#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R3-P1-07：纯 Python 长循环里的取消检查点与进度刷新。"""
from __future__ import annotations

import pytest

from app.core import analysis_control
from app.services import analyzer


def _sip_rows(n):
    return [(str(i), str(0.1 * i), '10.0.0.1', '5060', '', '10.0.0.2', '5060',
             '', '1 INVITE', '', 'INVITE sip:x SIP/2.0', '',
             'From: <sip:a@b>;tag=1\\r\\nTo: <sip:c@d>\\r\\nCall-ID: abc\\r\\n'
             'CSeq: 1 INVITE\\r\\n', '')
            for i in range(1, n + 1)]


def test_load_sip_checks_cancel_every_2000_rows(db, make_task, monkeypatch):
    """_load_sip 每 2,000 条调一次 checkpoint：20,000 条不再是
    6.41 秒不可取消的整段（review-3 实测速率）。"""
    task = make_task()
    calls = []
    real = analysis_control.checkpoint
    monkeypatch.setattr(analysis_control, 'checkpoint',
                        lambda: calls.append(1) or real())

    out = analyzer._load_sip(db, task, 'ignored.pcap',
                             rows_raw=_sip_rows(4500))

    assert len(out) == 4500
    # tick 在 2,000 / 4,000 各一次，_set_progress 在同两点各调一次。
    assert len(calls) >= 4


def test_load_sip_refreshes_progress(db, make_task):
    """_load_sip 长循环里定期刷新进度：2,500 条跑完时进度应为
    30 + 14*2000//2500 = 41，而不是停在步骤边界的 30。"""
    task = make_task()
    analyzer._load_sip(db, task, 'ignored.pcap', rows_raw=_sip_rows(2500))

    db.refresh(task)
    assert task.stage == '解析 SIP 信令'
    assert task.progress == 41


def test_load_sip_cancel_interrupts_long_loop(db, make_task):
    """取消落在 _load_sip 循环中途时必须立即中断，而不是等整段跑完。"""
    task = make_task()
    control = analysis_control.Control()
    control.cancel()
    token = analysis_control.current.set(control)
    try:
        with pytest.raises(analysis_control.Cancelled):
            analyzer._load_sip(db, task, 'ignored.pcap',
                               rows_raw=_sip_rows(4500))
    finally:
        analysis_control.current.reset(token)


def test_analyze_rtp_checks_cancel_between_streams(db, make_task, monkeypatch):
    """_analyze_rtp 的分组循环里有检查点：UDP 两条流之间取消能生效。"""
    from app.parsers import capture

    def _pkt(frame, ts, seq, src_port=50000):
        payload = (bytes([0x80, 96]) + seq.to_bytes(2, 'big')
                   + (0).to_bytes(4, 'big') + (0x1234).to_bytes(4, 'big')
                   + b'x' * 20)
        return {'frame': frame, 'ts': ts, 'epoch': None,
                'src_ip': '10.0.0.1', 'src_port': src_port,
                'dst_ip': '10.0.0.2', 'dst_port': 50000,
                'payload': payload, 'payload_size': len(payload),
                'payload_truncated': False}

    task = make_task()
    packets = [_pkt(1, 0.0, 1), _pkt(2, 0.1, 2),
               _pkt(3, 0.2, 1, src_port=50002),
               _pkt(4, 0.3, 2, src_port=50002)]
    monkeypatch.setattr(
        capture, 'extract_udp_rtp_and_rtcp',
        lambda _path: (packets, [], {'hit': False, 'truncated_streams': 0,
                                     'truncated_packets': 0,
                                     'truncated_stream_keys': []}))
    monkeypatch.setattr(capture, 'dump_tcp_segments', lambda _path: {})
    calls = []
    real = analysis_control.checkpoint
    monkeypatch.setattr(analysis_control, 'checkpoint',
                        lambda: calls.append(1) or real())

    streams, _, _ = analyzer._analyze_rtp(db, task, 'ignored.pcap')

    assert len(streams) == 2
    assert len(calls) >= 2  # 每组一次 + 逐流保存的 _set_progress 各一次
