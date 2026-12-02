"""第四轮后端复查 R3-P2-19：三遍 tshark 扫描耗时打进分析日志。

合并三遍扫描是重构（冻结期不做）；先把每遍耗时记下来作重构基线。
三条日志都以“tshark 扫描耗时”开头，便于 grep 汇总。
"""
import logging

from app.models.entities import AnalysisTask
from app.parsers import capture
from app.services import analyzer


def _pkt(number, ts):
    return {'number': number, 'ts': ts, 'src_ip': '10.0.0.1',
            'dst_ip': '10.0.0.2', 'src_port': 5060, 'dst_port': 5060,
            'transport': 'UDP', 'length': 100, 'protocols': 'sip',
            'file_offset': 0, 'raw_length': 0}


def test_index_scan_logs_elapsed(db, make_task, monkeypatch, tmp_path, caplog):
    """报文索引扫描（第 1 遍）记包数与耗时。"""
    p = tmp_path / 'x.pcap'
    p.write_bytes(b'\xd4\xc3\xb2\xa1' + b'\x00' * 100)
    task = make_task(path=str(p))
    info = capture.FileInfo(filename='x.pcap', file_size=104,
                            file_format='pcap', packet_count=3, duration=0.2)
    monkeypatch.setattr(capture, 'inspect_file', lambda _path: info)
    monkeypatch.setattr(capture, 'iter_packets',
                        lambda _path, **kw: iter([_pkt(1, 0.0), _pkt(2, 0.1),
                                                  _pkt(3, 0.2)]))
    monkeypatch.setattr(analyzer, '_load_sip', lambda *a, **k: [])
    monkeypatch.setattr(analyzer, '_analyze_rtp',
                        lambda *a, **k: ([], [], {}))
    with caplog.at_level(logging.INFO, logger='gb28181.analyzer'):
        analyzer.run_analysis(db, task.id)
    assert db.get(AnalysisTask, task.id).status.name == 'COMPLETED'
    lines = [r.message for r in caplog.records
             if 'tshark 扫描耗时：报文索引扫描' in r.message]
    assert len(lines) == 1, [r.message for r in caplog.records]
    assert '3 包' in lines[0] and '秒' in lines[0]


def test_rtp_scans_log_elapsed(db, make_task, monkeypatch, caplog):
    """UDP 抽取（第 2 遍）与 TCP 分段（第 3 遍）各记一条耗时。"""
    task = make_task()
    monkeypatch.setattr(
        capture, 'extract_udp_rtp_and_rtcp',
        lambda _path: ([], [], {'hit': False, 'truncated_streams': 0,
                                'truncated_packets': 0,
                                'truncated_stream_keys': []}))
    monkeypatch.setattr(capture, 'dump_tcp_segments', lambda _path: {})
    with caplog.at_level(logging.INFO, logger='gb28181.analyzer'):
        analyzer._analyze_rtp(db, task, 'ignored.pcap')
    msgs = [r.message for r in caplog.records]
    assert any('tshark 扫描耗时：UDP RTP 抽取 0 包' in m for m in msgs), msgs
    assert any('tshark 扫描耗时：TCP 分段抽取 0 个方向' in m for m in msgs), msgs
