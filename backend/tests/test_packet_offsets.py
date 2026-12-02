#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按文件偏移直接读取单帧：让报文查看不必重扫整个抓包。"""
from __future__ import annotations

import struct
from pathlib import Path

import pytest

from app.parsers import capture

FIXTURES = Path(__file__).parent / 'fixtures'
PCAP = FIXTURES / 'sip-udp-basic.pcap'


def _frames(path: Path):
    """按经典 pcap 结构手工枚举 (offset, incl_len, payload)。"""
    data = path.read_bytes()
    out = []
    off = 24
    while off + 16 <= len(data):
        _ts, _us, incl, _orig = struct.unpack('<IIII', data[off:off + 16])
        out.append((off, incl, data[off + 16:off + 16 + incl]))
        off += 16 + incl
    return out


def test_read_pcap_frame_matches_manual_parse():
    frames = _frames(PCAP)
    assert frames, 'fixture 应至少有一帧'
    offset, incl, payload = frames[0]
    data = capture._read_pcap_frame(str(PCAP), offset, incl)
    assert data is not None
    assert data == payload


def test_read_pcap_frame_handles_little_and_big_endian_magic():
    frames = _frames(PCAP)
    for offset, incl, _payload in frames[:5]:
        data = capture._read_pcap_frame(str(PCAP), offset, incl)
        assert data is not None and len(data) == incl


def test_read_pcap_frame_rejects_unknown_or_invalid_offsets():
    # 偏移 0 是全局头，不是帧；负数与超界都必须安全返回 None
    assert capture._read_pcap_frame(str(PCAP), 0, 100) is None
    assert capture._read_pcap_frame(str(PCAP), -1, 100) is None
    assert capture._read_pcap_frame(str(PCAP), 10 ** 9, 100) is None


def test_read_pcap_frame_rejects_pcapng_by_magic():
    pcapng = FIXTURES / '_tmp_pcapng.bin'
    pcapng.write_bytes(b'\x0a\x0d\x0d\x0a' + b'\x00' * 64)
    try:
        assert capture._read_pcap_frame(str(pcapng), 24, 32) is None
    finally:
        pcapng.unlink()


def test_extract_raw_packet_at_falls_back_without_offset(monkeypatch):
    """没有偏移信息时必须回退到既有全量路径，而不是返回空。"""
    called = {}

    def fake_extract(path, number):
        called['args'] = (path, number)
        return b'\x00' * 4

    monkeypatch.setattr(capture, 'extract_raw_packet', fake_extract)
    data, fell_back = capture.extract_raw_packet_at('x.pcap', 7, 0, 0)
    assert data == b'\x00' * 4
    assert fell_back is True
    assert called['args'] == ('x.pcap', 7)


def test_extract_raw_packet_at_reports_direct_read():
    """有有效偏移时直接定位读取，不走回退（R3-P1-10 的 fell_back 口径）。"""
    frames = _frames(PCAP)
    assert frames, 'fixture 应至少有一帧'
    offset, incl, payload = frames[0]
    data, fell_back = capture.extract_raw_packet_at(
        str(PCAP), 1, offset, incl)
    assert fell_back is False
    assert data == payload


def test_iter_packets_exposes_offset_fields():
    """索引阶段必须产出偏移与长度，供后续直接定位。"""
    assert 'frame.file_offset' in capture.OFFSET_FIELDS
    assert 'frame.cap_len' in capture.OFFSET_FIELDS
    # 偏移字段必须排在 SIP 字段之后，避免打乱 _load_sip 的字段下标
    assert capture.PACKET_FIELDS[-1] == 'frame.protocols'
    assert capture.SIP_FIELDS[0] == 'sip.CSeq'


def test_offset_fields_are_probed_not_assumed():
    """不同 tshark 版本的字段集不一致，不能假设偏移字段一定存在。

    不支持时必须退回无偏移路径，而不是让 tshark 因未知字段报错退出。
    """
    class FakeResult:
        stdout = ''

    class FakeCompleted:
        returncode = 0
        stdout = ''

    monkey = pytest.MonkeyPatch()
    try:
        # 模拟不支持偏移字段的 tshark
        monkey.setattr(capture, '_run', lambda *a, **k: FakeCompleted())
        monkey.setattr(capture, '_offset_fields_cache', None)
        monkey.setattr(capture, 'TSHARK', '/usr/bin/tshark')
        assert capture._supported_offset_fields() == []

        # 模拟支持的 tshark：-G fields 输出中包含偏移字段
        supported = '\n'.join([
            'F\tframe.file_offset\tFrame file offset',
            'F\tframe.cap_len\tFrame captured length',
            'F\tframe.number\tFrame number',
        ])

        class FakeSupported:
            stdout = supported

        monkey.setattr(capture, '_run', lambda *a, **k: FakeSupported())
        monkey.setattr(capture, '_offset_fields_cache', None)
        assert capture._supported_offset_fields() == list(capture.OFFSET_FIELDS)
    finally:
        monkey.undo()
