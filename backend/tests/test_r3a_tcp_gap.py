"""第三轮后端加固 R3-P1-03：TCP 空洞补零 16 MiB 预算截断。"""
from app.parsers import rtp_analyzer


def test_huge_gap_is_truncated_to_budget():
    """500MB 空洞不再物化 500MB 零字节；缓冲只含两段 + 16MiB 垫零。"""
    segs = {0: b'A' * 100, 500_000_100: b'B' * 100}
    buf, spans, info = rtp_analyzer.reassemble_tcp_with_spans(segs)
    assert info['truncated'] is True
    assert info['truncated_gaps'] == 1
    assert info['truncated_bytes'] == 500_000_100 - 100 - rtp_analyzer.TCP_GAP_MAX_BYTES
    assert len(buf) == 100 + rtp_analyzer.TCP_GAP_MAX_BYTES + 100
    assert buf[:100] == b'A' * 100
    assert buf[-100:] == b'B' * 100


def test_small_gap_still_zero_filled():
    segs = {0: b'A' * 10, 110: b'B' * 10}
    buf, spans, info = rtp_analyzer.reassemble_tcp_with_spans(segs)
    assert info['truncated'] is False
    assert len(buf) == 120
    assert buf[10:110] == b'\x00' * 100


def test_spans_stay_consistent_after_truncation():
    """截断后 spans 仍按实际缓冲位置记录，帧时间映射不被空洞带偏。"""
    segs = {0: b'A' * 100, 500_000_100: b'B' * 100}
    seg_ts = {0: 10.0, 500_000_100: 20.0}
    seg_last = {0: 10.5, 500_000_100: 20.5}
    buf, spans, info = rtp_analyzer.reassemble_tcp_with_spans(
        segs, seg_ts, seg_last)
    assert info['truncated'] is True
    assert len(spans) == 2
    assert spans[0] == {'start': 0, 'end': 100, 'first_ts': 10.0,
                        'last_ts': 10.5, 'seq': 0}
    assert spans[1]['start'] == 100 + rtp_analyzer.TCP_GAP_MAX_BYTES
    assert spans[1]['end'] == len(buf)
    assert spans[1]['first_ts'] == 20.0
    # 帧横跨截断空洞时，_frame_times 应取到第二段的真实时间。
    first, last = rtp_analyzer._frame_times(
        spans, [s['start'] for s in spans], 50, len(buf))
    assert first == 10.0
    assert last == 20.5


def test_gap_budget_is_global_not_per_gap():
    """多个中等空洞累计超过 16MiB 时，后面的空洞不再补零。"""
    gap = 10 * 1024 * 1024
    segs = {0: b'A' * 10, gap + 10: b'B' * 10,
            2 * gap + 20: b'C' * 10}
    buf, _spans, info = rtp_analyzer.reassemble_tcp_with_spans(segs)
    assert info['truncated'] is True
    assert info['truncated_gaps'] == 1
    # 第一个空洞补了 10MiB，第二个只剩 6MiB 预算。
    assert len(buf) == 30 + rtp_analyzer.TCP_GAP_MAX_BYTES
