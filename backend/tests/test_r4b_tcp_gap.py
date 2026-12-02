"""第四轮后端复查 R4-B-01：TCP 序号空洞可见性。

之前 reassemble_tcp_with_spans 的 info 只有 truncated* 键：16 MiB
以内的空洞被静默补零，对齐扫描只返回空洞一侧的帧，上层完全不知
道流在空洞处断开了。现在 info 另含 gap_count / gap_bytes，
_analyze_rtp 据此记一条 tcp_seq_gap media_limits 告警。
"""
from app.parsers import rtp_analyzer
from app.services import analyzer
from app.parsers import capture


def test_reassemble_reports_small_gap():
    """100 字节空洞：不截断，但 gap_count/gap_bytes 必须可见。"""
    segs = {0: b'A' * 10, 110: b'B' * 10}
    buf, spans, info = rtp_analyzer.reassemble_tcp_with_spans(segs)
    assert info['truncated'] is False
    assert info['gap_count'] == 1
    assert info['gap_bytes'] == 100
    assert len(buf) == 120


def test_reassemble_counts_multiple_gaps():
    segs = {0: b'A' * 10, 110: b'B' * 10, 500: b'C' * 10}
    _buf, _spans, info = rtp_analyzer.reassemble_tcp_with_spans(segs)
    assert info['gap_count'] == 2
    assert info['gap_bytes'] == 100 + 380


def test_reassemble_truncated_gap_still_counted():
    """超预算空洞：truncated* 与 gap_* 同时记，gap_bytes 是全量。"""
    segs = {0: b'A' * 100, 500_000_100: b'B' * 100}
    _buf, _spans, info = rtp_analyzer.reassemble_tcp_with_spans(segs)
    assert info['truncated'] is True
    assert info['truncated_gaps'] == 1
    assert info['gap_count'] == 1
    assert info['gap_bytes'] == 500_000_100 - 100


def _rtp_frame(seq, ssrc=7):
    payload = (bytes([0x80, 0x60]) + seq.to_bytes(2, 'big')
               + (seq * 1800).to_bytes(4, 'big')
               + ssrc.to_bytes(4, 'big') + b'\x00' * 4)
    return len(payload).to_bytes(2, 'big') + payload


def test_analyze_rtp_warns_on_tcp_seq_gap(db, make_task, monkeypatch):
    """前 3 帧 / 空洞 100B / 后 10 帧：扫描只返回后段，但必须告警。"""
    front = b''.join(_rtp_frame(i) for i in (1, 2, 3))
    back1 = b''.join(_rtp_frame(i) for i in range(4, 9))
    back2 = b''.join(_rtp_frame(i) for i in range(9, 14))
    gap_start = len(front) + 100
    # _analyze_rtp 要求每方向至少 3 段才处理：后段拆成两段。
    segs = {0: front, gap_start: back1, gap_start + len(back1): back2}
    entry = {
        'segs': segs,
        'seg_ts': {0: 10.0, gap_start: 10.5,
                   gap_start + len(back1): 10.55},
        'seg_last_ts': {0: 10.1, gap_start: 10.55,
                        gap_start + len(back1): 10.6},
        'meta': {'stream_id': 's1', 'src_ip': '10.0.0.1', 'src_port': 5000,
                 'dst_ip': '10.0.0.2', 'dst_port': 5000, 'ts': 10.0},
        't0': 10.0, 't1': 10.6,
    }
    monkeypatch.setattr(
        capture, 'extract_udp_rtp_and_rtcp',
        lambda _path: ([], [], {'hit': False, 'truncated_streams': 0,
                                'truncated_packets': 0,
                                'truncated_stream_keys': []}))
    monkeypatch.setattr(capture, 'dump_tcp_segments',
                        lambda _path: {'tcp0': entry})
    task = make_task()
    streams, media_limits, _sampling = analyzer._analyze_rtp(
        db, task, 'ignored.pcap')
    assert streams, '后段 10 帧应建出一条流'
    assert streams[0].packet_count == 10
    gap_warns = [m for m in media_limits if m['code'] == 'tcp_seq_gap']
    assert len(gap_warns) == 1, media_limits
    assert '1 处序号空洞' in gap_warns[0]['message']
    assert '100 字节' in gap_warns[0]['message']
