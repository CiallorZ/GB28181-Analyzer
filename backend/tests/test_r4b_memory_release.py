"""第四轮后端复查 R3-P1-06 低风险收口：中间态及时释放。

释放点：_load_sip 的 rows / by_cid、_analyze_rtp 的 udp_pkts /
udp_rtcp / parsed / groups、TCP 每方向的 segs/seg_ts 与 buf/spans、
方向字典本身。实测对比（/tmp/r4-probe-rtp-mem.py：UDP 2 万包 +
3 方向 × 20MB，独立进程 ru_maxrss）：改前 209.5 MiB → 改后
190.0 MiB（两次重复稳定）。单方向峰值仍卡在 reassemble 内部
（segs 与 buf 共存），要再降需流式重构，本轮不做。

本文件只测可观测的释放点（TCP 方向分段字典被清空）；UDP 侧的
del 是函数内局部变量，外部不可见，以探针对比数为据。
"""
from app.parsers import capture
from app.services import analyzer


def _rtp_frame(seq, ssrc=7):
    payload = (bytes([0x80, 0x60]) + seq.to_bytes(2, 'big')
               + (seq * 1800).to_bytes(4, 'big')
               + ssrc.to_bytes(4, 'big') + b'\x00' * 4)
    return len(payload).to_bytes(2, 'big') + payload


def test_tcp_direction_segments_released(db, make_task, monkeypatch):
    """TCP 方向处理完后，entry 的 segs/seg_ts 不再占内存。"""
    frames = b''.join(_rtp_frame(i) for i in range(1, 13))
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
    task = make_task()
    streams, _limits, _s = analyzer._analyze_rtp(db, task, 'ignored.pcap')
    assert len(streams) == 1
    assert streams[0].packet_count == 12
    assert entry['segs'] == {}
    assert entry['seg_ts'] == {}
    assert entry['seg_last_ts'] == {}
