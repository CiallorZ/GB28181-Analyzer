# -*- coding: utf-8 -*-
"""TCP（RFC4571）帧级时间对齐：多分段拼帧 / 乱序重传 / 帧跨分段。"""
from __future__ import annotations

from app.parsers import rtp_analyzer


def rtp_frame(seq: int, ts: int, ssrc: int = 0x11223344,
              marker: bool = False, payload_size: int = 48) -> bytes:
    payload = bytearray(12 + payload_size)
    payload[0] = 0x80
    payload[1] = 96 | (0x80 if marker else 0)
    payload[2:4] = seq.to_bytes(2, 'big')
    payload[4:8] = ts.to_bytes(4, 'big')
    payload[8:12] = ssrc.to_bytes(4, 'big')
    for i in range(12, len(payload)):
        payload[i] = i & 0xFF
    return len(payload).to_bytes(2, 'big') + bytes(payload)


def split_segments(data: bytes, base_seq: int, chunks: list[int], times: list[float]):
    """把字节流按 chunks 切成 TCP 段，返回 (segs, ts, last)。"""
    segs, seg_ts, seg_last = {}, {}, {}
    offset = 0
    for size, when in zip(chunks, times):
        part = data[offset:offset + size]
        seq = base_seq + offset
        segs[seq] = part
        seg_ts[seq] = when
        seg_last[seq] = when
        offset += size
    assert offset == len(data)
    return segs, seg_ts, seg_last


def parse_with_times(segs, seg_ts, seg_last, min_pkts=3):
    buf, spans, _gap = rtp_analyzer.reassemble_tcp_with_spans(segs, seg_ts, seg_last)
    got = rtp_analyzer.parse_rfc4571_streams(buf, min_pkts=min_pkts, spans=spans)
    assert got is not None
    _off, groups, _stats = got
    return buf, spans, groups


def test_frame_split_across_three_segments_uses_first_segment_time():
    frames = b''.join([
        rtp_frame(1, 1000, marker=True, payload_size=100),
        rtp_frame(2, 2000, marker=True, payload_size=60),
        rtp_frame(3, 3000, marker=True, payload_size=80),
    ])
    # 帧 1 跨 3 段；帧 2 独占一段；帧 3 跨 2 段。
    segs, ts, last = split_segments(
        frames, 1000, [40, 40, 34, 74, 40, 54],
        [10.0, 10.1, 10.2, 11.0, 12.0, 12.2])
    _buf, _spans, groups = parse_with_times(segs, ts, last)
    pkts = groups[0x11223344]

    assert [p.seq for p in pkts] == [1, 2, 3]
    assert pkts[0].first_pkt_ts == 10.0
    assert pkts[0].last_pkt_ts == 10.2
    assert pkts[1].first_pkt_ts == 11.0
    assert pkts[2].first_pkt_ts == 12.0
    assert pkts[2].last_pkt_ts == 12.2


def test_out_of_order_segments_reassemble_and_keep_earliest_time():
    frames = b''.join([
        rtp_frame(1, 1000, marker=True, payload_size=120),
        rtp_frame(2, 2000, marker=True, payload_size=120),
        rtp_frame(3, 3000, marker=True, payload_size=40),
    ])
    segs, ts, last = split_segments(
        frames, 5000, [64, 80, 100, 40, 38],
        [1.0, 1.2, 1.9, 2.0, 3.0])
    # 打乱插入顺序：解析函数必须按 seq 排序，而不是按到达顺序。
    shuffled = dict(sorted(segs.items(), key=lambda kv: kv[0], reverse=True))
    # 重传最早的一段：内容相同，时间更晚；首时间必须保留 1.0。
    retransmit_seq = min(segs)
    shuffled[retransmit_seq] = segs[retransmit_seq]
    ts = dict(ts)
    ts[retransmit_seq] = min(ts[retransmit_seq], 9.0)
    last = dict(last)
    last[retransmit_seq] = 9.9

    _buf, _spans, groups = parse_with_times(shuffled, ts, last)
    pkts = groups[0x11223344]
    assert [p.seq for p in pkts] == [1, 2, 3]
    assert pkts[0].first_pkt_ts == 1.0
    assert pkts[-1].first_pkt_ts == 2.0


def test_two_frames_in_one_segment_share_segment_timestamp():
    frames = rtp_frame(1, 1000, marker=True, payload_size=40) + \
        rtp_frame(2, 2000, marker=True, payload_size=40) + \
        rtp_frame(3, 3000, marker=True, payload_size=40)
    segs = {1000: frames}
    ts = {1000: 7.5}
    last = {1000: 7.8}
    _buf, _spans, groups = parse_with_times(segs, ts, last, min_pkts=3)
    pkts = groups[0x11223344]
    assert all(p.first_pkt_ts == 7.5 for p in pkts)
    assert all(p.last_pkt_ts == 7.8 for p in pkts)


def test_frame_index_groups_by_rtp_timestamp_and_exposes_capture_time():
    packets = [
        rtp_analyzer.RtpPacket(seq=1, timestamp=1000, ssrc=1,
                               arrival=10.0, size=100, marker=False,
                               first_pkt_ts=10.0),
        rtp_analyzer.RtpPacket(seq=2, timestamp=1000, ssrc=1,
                               arrival=10.05, size=100, marker=True,
                               first_pkt_ts=10.05),
        rtp_analyzer.RtpPacket(seq=3, timestamp=3000, ssrc=1,
                               arrival=10.2, size=120, marker=True,
                               first_pkt_ts=10.2),
    ]
    index = rtp_analyzer.build_frame_index(packets, stream_start=10.0,
                                           clock_rate=90000)
    frames = index['frames']
    assert len(frames) == 2
    assert frames[0]['packets'] == 2
    assert frames[0]['capture_ts'] == 0.0
    assert frames[0]['first_pkt_ts'] == 10.0
    assert frames[1]['video_ts'] == round(2000 / 90000, 3)
    assert index['truncated'] is False
