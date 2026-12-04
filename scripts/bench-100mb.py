#!/usr/bin/env python3
"""100 MB PCAP 解析基准（手动 / 单独 CI job 运行）。

默认生成一个约 100 MB 的合法 pcap（UDP/RTP），然后：
  1. 若 TShark 可用，走真实 `capture.extract_udp_rtp_and_rtcp` 解析；
  2. 无条件测量 Python 侧的 RTP 统计与帧索引构建，作为无外部工具时的
     可重复基线。
不打印虚构数字：没有 TShark 时 extract 字段明确为 skipped。

Usage:
  python scripts/bench-100mb.py --size-mb 100 --keep
  # 用指定解释器时直接用它运行脚本，例如：
  # backend/.venv/Scripts/python.exe scripts/bench-100mb.py --size-mb 100
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / 'backend'
OUT = ROOT / 'build' / 'bench-100mb.json'


def build_pcap(path: Path, size_mb: int) -> tuple[int, float]:
    target = size_mb * 1024 * 1024
    # Ethernet 14 + IPv4 20 + UDP 8 + RTP 12 + payload
    payload = 1400 - 14 - 20 - 8 - 12
    frame = bytearray()
    frame += b'\x00\x11\x22\x33\x44\x55'          # dst mac
    frame += b'\x66\x77\x88\x99\xaa\xbb'          # src mac
    frame += b'\x08\x00'                          # IPv4
    frame += bytes([0x45, 0x00]) + struct.pack('>H', 20 + 8 + 12 + payload)
    frame += b'\x00\x00\x00\x00'                  # id/flags
    frame += b'\x40\x11\x00\x00'                  # ttl/udp
    frame += bytes([192, 168, 1, 10]) + bytes([10, 12, 0, 18])  # ips
    frame += struct.pack('>HH', 5000, 9000)
    frame += struct.pack('>H', 8 + 12 + payload)
    frame += b'\x00\x00'                          # checksum (unchecked)
    frame += b'\x80\x60'                          # RTP v2, PT 96
    frame += b'\x00\x00'                          # seq patched per packet
    frame += b'\x00\x00\x00\x00'                  # ts patched
    frame += b'\x00\x00\x00\x2a'                  # ssrc
    frame += b'\x00' * payload
    record = 16 + len(frame)
    count = max(1, target // record)

    started = time.perf_counter()
    with open(path, 'wb') as fh:
        # little-endian pcap, microsecond timestamps
        fh.write(struct.pack('<IHHIIII', 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1))
        base = 1_700_000_000
        for i in range(count):
            frame[44:46] = struct.pack('>H', i & 0xFFFF)
            frame[46:50] = struct.pack('>I', (i * 2880) & 0xFFFFFFFF)
            sec = base + i // 50
            usec = (i % 50) * 20000
            fh.write(struct.pack('<IIII', sec, usec, len(frame), len(frame)))
            fh.write(frame)
    return count, time.perf_counter() - started


def parser_only(count: int) -> dict:
    sys.path.insert(0, str(BACKEND))
    from app.parsers import rtp_analyzer
    packets = [
        rtp_analyzer.RtpPacket(
            seq=i & 0xFFFF, timestamp=(i * 2880) & 0xFFFFFFFF, ssrc=42,
            payload_type=96, marker=(i % 50 == 49), arrival=i / 50.0,
            size=1400, payload=b'\x00' * 256, payload_size=256)
        for i in range(count)
    ]
    started = time.perf_counter()
    stat = rtp_analyzer.analyze_stream(packets, transport='UDP')
    elapsed = time.perf_counter() - started
    return {
        'seconds': round(elapsed, 3),
        'packets': stat.packet_count,
        'frames_indexed': len(stat.frame_index.get('frames') or []),
        'packets_per_second': round(stat.packet_count / elapsed) if elapsed else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--size-mb', type=int, default=100)
    parser.add_argument('--keep', action='store_true')
    parser.add_argument('--require-extract', action='store_true')
    parser.add_argument('--max-seconds', type=float, default=0)
    args = parser.parse_args()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    # Ubuntu 版 tshark 受 AppArmor 限制，只能读取 /tmp 下的抓包；放到系统
    # 临时目录既兼容该限制，也避免把 100 MB 中间文件留在工作区。
    tmp_root = '/tmp' if os.name == 'posix' and os.path.isdir('/tmp') else None
    bench_dir = Path(tempfile.mkdtemp(prefix='gb28181-bench-', dir=tmp_root))
    pcap = bench_dir / f'bench-{args.size_mb}mb.pcap'
    os.environ.setdefault('DATA_DIR', str(OUT.parent / 'bench-data'))
    os.environ.setdefault('DATABASE_URL',
                          'sqlite:///' + (OUT.parent / 'bench-data' / 'bench.db').as_posix())

    count, write_seconds = build_pcap(pcap, args.size_mb)
    size = pcap.stat().st_size
    result = {
        'environment': {
            'size_mb': args.size_mb, 'file_bytes': size, 'packets': count,
            'python': sys.version.split()[0], 'platform': sys.platform,
            'generation_seconds': round(write_seconds, 3),
        },
        'extract': {'status': 'skipped', 'reason': 'TShark 不可用'},
        'parser': parser_only(count),
    }

    try:
        sys.path.insert(0, str(BACKEND))
        from app.parsers import capture
        if capture.TSHARK:
            started = time.perf_counter()
            rtp, _rtcp, _budget = capture.extract_udp_rtp_and_rtcp(str(pcap))
            elapsed = time.perf_counter() - started
            result['extract'] = {
                'status': 'ok', 'seconds': round(elapsed, 3),
                'rtp_packets': len(rtp),
                'mb_per_second': round(size / 1024 / 1024 / elapsed, 1) if elapsed else None,
                'tshark': capture.TSHARK,
            }
    except ImportError as exc:
        # R3-P2-21：系统解释器缺依赖（如 dotenv）时记 skipped + 原因
        # “依赖缺失”，与“提取失败”区分，不让读报告的人误判。
        result['extract'] = {'status': 'skipped',
                             'reason': '依赖缺失：%s' % exc}
    except Exception as exc:  # noqa: BLE001 - 基准脚本如实记录失败
        result['extract'] = {'status': 'failed', 'reason': str(exc)}

    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not args.keep:
        pcap.unlink(missing_ok=True)
        bench_dir.rmdir()

    extract = result['extract']
    if args.require_extract and extract.get('status') != 'ok':
        print(f"BENCH FAILED: 需要 TShark 完成 100 MB 提取，实际状态={extract.get('status')}",
              file=sys.stderr)
        raise SystemExit(2)
    seconds = extract.get('seconds')
    if args.max_seconds and seconds is not None and seconds > args.max_seconds:
        print(f'BENCH FAILED: 提取耗时 {seconds:.3f}s 超过基线容忍 {args.max_seconds:.1f}s',
              file=sys.stderr)
        raise SystemExit(3)


if __name__ == '__main__':
    main()
