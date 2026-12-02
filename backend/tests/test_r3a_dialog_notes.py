"""第三轮后端加固 R3-P2-01 / R3-P2-03：分叉归属口径的 note 提示。"""
from app.parsers import session_builder, sip_parser

BASE = {'src_ip': '10.0.0.1', 'src_port': 5060,
        'dst_ip': '10.0.0.2', 'dst_port': 5060}
HDR = ('Via: SIP/2.0/UDP 10.0.0.1:5060;branch=z9hG4bK1\r\n'
       'From: <sip:34020000002000000001@10.0.0.1>;tag=from-1\r\n'
       'To: <sip:34020000001320000001@10.0.0.2>\r\n'
       'Call-ID: fork-call-1\r\n')
SDP = (b'v=0\r\nc=IN IP4 10.0.0.1\r\nm=video 8808 TCP/RTP/AVP 96\r\n'
       b'y=00001234\r\n')


def _invite(packet, ts, retrans=False):
    return sip_parser.build_message(
        HDR + 'CSeq: 1 INVITE\r\nContent-Type: application/sdp\r\n',
        SDP, {**BASE, 'packet_number': packet, 'timestamp': ts,
              'request_line': 'INVITE sip:x@10.0.0.2 SIP/2.0'})


def _response(packet, ts, code, tag=None):
    to = ('To: <sip:34020000001320000001@10.0.0.2>;tag=%s' % tag
          if tag else 'To: <sip:34020000001320000001@10.0.0.2>')
    hdr = HDR.replace(
        'To: <sip:34020000001320000001@10.0.0.2>', to)
    return sip_parser.build_message(
        hdr + 'CSeq: 1 INVITE\r\n', b'',
        {**BASE, 'src_ip': '10.0.0.2', 'dst_ip': '10.0.0.1',
         'packet_number': packet, 'timestamp': ts,
         'status_line': 'SIP/2.0 %d X' % code})


def test_untagged_final_response_gets_note_on_first_leg():
    """R3-P2-01：无 To-Tag 的 486 并入已有 200 的首腿时记 note，不静默消失。"""
    msgs = [_invite(1, 10.0), _response(2, 10.2, 200, 'to-a'),
            _response(3, 10.3, 486)]
    dialogs = session_builder.build_dialogs(msgs)
    assert len(dialogs) == 1
    assert dialogs[0].final_code == 200
    assert any('486' in n and '无 To-Tag' in n for n in dialogs[0].notes)
    sessions = session_builder.build_sessions(dialogs, msgs)
    assert len(sessions) == 1
    assert any('486' in n for n in sessions[0].notes)


def test_untagged_final_without_own_final_gets_no_note():
    """首腿自己尚无终态时，无 To-Tag 终态就是该腿的终态，无需提示。"""
    msgs = [_invite(1, 10.0), _response(2, 10.2, 486)]
    dialogs = session_builder.build_dialogs(msgs)
    assert len(dialogs) == 1
    assert dialogs[0].final_code == 486
    assert dialogs[0].notes == []


def test_shared_retransmission_noted_on_later_legs():
    """R3-P2-03：共享 INVITE 重传只记首腿，后腿 Dialog 记一条说明。"""
    msgs = [_invite(1, 10.0), _invite(2, 10.05),
            _response(3, 10.2, 200, 'to-a'),
            _response(4, 10.3, 486, 'to-b')]
    dialogs = session_builder.build_dialogs(msgs)
    assert len(dialogs) == 2
    by_tag = {d.to_tag: d for d in dialogs}
    assert by_tag['to-a'].retransmissions == 1
    assert by_tag['to-a'].notes == []
    assert by_tag['to-b'].retransmissions == 0
    assert any('共享报文的重传只记首腿' in n for n in by_tag['to-b'].notes)
    sessions = session_builder.build_sessions(dialogs, msgs)
    b_session = [s for s in sessions if s.final_code == 486][0]
    assert any('共享报文的重传只记首腿' in n for n in b_session.notes)
