"""第四轮后端复查 R4-B-02：RFC4571 扫描中断文案。

之前无论是否找到对齐，media_limits 都写“已返回扫描中断前找到的
最优对齐”——扫描中断且 got 为 None 时根本没有返回任何流，是假话。
现在按 got 是否为 None 区分两句文案。
"""
from app.parsers import capture, rtp_analyzer
from app.services import analyzer


def _rtp_frame(seq, ssrc=7):
    payload = (bytes([0x80, 0x60]) + seq.to_bytes(2, 'big')
               + (seq * 1800).to_bytes(4, 'big')
               + ssrc.to_bytes(4, 'big') + b'\x00' * 4)
    return len(payload).to_bytes(2, 'big') + payload


def _tcp_entry(monkeypatch, parse_mock):
    frames = b''.join(_rtp_frame(i) for i in range(1, 13))
    # 拆成 3 段（_analyze_rtp 要求每方向至少 3 段）。
    segs = {0: frames[:36], 36: frames[36:108], 108: frames[108:]}
    entry = {
        'segs': segs,
        'seg_ts': {0: 10.0, 36: 10.1, 108: 10.2},
        'seg_last_ts': {0: 10.1, 36: 10.15, 108: 10.25},
        'meta': {'stream_id': 's1', 'src_ip': '10.0.0.1', 'src_port': 5000,
                 'dst_ip': '10.0.0.2', 'dst_port': 5000, 'ts': 10.0},
        't0': 10.0, 't1': 10.25,
    }
    monkeypatch.setattr(
        capture, 'extract_udp_rtp_and_rtcp',
        lambda _path: ([], [], {'hit': False, 'truncated_streams': 0,
                                'truncated_packets': 0,
                                'truncated_stream_keys': []}))
    monkeypatch.setattr(capture, 'dump_tcp_segments',
                        lambda _path: {'tcp0': entry})
    monkeypatch.setattr(rtp_analyzer, 'parse_rfc4571_streams', parse_mock)


def _aborted_warns(media_limits):
    warns = [m for m in media_limits if m['code'] == 'rfc4571_scan_aborted']
    assert len(warns) == 1, media_limits
    return warns[0]['message']


def test_aborted_without_alignment_says_none_found(db, make_task, monkeypatch):
    """扫描中断且没找到对齐：文案必须说未确认任何媒体流。"""
    def _none(buf, **kw):
        info = kw.get('scan_info')
        if info is not None:
            info['aborted'] = True
            info['frame_ops'] = 2000001
        return None

    _tcp_entry(monkeypatch, _none)
    _streams, media_limits, _s = analyzer._analyze_rtp(
        db, make_task(), 'ignored.pcap')
    msg = _aborted_warns(media_limits)
    assert '未找到可用对齐，该方向未确认任何媒体流' in msg
    assert '最优对齐' not in msg


def test_aborted_with_best_alignment_says_best(db, make_task, monkeypatch):
    """扫描中断但已找到对齐：文案保留“最优对齐”。"""
    real_parse = rtp_analyzer.parse_rfc4571_streams

    def _best(buf, **kw):
        got = real_parse(buf, **kw)
        info = kw.get('scan_info')
        if info is not None:
            info['aborted'] = True
            info['frame_ops'] = 2000001
        return got

    _tcp_entry(monkeypatch, _best)
    streams, media_limits, _s = analyzer._analyze_rtp(
        db, make_task(), 'ignored.pcap')
    assert streams, '真实解析应建出流'
    msg = _aborted_warns(media_limits)
    assert '已返回扫描中断前找到的最优对齐' in msg
