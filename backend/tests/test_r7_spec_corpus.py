#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第 7 轮：GB/T 28181 标准示例语料回归测试。

语料来源：GB/T 28181-2016 附录 J 示例信令 + GB/T 28181-2022 对应条款，
全文见 ~/workspace/GB28181-standards/（仓库之外，仅内部校准）。
每条测试名写明标准条款；断言的是“标准认为应有的引擎结论”，不是
“当前引擎给出的结论”——修复前部分测试会失败，失败项即第 7 轮的问题清单。

构造方式：按标准示例写真实 SIP 文本，走 build_message → build_dialogs →
build_sessions → diagnose/build_verdict 全链路（与真实抓包同一条路），
不用 dict 捷径，避免测不到解析/归并层的问题。

要点（与标准核对后）：
- 2016 §9.2.2.1 / 2022 §9.2.2.1 是 20 条信令（a–t），不是 8 步；
  一次点播建立 3 个独立 INVITE 对话，各自由独立 Call-ID 标识。
- Subject 格式（2016 附录 K / 2022 附录 L）：
  ``发送者ID:发送方媒体流序列号,接收者ID:接收方媒体流序列号``——
  第二字段是媒体流序列号（实时首位 0、历史首位 1），不是 SSRC；
  SSRC 只在 SDP y= 里（10 位十进制，首位 0 实时 / 1 历史）。
  因此 Subject 第二字段与 y= 不相等是正常的，引擎不得因此报 SSRC 不一致。
- 同一对话内 CSeq：INVITE 1、BYE 2（主叫侧）、ACK 与 INVITE 同号 1；
  被叫侧首个请求（BYE）CSeq 从 1 开始（RFC 3261 各自计数）。
- 心跳（§9.6.1）：间隔默认 60 s、连续超时默认 3 次才判离线，单次超时不判离线。
"""
from __future__ import annotations

from app.parsers.session_builder import build_dialogs, build_sessions
from app.parsers.sip_parser import build_message
from app.services.analyzer import _message_dict, _session_dict
from app.services.diagnosis import build_verdict, diagnose

# ---- 固定身份（取自标准示例的编码规则，§6.1）----
RECV = '64010000001320000001'   # 媒体流接收者（客户端）
SRV = '64010000002000000001'    # SIP 服务器
MS = '64010000002020000001'     # 媒体服务器
DEV = '64010000041310000345'    # 媒体流发送者（通道）
RECV_IP, SRV_IP, MS_IP, DEV_IP = '10.0.0.11', '10.0.0.1', '10.0.0.2', '10.0.0.3'
SSRC_LIVE = '0100000001'        # 实时 SSRC（首位 0，域标识 10000，流 0001）
SSRC_HIST = '1100000000'        # 历史 SSRC（首位 1）
SUBJ_LIVE = '%s:00000001,%s:00000001' % (DEV, SRV)
SUBJ_HIST = '%s:1000000001,%s:00000001' % (DEV, SRV)


def _text(start, headers, body=b''):
    """拼一条 SIP 文本；Content-Length 由 helper 按字节数自动补。"""
    lines = [start]
    for name, value in headers:
        lines.append('%s: %s' % (name, value))
    lines.append('Content-Length: %d' % len(body))
    return '\r\n'.join(lines), body


def _sdp(o_id, o_ip, c_ip, s_name='Play', y=None, sendonly=False,
         u=None, t='0 0', extra_a=()):
    lines = ['v=0', 'o=%s 0 0 IN IP4 %s' % (o_id, o_ip), 's=%s' % s_name]
    if u:
        lines.append('u=%s' % u)
    lines += ['c=IN IP4 %s' % c_ip, 't=%s' % t,
              'm=video 6000 RTP/AVP 96',
              'a=sendonly' if sendonly else 'a=recvonly',
              'a=rtpmap:96 PS/90000']
    lines += list(extra_a)
    if y:
        lines.append('y=%s' % y)
    return ('\r\n'.join(lines) + '\r\n').encode()


def _req(method, uri, frm, from_tag, to, to_tag, call_id, cseq, branch,
         src, sport, dst, dport, extra=(), body=b'', packet=1, ts=1.0):
    start = '%s %s SIP/2.0' % (method, uri)
    via = 'SIP/2.0/UDP %s:%d;branch=%s' % (src, sport, branch)
    from_hdr = '<sip:%s@%s>;tag=%s' % (frm, src, from_tag)
    to_hdr = '<sip:%s@%s>%s' % (to, dst, ';tag=%s' % to_tag if to_tag else '')
    headers = [('Via', via), ('From', from_hdr), ('To', to_hdr),
               ('Call-ID', call_id), ('CSeq', '%d %s' % (cseq, method)),
               ('Max-Forwards', '70')] + list(extra)
    raw_header, raw_body = _text(start, headers, body)
    return {'raw_header': raw_header, 'raw_body': raw_body, 'packet': packet,
            'ts': ts, 'src': src, 'sport': sport, 'dst': dst, 'dport': dport,
            'via': via, 'from_hdr': from_hdr, 'to_hdr': to_hdr,
            'call_id': call_id, 'cseq': '%d %s' % (cseq, method)}


def _resp(status, reason, req, packet, ts, to_tag='', extra=(), body=b''):
    """按请求镜像 Via/From/To/Call-ID/CSeq，收发方向对调；to_tag 为被叫分配的 tag。"""
    start = 'SIP/2.0 %d %s' % (status, reason)
    to_hdr = req['to_hdr']
    if to_tag and ';tag=' not in to_hdr:
        to_hdr = to_hdr + ';tag=%s' % to_tag
    headers = [('Via', req['via']), ('From', req['from_hdr']), ('To', to_hdr),
               ('Call-ID', req['call_id']), ('CSeq', req['cseq']),
               ('Max-Forwards', '70')] + list(extra)
    raw_header, raw_body = _text(start, headers, body)
    return {'raw_header': raw_header, 'raw_body': raw_body, 'packet': packet,
            'ts': ts, 'src': req['dst'], 'sport': req['dport'],
            'dst': req['src'], 'dport': req['sport']}


def _run(specs, capture_end):
    """全链路：解析 → 归并对话 → 建会话 → 诊断 → 一眼结论。"""
    infos = []
    for sp in specs:
        meta = {'packet_number': sp['packet'], 'timestamp': sp['ts'],
                'src_ip': sp['src'], 'src_port': sp['sport'],
                'dst_ip': sp['dst'], 'dst_port': sp['dport']}
        first = sp['raw_header'].split('\r\n')[0]
        if first.startswith('SIP/'):
            meta['status_line'] = first
            meta['status_code'] = int(first.split()[1])
        else:
            meta['request_line'] = first
        info = build_message(sp['raw_header'], sp['raw_body'], meta)
        assert info is not None, sp['packet']
        infos.append(info)
    dialogs = build_dialogs(infos)
    sessions = build_sessions(dialogs, infos)
    msg_dicts = [_message_dict(x) for x in infos]
    session_dicts = [_session_dict(s, i + 1) for i, s in enumerate(sessions)]
    diags = diagnose({'sessions': session_dicts, 'streams': [],
                      'messages': msg_dicts, 'capture_end': capture_end})
    verdict = build_verdict(diags, session_dicts, [], {'count': len(msg_dicts)}, [])
    return {'infos': infos, 'dialogs': dialogs, 'sessions': sessions,
            'msg_dicts': msg_dicts, 'session_dicts': session_dicts,
            'diagnostics': diags, 'verdict': verdict}


def _rules(diags, rule_id):
    return [d for d in diags if d.rule_id == rule_id]


def _healthy(result):
    assert result['verdict']['status'] == 'healthy', result['verdict']
    problems = [d for d in result['diagnostics']
                if d.severity in ('warning', 'critical')]
    assert not problems, problems


def _dict_msg(method='MESSAGE', is_request=True, status=None, call='call-1',
              cseq=1, branch='z9hG4bK-b1', src='10.0.0.3', dst='10.0.0.1',
              sport=5060, dport=5060, packet=1, ts=1.0, gb_command=''):
    """dict 层消息（diagnose 级测试用，复用 test_r6 的构造方式）。"""
    return {'packet_number': packet, 'timestamp': ts,
            'is_request': is_request, 'method': method if is_request else '',
            'status_code': status, 'call_id': call, 'cseq_number': cseq,
            'cseq_method': method, 'via_branch': branch,
            'source_ip': src, 'destination_ip': dst,
            'source_port': sport, 'destination_port': dport,
            'parse_errors': [], 'sdp_errors': [], 'gb_command': gb_command}


def _dict_resp(status, req, packet, ts):
    return _dict_msg(method=req['cseq_method'], is_request=False, status=status,
                     call=req['call_id'], cseq=req['cseq_number'],
                     branch=req['via_branch'], src=req['destination_ip'],
                     dst=req['source_ip'], sport=req['destination_port'],
                     dport=req['source_port'], packet=packet, ts=ts)


def _dict_session(**kw):
    base = {'id': 1, 'device_id': DEV, 'signal_status': 'success',
            'media_status': 'received', 'end_reason': 'normal',
            'start_time': 1.0, 'end_time': 9.0, 'call_ids': ['call-1'],
            'final_code': 200}
    base.update(kw)
    return base


def _manscdp(cmd, sn, device=DEV, extra=''):
    body = ('<?xml version="1.0"?><Notify><CmdType>%s</CmdType><SN>%s</SN>'
            '<DeviceID>%s</DeviceID>%s</Notify>') % (cmd, sn, device, extra)
    return body.encode()


def _ct_manscdp():
    return [('Content-Type', 'Application/MANSCDP+xml')]


# ============================================================
# §9.1 注册 / 注销（2016 附录 J.1 / J.3）
# ============================================================
def test_spec_9_1_register_digest_ok():
    # REGISTER → 401 → 带 Authorization 的 REGISTER（CSeq 2）→ 200 OK。
    r1 = _req('REGISTER', 'sip:%s@%s' % (SRV, SRV_IP), DEV, 't-reg1', SRV, '',
              'reg-1', 1, 'z9hG4bK-r1', DEV_IP, 5060, SRV_IP, 5060,
              extra=[('Contact', '<sip:%s@%s:5060>' % (DEV, DEV_IP)),
                     ('Expires', '3600')], packet=1, ts=1.0)
    r2 = _req('REGISTER', 'sip:%s@%s' % (SRV, SRV_IP), DEV, 't-reg1', SRV, '',
              'reg-1', 2, 'z9hG4bK-r2', DEV_IP, 5060, SRV_IP, 5060,
              extra=[('Contact', '<sip:%s@%s:5060>' % (DEV, DEV_IP)),
                     ('Expires', '3600'),
                     ('Authorization', 'Digest username="%s", realm="64010000", '
                      'nonce="6fe9ba44a76be22a", uri="sip:%s@%s:5060", '
                      'response="9625d92d1bddea7a911926e0db054968", algorithm=MD5'
                      % (DEV, SRV, SRV_IP))], packet=3, ts=1.2)
    specs = [r1, _resp(401, 'Unauthorized', r1, 2, 1.05,
                       extra=[('WWW-Authenticate',
                               'Digest realm="64010000", nonce="6fe9ba44a76be22a"')]),
             r2, _resp(200, 'OK', r2, 4, 1.25,
                       extra=[('Expires', '3600')])]
    assert _run(specs, 1000.0)['diagnostics'] == []
    _healthy(_run(specs, 1000.0))


def test_spec_9_1_deregister_ok():
    # 注销：REGISTER Expires:0 → 401 → REGISTER Expires:0 → 200 OK。
    r1 = _req('REGISTER', 'sip:%s@%s' % (SRV, SRV_IP), DEV, 't-reg1', SRV, '',
              'reg-1', 1, 'z9hG4bK-r1', DEV_IP, 5060, SRV_IP, 5060,
              extra=[('Contact', '<sip:%s@%s:5060>' % (DEV, DEV_IP)),
                     ('Expires', '0')], packet=1, ts=1.0)
    r2 = _req('REGISTER', 'sip:%s@%s' % (SRV, SRV_IP), DEV, 't-reg1', SRV, '',
              'reg-1', 2, 'z9hG4bK-r2', DEV_IP, 5060, SRV_IP, 5060,
              extra=[('Contact', '<sip:%s@%s:5060>' % (DEV, DEV_IP)),
                     ('Expires', '0')], packet=3, ts=1.2)
    specs = [r1, _resp(401, 'Unauthorized', r1, 2, 1.05),
             r2, _resp(200, 'OK', r2, 4, 1.25,
                       extra=[('Expires', '0')])]
    _healthy(_run(specs, 1000.0))


# ============================================================
# §9.2.2.1 实时点播 20 条信令（2016 附录 J.4）
# ============================================================
def _playback_20msg():
    """返回 §9.2.2.1 的 20 条信令（4 腿 × INVITE/200/ACK + 4 腿 × BYE/200）。"""
    specs, pkt, ts = [], [0], [100.0]

    def seq():
        pkt[0] += 1
        ts[0] += 0.1
        return pkt[0], ts[0]

    # 腿 A：接收者 ↔ 服务器（Call-ID A）
    p, t = seq()
    inv_a = _req('INVITE', 'sip:%s@%s' % (DEV, DEV_IP), RECV, 't-a1', DEV, '',
                 'call-A', 1, 'z9hG4bK-a1', RECV_IP, 5060, SRV_IP, 5060,
                 extra=[('Contact', '<sip:%s@%s:5060>' % (RECV, RECV_IP)),
                        ('Subject', SUBJ_LIVE),
                        ('Content-Type', 'application/sdp')],
                 body=_sdp(RECV, RECV_IP, RECV_IP), packet=p, ts=t)
    p, t = seq()
    resp_a = _resp(200, 'OK', inv_a, p, t, to_tag='t-a2',
                   extra=[('Content-Type', 'application/sdp')],
                   body=_sdp(MS, MS_IP, MS_IP, s_name='EmbeddedNetDVR',
                             y=SSRC_LIVE, sendonly=True))
    p, t = seq()
    ack_a = _req('ACK', 'sip:%s@%s' % (DEV, DEV_IP), RECV, 't-a1', DEV, 't-a2',
                 'call-A', 1, 'z9hG4bK-a1', RECV_IP, 5060, SRV_IP, 5060,
                 packet=p, ts=t)
    specs += [inv_a, resp_a, ack_a]
    # 腿 B：服务器 ↔ 媒体服务器（发送腿，INVITE 无 SDP；Call-ID B）
    p, t = seq()
    inv_b = _req('INVITE', 'sip:%s@%s' % (MS, MS_IP), SRV, 't-b1', MS, '',
                 'call-B', 1, 'z9hG4bK-b1', SRV_IP, 5060, MS_IP, 5060,
                 extra=[('Contact', '<sip:%s@%s:5060>' % (SRV, SRV_IP)),
                        ('Subject', SUBJ_LIVE)], packet=p, ts=t)
    p, t = seq()
    resp_b = _resp(200, 'OK', inv_b, p, t, to_tag='t-b2',
                   extra=[('Content-Type', 'application/sdp')],
                   body=_sdp(MS, MS_IP, MS_IP, s_name='EmbeddedNetDVR'))
    p, t = seq()
    ack_b = _req('ACK', 'sip:%s@%s' % (MS, MS_IP), SRV, 't-b1', MS, 't-b2',
                 'call-B', 1, 'z9hG4bK-b1', SRV_IP, 5060, MS_IP, 5060,
                 extra=[('Content-Type', 'application/sdp')],
                 body=_sdp(DEV, DEV_IP, DEV_IP, y=SSRC_LIVE, sendonly=True),
                 packet=p, ts=t)
    specs += [inv_b, resp_b, ack_b]
    # 腿 C：服务器 ↔ 发送者（Call-ID C；INVITE 带 y=，200 OK 回同一 y=）
    p, t = seq()
    inv_c = _req('INVITE', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-c1', DEV, '',
                 'call-C', 1, 'z9hG4bK-c1', SRV_IP, 5060, DEV_IP, 5060,
                 extra=[('Contact', '<sip:%s@%s:5060>' % (SRV, SRV_IP)),
                        ('Subject', SUBJ_LIVE),
                        ('Content-Type', 'application/sdp')],
                 body=_sdp(SRV, SRV_IP, SRV_IP, y=SSRC_LIVE),
                 packet=p, ts=t)
    p, t = seq()
    # J.4.5：发送者 200 OK 的 y= 为 9 位 100000001（原文如此），与 INVITE 的
    # 10 位 0100000001 归一化后数值相等——重定义后的 SDP-003 不得因此触发。
    resp_c = _resp(200, 'OK', inv_c, p, t, to_tag='t-c2',
                   extra=[('Content-Type', 'application/sdp')],
                   body=_sdp(DEV, DEV_IP, DEV_IP, y='100000001', sendonly=True))
    p, t = seq()
    ack_c = _req('ACK', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-c1', DEV, 't-c2',
                 'call-C', 1, 'z9hG4bK-c1', SRV_IP, 5060, DEV_IP, 5060,
                 packet=p, ts=t)
    specs += [inv_c, resp_c, ack_c]
    # 腿 D：服务器 ↔ 媒体服务器（接收腿，INVITE 增加 SSRC；Call-ID D）
    p, t = seq()
    inv_d = _req('INVITE', 'sip:%s@%s' % (MS, MS_IP), SRV, 't-d1', MS, '',
                 'call-D', 1, 'z9hG4bK-d1', SRV_IP, 5060, MS_IP, 5060,
                 extra=[('Contact', '<sip:%s@%s:5060>' % (SRV, SRV_IP)),
                        ('Subject', SUBJ_LIVE),
                        ('Content-Type', 'application/sdp')],
                 body=_sdp(SRV, SRV_IP, SRV_IP, y=SSRC_LIVE),
                 packet=p, ts=t)
    p, t = seq()
    resp_d = _resp(200, 'OK', inv_d, p, t, to_tag='t-d2',
                   extra=[('Content-Type', 'application/sdp')],
                   body=_sdp(MS, MS_IP, MS_IP, y=SSRC_LIVE, sendonly=True))
    p, t = seq()
    ack_d = _req('ACK', 'sip:%s@%s' % (MS, MS_IP), SRV, 't-d1', MS, 't-d2',
                 'call-D', 1, 'z9hG4bK-d1', SRV_IP, 5060, MS_IP, 5060,
                 packet=p, ts=t)
    specs += [inv_d, resp_d, ack_d]
    # 拆除：接收者腿 → 媒体服务器接收腿 → 媒体服务器发送腿 → 发送者腿
    for call, frm, ftag, to, ttag, s_ip, d_ip in (
            ('call-A', RECV, 't-a1', DEV, 't-a2', RECV_IP, SRV_IP),
            ('call-D', SRV, 't-d1', MS, 't-d2', SRV_IP, MS_IP),
            ('call-B', SRV, 't-b1', MS, 't-b2', SRV_IP, MS_IP),
            ('call-C', SRV, 't-c1', DEV, 't-c2', SRV_IP, DEV_IP)):
        p, t = seq()
        bye = _req('BYE', 'sip:%s@%s' % (to, d_ip), frm, ftag, to, ttag,
                   call, 2, 'z9hG4bK-bye-%s' % call, s_ip, 5060, d_ip, 5060,
                   packet=p, ts=t)
        p, t = seq()
        specs += [bye, _resp(200, 'OK', bye, p, t)]
    return specs


def test_spec_9_2_2_playback_20msg_ok():
    result = _run(_playback_20msg(), 1000.0)
    assert len(result['sessions']) == 4, result['session_dicts']
    for s in result['session_dicts']:
        assert s['signal_status'] == 'success', s
        assert s['end_reason'] == 'normal', s
    # Subject 媒体流序列号（00000001）与 SDP y=（0100000001）不相等是正常的，
    # 绝不能报 SDP-003。
    assert not _rules(result['diagnostics'], 'SDP-003'), result['diagnostics']
    _healthy(result)


def test_spec_9_2_2_callee_bye_ok():
    # 被叫先挂断（用户抓包的拆除方向）：INVITE → 200 OK → ACK →
    # 被叫 BYE（被叫侧 CSeq 从 1 开始）→ 200 OK。同一对话，不得拆成两个 Dialog。
    inv = _req('INVITE', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, '',
               'call-1', 1, 'z9hG4bK-i1', SRV_IP, 5060, DEV_IP, 5060,
               extra=[('Contact', '<sip:%s@%s:5060>' % (SRV, SRV_IP)),
                      ('Subject', SUBJ_LIVE),
                      ('Content-Type', 'application/sdp')],
               body=_sdp(SRV, SRV_IP, SRV_IP, y=SSRC_LIVE), packet=1, ts=1.0)
    bye = _req('BYE', 'sip:%s@%s' % (SRV, SRV_IP), DEV, 't-d1', SRV, 't-s1',
               'call-1', 1, 'z9hG4bK-b1', DEV_IP, 5060, SRV_IP, 5060,
               packet=5, ts=5.0)
    specs = [inv, _resp(200, 'OK', inv, 2, 1.1, to_tag='t-d1',
                        extra=[('Content-Type', 'application/sdp')],
                        body=_sdp(DEV, DEV_IP, DEV_IP, y=SSRC_LIVE, sendonly=True)),
             _req('ACK', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, 't-d1',
                  'call-1', 1, 'z9hG4bK-i1', SRV_IP, 5060, DEV_IP, 5060,
                  packet=3, ts=1.2),
             bye, _resp(200, 'OK', bye, 6, 5.1)]
    result = _run(specs, 1000.0)
    assert len(result['dialogs']) == 1, result['dialogs']
    assert len(result['sessions']) == 1
    s = result['session_dicts'][0]
    assert s['end_reason'] == 'normal', s
    assert s['end_time'] == 5.0, s
    assert not _rules(result['diagnostics'], 'SDP-003'), result['diagnostics']
    _healthy(result)


def test_spec_9_2_2_callee_bye_no_final_response():
    # 用户抓包 cap_20261124_093216.pcap 的原样复现（简化为单腿）：
    # INVITE（Subject 序列号 00000002，y=0600009626）→ 200 OK → ACK →
    # 被叫 BYE（CSeq 1）重传 11 次、平台只回 100 Trying、300 多秒无 200 OK。
    subj = '44060453031329016499:00000002,44060000832007000001:00000002'
    inv = _req('INVITE', 'sip:44060453031329016499@10.4.0.111:35177',
               '44060000832007000001', 't-p1', '44060453031329016499', '',
               'pcap-call', 1, 'z9hG4bK-p1', '172.29.136.117', 50001,
               '10.4.0.111', 35177,
               extra=[('Contact', '<sip:44060000832007000001@172.29.136.117:50001>'),
                      ('Subject', subj),
                      ('Content-Type', 'application/sdp')],
               body=_sdp('44060000832007000001', '172.29.136.117',
                         '172.29.136.117', y='0600009626'),
               packet=1, ts=100.0)
    specs = [inv, _resp(200, 'OK', inv, 2, 100.1, to_tag='t-p2',
                        extra=[('Content-Type', 'application/sdp')],
                        body=_sdp('44060453031329016499', '19.130.177.115',
                                  '19.130.177.115', y='0600009626', sendonly=True)),
             _req('ACK', 'sip:44060453031329016499@10.4.0.111:35177',
                  '44060000832007000001', 't-p1', '44060453031329016499', 't-p2',
                  'pcap-call', 1, 'z9hG4bK-p1', '172.29.136.117', 50001,
                  '10.4.0.111', 35177, packet=3, ts=100.2)]
    # BYE 重传：0.4/1.0/2.1/4.1 秒退避（RFC 3261），共 11 次
    t_bye, pkt = 155.0, 4
    for i, gap in enumerate([0, 0.4, 1.0, 2.1, 4.1, 4.1, 4.1, 4.1, 4.1, 4.1, 4.1]):
        t_bye += gap
        pkt += 1
        bye = _req('BYE', 'sip:44060000832007000001@172.29.136.117:50001',
                   '44060453031329016499', 't-p2', '44060000832007000001', 't-p1',
                   'pcap-call', 1, 'z9hG4bK-pbye', '19.130.177.111', 35177,
                   '172.29.136.117', 50001, packet=pkt, ts=t_bye)
        specs.append(bye)
        if i < 9:
            specs.append(_resp(100, 'Trying', bye, pkt + 100, t_bye + 0.05))
    result = _run(specs, 500.0)
    s = result['session_dicts'][0]
    assert s['end_reason'] == 'abnormal', s
    # Subject 序列号 00000002 与 y= 0600009626 不相等是正常的，不得报 SDP-003。
    assert not _rules(result['diagnostics'], 'SDP-003'), result['diagnostics']
    ev = _rules(result['diagnostics'], 'SIP-007')
    assert len(ev) == 1, result['diagnostics']
    assert ev[0].severity == 'warning'
    assert result['verdict']['status'] == 'attention'
    assert 'SIP-007' in result['verdict']['lead_rule_ids']
    assert 'SDP-003' not in result['verdict']['lead_rule_ids']


# ============================================================
# §9.6 心跳保活 / §9.3 PTZ 与设备控制 / §9.5 查询 / §9.7 录像查询
# （MESSAGE 流：正常完成必须有正面记录 SIP-009）
# ============================================================
def _msg_flow(cmd, sn, src, dst, src_ip, dst_ip, call, cseq, branch,
              packet, ts, extra_body=''):
    req = _req('MESSAGE', 'sip:%s@%s' % (dst, dst_ip), src, 't-%s' % call,
               dst, '', call, cseq, branch, src_ip, 5060, dst_ip, 5060,
               extra=_ct_manscdp(),
               body=_manscdp(cmd, sn, extra=extra_body),
               packet=packet, ts=ts)
    return [req, _resp(200, 'OK', req, packet + 1, ts + 0.05)]


def test_spec_9_6_keepalive_ok():
    # J.12：MESSAGE Keepalive → 200 OK，60 s 间隔 ×3。
    specs = []
    for i in range(3):
        specs += _msg_flow('Keepalive', str(i + 1), DEV, SRV, DEV_IP, SRV_IP,
                           'ka-1', i + 1, 'z9hG4bK-k%d' % (i + 1),
                           2 * i + 1, 100.0 + i * 60,
                           extra_body='<Status>OK</Status>')
    result = _run(specs, 1000.0)
    ev = _rules(result['diagnostics'], 'SIP-009')
    assert len(ev) == 1, result['diagnostics']
    assert ev[0].evidence['cmd_type'] == 'Keepalive'
    assert ev[0].evidence['completed'] == 3 and ev[0].evidence['total'] == 3
    assert ev[0].evidence.get('observation_only') is True
    assert result['verdict']['status'] == 'healthy', result['verdict']


def test_spec_9_3_ptz_no_response_ok():
    # J.6 无应答命令：MESSAGE → 200 OK（源设备→服务器），MESSAGE → 200 OK（服务器→目标设备）。
    specs = []
    specs += _msg_flow('DeviceControl', '11', RECV, SRV, RECV_IP, SRV_IP,
                       'ptz-1', 1, 'z9hG4bK-p1', 1, 100.0,
                       extra_body='<ControlPriority>5</ControlPriority>'
                                  '<PTZCmd>0000000000000000</PTZCmd>')
    specs += _msg_flow('DeviceControl', '11', SRV, DEV, SRV_IP, DEV_IP,
                       'ptz-2', 1, 'z9hG4bK-p2', 3, 100.1,
                       extra_body='<ControlPriority>5</ControlPriority>'
                                  '<PTZCmd>0000000000000000</PTZCmd>')
    result = _run(specs, 1000.0)
    ev = _rules(result['diagnostics'], 'SIP-009')
    assert len(ev) == 1, result['diagnostics']
    assert ev[0].evidence['cmd_type'] == 'DeviceControl'
    assert ev[0].evidence['completed'] == 2 and ev[0].evidence['total'] == 2
    _healthy(result)


def test_spec_9_3_control_with_response_ok():
    # J.7 有应答命令：8 条（命令 4 条 + 响应命令 4 条，响应带 <Result>OK</Result>）。
    specs = []
    specs += _msg_flow('DeviceControl', '17', RECV, SRV, RECV_IP, SRV_IP,
                       'ctl-1', 1, 'z9hG4bK-c1', 1, 100.0)
    specs += _msg_flow('DeviceControl', '17', SRV, DEV, SRV_IP, DEV_IP,
                       'ctl-2', 1, 'z9hG4bK-c2', 3, 100.1)
    specs += _msg_flow('DeviceControl', '17', DEV, SRV, DEV_IP, SRV_IP,
                       'ctl-3', 1, 'z9hG4bK-c3', 5, 100.2,
                       extra_body='<Result>OK</Result>')
    specs += _msg_flow('DeviceControl', '17', SRV, RECV, SRV_IP, RECV_IP,
                       'ctl-4', 1, 'z9hG4bK-c4', 7, 100.3,
                       extra_body='<Result>OK</Result>')
    result = _run(specs, 1000.0)
    ev = _rules(result['diagnostics'], 'SIP-009')
    assert len(ev) == 1, result['diagnostics']
    assert ev[0].evidence['completed'] == 4 and ev[0].evidence['total'] == 4
    _healthy(result)


def test_spec_9_5_catalog_query_ok():
    # J.9 目录查询：8 条（查询 4 条 + 应答 4 条，SN 相同）。
    specs = []
    specs += _msg_flow('Catalog', '1', RECV, SRV, RECV_IP, SRV_IP,
                       'cat-1', 1, 'z9hG4bK-q1', 1, 100.0)
    specs += _msg_flow('Catalog', '1', SRV, DEV, SRV_IP, DEV_IP,
                       'cat-2', 1, 'z9hG4bK-q2', 3, 100.1)
    specs += _msg_flow('Catalog', '1', DEV, SRV, DEV_IP, SRV_IP,
                       'cat-3', 1, 'z9hG4bK-q3', 5, 100.2,
                       extra_body='<SumNum>1</SumNum>')
    specs += _msg_flow('Catalog', '1', SRV, RECV, SRV_IP, RECV_IP,
                       'cat-4', 1, 'z9hG4bK-q4', 7, 100.3,
                       extra_body='<SumNum>1</SumNum>')
    result = _run(specs, 1000.0)
    ev = _rules(result['diagnostics'], 'SIP-009')
    assert len(ev) == 1, result['diagnostics']
    assert ev[0].evidence['cmd_type'] == 'Catalog'
    assert ev[0].evidence['completed'] == 4 and ev[0].evidence['total'] == 4
    _healthy(result)


def test_spec_9_7_record_query_ok():
    # J.13 录像检索：4 条（MESSAGE → 200 OK → MESSAGE 结果 → 200 OK）。
    specs = []
    specs += _msg_flow('RecordInfo', '17430', RECV, DEV, RECV_IP, DEV_IP,
                       'rec-1', 1, 'z9hG4bK-r1', 1, 100.0,
                       extra_body='<StartTime>2010-11-11T19:46:17</StartTime>'
                                  '<EndTime>2010-11-12T19:46:17</EndTime>'
                                  '<FilePath>64010000002100000001</FilePath>'
                                  '<Type>time</Type>')
    specs += _msg_flow('RecordInfo', '17430', DEV, RECV, DEV_IP, RECV_IP,
                       'rec-2', 1, 'z9hG4bK-r2', 3, 100.1,
                       extra_body='<SumNum>100</SumNum>')
    result = _run(specs, 1000.0)
    ev = _rules(result['diagnostics'], 'SIP-009')
    assert len(ev) == 1, result['diagnostics']
    assert ev[0].evidence['cmd_type'] == 'RecordInfo'
    assert ev[0].evidence['completed'] == 2 and ev[0].evidence['total'] == 2
    _healthy(result)


# ============================================================
# §9.11 订阅与通知（2016 附录 J.18–J.22）
# ============================================================
def test_spec_9_8_alarm_notify_ok():
    # 2016 附录 J.8：报警流 8 条消息，用 4 个不同 Call-ID，每对 MESSAGE/200 OK
    # 各自成对（通知→响应→转发通知→响应）。无 INVITE，不应产生会话，
    # 但 4 个 Alarm 事务都应被 SIP-009 计为正常完成。
    specs = []
    specs += _msg_flow('Alarm', '1', DEV, SRV, DEV_IP, SRV_IP,
                       'alarm-1', 1, 'z9hG4bK-a1', 1, 100.0,
                       extra_body='<AlarmMethod>1</AlarmMethod>')
    specs += _msg_flow('Alarm', '1', SRV, DEV, SRV_IP, DEV_IP,
                       'alarm-2', 1, 'z9hG4bK-a2', 3, 100.1,
                       extra_body='<Result>OK</Result>')
    specs += _msg_flow('Alarm', '2', DEV, SRV, DEV_IP, SRV_IP,
                       'alarm-3', 1, 'z9hG4bK-a3', 5, 100.2,
                       extra_body='<AlarmMethod>1</AlarmMethod>')
    specs += _msg_flow('Alarm', '2', SRV, DEV, SRV_IP, DEV_IP,
                       'alarm-4', 1, 'z9hG4bK-a4', 7, 100.3,
                       extra_body='<Result>OK</Result>')
    result = _run(specs, 1000.0)
    assert not result['sessions'], result['session_dicts']
    assert _rules(result['diagnostics'], 'SIP-001') == []
    assert _rules(result['diagnostics'], 'SIP-004') == []
    assert _rules(result['diagnostics'], 'SIP-005') == []
    ev = _rules(result['diagnostics'], 'SIP-009')
    assert len(ev) == 1, result['diagnostics']
    assert ev[0].evidence['completed'] == 4 and ev[0].evidence['total'] == 4
    assert ev[0].evidence['cmd_type'] == 'Alarm'


def test_spec_9_11_subscribe_notify_ok():
    sub = _req('SUBSCRIBE', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, '',
               'sub-1', 1, 'z9hG4bK-s1', SRV_IP, 5060, DEV_IP, 5060,
               extra=[('Event', 'presence'), ('Expires', '600'),
                      ('Content-Type', 'Application/MANSCDP+xml')],
               body=_manscdp('Catalog', '1'), packet=1, ts=100.0)
    specs = [sub, _resp(200, 'OK', sub, 2, 100.05)]
    for i, cseq in enumerate((1, 2)):
        ntf = _req('NOTIFY', 'sip:%s@%s' % (SRV, SRV_IP), DEV, 't-n1', SRV, 't-s1',
                   'sub-1', cseq, 'z9hG4bK-n%d' % (i + 1), DEV_IP, 5060,
                   SRV_IP, 5060,
                   extra=[('Event', 'presence'),
                          ('Subscription-State', 'active;expires=90;retry-after=0'),
                          ('Content-Type', 'Application/MANSCDP+xml')],
                   body=_manscdp('Catalog', '1'),
                   packet=3 + 2 * i, ts=110.0 + i * 10)
        specs += [ntf, _resp(200, 'OK', ntf, 4 + 2 * i, 110.05 + i * 10)]
    result = _run(specs, 1000.0)
    ev = _rules(result['diagnostics'], 'SIP-009')
    by_method = {e.evidence['method']: e for e in ev}
    assert by_method['SUBSCRIBE'].evidence['completed'] == 1
    assert by_method['NOTIFY'].evidence['completed'] == 2
    _healthy(result)


# ============================================================
# §9.8 历史回放（J.14，含会话内 INFO）/ §9.9 文件下载（J.16）
# ============================================================
def test_spec_9_8_playback_info_ok():
    # 回放：INVITE（s=Playback，u=通道:类型，t=时间段）→ 200 OK → ACK →
    # 会话内 INFO（PLAY，CSeq 6）→ 200 OK → 发送者 MESSAGE（回放结束通知，CSeq 7）
    # → 200 OK → 主叫 BYE → 200 OK。被叫发的 MESSAGE 不得另拆一个 Dialog。
    inv = _req('INVITE', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, '',
               'call-pb', 1, 'z9hG4bK-i1', SRV_IP, 5060, DEV_IP, 5060,
               extra=[('Contact', '<sip:%s@%s:5060>' % (SRV, SRV_IP)),
                      ('Subject', SUBJ_HIST),
                      ('Content-Type', 'application/sdp')],
               body=_sdp(SRV, SRV_IP, SRV_IP, s_name='Playback',
                         u='%s:3' % DEV, t='1288625085 1288625871',
                         y=SSRC_HIST),
               packet=1, ts=100.0)
    info = _req('INFO', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, 't-d1',
                'call-pb', 6, 'z9hG4bK-f1', SRV_IP, 5060, DEV_IP, 5060,
                extra=[('Content-Type', 'Application/MANSRTSP')],
                body=b'PLAY MANSRTSP/1.0\r\nCSeq: 5\r\nScale: 1.0\r\nRange: npt=196-\r\n\r\n',
                packet=4, ts=102.0)
    msg = _req('MESSAGE', 'sip:%s@%s' % (SRV, SRV_IP), DEV, 't-d1', SRV, 't-s1',
               'call-pb', 7, 'z9hG4bK-m1', DEV_IP, 5060, SRV_IP, 5060,
               extra=_ct_manscdp(),
               body=_manscdp('MediaStatus', '5'),
               packet=6, ts=103.0)
    bye = _req('BYE', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, 't-d1',
               'call-pb', 2, 'z9hG4bK-b1', SRV_IP, 5060, DEV_IP, 5060,
               packet=8, ts=104.0)
    specs = [inv, _resp(200, 'OK', inv, 2, 100.1, to_tag='t-d1',
                        extra=[('Content-Type', 'application/sdp')],
                        body=_sdp(DEV, DEV_IP, DEV_IP, s_name='Playback',
                                  u='%s:3' % DEV, t='1288625085 1288625871',
                                  y=SSRC_HIST, sendonly=True)),
             _req('ACK', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, 't-d1',
                  'call-pb', 1, 'z9hG4bK-i1', SRV_IP, 5060, DEV_IP, 5060,
                  packet=3, ts=100.2),
             info, _resp(200, 'OK', info, 5, 102.05),
             msg, _resp(200, 'OK', msg, 7, 103.05),
             bye, _resp(200, 'OK', bye, 9, 104.05)]
    result = _run(specs, 1000.0)
    assert len(result['dialogs']) == 1, result['dialogs']
    s = result['session_dicts'][0]
    assert s['signal_status'] == 'success' and s['end_reason'] == 'normal', s
    assert not _rules(result['diagnostics'], 'SDP-003'), result['diagnostics']
    _healthy(result)


def test_spec_9_9_download_ok():
    # J.16：INVITE（s=Download，a=downloadspeed）→ 200 OK（a=filesize）→ ACK → BYE → 200 OK。
    inv = _req('INVITE', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, '',
               'call-dl', 1, 'z9hG4bK-i1', SRV_IP, 5060, DEV_IP, 5060,
               extra=[('Contact', '<sip:%s@%s:5060>' % (SRV, SRV_IP)),
                      ('Subject', SUBJ_HIST),
                      ('Content-Type', 'application/sdp')],
               body=_sdp(SRV, SRV_IP, SRV_IP, s_name='Download',
                         u='%s:3' % DEV, t='1288625085 1288625871',
                         y=SSRC_HIST, extra_a=('a=downloadspeed:4',)),
               packet=1, ts=100.0)
    bye = _req('BYE', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, 't-d1',
               'call-dl', 2, 'z9hG4bK-b1', SRV_IP, 5060, DEV_IP, 5060,
               packet=4, ts=102.0)
    specs = [inv, _resp(200, 'OK', inv, 2, 100.1, to_tag='t-d1',
                        extra=[('Content-Type', 'application/sdp')],
                        body=_sdp(DEV, DEV_IP, DEV_IP, s_name='Download',
                                  u='%s:3' % DEV, t='1288625085 1288625871',
                                  y=SSRC_HIST, sendonly=True,
                                  extra_a=('a=filesize:10485760',))),
             _req('ACK', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, 't-d1',
                  'call-dl', 1, 'z9hG4bK-i1', SRV_IP, 5060, DEV_IP, 5060,
                  packet=3, ts=100.2),
             bye, _resp(200, 'OK', bye, 5, 102.05)]
    result = _run(specs, 1000.0)
    assert result['session_dicts'][0]['end_reason'] == 'normal'
    assert not _rules(result['diagnostics'], 'SDP-003'), result['diagnostics']
    _healthy(result)


# ============================================================
# 异常 / 边界（标准明确写了的情形）
# ============================================================
def test_spec_9_2_invite_no_response():
    inv = _req('INVITE', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, '',
               'call-1', 1, 'z9hG4bK-i1', SRV_IP, 5060, DEV_IP, 5060,
               extra=[('Subject', SUBJ_LIVE),
                      ('Content-Type', 'application/sdp')],
               body=_sdp(SRV, SRV_IP, SRV_IP, y=SSRC_LIVE),
               packet=1, ts=1.0)
    result = _run([inv], 100.0)
    ev = _rules(result['diagnostics'], 'SIP-001')
    assert len(ev) == 1 and ev[0].severity == 'critical', result['diagnostics']
    # SIP-001（incomplete）是 suspected，按结论规则“只有 critical +
    # confirmed 才判 blocked”，应为 attention 而非 blocked。
    assert result['verdict']['status'] == 'attention'


def test_spec_9_2_invite_486_rejected():
    inv = _req('INVITE', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, '',
               'call-1', 1, 'z9hG4bK-i1', SRV_IP, 5060, DEV_IP, 5060,
               extra=[('Subject', SUBJ_LIVE),
                      ('Content-Type', 'application/sdp')],
               body=_sdp(SRV, SRV_IP, SRV_IP, y=SSRC_LIVE),
               packet=1, ts=1.0)
    result = _run([inv, _resp(486, 'Busy Here', inv, 2, 1.1, to_tag='t-d1')],
                  1000.0)
    ev = _rules(result['diagnostics'], 'SIP-003')
    assert len(ev) == 1 and ev[0].evidence_level == 'confirmed'
    assert result['session_dicts'][0]['end_reason'] == 'rejected'
    assert result['verdict']['status'] in ('attention', 'blocked')


def test_spec_9_2_invite_488_sdp_rejected():
    # SDP 附录末尾：收到无法满足的 SDP 时回 488。
    inv = _req('INVITE', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, '',
               'call-1', 1, 'z9hG4bK-i1', SRV_IP, 5060, DEV_IP, 5060,
               extra=[('Subject', SUBJ_LIVE),
                      ('Content-Type', 'application/sdp')],
               body=_sdp(SRV, SRV_IP, SRV_IP, y=SSRC_LIVE),
               packet=1, ts=1.0)
    result = _run([inv, _resp(488, 'Not Acceptable Here', inv, 2, 1.1,
                              to_tag='t-d1')], 1000.0)
    assert len(_rules(result['diagnostics'], 'SIP-003')) == 1
    assert result['session_dicts'][0]['end_reason'] == 'rejected'


def test_spec_9_2_bye_481_call_does_not_exist():
    # BYE 回 481：会话结束事务失败，应报 SIP-008（confirmed），不是 SIP-007。
    inv = _req('INVITE', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, '',
               'call-1', 1, 'z9hG4bK-i1', SRV_IP, 5060, DEV_IP, 5060,
               extra=[('Subject', SUBJ_LIVE),
                      ('Content-Type', 'application/sdp')],
               body=_sdp(SRV, SRV_IP, SRV_IP, y=SSRC_LIVE), packet=1, ts=1.0)
    bye = _req('BYE', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, 't-d1',
               'call-1', 2, 'z9hG4bK-b1', SRV_IP, 5060, DEV_IP, 5060,
               packet=4, ts=4.0)
    specs = [inv, _resp(200, 'OK', inv, 2, 1.1, to_tag='t-d1',
                        extra=[('Content-Type', 'application/sdp')],
                        body=_sdp(DEV, DEV_IP, DEV_IP, y=SSRC_LIVE, sendonly=True)),
             _req('ACK', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-s1', DEV, 't-d1',
                  'call-1', 1, 'z9hG4bK-i1', SRV_IP, 5060, DEV_IP, 5060,
                  packet=3, ts=1.2),
             bye, _resp(481, 'Call/Transaction Does Not Exist', bye, 5, 4.1)]
    result = _run(specs, 1000.0)
    ev = _rules(result['diagnostics'], 'SIP-008')
    assert len(ev) == 1 and ev[0].evidence_level == 'confirmed', result['diagnostics']
    assert ev[0].evidence['bye_response_code'] == 481
    assert not _rules(result['diagnostics'], 'SIP-007'), result['diagnostics']
    assert result['session_dicts'][0]['end_reason'] == 'abnormal'


def test_spec_rfc3261_orphan_response_kept_as_info():
    # 孤响应（round-6 未决项 2：保留，但只是 info/insufficient，不进结论层）。
    resp = _dict_msg(is_request=False, status=200, call='orphan-1', cseq=1,
                     branch='z9hG4bK-o1', packet=1, ts=1.0)
    diags = diagnose({'messages': [resp], 'capture_end': 1000.0})
    ev = _rules(diags, 'SIP-005')
    assert len(ev) == 1 and ev[0].severity == 'info'
    assert ev[0].evidence_level == 'insufficient'
    verdict = build_verdict(diags, [], [], {'count': 1}, [])
    assert 'SIP-005' not in verdict['lead_rule_ids']


def test_spec_9_6_keepalive_no_response_is_sip010_not_offline():
    # 单条 Keepalive 32 秒无响应：应报 SIP-010（请求超时无响应），
    # 但不得据此声称设备离线（§9.6.1：连续 3 次超时才判离线）。
    req = _dict_msg(method='MESSAGE', call='ka-1', cseq=1,
                    branch='z9hG4bK-k1', packet=1, ts=1.0,
                    gb_command='Keepalive')
    diags = diagnose({'messages': [req], 'capture_end': 100.0})
    ev = _rules(diags, 'SIP-010')
    assert len(ev) == 1 and ev[0].severity == 'warning', diags
    assert '离线' not in ev[0].title and '离线' not in ev[0].description
    assert '下线' not in ev[0].title and '下线' not in ev[0].description


# ============================================================
# SDP-003（重定义后）：只比较同一对话内 INVITE offer y= 与 200 OK answer y=
# ============================================================
def test_spec_sdp003_offer_answer_mismatch():
    # offer y=0100000001，answer y=0100000002：同一对话内 SSRC 变了，应报。
    # 证据等级只给 suspected：标准示例自身在 SSRC 写法上就不严谨（J.4.5 的
    # 9 位与 10 位），单凭值不等不能断言为已确认的违规。
    # related_packet_ids 必须同时含 offer（INVITE）与 answer（200 OK），
    # 顺序 offer 在前、answer 在后：CI run #168 的 e2e 曾只关联了 answer。
    s = _dict_session(sdp_offer_ssrc=SSRC_LIVE, sdp_ssrc='0100000002',
                      sdp_offer_packet=1, sdp_ssrc_packet=3)
    diags = diagnose({'sessions': [s]})
    ev = _rules(diags, 'SDP-003')
    assert len(ev) == 1, diags
    assert ev[0].severity == 'warning' and ev[0].evidence_level == 'suspected'
    assert ev[0].evidence['offer_ssrc'] == SSRC_LIVE
    assert ev[0].evidence['answer_ssrc'] == '0100000002'
    assert 'subject_ssrc' not in ev[0].evidence
    assert ev[0].related_packet_ids == [1, 3], ev[0].related_packet_ids


def test_spec_sdp003_offer_answer_equal_ok():
    # offer 与 answer y= 相同（标准示例 J.4.5 的 9 位写法 100000001 与
    # 10 位 0100000001 归一化后也相等）：不报。
    s = _dict_session(sdp_offer_ssrc=SSRC_LIVE, sdp_ssrc='100000001')
    assert not _rules(diagnose({'sessions': [s]}), 'SDP-003')


def test_spec_sdp003_subject_seq_never_compared():
    # Subject 媒体流序列号与 y= 不同是正常的：只有 Subject、无 offer y= 时不报。
    s = _dict_session(subject_ssrc='00000002', sdp_ssrc=SSRC_LIVE,
                      sdp_offer_ssrc='')
    assert not _rules(diagnose({'sessions': [s]}), 'SDP-003')


def test_spec_sdp005_uses_sdp_y_only():
    # 只有 Subject（无 y=）时，协商 SSRC 无从谈起，不得拿序列号当 SSRC 去比对流。
    s = _dict_session(subject_ssrc='00000002', sdp_ssrc='',
                      sdp_offer_ssrc='')
    stream = {'id': 5, 'session_id': 1, 'ssrc': 100000001,
              'source_port': 6000, 'destination_port': 6000,
              'start_time': 1.0, 'end_time': 9.0}
    assert not _rules(diagnose({'sessions': [s], 'streams': [stream]}), 'SDP-005')
    # 有 y= 且流 SSRC 与 y= 一致时不报；不一致时报，且 declared_from 必须是 SDP y=。
    s2 = _dict_session(sdp_ssrc=SSRC_LIVE, sdp_offer_ssrc=SSRC_LIVE)
    assert not _rules(diagnose({'sessions': [s2], 'streams': [stream]}), 'SDP-005')
    stream2 = dict(stream, ssrc=999999999)
    ev = _rules(diagnose({'sessions': [s2], 'streams': [stream2]}), 'SDP-005')
    assert len(ev) == 1 and ev[0].evidence['declared_from'] == 'SDP y=', ev


def test_spec_positives_only_stays_healthy():
    # 只有正面记录（无问题、无其他诊断）时，结论仍是 healthy，
    # 不是“仅有观察项，暂不能判定根因”。
    specs = []
    for i in range(3):
        specs += _msg_flow('Keepalive', str(i + 1), DEV, SRV, DEV_IP, SRV_IP,
                           'ka-1', i + 1, 'z9hG4bK-k%d' % (i + 1),
                           2 * i + 1, 100.0 + i * 60,
                           extra_body='<Status>OK</Status>')
    result = _run(specs, 1000.0)
    assert _rules(result['diagnostics'], 'SIP-009'), result['diagnostics']
    assert result['verdict']['status'] == 'healthy', result['verdict']
    assert result['verdict']['headline'] == '本次抓包未发现可确认的问题'
