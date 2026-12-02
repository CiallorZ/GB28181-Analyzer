"""第四轮后端复查 R3-P2-25：build_frame_index 跳过重复排序。

analyze_stream 入口已按 (arrival, seq) 原地排好序，之后没有任何重排，
build_frame_index 再 sorted 一次是纯浪费。already_sorted=True 时跳过；
默认仍排序，外部调用不受影响。
"""
import builtins

import pytest

from app.parsers.rtp_analyzer import RtpPacket, analyze_stream, build_frame_index


def _pkts(n=50):
    return [RtpPacket(seq=i % 65536, timestamp=(i // 5) * 1800, ssrc=7,
                      payload_type=96, arrival=i * 0.04, size=100,
                      payload=b'\x00' * 10, marker=(i % 5 == 4))
            for i in range(n)]


def test_flag_skips_sorted(monkeypatch):
    """already_sorted=True 时不调 sorted；False 时仍调。"""
    pkts = _pkts()

    def _boom(*a, **k):
        raise AssertionError('sorted should not be called')

    monkeypatch.setattr(builtins, 'sorted', _boom)
    out = build_frame_index(pkts, already_sorted=True)
    assert len(out['frames']) == 10
    with pytest.raises(AssertionError):
        build_frame_index(pkts, already_sorted=False)


def test_flag_on_off_identical_results():
    """同一批已排好序的包：flag 开/关结果完全一致。"""
    pkts = _pkts()
    on = build_frame_index(list(pkts), already_sorted=True)
    off = build_frame_index(list(pkts), already_sorted=False)
    assert on == off


def test_analyze_stream_frame_index_matches_sorted_build():
    """analyze_stream 的帧索引与“手动排序后再建索引”完全一致。"""
    pkts = _pkts(120)
    shuffled = list(reversed(pkts))
    st = analyze_stream(list(shuffled))
    expect = build_frame_index(
        sorted(pkts, key=lambda p: (p.arrival, p.seq)),
        st.start_time, st.clock_rate)
    assert st.frame_index['frames'] == expect['frames']
    assert st.frame_index['total_frames'] == expect['total_frames']
