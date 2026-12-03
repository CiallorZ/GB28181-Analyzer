"""第三轮后端加固 R3-P2-10：tshark 数值字段坏值不再杀死整段提取。"""
from app.parsers import capture


def test_dump_tcp_segments_bad_port_does_not_raise(monkeypatch):
    """端口字段非数字时，旧代码在 try 之外 int() 直接穿出生成器。"""
    rows = [
        ['1', '1000', '1.000', '10.0.0.1', 'not-a-port', '10.0.0.2', '40000', 'aabb'],
        ['1', '1002', '1.200', '10.0.0.1', '5060', '10.0.0.2', 'also-bad', 'ccdd'],
    ]
    monkeypatch.setattr(capture, 'TSHARK', '/bin/true')
    monkeypatch.setattr(capture, 'iter_fields', lambda *a, **k: iter(rows))

    out = capture.dump_tcp_segments('ignored.pcap')
    assert len(out) == 2
    up = out['1:10.0.0.1:not-a-port->10.0.0.2:40000']
    assert up['meta']['src_port'] is None
    assert sorted(up['segs']) == [1000]
    down = out['1:10.0.0.1:5060->10.0.0.2:also-bad']
    assert down['meta']['dst_port'] is None
    assert sorted(down['segs']) == [1002]


def test_extract_udp_rtp_bad_port_does_not_raise(monkeypatch):
    """RTP 提取的端口 int() 同样在 try 之外，坏行应跳过/记 None 而非失败。"""
    rtp = bytes([0x80, 0x60, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00,
                 0x00, 0x00, 0x00, 0x2a]) + b'\x00' * 8
    rows = [
        ['1', '0.100', '10.0.0.1', 'bad', '10.0.0.2', '9000',
         rtp.hex(), '1700000000.100'],
        ['2', '0.200', '10.0.0.1', '5000', '10.0.0.2', 'bad',
         rtp.hex(), '1700000000.200'],
    ]
    monkeypatch.setattr(capture, 'TSHARK', '/bin/true')
    monkeypatch.setattr(capture, 'iter_fields', lambda *a, **k: iter(rows))

    rtp_out, rtcp_out, _budget = capture.extract_udp_rtp_and_rtcp('ignored.pcap')
    assert len(rtp_out) == 2
    assert rtp_out[0]['src_port'] is None
    assert rtp_out[1]['dst_port'] is None


def test_iter_packets_bad_timestamp_does_not_raise(monkeypatch):
    """float(ts) 原在 try 之外：单行坏时间戳会杀死整个索引扫描。"""
    from test_iter_packets_fields import FakeProc

    rows = [
        '\x1f'.join(['1', 'not-a-time', '100', '192.168.1.10',
                      '192.168.1.20', '', '', '', '', '5060', '5060',
                      'sip:udp']),
        '\x1f'.join(['2', '0.100', '100', '192.168.1.10',
                      '192.168.1.20', '', '', '', '', '5060', '5060',
                      'sip:udp']),
    ]
    monkeypatch.setattr(capture, 'TSHARK', '/usr/bin/tshark')
    monkeypatch.setattr(capture, '_offset_fields_cache', [])
    monkeypatch.setattr(capture, '_tshark_lines',
                        lambda cmd, timeout=0: FakeProc(list(rows)))

    items = list(capture.iter_packets('x.pcap'))
    assert len(items) == 2
    assert items[0]['ts'] is None
    assert items[1]['ts'] == 0.1
