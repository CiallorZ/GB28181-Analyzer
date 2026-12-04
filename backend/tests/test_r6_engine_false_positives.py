#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R6：分析引擎误判修复的回归测试。

根因（SIP-004“重复 SIP 请求”）：旧逻辑只看同一 Call-ID 内 Via 分支
不同（或同一会话内 Call-ID 不同），就把请求判为“被重新发起”。
但 REGISTER 摘要鉴权、REGISTER 刷新、Keepalive、云台控制、目录分片
推送、re-INVITE 等正常流程都会沿用同一 Call-ID、换新 Via 分支、
递增 CSeq 重新发请求——全部被误报成 warning，结论被顶成 attention。

修复：只有同一 CSeq 出现多份、且分支或 Call-ID 不同，才算同一事务
被重新发起；CSeq 递增的先后请求是正常事务序列，不报。
"""
from __future__ import annotations

from app.services.diagnosis import build_verdict, diagnose

DEV, PLAT = '10.1.0.10', '10.1.0.20'


def _msg(method='MESSAGE', is_request=True, status=None, call='call-1',
         cseq=1, branch='z9hG4bK-b1', src=DEV, dst=PLAT, sport=5060,
         dport=5060, packet=1, ts=1.0):
    return {'packet_number': packet, 'timestamp': ts,
            'is_request': is_request, 'method': method if is_request else '',
            'status_code': status, 'call_id': call, 'cseq_number': cseq,
            'cseq_method': method, 'via_branch': branch,
            'source_ip': src, 'destination_ip': dst,
            'source_port': sport, 'destination_port': dport,
            'parse_errors': [], 'sdp_errors': []}


def _resp(status, req, packet, ts):
    return _msg(method=req['cseq_method'], is_request=False, status=status,
                call=req['call_id'], cseq=req['cseq_number'],
                branch=req['via_branch'], src=req['destination_ip'],
                dst=req['source_ip'], sport=req['destination_port'],
                dport=req['source_port'], packet=packet, ts=ts)


def _answered(req, packet, ts):
    return [req, _resp(200, req, packet, ts)]


def _diagnostics(messages, **data):
    return diagnose({'messages': messages, 'capture_end': 1000.0, **data})


def _no_sip004(messages, **data):
    events = _diagnostics(messages, **data)
    assert not [e for e in events if e.rule_id == 'SIP-004'], events
    return events


def _healthy(messages, **data):
    events = _no_sip004(messages, **data)
    verdict = build_verdict(events, data.get('sessions') or [], [],
                            {'count': len(messages)}, [])
    assert verdict['status'] == 'healthy', verdict
    return events


# ---------------------------------------------------------------
# 正常流程：不得报 SIP-004，结论须为 healthy
# ---------------------------------------------------------------
def test_register_digest_auth_is_not_a_duplicate():
    # REGISTER -> 401 -> 带鉴权重发 REGISTER -> 200 OK：标准鉴权流程。
    r1 = _msg('REGISTER', call='reg-1', cseq=1, branch='z9hG4bK-r1',
              packet=1, ts=1.0)
    r2 = _msg('REGISTER', call='reg-1', cseq=2, branch='z9hG4bK-r2',
              packet=3, ts=1.2)
    messages = [r1, _resp(401, r1, 2, 1.05), r2, _resp(200, r2, 4, 1.25)]
    assert _diagnostics(messages) == []
    _healthy(messages)


def test_register_refresh_reusing_call_id_is_not_a_duplicate():
    messages = []
    for i, cseq in enumerate((1, 2, 3)):
        req = _msg('REGISTER', call='reg-1', cseq=cseq,
                   branch='z9hG4bK-r%d' % cseq,
                   packet=2 * i + 1, ts=10.0 + i * 60)
        messages += _answered(req, 2 * i + 2, 10.0 + i * 60 + 0.05)
    _healthy(messages)


def test_ptz_control_reusing_call_id_is_not_a_duplicate():
    messages = []
    for i, cseq in enumerate((1, 2)):
        req = _msg('MESSAGE', call='ptz-1', cseq=cseq,
                   branch='z9hG4bK-p%d' % cseq, src=PLAT, dst=DEV,
                   packet=2 * i + 1, ts=20.0 + i)
        messages += _answered(req, 2 * i + 2, 20.0 + i + 0.05)
    _healthy(messages)


def test_keepalive_reusing_call_id_is_not_a_duplicate():
    messages = []
    for i, cseq in enumerate((1, 2, 3)):
        req = _msg('MESSAGE', call='ka-1', cseq=cseq,
                   branch='z9hG4bK-k%d' % cseq,
                   packet=2 * i + 1, ts=30.0 + i * 60)
        messages += _answered(req, 2 * i + 2, 30.0 + i * 60 + 0.05)
    _healthy(messages)


def test_catalog_split_push_is_not_a_duplicate():
    messages = []
    for i, cseq in enumerate((1, 2)):
        req = _msg('MESSAGE', call='cat-1', cseq=cseq,
                   branch='z9hG4bK-c%d' % cseq,
                   packet=2 * i + 1, ts=40.0 + i)
        messages += _answered(req, 2 * i + 2, 40.0 + i + 0.05)
    _healthy(messages)


def test_record_query_and_answer_produce_only_positive_record():
    # R7：正常完成的 MESSAGE 流会产生一条 SIP-009 正面记录（INFO），
    # 但不得有任何 warning/critical 的误报诊断。
    query = _msg('MESSAGE', call='q-1', cseq=1, branch='z9hG4bK-q1',
                 src=PLAT, dst=DEV, packet=1, ts=5.0)
    answer = _msg('MESSAGE', call='a-1', cseq=1, branch='z9hG4bK-a1',
                  packet=3, ts=5.5)
    messages = [query, _resp(200, query, 2, 5.05),
                answer, _resp(200, answer, 4, 5.55)]
    events = _diagnostics(messages)
    assert [e for e in events if e.severity in ('warning', 'critical')] == [], events
    positives = [e for e in events if e.rule_id == 'SIP-009']
    assert len(positives) == 1, events
    assert positives[0].evidence['completed'] == 2
    assert positives[0].evidence['total'] == 2


def test_reinvite_with_incremented_cseq_is_not_a_duplicate():
    session = [{'id': 1, 'device_id': '34020000001320000001',
                'signal_status': 'success', 'media_status': 'received',
                'call_ids': ['inv-1'], 'start_time': 1.0, 'end_time': 100.0,
                'end_reason': 'capture_ended'}]
    inv1 = _msg('INVITE', call='inv-1', cseq=1, branch='z9hG4bK-i1',
                src=PLAT, dst=DEV, packet=1, ts=1.0)
    inv2 = _msg('INVITE', call='inv-1', cseq=2, branch='z9hG4bK-i2',
                src=PLAT, dst=DEV, packet=3, ts=50.0)
    messages = [inv1, _resp(200, inv1, 2, 1.1),
                inv2, _resp(200, inv2, 4, 50.1)]
    _healthy(messages, sessions=session)


# ---------------------------------------------------------------
# 真阳性对照：修完仍须报警，不放宽异常检出
# ---------------------------------------------------------------
def test_same_cseq_different_branch_still_a_duplicate():
    first = _msg('MESSAGE', call='dup-1', cseq=5, branch='z9hG4bK-d1',
                 packet=1, ts=60.0)
    second = _msg('MESSAGE', call='dup-1', cseq=5, branch='z9hG4bK-d2',
                  packet=2, ts=60.5)
    # 两条无响应的 MESSAGE 还会各报一条 SIP-010（R7 新规则），这里只
    # 断言 SIP-004 的重复检出不受影响。
    events = [e for e in _diagnostics([first, second])
              if e.rule_id == 'SIP-004']
    assert len(events) == 1
    event = events[0]
    assert event.rule_id == 'SIP-004'
    assert event.severity == 'warning'
    assert event.evidence_level == 'suspected'
    assert event.evidence['kind'] == 'duplicate'
    assert event.evidence['observations'] == 2
    assert event.evidence['cseq_numbers'] == [5]


def test_duplicate_hidden_among_sequential_requests_still_found():
    # CSeq 1、2 是正常序列；CSeq 2 被换分支重发一份，必须只报那两份。
    r1 = _msg('MESSAGE', call='mix-1', cseq=1, branch='z9hG4bK-m1',
              packet=1, ts=70.0)
    r2 = _msg('MESSAGE', call='mix-1', cseq=2, branch='z9hG4bK-m2',
              packet=2, ts=70.5)
    r2_dup = _msg('MESSAGE', call='mix-1', cseq=2, branch='z9hG4bK-m3',
                  packet=3, ts=71.0)
    # 三条无响应的 MESSAGE 还会各报一条 SIP-010（R7 新规则），这里只
    # 断言 SIP-004 的重复检出不受影响。
    events = [e for e in _diagnostics([r1, r2, r2_dup])
              if e.rule_id == 'SIP-004']
    assert len(events) == 1
    event = events[0]
    assert event.rule_id == 'SIP-004'
    assert event.evidence['observations'] == 2
    assert event.evidence['cseq_numbers'] == [2]
    assert event.related_packet_ids == [2, 3]


def test_unanswered_register_still_reported():
    req = _msg('REGISTER', call='reg-x', cseq=1, branch='z9hG4bK-rx',
               packet=1, ts=1.0)
    events = diagnose({'messages': [req], 'capture_end': 40.0})
    assert [e.rule_id for e in events] == ['SIP-002']
    assert events[0].severity == 'warning'
    assert events[0].evidence_level == 'suspected'
