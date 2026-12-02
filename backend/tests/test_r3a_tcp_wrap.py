"""第三轮后端加固 R3-P2-15：TCP 32 位序号回绕展开。

评估结论：改动小，只动 reassemble_tcp_with_spans 一个纯函数（排序与
空洞计算改走展开后的序号空间，spans 仍记原始 seq），故直接做；
不做“只记警告不展开”的降级方案。
"""
from app.parsers import rtp_analyzer

MAX32 = 2 ** 32


def test_wraparound_segments_are_not_dropped():
    """回绕点后的段旧代码会按重叠段跳过（skip >= len 即 continue）。"""
    segs = {
        MAX32 - 100: b'A' * 100,   # 回绕前最后一段
        0: b'B' * 100,             # 回绕后第一段
        100: b'C' * 100,
    }
    buf, spans, info = rtp_analyzer.reassemble_tcp_with_spans(segs)
    assert info['wrapped'] is True
    assert buf == b'A' * 100 + b'B' * 100 + b'C' * 100
    assert [s['seq'] for s in spans] == [MAX32 - 100, 0, 100]
    assert spans[1]['start'] == 100
    assert spans[2]['start'] == 200


def test_wraparound_with_gap_and_timestamps():
    segs = {MAX32 - 50: b'A' * 50, 1000: b'B' * 50}
    seg_ts = {MAX32 - 50: 10.0, 1000: 20.0}
    buf, spans, info = rtp_analyzer.reassemble_tcp_with_spans(segs, seg_ts, seg_ts)
    assert info['wrapped'] is True
    # 空洞 = 展开后 1000 + 2^32 - (2^32-50+50) = 1000 字节，照常补零。
    assert len(buf) == 50 + 1000 + 50
    assert spans[1]['first_ts'] == 20.0
    assert spans[1]['start'] == 1050


def test_no_wraparound_flag_without_crossing():
    segs = {1000: b'A' * 10, 2000: b'B' * 10}
    _buf, _spans, info = rtp_analyzer.reassemble_tcp_with_spans(segs)
    assert info['wrapped'] is False


def test_out_of_order_arrival_without_wrap_still_ordered():
    """首段不是最小序号时，负 delta 段排到前面，不报回绕。"""
    segs = {500: b'B' * 10, 0: b'A' * 10}
    buf, spans, info = rtp_analyzer.reassemble_tcp_with_spans(segs)
    assert info['wrapped'] is False
    assert buf == b'A' * 10 + b'\x00' * 490 + b'B' * 10
    assert [s['seq'] for s in spans] == [0, 500]
