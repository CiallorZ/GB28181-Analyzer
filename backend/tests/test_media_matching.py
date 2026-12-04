#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""会话-媒体流配对打分回归

`_match_score` 是「哪条流属于哪个会话」的唯一判据。
打错的后果比打不出分更严重：流会被静默归到错误会话，用户看到的是
「某个会话有媒体、某个会话没媒体」，而真实情况完全相反。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.parsers import session_builder, sip_parser  # noqa: E402
from app.parsers.session_builder import SessionInfo, _match_score  # noqa: E402


def _session(**kw) -> SessionInfo:
    s = SessionInfo()
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def _stream(**kw) -> dict:
    st = {'ssrc': 0, 'src_port': None, 'dst_port': None, 'transport': 'UDP',
          'start_time': 0.0, 'end_time': 1.0}
    st.update(kw)
    return st


class TestSsrcMissing:
    def test_zero_ssrc_does_not_match(self):
        """SSRC=0 表示「没解析到」，不能当成匹配成功"""
        s = _session(sdp_ssrc='00001234')
        st = _stream(ssrc=0, dst_port=9999)
        assert _match_score(s, st) == 0

    def test_none_ssrc_does_not_match(self):
        s = _session(sdp_ssrc='00001234')
        st = _stream(ssrc=None, dst_port=9999)
        assert _match_score(s, st) == 0

    def test_zero_ssrc_with_matching_port_still_only_weak(self):
        """即使端口对上，也只能拿到端口分，不能拿到 SSRC 满分"""
        s = _session(sdp_ssrc='00001234', negotiated_port=8808)
        st = _stream(ssrc=0, dst_port=8808)
        assert _match_score(s, st) == 60

    def test_all_zero_session_ssrc_ignored(self):
        """SDP 里写 y=00000000 时也不该参与匹配"""
        s = _session(sdp_ssrc='00000000')
        st = _stream(ssrc=0x1234, dst_port=9999)
        assert _match_score(s, st) == 0


class TestSsrcMatching:
    def test_exact_match_wins(self):
        s = _session(sdp_ssrc='00001234')
        assert _match_score(s, _stream(ssrc=0x1234)) == 10000

    def test_match_without_leading_zeros(self):
        s = _session(sdp_ssrc='1234')
        assert _match_score(s, _stream(ssrc=0x1234)) == 10000

    def test_match_ten_digit_gb_form(self):
        """GB 里 y= 是 10 位十进制，不是十六进制

        y=0600001869 按十进制是 600001869 = 0x23C34D4D。
        误当十六进制会得到 0x0600001869（33 位，超出 SSRC 范围），
        永远不可能与真实流匹配。实测抓包 8/8 都按十进制对上。
        """
        s = _session(sdp_ssrc='0600001869')
        assert _match_score(s, _stream(ssrc=0x23C34D4D)) == 10000
        # 按十六进制解释的值（超出 32 位）不应该匹配任何真实流
        assert _match_score(s, _stream(ssrc=0x0600001869 & 0xFFFFFFFF)) == 0

    def test_subject_seq_does_not_match_as_ssrc(self):
        # R7：Subject 第二字段是媒体流序列号（附录 K/L），不是 SSRC，
        # 绝不能拿它与线上流的 SSRC 匹配；只有 SDP y= 参与匹配。
        s = _session(subject_ssrc='00001234')
        assert _match_score(s, _stream(ssrc=0x1234)) == 0

    def test_ssrc_beats_port_only(self):
        """SSRC 命中的流必须排在只有端口命中的流前面"""
        s = _session(sdp_ssrc='00001234', negotiated_port=8808)
        by_ssrc = _match_score(s, _stream(ssrc=0x1234, dst_port=1))
        by_port = _match_score(s, _stream(ssrc=0x9999, dst_port=8808))
        assert by_ssrc > by_port

    def test_wrong_ssrc_does_not_match(self):
        s = _session(sdp_ssrc='00001234')
        assert _match_score(s, _stream(ssrc=0x9999, dst_port=9999)) == 0

    def test_offer_ssrc_matches_when_answer_differs(self):
        """R7 回归：offer 与 answer 的 y= 不一致（SDP-003）时，媒体跟 offer 走

        SSRC 由本域产生并经 INVITE 发给设备（§6.1），200 OK 里那个
        不一样的值是待报的异常，不是媒体归属的依据。F4 去掉 Subject
        匹配后只剩 sdp_ssrc（answer 值）可试，e2e 夹具的流（SSRC
        0x1234 = offer y=）就只剩弱关联、首媒体耗时算不出来。
        """
        s = _session(sdp_ssrc='00005678', sdp_offer_ssrc='00001234')
        assert _match_score(s, _stream(ssrc=0x1234, dst_port=9999)) == 10000

    def test_answer_ssrc_matches_when_offer_differs(self):
        """answer 的 y= 仍是合法候选：媒体跟 answer 走时也要精确命中"""
        s = _session(sdp_ssrc='00005678', sdp_offer_ssrc='00001234')
        assert _match_score(s, _stream(ssrc=0x5678, dst_port=9999)) == 10000

    def test_neither_offer_nor_answer_matches(self):
        s = _session(sdp_ssrc='00005678', sdp_offer_ssrc='00001234')
        assert _match_score(s, _stream(ssrc=0x9999, dst_port=9999)) == 0


class TestOfferSsrcEndToEnd:
    """e2e 夹具的无 tshark 复现：offer y=00001234 / answer a=y=00005678 /
    媒体 SSRC 0x1234，首媒体耗时必须算得出（CI run #164 的失败点）。"""

    _SDP_OFFER = (b'v=0\r\no=34020000001320000001 0 0 IN IP4 192.168.1.10\r\ns=Play\r\n'
                  b'c=IN IP4 192.168.1.10\r\nt=0 0\r\ny=00001234\r\nf=v/2/5/25/1/4000a/1/1a\r\n'
                  b'm=video 8808 TCP/RTP/AVP 96 98 97\r\n'
                  b'a=recvonly\r\na=setup:passive\r\na=connection:new\r\na=rtpmap:96 PS/90000\r\n')
    _SDP_ANSWER = (b'v=0\r\no=34020000001310000001 0 0 IN IP4 192.168.1.20\r\ns=Play\r\n'
                   b'c=IN IP4 192.168.1.20\r\nt=0 0\r\nm=video 9 TCP/RTP/AVP 96 98 97\r\n'
                   b'a=sendonly\r\na=setup:active\r\na=rtpmap:96 PS/90000\r\na=y=00005678\r\n')
    _CALLID = 'abc123def456@192.168.1.10'

    def _msgs(self):
        base = {'src_ip': '192.168.1.10', 'src_port': 5060,
                'dst_ip': '192.168.1.20', 'dst_port': 5060}
        common = ('Via: SIP/2.0/UDP 192.168.1.10:5060;branch=z9hG4bK-inv-1\r\n'
                  'From: <sip:34020000001320000001@192.168.1.10>;tag=fromtag1\r\n')
        to = 'To: <sip:34020000001310000001@192.168.1.20>\r\n'
        to_tagged = 'To: <sip:34020000001310000001@192.168.1.20>;tag=totag1\r\n'
        return [
            sip_parser.build_message(
                common + to + 'Call-ID: %s\r\nCSeq: 1 INVITE\r\n'
                'Contact: <sip:34020000001320000001@192.168.1.10:5060>\r\n'
                'Subject: 34020000001320000001:00001234,34020000001310000001:0\r\n'
                'Content-Type: application/sdp\r\n' % self._CALLID,
                self._SDP_OFFER,
                {**base, 'packet_number': 1, 'timestamp': 0.0,
                 'request_line': 'INVITE sip:34020000001310000001@192.168.1.20 SIP/2.0'}),
            sip_parser.build_message(
                common + to + 'Call-ID: %s\r\nCSeq: 1 INVITE\r\n' % self._CALLID,
                b'',
                {**base, 'src_ip': '192.168.1.20', 'dst_ip': '192.168.1.10',
                 'packet_number': 2, 'timestamp': 0.01,
                 'status_line': 'SIP/2.0 100 Trying'}),
            sip_parser.build_message(
                common + to_tagged + 'Call-ID: %s\r\nCSeq: 1 INVITE\r\n'
                'Contact: <sip:34020000001310000001@192.168.1.20:5060>\r\n'
                'Content-Type: application/sdp\r\n' % self._CALLID,
                self._SDP_ANSWER,
                {**base, 'src_ip': '192.168.1.20', 'dst_ip': '192.168.1.10',
                 'packet_number': 3, 'timestamp': 0.22,
                 'status_line': 'SIP/2.0 200 OK'}),
            sip_parser.build_message(
                'Via: SIP/2.0/UDP 192.168.1.10:5060;branch=z9hG4bK-ack-1\r\n'
                'From: <sip:34020000001320000001@192.168.1.10>;tag=fromtag1\r\n'
                + to_tagged + 'Call-ID: %s\r\nCSeq: 1 ACK\r\n' % self._CALLID,
                b'',
                {**base, 'packet_number': 4, 'timestamp': 0.23,
                 'request_line': 'ACK sip:34020000001310000001@192.168.1.20 SIP/2.0'}),
            sip_parser.build_message(
                'Via: SIP/2.0/UDP 192.168.1.10:5060;branch=z9hG4bK-bye-1\r\n'
                'From: <sip:34020000001320000001@192.168.1.10>;tag=fromtag1\r\n'
                + to_tagged + 'Call-ID: %s\r\nCSeq: 2 BYE\r\n' % self._CALLID,
                b'',
                {**base, 'packet_number': 126, 'timestamp': 3.84,
                 'request_line': 'BYE sip:34020000001310000001@192.168.1.20 SIP/2.0'}),
        ]

    def test_offer_ssrc_media_links_exact_and_latency(self):
        msgs = [m for m in self._msgs() if m is not None]
        assert len(msgs) == 5
        dialogs = session_builder.build_dialogs(msgs)
        sessions = session_builder.build_sessions(dialogs, msgs)
        assert len(sessions) == 1
        s = sessions[0]
        assert s.sdp_ssrc == '00005678'
        assert s.sdp_offer_ssrc == '00001234'
        stream = {'ssrc': 0x1234, 'src_port': 40000, 'dst_port': 8808,
                  'transport': 'UDP', 'start_time': 0.24, 'end_time': 3.84}
        session_builder.link_media(sessions, [stream])
        assert s.link_mode == 'exact'
        assert s.media_status == 'received'
        assert s.first_media_latency is not None
        assert abs(s.first_media_latency - 0.24) < 0.05
