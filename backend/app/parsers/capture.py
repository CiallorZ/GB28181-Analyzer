#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抓包文件底层读取（M01-02 / M02）

用 tshark 做报文抽取，但**不信任它的解析结果**——
SIP/SDP/RTP/PS 全部由本项目自研解析器处理，tshark 只负责：
1. 读文件、识别格式
2. 按过滤条件输出指定字段

原则：
- 流式读取，不把整个 pcap 载入内存
- 所有命令列表传参，不用 shell=True
- 每个外部进程都有超时，异常带上下文
"""
from __future__ import annotations

import hashlib
import logging
import os
import queue
import re
import struct
import subprocess
import tempfile
import threading
import time
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime

from ..core import analysis_control, toolchain
from . import rtp_analyzer

log = logging.getLogger('gb28181.capture')

# tshark 字段模式下 payload 通常是连续十六进制；仅在遇到异常格式时才回退到正则清理。
_HEX_CLEAN_RE = re.compile(r'[^0-9a-fA-F]')


def _payload_hex_to_bytes(value: str) -> bytes:
    """把 tshark 的 hex 字段转为 bytes，快路径避免逐包正则扫描。"""
    try:
        return bytes.fromhex(value)
    except (ValueError, TypeError):
        return bytes.fromhex(_HEX_CLEAN_RE.sub('', value))


# ---------------------------------------------------------------
# 工具定位
# ---------------------------------------------------------------
def refresh_tools() -> None:
    """Re-read manual paths, environment and PATH without restarting the app."""
    global TSHARK, CAPINFOS, FFMPEG, FFPROBE, DUMPCAP
    paths = toolchain.status()['tools']
    TSHARK = paths['tshark']['path']
    CAPINFOS = paths['capinfos']['path']
    FFMPEG = paths['ffmpeg']['path']
    FFPROBE = paths['ffprobe']['path']
    DUMPCAP = paths['dumpcap']['path']


TSHARK = None
CAPINFOS = None
FFMPEG = None
FFPROBE = None
DUMPCAP = None
refresh_tools()

TSHARK_TIMEOUT = 1800        # 单次 tshark 超时（秒）
FFMPEG_TIMEOUT = 900
MAX_PACKET_FOR_DETAIL = 5000  # 明细表最多入库多少条（其余仅保留索引）


class CaptureError(RuntimeError):
    """抓包读取失败，消息面向用户可读"""


# ---------------------------------------------------------------
# 文件信息（M01-02）
# ---------------------------------------------------------------
@dataclass
class FileInfo:
    filename: str = ''
    file_size: int = 0
    file_format: str = ''
    checksum: str = ''
    packet_count: int | None = None
    capture_start: datetime | None = None
    capture_end: datetime | None = None
    duration: float | None = None
    link_type: str = ''
    ip_count: int | None = None
    tcp_count: int | None = None
    udp_count: int | None = None
    warnings: list = field(default_factory=list)


def _run(cmd: list[str], timeout: int, what: str) -> subprocess.CompletedProcess:
    try:
        return analysis_control.run(cmd, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), capture_output=True, text=True,
                              errors='replace', timeout=timeout)
    except analysis_control.Cancelled:
        raise
    except subprocess.TimeoutExpired:
        raise CaptureError('%s 超时（%d 秒）' % (what, timeout))
    except FileNotFoundError:
        raise CaptureError('找不到程序：%s' % cmd[0])
    except Exception as e:
        raise CaptureError('%s 失败：%s' % (what, e))


def file_checksum(path: str, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def inspect_file(path: str) -> FileInfo:
    """提取抓包文件元信息（M01-02）"""
    if not TSHARK:
        raise CaptureError('未找到 tshark，请安装 Wireshark 或将 tshark 加入 PATH')

    info = FileInfo(
        filename=os.path.basename(path),
        file_size=os.path.getsize(path),
        checksum=file_checksum(path),
    )

    # 格式：读文件头魔数
    with open(path, 'rb') as f:
        magic = f.read(4)
    if magic == b'\xd4\xc3\xb2\xa1' or magic == b'\xa1\xb2\xc3\xd4':
        info.file_format = 'pcap'
    elif magic == b'\x0a\x0d\x0d\x0a':
        info.file_format = 'pcapng'
    else:
        info.file_format = 'unknown'
        info.warnings.append('文件头不是标准 pcap/pcapng 魔数，可能不是抓包文件')

    # capinfos 拿整体信息
    capinfos = CAPINFOS
    if not capinfos and TSHARK:
        for name in ('capinfos', 'capinfos.exe'):
            cand = os.path.join(os.path.dirname(TSHARK), name)
            if os.path.isfile(cand):
                capinfos = cand
                break
    if capinfos and os.path.isfile(capinfos):
        # -T -M 输出：第一行是表头，第二行是数据，都用 tab 分隔
        r = _run([capinfos, '-T', '-M', path], 120, 'capinfos')
        if r.returncode == 0:
            kv = _parse_capinfos(r.stdout)
            info.packet_count = _to_int(kv.get('Number of packets'))
            info.duration = _to_float(kv.get('Capture duration (seconds)'))
            info.link_type = kv.get('File encapsulation', '')
            info.capture_start = _parse_time(kv.get('Start time'))
            info.capture_end = _parse_time(kv.get('End time'))
            # capinfos 自己给的校验和可用于交叉核对
            sha = kv.get('SHA256', '')
            if sha and sha != info.checksum:
                info.warnings.append('文件校验和与 capinfos 计算不一致')
        else:
            info.warnings.append('capinfos 读取失败，文件可能损坏')

    # 文件有效性由 capinfos 与后续报文索引阶段共同保证；"未发现 IP 层流量"
    # 由 analyzer 在索引阶段按实际报文统计后给出。这里不再额外全量跑一遍
    # tshark io,phs —— 那会让每次分析都多读一遍完整抓包（大文件可达数十秒）。
    # 抓包完整性判断
    if info.packet_count is not None and info.packet_count == 0:
        info.warnings.append('文件内没有任何报文')
    if info.duration is not None and info.duration <= 0:
        info.warnings.append('抓包时间跨度异常（可能只有一个报文或时间戳损坏）')

    return info


def _parse_capinfos(stdout: str) -> dict:
    """解析 capinfos -T -M 的 tab 表格：首行表头，次行数据"""
    lines = [ln for ln in stdout.splitlines() if ln.strip()]
    if len(lines) < 2:
        return {}
    header = [h.strip() for h in lines[0].split('\t')]
    values = [v.strip() for v in lines[1].split('\t')]
    return {k: v for k, v in zip(header, values) if k}


def _to_int(s) -> int | None:
    try:
        return int(str(s).strip())
    except (TypeError, ValueError):
        return None


def _to_float(s) -> float | None:
    try:
        return float(str(s).strip())
    except (TypeError, ValueError):
        return None


def _parse_time(s) -> datetime | None:
    if not s:
        return None
    s = str(s).strip()
    for fmt in ('%Y-%m-%d %H:%M:%S.%f', '%Y-%m-%d %H:%M:%S',
                '%b %d, %Y %H:%M:%S.%f', '%b %d, %Y %H:%M:%S'):
        try:
            # capinfos 输出不带时区，这里按抓包机本地时间原样保留
            return datetime.strptime(s, fmt)  # noqa: DTZ007
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------
# 报文索引（M02）
# ---------------------------------------------------------------
PACKET_FIELDS = [
    'frame.number', 'frame.time_relative', 'frame.len',
    'ip.src', 'ip.dst', 'ipv6.src', 'ipv6.dst',
    'tcp.srcport', 'tcp.dstport', 'udp.srcport', 'udp.dstport',
    'frame.protocols',
]

# 帧在文件中的偏移与捕获长度：落库后查看单条报文可以直接 seek，
# 不必为了一个报文重扫整个抓包。放在 SIP 字段之后追加，避免打乱
# _load_sip 依赖的字段下标。
OFFSET_FIELDS = ['frame.file_offset', 'frame.cap_len']

# 不同 tshark 版本的字段集并不一致（例如部分 Linux 构建不提供
# frame.file_offset）。请求不存在的字段会让 tshark 直接报错退出，
# 因此这里先探测一次并缓存结果；不支持就退回到无偏移的旧路径。
_offset_fields_cache: list | None = None


def _supported_offset_fields() -> list:
    global _offset_fields_cache
    if _offset_fields_cache is not None:
        return _offset_fields_cache
    supported = []
    if TSHARK:
        try:
            probe = _run([TSHARK, '-G', 'fields'], 60, '读取 tshark 字段表')
            text = probe.stdout or ''
            available = set()
            for line in text.splitlines():
                parts = line.split('\t')
                # tshark -G fields 的列位在不同版本间有差异
                # （类型标记 / 缩写 / 字段名的顺序不完全一致），
                # 因此按「字段名精确出现在前几列」判断，兼容两种排布。
                if len(parts) < 2:
                    continue
                for name in OFFSET_FIELDS:
                    if name in parts[1:3]:
                        available.add(name)
            if all(f in available for f in OFFSET_FIELDS):
                supported = list(OFFSET_FIELDS)
        except Exception:
            supported = []
    _offset_fields_cache = supported
    return supported

# 地址和端口直接复用报文索引字段。部分 TShark 版本收到重复的 -e
# 时只填最后一列，会把前面索引列的 IP 和端口留空。
SIP_FIELDS = [
    'sip.CSeq', 'sip.Status-Code',
    'sip.Request-Line', 'sip.Status-Line',
    'sip.msg_hdr', 'sip.msg_body',
]


def _tshark_lines(cmd, timeout: float = TSHARK_TIMEOUT):
    # A capture with many diagnostics can fill a stderr pipe while stdout
    # is still being read. Spool stderr and retain only a short error excerpt.
    #
    # 流式读取后不再有 subprocess.run(timeout=...)，但外部进程仍必须有
    # 时限：tshark 卡在坏抓包或失效的网络盘上时，不能把分析线程永久挂住。
    # 关键：``for line in proc.stdout`` 可能在进程一行都不输出时无限阻塞，
    # 所以把阻塞读放进后台线程，主线程按 deadline 有界地取队列，确保
    # "一行不出" 和 "输出中途卡住" 两种情况都会超时。
    with tempfile.TemporaryFile() as stderr:
        proc = subprocess.Popen(
            cmd, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            stdout=subprocess.PIPE, stderr=stderr, text=True, errors='replace',
            bufsize=1 << 20)
        started = time.monotonic()
        lines: queue.Queue = queue.Queue()
        reader_error: list[BaseException] = []

        def _read_stdout():
            try:
                for line in proc.stdout:
                    lines.put(line)
            except BaseException as exc:      # 让读错误在主线程可见
                reader_error.append(exc)
            finally:
                lines.put(None)                # EOF 哨兵：与真实输出行(None 不会出现)区分

        thread = threading.Thread(target=_read_stdout, daemon=True)
        thread.start()
        try:
            with analysis_control.track(proc):
                while True:
                    remaining = timeout - (time.monotonic() - started)
                    if remaining <= 0:
                        raise CaptureError('tshark 读取超时（%g 秒）' % timeout)
                    try:
                        # 有界等待：stdout 阻塞时仍能检查 deadline
                        line = lines.get(timeout=min(remaining, 0.5))
                    except queue.Empty:
                        analysis_control.checkpoint()
                        continue
                    if line is None:
                        break
                    yield line
                if reader_error:
                    raise reader_error[0]
                try:
                    status = proc.wait(timeout=10)
                except subprocess.TimeoutExpired as exc:
                    raise CaptureError('tshark 输出结束后未能正常退出') from exc
                analysis_control.checkpoint()
                if status:
                    size = stderr.seek(0, os.SEEK_END)
                    stderr.seek(max(0, size - 1600))
                    error = stderr.read(1600).decode('utf-8', errors='replace').strip()
                    raise CaptureError('tshark 读取报文失败：' + (error[-400:] or f'退出码 {status}'))
        except FileNotFoundError as exc:
            # 工具路径失效（Wireshark 被卸载/移动）时给出可读错误，
            # 而不是把 WinError 2 原样写进任务错误信息。
            raise CaptureError('找不到程序：%s' % cmd[0]) from exc
        finally:
            if proc.poll() is None:
                proc.kill()
                # 不让 wait() 无限挂住：短等后仍未退出就再 kill 并直接回收，
                # 避免坏进程/假进程把分析线程钉死在 finally 里。
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            if proc.stdout:
                proc.stdout.close()           # 读线程若有阻塞读，会随之退出


def iter_packets(path: str, display_filter: str | None = None,
                 limit: int | None = None, include_sip: bool = False):
    """流式产出报文索引，避免一次性载入内存

    yield dict:
      number, ts, src_ip, dst_ip, src_port, dst_port, transport, length, protocols
      sip —— 仅在 include_sip=True 且该报文含 SIP 字段时出现，元组顺序与
             _load_sip 的字段顺序完全一致：
             (frame, time, ip.src, udp.srcport, tcp.srcport, ip.dst,
              udp.dstport, tcp.dstport, sip.CSeq, sip.Status-Code,
              sip.Request-Line, sip.Status-Line, sip.msg_hdr, sip.msg_body)
    """
    if not TSHARK:
        raise CaptureError('未找到 tshark')

    offset_fields = _supported_offset_fields()

    def _read(with_offsets):
        """读取报文索引；with_offsets=False 时不请求偏移字段。"""
        fields = (PACKET_FIELDS + (SIP_FIELDS if include_sip else [])
                  + (offset_fields if with_offsets else []))
        cmd = [TSHARK, '-r', path, '-T', 'fields',
               '-E', 'separator=\x1f', '-E', 'occurrence=f']
        if display_filter:
            cmd += ['-Y', display_filter]
        for f in fields:
            cmd += ['-e', f]

        count = 0
        with closing(_tshark_lines(cmd)) as lines:
            for line in lines:
                parts = line.rstrip('\r\n').split('\x1f')
                while len(parts) < len(fields):
                    parts.append('')
                (num, ts, ln, ip_src, ip_dst, v6_src, v6_dst,
                 t_sport, t_dport, u_sport, u_dport, protos) = parts[:12]

                if not num:
                    continue
                transport = ''
                if t_sport or t_dport:
                    transport = 'TCP'
                elif u_sport or u_dport:
                    transport = 'UDP'

                def _int(v):
                    try:
                        return int(v)
                    except (TypeError, ValueError):
                        return None

                item = {
                    'number': _int(num),
                    # R3-P2-10：float(ts) 原在 try 之外，单行坏时间戳会
                    # 杀死整个索引扫描；改走安全转换，坏值记 None。
                    'ts': _to_float(ts),
                    'src_ip': ip_src or v6_src or None,
                    'dst_ip': ip_dst or v6_dst or None,
                    'src_port': _int(t_sport) or _int(u_sport),
                    'dst_port': _int(t_dport) or _int(u_dport),
                    'transport': transport,
                    'length': _int(ln) or 0,
                    'protocols': protos or '',
                }
                if include_sip:
                    sip = parts[12:12 + len(SIP_FIELDS)]
                    if any(sip):
                        item['sip'] = (num, ts, ip_src, u_sport, t_sport,
                                       ip_dst, u_dport, t_dport, *sip)
                # 偏移字段在最末尾；该 tshark 不支持时留 0 表示"未知"，
                # 调用方会回退到全量扫描。
                if with_offsets and offset_fields:
                    offset_idx = len(fields) - len(offset_fields)
                    item['file_offset'] = _int(parts[offset_idx]) or 0
                    item['raw_length'] = _int(parts[offset_idx + 1]) or 0
                else:
                    item['file_offset'] = 0
                    item['raw_length'] = 0
                yield item
                count += 1
                if limit and count >= limit:
                    break

    # 探测可能误判（例如某些构建的字段表与实际不一致），因此再加一道兜底：
    # 带偏移字段的读取失败时，降级为不带偏移重跑一次，并永久关闭偏移支持。
    global _offset_fields_cache
    try:
        for item in _read(bool(offset_fields)):
            yield item
        return
    except CaptureError:
        if not offset_fields:
            raise
        log.warning('tshark 不支持帧偏移字段，降级为不带偏移的读取')
    _offset_fields_cache = []
    for item in _read(False):
        yield item


# ---------------------------------------------------------------
# 域值抽取（供 SIP / RTP / TCP 流使用）
# ---------------------------------------------------------------
def iter_fields(path: str, fields: list[str],
                display_filter: str | None = None,
                separator: str = '\x1f'):
    """流式产出字段行，避免把整份 tshark 输出读进内存

    大抓包（数百 MB）时 ``subprocess.run(capture_output=True)`` 会同时
    持有 stdout/stderr 的完整字符串；RTP 载荷还要按十六进制展开成
    两倍大小的文本。这里改为逐行读取，调用方按需聚合或丢弃。
    """
    if not TSHARK:
        raise CaptureError('未找到 tshark')
    cmd = [TSHARK, '-r', path, '-T', 'fields',
           '-E', 'separator=' + separator, '-E', 'occurrence=f']
    if display_filter:
        cmd += ['-Y', display_filter]
    for f in fields:
        cmd += ['-e', f]
    with closing(_tshark_lines(cmd)) as lines:
        for line in lines:
            if not line.strip():
                continue
            parts = line.rstrip('\r\n').split(separator)
            while len(parts) < len(fields):
                parts.append('')
            yield parts[:len(fields)]


def extract_fields(path: str, fields: list[str], display_filter: str | None = None,
                   separator: str = '\x1f') -> list[list[str]]:
    """按字段抽取，返回二维列表。用于 SIP 头、RTP 头等结构化数据"""
    return list(iter_fields(path, fields, display_filter, separator))


# ---------------------------------------------------------------
# RTP 抽取（自研，不依赖 tshark 的 rtp 解码器）
# ---------------------------------------------------------------
# TCP 重组需要保存完整段；为防止多路大码流把内存吃光，设一个全局预算。
# 超出后仍记录时间窗与元信息，但不再保存负载，并在结果里标记。
TCP_PAYLOAD_KEEP_BYTES = 256 * 1024 * 1024


def dump_tcp_segments(path: str) -> dict:
    """导出 TCP 负载段，按「stream + 方向」聚合

    返回 {key: {segs: {seq: bytes}, meta: {...}, t0, t1, truncated}}

    一个 tcp.stream 天然是双向的，两个方向各有独立的 seq 空间。
    混在一起按 seq 排序时，反向数据会被判成"空洞"，reassemble_tcp
    会补出几百 KB 的零字节，RFC4571 随之错位。这里按方向拆开，
    并顺手记录该方向负载段的起止时间，调用方不必再跑一次 tshark。
    """
    if not TSHARK:
        raise CaptureError('未找到 tshark')
    streams: dict = {}
    kept_bytes = 0
    rows = iter_fields(path, [
        'tcp.stream', 'tcp.seq_raw', 'tcp.time_relative',
        'ip.src', 'tcp.srcport', 'ip.dst', 'tcp.dstport', 'tcp.payload'
    ], 'tcp.len>0')
    for r in rows:
        sid, seq_s, ts_s, sip, sport, dip, dport, hexpay = (r + [''] * 8)[:8]
        if not hexpay or not seq_s:
            continue
        try:
            seq = int(seq_s)
            data = _payload_hex_to_bytes(hexpay)
            ts = float(ts_s) if ts_s else 0.0
        except (ValueError, TypeError):
            continue
        if not data:
            continue
        key = '%s:%s:%s->%s:%s' % (sid, sip, sport, dip, dport)
        entry = streams.setdefault(key, {
            'segs': {}, 'meta': {}, 'seg_ts': {}, 'seg_last_ts': {},
            't0': None, 't1': None, 'truncated': False,
        })
        entry['t0'] = ts if entry['t0'] is None else min(entry['t0'], ts)
        entry['t1'] = ts if entry['t1'] is None else max(entry['t1'], ts)
        if not entry['meta']:
            entry['meta'] = {
                'ts': ts,
                'stream_id': sid,
                # R3-P2-10：端口 int() 原在 try 之外，坏值会杀死整个
                # TCP 提取；改走 _to_int，坏值记 None。
                'src_ip': sip, 'src_port': _to_int(sport),
                'dst_ip': dip, 'dst_port': _to_int(dport),
            }
        if kept_bytes + len(data) > TCP_PAYLOAD_KEEP_BYTES:
            entry['truncated'] = True
            continue
        # 同一 seq 的重传/重叠段：保留首段内容，时间取最早到达；
        # seg_last_ts 记录该字节范围最后一次出现的时间。
        if seq in entry['segs']:
            same = entry['segs'][seq] == data
            entry['seg_ts'][seq] = min(entry['seg_ts'].get(seq, ts), ts)
            entry['seg_last_ts'][seq] = max(entry['seg_last_ts'].get(seq, ts), ts)
            if same:
                continue
        kept_bytes += len(data)
        entry['segs'][seq] = data
        entry['seg_ts'].setdefault(seq, ts)
        entry['seg_last_ts'].setdefault(seq, ts)
    return streams


# UDP RTP 的载荷只为编码分析/预览保留开头一段；统计所需的 RTP 头始终保留。
# 不设上限时，一份 227 MiB 的抓包在 Python 里会膨胀到 2.6 GiB。
RTP_PAYLOAD_KEEP_SECONDS = 60.0
RTP_PAYLOAD_KEEP_BYTES = 256 * 1024 * 1024
RTP_HEADER_BYTES = 12


def extract_udp_rtp_and_rtcp(path: str) -> tuple[list, list, dict]:
    """一次扫描同时抽取 UDP RTP 与 RTCP

    大抓包只保留每条流开头 60 秒 / 全局 256 MiB 的完整 RTP 载荷，
    之后的包仍保留 RTP 头和真实载荷长度，包数、码率、序号缺口
    统计不受影响；只有 PS/ES 编码分析与预览取样会被限制。

    RTCP 通常很小，全部保留；compound 包交给 rtcp_analyzer 解析。

    第三返回值是预算命中情况：{'hit': bool, 'truncated_streams': int,
    'truncated_packets': int, 'truncated_stream_keys': [(ssrc, src_ip,
    src_port, dst_ip, dst_port), ...]}。调用方把它并入 media_limits，
    否则纯 UDP 大抓包即使编码分析只取了前 60 秒，结论也不会带任何
    限定（B-04）。
    """
    if not TSHARK:
        raise CaptureError('未找到 tshark')
    rtp_out: list = []
    rtcp_out: list = []
    stream_start: dict = {}
    kept_bytes = 0
    truncated_streams: set = set()
    truncated_packets = 0
    for r in iter_fields(path, [
        'frame.number', 'frame.time_relative',
        'ip.src', 'udp.srcport', 'ip.dst', 'udp.dstport', 'udp.payload',
        # 墙钟时间只给 RTCP 用：SR 里的 NTP 是发送端时钟，和抓包机时钟
        # 一比就能看出两端时间偏差（含单向传输时延）。
        'frame.time_epoch',
    ], 'udp.length>20'):
        r = (r + [''] * 8)[:8]
        try:
            payload = _payload_hex_to_bytes(r[6])
        except (ValueError, TypeError):
            continue
        if len(payload) < 8 or (payload[0] >> 6) != 2:
            continue
        try:
            ts = float(r[1]) if r[1] else 0.0
            frame = int(r[0]) if r[0] else 0
        except (TypeError, ValueError):
            continue
        epoch = None
        if r[7]:
            try:
                epoch = float(r[7])
            except ValueError:
                epoch = None
        meta = {
            'frame': frame, 'ts': ts, 'epoch': epoch,
            # R3-P2-10：端口 int() 原在 try 之外，坏值会杀死整个 RTP 阶段；
            # 改走 _to_int，坏值记 None。
            'src_ip': r[2], 'src_port': _to_int(r[3]),
            'dst_ip': r[4], 'dst_port': _to_int(r[5]),
        }
        # 先判 RTCP：版本位与 RTP 相同，PT 200-207 不属于媒体统计。
        if rtp_analyzer.is_rtcp(payload):
            rtcp_out.append({**meta, 'payload': payload})
            continue
        if len(payload) < 12:
            continue
        ssrc_key = payload[8:12]
        stream_key = (ssrc_key, r[2], r[3], r[4], r[5])
        t0 = stream_start.setdefault(stream_key, ts)
        keep = (ts - t0 <= RTP_PAYLOAD_KEEP_SECONDS
                and kept_bytes + len(payload) <= RTP_PAYLOAD_KEEP_BYTES)
        if keep:
            kept_bytes += len(payload)
            kept = payload
        else:
            # 至少保留固定头，上层还要解析序号/时间戳/SSRC。
            kept = payload[:RTP_HEADER_BYTES]
            truncated_packets += 1
            truncated_streams.add((
                int.from_bytes(ssrc_key, 'big'),
                r[2], _to_int(r[3]),
                r[4], _to_int(r[5])))
        rtp_out.append({
            **meta,
            'payload': kept,
            'payload_size': len(payload),
            'payload_truncated': not keep,
        })
    budget = {
        'hit': bool(truncated_streams),
        'truncated_streams': len(truncated_streams),
        'truncated_packets': truncated_packets,
        'truncated_stream_keys': sorted(
            truncated_streams, key=lambda k: (str(k[1]), k[0] or 0)),
    }
    return rtp_out, rtcp_out, budget


def extract_udp_rtp(path: str) -> list:
    """抽取 UDP 承载的 RTP（兼容旧调用，RTCP 由新接口单独返回）"""
    return extract_udp_rtp_and_rtcp(path)[0]


def _read_pcap_frame(path: str, offset: int, length: int) -> bytes | None:
    """按文件偏移直接读取一帧原始字节（经典 pcap 格式）。

    经典 pcap 的结构固定：16 字节全局头，之后每帧是 16 字节包头 + 载荷。
    因此给定 frame.file_offset 可以直接 seek 取回整帧，无需重扫整个文件。
    pcapng 的块结构不固定，这里不解析，由调用方回退到全量扫描。
    """
    if offset <= 0 or length <= 0:
        return None
    try:
        with open(path, 'rb') as fh:
            magic = fh.read(4)
            if magic not in (b'\xd4\xc3\xb2\xa1', b'\xa1\xb2\xc3\xd4',
                             b'\x4d\x3c\xb2\xa1', b'\xa1\xb2\x3c\x4d'):
                return None  # pcapng 或未知格式
            fh.seek(offset)
            header = fh.read(16)
            if len(header) < 16:
                return None
            incl_len = struct.unpack('<I' if magic in (b'\xd4\xc3\xb2\xa1', b'\x4d\x3c\xb2\xa1')
                                     else '>I', header[8:12])[0]
            if incl_len <= 0 or incl_len > length + 4096:
                return None
            return fh.read(incl_len)
    except OSError:
        return None


def extract_raw_packet_at(path: str, number: int, file_offset: int = 0,
                          raw_length: int = 0) -> tuple[bytes | None, bool]:
    """优先按已知偏移直接读取单帧原始字节；不可用时回退到全量扫描。

    返回 (data, fell_back)：fell_back 为真表示走了全量扫描回退路径
    （无偏移，或偏移读取失败），调用方据此在响应里标注
    （R3-P1-10），引导用户重分析一次拿到偏移。
    """
    if file_offset and raw_length:
        data = _read_pcap_frame(path, file_offset, raw_length)
        if data:
            return data, False
    return extract_raw_packet(path, number), True


def extract_raw_packet(path: str, number: int) -> bytes | None:
    """按报文号取原始字节（M12 十六进制视图）"""
    if not TSHARK:
        raise CaptureError('未找到 tshark')
    # -x 输出完整帧；不再先跑一次 fields 查询（结果未使用，纯浪费）
    r2 = _run([TSHARK, '-r', path, '-Y', 'frame.number==%d' % number,
               '-x'], 120, '读取报文十六进制')
    if r2.returncode != 0:
        return None
    # -x 输出形如：
    # 0000  00 11 22 ...   ....
    chunks = []
    for line in r2.stdout.splitlines():
        m = line.strip()
        if not m or ':' in m.split(' ')[0] if m else True:
            continue
        # 跳过非数据行
        parts = m.split()
        if not parts or len(parts[0]) != 4:
            continue
        try:
            int(parts[0], 16)
        except ValueError:
            continue
        hexbytes = []
        for p in parts[1:]:
            if len(p) == 2:
                try:
                    int(p, 16)
                    hexbytes.append(p)
                except ValueError:
                    break
            else:
                break
        if hexbytes:
            chunks.append(''.join(hexbytes))
    if not chunks:
        return None
    try:
        return bytes.fromhex(''.join(chunks))
    except ValueError:
        return None
