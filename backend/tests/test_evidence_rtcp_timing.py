# -*- coding: utf-8 -*-
"""P2 产品走查 v1.4.6：第 7 项 —— RTCP 接口可观测耗时。

响应带 elapsed_ms（从收到请求到解析完成，含 tshark 扫描），
URL 与错误体不变；tshark 用 monkeypatch 桩掉，不依赖本机装 tshark。
"""
from __future__ import annotations

from app.api import evidence as evidence_api


def _fake_tshark_output(args):
    return ('42\t1234\t10\t5\t0.001\t0.020\n'
            'broken-line-without-tabs\n'
            '43\t5678\t0\t0\t0.000\t\n')


def test_rtcp_reports_elapsed_ms(client, db, make_task, tmp_path, monkeypatch):
    pcap = tmp_path / 'empty.pcap'
    pcap.write_bytes(b'')
    task = make_task(path=str(pcap))
    monkeypatch.setattr(evidence_api, 'tshark', _fake_tshark_output)

    r = client.get(f'/api/v1/tasks/{task.id}/rtcp')
    assert r.status_code == 200
    body = r.json()
    assert body['reports'] == [
        {'frame': 42, 'ssrc': '1234', 'loss': 3.91, 'lost': '5',
         'jitter': '0.001', 'delay': '0.020'},
        {'frame': 43, 'ssrc': '5678', 'loss': 0.0, 'lost': '0',
         'jitter': '0.000', 'delay': None},
    ]
    assert body['skipped'] == 1
    assert isinstance(body['elapsed_ms'], (int, float))
    assert body['elapsed_ms'] >= 0


def test_rtcp_missing_capture_still_404(client, db, make_task):
    task = make_task()          # 默认指向不存在的文件
    assert client.get(f'/api/v1/tasks/{task.id}/rtcp').status_code == 404
