#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第五轮后端打磨（R5-B-01～R5-B-07）回归测试。"""
from __future__ import annotations

import struct
import threading
import time

import pytest

from app.core import analysis_control
from app.parsers import rtp_analyzer


def _distinct_ssrc_buf(n_frames: int) -> bytes:
    """每帧 SSRC 各不相同：任何一组都达不到 min_pkts=3，扫描无法提前退出。

    与走查探针对抗形状一致：700,000 帧约 9.8MB，无取消时本机约 11～22 秒。
    """
    out = bytearray()
    for i in range(n_frames):
        rtp = bytes([0x80, 96]) + struct.pack('>HII', i % 65536, 1000 + i,
                                              1000 + i)
        out += len(rtp).to_bytes(2, 'big') + rtp
    return bytes(out)


def test_r5_b01_rfc4571_inner_loop_cancel():
    """R5-B-01：内层帧循环每 65536 个 frame_ops 检查取消。

    0.5 秒后取消：之前内层全程无检查点，要等 2,000,000 帧次预算耗尽
    （无取消约 11.47 秒）才轮到外层检查点；现在应远小于该耗时。
    """
    buf = _distinct_ssrc_buf(700000)
    control = analysis_control.Control()
    token = analysis_control.current.set(control)
    try:
        threading.Timer(0.5, control.cancel).start()
        t0 = time.monotonic()
        with pytest.raises(analysis_control.Cancelled):
            rtp_analyzer.parse_rfc4571_streams(buf)
        dt = time.monotonic() - t0
        assert dt < 3.0, '取消后 %.2fs 才中断，内层检查点未生效' % dt
    finally:
        analysis_control.current.reset(token)


def test_r5_b02_pdml_cache_stale_across_file(monkeypatch, tmp_path):
    """R5-B-02：同一任务换文件重分析，PDML 缓存不再返回旧文件协议树。

    键含文件路径 + 大小/mtime 指纹：换路径、同路径覆写都重新扫描；
    同一文件第二次点击仍命中缓存。
    """
    from app.api import diagnostics

    diagnostics._LAYERS_CACHE.clear()
    calls = {'n': 0}

    def fake_uncached(path, number, raw=None):
        calls['n'] += 1
        return [{'name': 'sip', 'path': path, 'fields': []}]

    monkeypatch.setattr(diagnostics, '_build_layers_uncached', fake_uncached)
    a = tmp_path / 'a.pcap'
    a.write_bytes(b'A' * 10)
    b = tmp_path / 'b.pcap'
    b.write_bytes(b'B' * 10)

    r1 = diagnostics._build_layers(1, str(a), 5)
    r2 = diagnostics._build_layers(1, str(a), 5)
    assert calls['n'] == 1 and r1 == r2  # 同文件命中缓存

    r3 = diagnostics._build_layers(1, str(b), 5)
    assert calls['n'] == 2
    assert r3[0]['path'] == str(b)  # 换文件重新扫描，不再返回 /a.pcap 的树

    a.write_bytes(b'A' * 20)  # 同路径覆写：大小变了，指纹失效
    r4 = diagnostics._build_layers(1, str(a), 5)
    assert calls['n'] == 3
    assert r4[0]['path'] == str(a)


def test_r5_b02_pdml_cache_key_still_distinguishes_missing_paths(monkeypatch):
    """R5-B-02：stat 失败的路径（如测试里的假路径）退化到只含路径的键，
    不同路径仍不互相命中。"""
    from app.api import diagnostics

    diagnostics._LAYERS_CACHE.clear()
    calls = {'n': 0}

    def fake_uncached(path, number, raw=None):
        calls['n'] += 1
        return [{'name': 'sip', 'path': path, 'fields': []}]

    monkeypatch.setattr(diagnostics, '_build_layers_uncached', fake_uncached)
    r1 = diagnostics._build_layers(1, '/a.pcap', 5)
    r2 = diagnostics._build_layers(1, '/b.pcap', 5)
    assert calls['n'] == 2
    assert r1[0]['path'] == '/a.pcap'
    assert r2[0]['path'] == '/b.pcap'


def _sip_row(i, sport='5060', dport='5060', number=None, ts=None):
    """一行 _load_sip 输入：14 列，与 capture.iter_packets 的 SIP 顺带字段同序。"""
    hdr = ('From: <sip:a@b>;tag=1\\r\\nTo: <sip:c@d>\\r\\nCall-ID: abc\\r\\n'
           'CSeq: 1 INVITE\\r\\n')
    return (str(i) if number is None else number,
            str(0.1 * i) if ts is None else ts,
            '10.0.0.1', sport, '', '10.0.0.2', dport, '',
            '1 INVITE', '', 'INVITE sip:x SIP/2.0', '', hdr, '')


def test_r5_b03_load_sip_bad_values_kept_as_none_skipped_counted(db, make_task):
    """R5-B-03：坏端口记 None、行保留；坏帧号/坏时间戳/缺列的行跳过并计数。

    之前 meta 构造的 int()/float() 在 try 之外，坏值行被 continue 静默
    丢弃、无计数：走查探针里坏端口行直接丢了 1 行。
    """
    from app.models.entities import SipMessage
    from app.services import analyzer

    task = make_task()
    rows = [
        _sip_row(1),                                        # 好行
        _sip_row(2, sport='abc', dport='xyz'),              # 坏端口：保留，端口 None
        _sip_row(3, number='xx'),                           # 坏帧号：跳过
        _sip_row(4, ts='yy'),                               # 坏时间戳：跳过
        ('9',),                                             # 缺列：跳过
    ]
    counters: dict = {}
    out = analyzer._load_sip(db, task, 'ignored.pcap', rows_raw=rows,
                             counters=counters)

    assert len(out) == 2
    assert db.query(SipMessage).filter(
        SipMessage.task_id == task.id).count() == 2
    bad_port = [m for m in out if m['info'].packet_number == 2][0]['info']
    assert bad_port.source_port is None
    assert bad_port.destination_port is None
    assert counters.get('sip_skipped_rows') == 3


def test_r5_b03_skipped_rows_surface_as_cap001():
    """R5-B-03：_run 第 7 步把跳过行数记入 limits 后，diagnose 应产出
    一条 CAP-001 诊断（与 media_limits 同口径）。"""
    from app.services import diagnosis as diag_engine

    diags = diag_engine.diagnose({
        'sessions': [], 'streams': [], 'messages': [], 'capture_end': None,
        'limits': [{'code': 'sip_skipped_rows', 'level': 'warning',
                    'message': 'SIP 信令解析跳过 3 行（帧号或时间戳数值'
                               '无法解析）；端口等坏值记为空值保留，未跳过'}],
    })
    assert any(d.rule_id == 'CAP-001' and '跳过 3 行' in d.description
               for d in diags)


def test_r5_b04_tcp_wrap_flag_arrival_order_independent():
    """R5-B-04：同一组跨回绕点的段，两种到达顺序都应报 wrapped。

    之前 wrapped 依赖首段到达顺序：回绕后的段先到时 anchor 落在
    回绕后，展开值永远 < 2^32，漏报（走查探针：False/True）。
    """
    _, _, info_post_first = rtp_analyzer.reassemble_tcp_with_spans(
        {100: b'A' * 100, 0xFFFFFF00: b'B' * 100})
    _, _, info_pre_first = rtp_analyzer.reassemble_tcp_with_spans(
        {0xFFFFFF00: b'B' * 100, 100: b'A' * 100})
    assert info_post_first['wrapped'] is True
    assert info_pre_first['wrapped'] is True


def test_r5_b04_tcp_wrap_flag_false_without_wrap():
    """R5-B-04：不跨回绕点的窗口两种顺序都不报 wrapped（无假阳性）。"""
    _, _, info_high = rtp_analyzer.reassemble_tcp_with_spans(
        {0xFFFFFF00: b'B' * 100, 0xFFFFFF80: b'C' * 100})
    _, _, info_low = rtp_analyzer.reassemble_tcp_with_spans(
        {100: b'A' * 100, 200: b'B' * 100})
    assert info_high['wrapped'] is False
    assert info_low['wrapped'] is False


def test_r5_b05_session_metrics_404_for_missing_session(client):
    """R5-B-05：不存在的会话 session_metrics 应报 404（与 session_sip
    同款），不再返回 200 空列表。"""
    r = client.get('/api/v1/sessions/999999/metrics')
    assert r.status_code == 404
    assert '会话不存在' in str(r.json())


def test_r5_b06_report_time_has_utc_suffix():
    """R5-B-06：MD/HTML 正文时间带 ' UTC' 后缀（与 JSON 分支的 Z 同口径），
    空值仍为 '—'。此前裸 strftime 无时区标注。"""
    from datetime import datetime

    from app.services import report

    assert report._time(datetime(2026, 12, 1, 8, 30, 0)) == '2026-12-01 08:30:00 UTC'  # noqa: DTZ001
    assert report._time(None) == '—'


def _big_stream(n_packets=200000):
    """单流大包：与走查探针同形，20 万包无取消约 1.60 秒。"""
    return [rtp_analyzer.RtpPacket(
        seq=i % 65536, timestamp=1000 + (i // 50), ssrc=1234,
        payload_type=96, marker=(i % 50 == 49), size=1200,
        payload=b'\x00' * 100, arrival=i * 0.02)
        for i in range(n_packets)]


def test_r5_b07_analyze_stream_cancel_midway():
    """R5-B-07：analyze_stream 内部多处 O(n) 循环定期 checkpoint。

    之前单流 20 万包 1.60 秒全程不可取消；现 0.5 秒后取消应在远小于
    整段耗时内中断。
    """
    pkts = _big_stream()
    control = analysis_control.Control()
    token = analysis_control.current.set(control)
    try:
        threading.Timer(0.5, control.cancel).start()
        t0 = time.monotonic()
        with pytest.raises(analysis_control.Cancelled):
            rtp_analyzer.analyze_stream(pkts, transport='UDP')
        dt = time.monotonic() - t0
        assert dt < 1.0, '取消后 %.2fs 才中断（整段约 1.60 秒）' % dt
    finally:
        analysis_control.current.reset(token)
