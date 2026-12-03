"""第三轮后端加固 R3-P1-04：RFC4571 对齐扫描工作量预算 + 取消检查点。"""
import pytest

from app.core import analysis_control
from app.parsers import rtp_analyzer


def _adversarial_buf(n_frames=700):
    """每帧 SSRC 各不相同：任何一组都达不到 min_pkts=3，扫描无法提前退出。"""
    out = bytearray()
    for i in range(n_frames):
        payload = bytes([0x80, 0x60, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])
        payload += (1000 + i).to_bytes(4, 'big')
        payload += b'\x00' * 4
        out += len(payload).to_bytes(2, 'big') + payload
    return bytes(out)


def test_scan_budget_stops_and_returns_none_with_info():
    buf = _adversarial_buf()
    info: dict = {}
    got = rtp_analyzer.parse_rfc4571_streams(
        buf, max_frame_ops=1000, scan_info=info)
    assert got is None
    assert info['aborted'] is True
    assert info['frame_ops'] <= 1001


def test_scan_budget_returns_best_so_far():
    """预算耗尽时返回中断前找到的最优对齐，而不是丢掉已有结果。"""
    good = bytearray()
    for i in range(10):
        payload = bytes([0x80, 0x60, 0x00, i, 0x00, 0x00, 0x00, 0x00])
        payload += (42).to_bytes(4, 'big') + b'\x00' * 4
        good += len(payload).to_bytes(2, 'big') + payload
    buf = bytes(good) + _adversarial_buf(700)
    info: dict = {}
    got = rtp_analyzer.parse_rfc4571_streams(
        buf, max_frame_ops=500, scan_info=info)
    assert info['aborted'] is True
    assert got is not None
    off, groups, stats = got
    assert off == 0
    assert stats.get('scan_aborted') is True
    assert len(groups[42]) == 10


def test_scan_without_budget_still_finds_aligned_stream():
    """正常对齐的流不受预算影响（回归：提前退出路径仍在）。"""
    buf = bytearray()
    for i in range(500):
        payload = bytes([0x80, 0x60, 0x00, i & 0xFF, 0x00, 0x00, 0x00, 0x00])
        payload += (7).to_bytes(4, 'big') + b'\x00' * 4
        buf += len(payload).to_bytes(2, 'big') + payload
    info: dict = {}
    got = rtp_analyzer.parse_rfc4571_streams(bytes(buf), scan_info=info)
    assert got is not None
    assert info['aborted'] is False
    assert len(got[1][7]) == 500


def test_scan_cancelled_via_checkpoint():
    """偏移循环内的 checkpoint 让取消能中断扫描。"""
    control = analysis_control.Control()
    token = analysis_control.current.set(control)
    try:
        control.cancel()
        buf = _adversarial_buf(700)
        with pytest.raises(analysis_control.Cancelled):
            rtp_analyzer.parse_rfc4571_streams(buf)
    finally:
        analysis_control.current.reset(token)
