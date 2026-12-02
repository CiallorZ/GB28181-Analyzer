"""第三轮后端加固 R3-P1-05：CSeq 加界 + 其余无界整数入 DB 的扫查结论。

扫查结论（写进测试锁定）：
- status_code：起始行正则只取 3 位数字，有界。
- packet_number：tshark 帧号，随报文数递增，有界。
- RTP 序号/SSRC：定长字节解析，有界。
- SDP m= 端口：_to_int 本身无界，且超范围时旧代码只记错不置 None，
  会经 negotiated_port 入库溢出——与 CSeq 一起修（置 None）。
- 只有 CSeq 是解析器里直接 int() 无上界的字段。
"""
from app.parsers import sip_parser
from app.services import analyzer


def _invite_row(cseq, n=1):
    return (str(n), '0.1', '10.0.0.1', '5060', '', '10.0.0.2', '5060', '',
            '%s INVITE' % cseq, '', 'INVITE sip:x SIP/2.0', '',
            'From: <sip:a@b>;tag=1\r\nTo: <sip:c@d>\r\nCall-ID: abc\r\n'
            'CSeq: %s INVITE\r\n' % cseq, '')


def test_cseq_over_2_31_minus_1_becomes_none_with_parse_error():
    info = sip_parser.build_message(
        'Via: SIP/2.0/UDP 10.0.0.1:5060\r\nCall-ID: abc\r\n'
        'CSeq: 10000000000000000000000000 INVITE\r\n',
        b'', {'packet_number': 1, 'timestamp': 0.1, 'src_ip': '10.0.0.1',
             'src_port': 5060, 'dst_ip': '10.0.0.2', 'dst_port': 5060,
             'request_line': 'INVITE sip:x SIP/2.0', 'status_line': '',
             'status_code': None})
    assert info.cseq_number is None
    assert any('CSeq' in e for e in info.parse_errors)
    assert info.cseq_method == 'INVITE'


def test_cseq_at_2_31_minus_1_still_accepted():
    info = sip_parser.build_message(
        'Via: SIP/2.0/UDP 10.0.0.1:5060\r\nCall-ID: abc\r\n'
        'CSeq: 2147483647 INVITE\r\n',
        b'', {'packet_number': 1, 'timestamp': 0.1, 'src_ip': '10.0.0.1',
             'src_port': 5060, 'dst_ip': '10.0.0.2', 'dst_port': 5060,
             'request_line': 'INVITE sip:x SIP/2.0', 'status_line': '',
             'status_code': None})
    assert info.cseq_number == 2147483647


def test_sdp_port_out_of_range_becomes_none():
    sdp = sip_parser.parse_sdp(
        'v=0\r\no=a 0 0 IN IP4 10.0.0.1\r\ns=-\r\nc=IN IP4 10.0.0.1\r\n'
        't=0 0\r\nm=video 99999999999999999999 RTP/AVP 96\r\n')
    assert sdp is not None
    assert sdp.media[0]['port'] is None
    assert any('端口无效' in e for e in sdp.errors)


def test_huge_cseq_does_not_fail_load_sip(db, make_task):
    """一条 CSeq 超大报文不再杀死整库写入：其余报文照常入库。"""
    task = make_task()
    rows = [_invite_row('10000000000000000000000000', 1),
            _invite_row('2', 2)]
    out = analyzer._load_sip(db, task, 'ignored.pcap', rows_raw=rows)
    assert len(out) == 2
    assert out[0]['info'].cseq_number is None
    assert out[1]['info'].cseq_number == 2
    db.commit()
    from app.models.entities import SipMessage
    stored = db.query(SipMessage).filter(
        SipMessage.task_id == task.id).order_by(SipMessage.id).all()
    assert len(stored) == 2
    assert stored[0].cseq_number is None
    assert stored[1].cseq_number == 2
