"""第三轮后端加固 R3-P2-09：_remove_emulation C 实现 + analyze_es 可取消。"""
import time

import pytest

from app.core import analysis_control
from app.parsers import ps_parser


def test_remove_emulation_matches_bytewise_semantics():
    cases = [
        b'',
        b'\x00\x00\x03',
        b'\x00\x00\x03\x00\x00\x03',
        b'\x00\x00\x00\x03',          # 00 00 00 03：第二字节起才匹配
        b'\x00\x00\x03\x03',
        b'\x01\x00\x00\x03\x02\x00\x00\x03\x00',
        bytes(range(256)) * 4,
    ]
    for data in cases:
        assert ps_parser._remove_emulation(data) == _reference(data)


def _reference(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        if i + 2 < n and data[i] == 0 and data[i + 1] == 0 and data[i + 2] == 3:
            out += b'\x00\x00'
            i += 3
        else:
            out.append(data[i])
            i += 1
    return bytes(out)


def test_remove_emulation_is_much_faster_than_before():
    data = bytes([0, 0, 3, 1, 2, 3, 4, 5] * 1_000_000)  # 8MB
    started = time.perf_counter()
    out = ps_parser._remove_emulation(data)
    elapsed = time.perf_counter() - started
    assert out == _reference(data)
    # 逐字节循环 8MB 约 2 秒；C 实现应在 0.2 秒内。
    assert elapsed < 0.5, '仍太慢：%.2fs' % elapsed


def _small_nal_es(n=5000):
    """每包一个小 NAL 的 ES：够触发 checkpoint，又不至于跑太久。"""
    out = bytearray()
    for i in range(n):
        # H.264 非 IDR slice：00 00 01 01 + 2 字节
        out += b'\x00\x00\x01\x01\x00\x00'
    return bytes(out)


def test_analyze_es_cancelled_via_checkpoint():
    control = analysis_control.Control()
    token = analysis_control.current.set(control)
    try:
        control.cancel()
        with pytest.raises(analysis_control.Cancelled):
            ps_parser.analyze_es(_small_nal_es())
    finally:
        analysis_control.current.reset(token)


def test_analyze_es_without_control_completes():
    info = ps_parser.analyze_es(_small_nal_es(100))
    assert info.codec == 'H.264'
