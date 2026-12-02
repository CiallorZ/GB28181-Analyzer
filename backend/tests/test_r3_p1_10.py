#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R3-P1-10：报文详情 PDML 小缓存 + 回退路径标注。"""
from __future__ import annotations

from types import SimpleNamespace

from app.api import diagnostics
from app.core import analysis_control
from app.models.entities import PacketIndex
from app.parsers import capture


def _fake_pdml_result():
    """一帧 PDML：IP 层一个字段，pos/size 与 raw 前 4 字节对应。"""
    stdout = (
        '<pdml><packet>'
        '<proto name="geninfo" showname="General information">'
        '<field name="num" showname="Number: 5"/></proto>'
        '<proto name="ip" showname="Internet Protocol version 4">'
        '<field name="ip.src" showname="Source: 1.2.3.4" pos="0" size="4" '
        'value="01020304"/></proto>'
        '</packet></pdml>')
    return SimpleNamespace(stdout=stdout)


def test_build_layers_caches_by_task_and_packet(monkeypatch):
    """同一 (task_id, packet_number) 第二次点击不再跑 tshark；
    换报文号则重新跑；返回的是深拷贝，改动不污染缓存。"""
    diagnostics._LAYERS_CACHE.clear()
    monkeypatch.setattr(capture, 'TSHARK', '/usr/bin/tshark')
    calls = []
    monkeypatch.setattr(
        analysis_control, 'run',
        lambda *a, **k: calls.append(1) or _fake_pdml_result())
    raw = bytes([1, 2, 3, 4])

    first = diagnostics._build_layers(1, 'x.pcap', 5, raw)
    second = diagnostics._build_layers(1, 'x.pcap', 5, raw)
    assert len(calls) == 1
    assert first == second
    assert first is not second
    assert first[0]['name'] == 'Internet Protocol version 4'
    assert first[0]['fields'][0]['offset'] == 0

    diagnostics._build_layers(1, 'x.pcap', 6, raw)
    assert len(calls) == 2
    diagnostics._build_layers(2, 'x.pcap', 5, raw)
    assert len(calls) == 3  # 任务不同，缓存键不同


def test_build_layers_evicts_oldest_after_128(monkeypatch):
    """缓存上限 128 条：塞满后再进一条，最早的一条被逐出，下次
    点击重新跑 tshark。"""
    diagnostics._LAYERS_CACHE.clear()
    monkeypatch.setattr(capture, 'TSHARK', '/usr/bin/tshark')
    calls = []
    monkeypatch.setattr(
        analysis_control, 'run',
        lambda *a, **k: calls.append(1) or _fake_pdml_result())
    raw = bytes([1, 2, 3, 4])

    for n in range(1, diagnostics.LAYERS_CACHE_MAX + 1):
        diagnostics._build_layers(1, 'x.pcap', n, raw)
    assert len(calls) == diagnostics.LAYERS_CACHE_MAX
    diagnostics._build_layers(1, 'x.pcap', 999, raw)
    assert len(diagnostics._LAYERS_CACHE) == diagnostics.LAYERS_CACHE_MAX
    diagnostics._build_layers(1, 'x.pcap', 1, raw)
    assert len(calls) == diagnostics.LAYERS_CACHE_MAX + 2


def test_packet_detail_marks_fallback_scan(client, db, make_task, monkeypatch):
    """无偏移的老任务：响应里标注“无偏移回退全量扫描”。"""
    task = make_task()
    row = PacketIndex(task_id=task.id, file_id=1, packet_number=5,
                      protocol='IP', file_offset=0, raw_length=0)
    db.add(row)
    db.commit()
    monkeypatch.setattr(capture, 'extract_raw_packet_at',
                        lambda *a, **k: (b'\x00' * 4, True))

    r = client.get(f'/api/v1/packets/{row.id}')
    assert r.status_code == 200
    assert r.json()['raw_note'] == '无偏移回退全量扫描'
    assert r.json()['raw_hex'] == '00000000'


def test_packet_detail_no_note_on_direct_read(client, db, make_task,
                                             monkeypatch):
    """有偏移直接定位读取时不标注。"""
    task = make_task()
    row = PacketIndex(task_id=task.id, file_id=1, packet_number=5,
                      protocol='IP', file_offset=24, raw_length=60)
    db.add(row)
    db.commit()
    monkeypatch.setattr(capture, 'extract_raw_packet_at',
                        lambda *a, **k: (b'\x00' * 4, False))

    r = client.get(f'/api/v1/packets/{row.id}')
    assert r.status_code == 200
    assert r.json()['raw_note'] is None
