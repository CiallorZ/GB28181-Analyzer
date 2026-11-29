#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""iter_packets 的字段解析：偏移字段可用与不可用两种 tshark 行为。

背景：不同 tshark 构建提供的字段集并不一致（Ubuntu 的某些构建不提供
frame.file_offset），请求不存在的字段会让 tshark 直接报错退出。因此索引
阶段必须能探测并降级，而不是让整个分析失败。
"""
from __future__ import annotations

import pytest

from app.parsers import capture


class FakeProc:
    """模拟 tshark 子进程：按行吐出预设输出。"""

    def __init__(self, lines, fail=False):
        self.stdout = iter(lines)
        self._fail = fail
        self.killed = False

    def __iter__(self):
        if self._fail:
            raise capture.CaptureError('tshark: Some fields aren\'t valid')
        return self

    def __next__(self):
        return next(self.stdout)

    def poll(self):
        return None

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0

    def close(self):
        pass


def _rows(with_offsets, count=3):
    rows = []
    for i in range(count):
        parts = ['%d' % (i + 1), '0.%03d' % i, '100',
                 '192.168.1.10', '192.168.1.20', '', '',
                 '', '', '5060', '5060', 'sip:udp']
        if with_offsets:
            parts += ['%d' % (24 + i * 116), '100']
        rows.append('\x1f'.join(parts))
    return rows


@pytest.fixture
def fake_tshark(monkeypatch):
    def install(rows, fail=False):
        monkeypatch.setattr(capture, 'TSHARK', '/usr/bin/tshark')
        monkeypatch.setattr(capture, '_offset_fields_cache', None)
        monkeypatch.setattr(
            capture, '_tshark_lines',
            lambda cmd, timeout=0: FakeProc(list(rows), fail=fail))
        return cmd_box
    cmd_box = []
    return install


def test_iter_packets_reads_offsets_when_supported(fake_tshark):
    rows = _rows(with_offsets=True)
    fake_tshark(rows)
    # 探测已确认该 tshark 支持偏移字段
    capture._offset_fields_cache = list(capture.OFFSET_FIELDS)
    items = list(capture.iter_packets('x.pcap'))
    assert len(items) == 3
    assert items[0]['file_offset'] == 24
    assert items[0]['raw_length'] == 100


def test_iter_packets_without_offset_fields(fake_tshark):
    rows = _rows(with_offsets=False)
    fake_tshark(rows)
    items = list(capture.iter_packets('x.pcap'))
    assert len(items) == 3
    assert items[0]['file_offset'] == 0
    assert items[0]['raw_length'] == 0


def test_iter_packets_falls_back_when_tshark_rejects_fields(fake_tshark):
    """探测误判时，带偏移的读取失败必须降级而不是让分析失败。"""
    state = {'calls': 0}

    def fake_lines(cmd, timeout=0):
        state['calls'] += 1
        if state['calls'] == 1:
            return FakeProc([], fail=True)
        return FakeProc(_rows(with_offsets=False))

    import pytest as _pytest
    monkey = _pytest.MonkeyPatch()
    try:
        monkey.setattr(capture, 'TSHARK', '/usr/bin/tshark')
        monkey.setattr(capture, '_offset_fields_cache', list(capture.OFFSET_FIELDS))
        monkey.setattr(capture, '_tshark_lines', fake_lines)
        items = list(capture.iter_packets('x.pcap'))
        assert len(items) == 3
        assert items[0]['file_offset'] == 0
        # 降级后应永久关闭偏移支持
        assert capture._offset_fields_cache == []
    finally:
        monkey.undo()
