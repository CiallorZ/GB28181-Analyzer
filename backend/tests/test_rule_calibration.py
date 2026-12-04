#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则校准测试：三条被误判的规则必须给出不误导人的结论。

覆盖：
- SIP-004：正常重传不是协议故障；事务标识不同的重复请求才值得怀疑。
- SIP-006：解析器局限不能当"已确认的协议违规"，同一错误不重复报。
- SDP-002：弱关联流也要比较协商值与实际端点（关联不上往往正是差异造成的）。
"""
from __future__ import annotations

from app.services.diagnosis import Diagnostic, build_verdict, diagnose
from app.services.root_cause import build_root_cause


def message(**fields):
    base = {'packet_number': 11, 'timestamp': 3., 'is_request': True,
            'method': 'INVITE', 'source_ip': '10.1.0.1', 'destination_ip': '10.1.0.2',
            'source_port': 5060, 'destination_port': 5060,
            'via_branch': 'z9hG4bK-test', 'call_id': 'demo', 'cseq_number': 1}
    base.update(fields)
    return base


def matches(rule, **data):
    return [event for event in diagnose(data) if event.rule_id == rule]


# ---------------------------------------------------------------
# SIP-004：重传 vs 重复请求
# ---------------------------------------------------------------
def test_same_branch_copies_are_retransmission_not_a_fault():
    # 同一事务键（Call-ID/CSeq/方法/Via 分支都相同）的多份副本 = 重传
    copies = [message(packet_number=20 + i, timestamp=3.0 + i * 0.5)
              for i in range(4)]
    events = matches('SIP-004', messages=copies)
    assert events, '重传仍应作为观察项出现在明细里'
    for event in events:
        assert event.severity != 'warning', '正常重传不能报成警告'
        assert event.evidence_level != 'confirmed'
        assert '重传' in event.title
        assert '重传' in event.description
        assert event.evidence['kind'] == 'retransmission'
        assert event.evidence['observation_only'] is True


def test_retransmission_never_heads_the_one_glance_conclusion():
    copies = [message(packet_number=20 + i, timestamp=3.0 + i * 0.5)
              for i in range(4)]
    events = diagnose({'messages': copies})
    verdict = build_verdict(events, [], [], {'count': 10}, [])
    # 该测试的本意是“重传不主导一眼结论”（lead_rule_ids 与 headline
    # 不变）；观察项本身不是问题，故不应把结论顶成 observation，
    # 只有正面记录/重传观察项的健康抓包应判 healthy。
    assert verdict['status'] == 'healthy'
    assert 'SIP-004' not in verdict['lead_rule_ids']
    assert '重传' not in verdict['headline']


def test_different_via_branch_for_same_channel_is_a_duplicate():
    copies = [message(packet_number=20 + i, timestamp=3.0 + i * 0.5)
              for i in range(3)]
    copies.append(message(packet_number=30, timestamp=5.0,
                          via_branch='z9hG4bK-other'))
    events = matches('SIP-004', messages=copies)
    duplicates = [e for e in events if e.evidence.get('kind') == 'duplicate']
    assert len(duplicates) == 1
    duplicate = duplicates[0]
    assert duplicate.severity == 'warning'
    assert duplicate.evidence_level == 'suspected'
    assert '重复' in duplicate.title
    assert '重发' in duplicate.description or '重新发起' in duplicate.description
    assert duplicate.evidence['observations'] == 4
    assert duplicate.evidence['via_branches'] == ['z9hG4bK-other', 'z9hG4bK-test']


def test_different_call_id_for_same_session_is_a_duplicate():
    sessions = [{'id': 1, 'call_ids': ['demo', 'other'],
                 'signal_status': 'success', 'media_status': 'received'}]
    messages = [message(call_id='demo', packet_number=40),
                message(call_id='other', packet_number=41)]
    events = matches('SIP-004', sessions=sessions, messages=messages)
    duplicates = [e for e in events if e.evidence.get('kind') == 'duplicate']
    assert len(duplicates) == 1
    assert duplicates[0].severity == 'warning'
    assert duplicates[0].evidence_level == 'suspected'
    assert duplicates[0].session_id == 1


def test_different_call_id_for_different_sessions_is_not_a_duplicate():
    sessions = [{'id': 1, 'call_ids': ['demo'], 'signal_status': 'success',
                 'media_status': 'received'},
                {'id': 2, 'call_ids': ['other'], 'signal_status': 'success',
                 'media_status': 'received'}]
    messages = [message(call_id='demo', packet_number=40),
                message(call_id='other', packet_number=41)]
    assert not [e for e in matches('SIP-004', sessions=sessions, messages=messages)
                if e.evidence.get('kind') == 'duplicate']


# ---------------------------------------------------------------
# SIP-006：解析器局限 != 协议违规
# ---------------------------------------------------------------
def test_parser_limitation_is_info_and_insufficient():
    events = matches('SIP-006', messages=[
        message(packet_number=51, parse_errors=['起始行无法识别：garbage'])])
    assert len(events) == 1
    event = events[0]
    assert event.severity == 'info'
    assert event.evidence_level == 'insufficient'
    assert event.evidence_level != 'confirmed'
    assert event.evidence['parse_limitation'] is True
    assert '解析器' in event.description
    assert '截断' in event.description or '格式差异' in event.description


def test_parser_limitation_is_never_a_confirmed_root_cause():
    sessions = [{'id': 1, 'device_id': 'dev', 'signal_status': 'failed',
                 'final_code': 404, 'media_status': 'no_media'}]
    limitation = Diagnostic(
        rule_id='SIP-006', severity='info', evidence_level='insufficient',
        title='SIP 报文未被解析器完整识别',
        description='解析器未能识别…，可能为抓包截断或格式差异',
        evidence={'parse_limitation': True, 'count': 12}, session_id=1)
    result = build_root_cause([limitation], sessions, [], {'count': 10}, [])
    assert result['failure_stage'] != 'signaling'
    assert result['confidence'] != 'confirmed'
    assert 'SIP-006' not in result['evidence_rule_ids']

    # 即便有人把它标成 critical/confirmed，解析器局限也不能当信令根因。
    forced = Diagnostic(
        rule_id='SIP-006', severity='critical', evidence_level='confirmed',
        title='SIP 报文解析异常', description='',
        evidence={'parse_limitation': True}, session_id=1)
    forced_result = build_root_cause([forced], sessions, [], {'count': 10}, [])
    assert forced_result['failure_stage'] != 'signaling'
    assert forced_result['confidence'] != 'confirmed'


def test_same_parse_error_is_reported_once_with_a_count():
    messages = [message(packet_number=60 + i,
                        parse_errors=['缺少或无法解析 CSeq'])
                for i in range(6)]
    events = matches('SIP-006', messages=messages)
    assert len(events) == 1
    event = events[0]
    assert event.evidence['count'] == 6
    assert event.related_packet_ids == [60, 61, 62, 63, 64]
    assert event.evidence_level == 'insufficient'


def test_distinct_parse_error_signatures_are_separated():
    messages = [message(packet_number=70, parse_errors=['缺少或无法解析 CSeq']),
                message(packet_number=71, parse_errors=['起始行无法识别：x'])]
    events = matches('SIP-006', messages=messages)
    assert len(events) == 2
    assert all(e.evidence['count'] == 1 for e in events)


def test_structural_parse_error_stays_suspected_not_confirmed():
    events = matches('SIP-006', messages=[
        message(packet_number=80, parse_errors=['状态行格式异常：SIP/2.0 x'])])
    assert len(events) == 1
    event = events[0]
    assert event.severity == 'warning'
    assert event.evidence_level == 'suspected'
    assert event.evidence_level != 'confirmed'
    assert 'parse_limitation' not in event.evidence


# ---------------------------------------------------------------
# SDP-002：弱关联流也要比较协商值与实际端点
# ---------------------------------------------------------------
def test_weak_link_endpoint_mismatch_is_reported():
    session = {'id': 1, 'call_ids': ['demo'], 'negotiated_ip': '192.168.1.20',
               'negotiated_port': 9000, 'negotiated_transport': 'UDP'}
    stream = {'id': 5, 'session_id': 1, 'link_mode': 'weak', 'transport': 'UDP',
              'source_ip': '192.168.1.30', 'destination_ip': '192.168.1.40',
              'source_port': 8600, 'destination_port': 9001}
    events = matches('SDP-002', sessions=[session], streams=[stream])
    assert len(events) == 1
    event = events[0]
    assert event.severity == 'warning'
    assert event.evidence_level == 'suspected'
    assert event.evidence_level != 'confirmed'
    assert '弱关联' in event.description
    assert 'link_mode=weak' in event.description
    assert event.evidence['link_mode'] == 'weak'
    assert event.evidence['negotiated_address'] == '192.168.1.20'
    assert event.evidence['addresses'] == ['192.168.1.30', '192.168.1.40']


def test_exact_link_behaviour_is_unchanged():
    session = {'id': 1, 'call_ids': ['demo'], 'negotiated_ip': '192.168.1.20',
               'negotiated_port': 9000, 'negotiated_transport': 'UDP'}
    stream = {'id': 5, 'session_id': 1, 'link_mode': 'exact', 'transport': 'UDP',
              'source_ip': '192.168.1.30', 'destination_ip': '192.168.1.40',
              'source_port': 8600, 'destination_port': 9001}
    events = matches('SDP-002', sessions=[session], streams=[stream])
    assert len(events) == 1
    event = events[0]
    assert event.severity == 'warning'
    assert event.evidence_level == 'suspected'
    assert event.title == '已关联媒体流的端点或传输方式与协商值不同'
    assert 'SSRC 已精确关联' in event.description


def test_unspecified_or_missing_negotiated_address_is_not_reported():
    session = {'id': 1, 'call_ids': ['demo'], 'negotiated_ip': '0.0.0.0',
               'negotiated_port': 9000, 'negotiated_transport': 'UDP'}
    stream = {'id': 5, 'session_id': 1, 'link_mode': 'weak', 'transport': 'UDP',
              'source_ip': '192.168.1.30', 'destination_ip': '192.168.1.40',
              'source_port': 8600, 'destination_port': 9001}
    assert not matches('SDP-002', sessions=[session], streams=[stream])

    missing = {'id': 1, 'call_ids': ['demo'], 'negotiated_port': 9000,
               'negotiated_transport': 'UDP'}
    assert not matches('SDP-002', sessions=[missing], streams=[stream])

    no_endpoints = {**stream, 'source_ip': None, 'destination_ip': None}
    assert not matches('SDP-002', sessions=[session], streams=[no_endpoints])


def test_matching_weak_link_is_not_reported():
    session = {'id': 1, 'call_ids': ['demo'], 'negotiated_ip': '192.168.1.20',
               'negotiated_port': 9000, 'negotiated_transport': 'UDP'}
    stream = {'id': 5, 'session_id': 1, 'link_mode': 'weak', 'transport': 'UDP',
              'source_ip': '192.168.1.20', 'destination_ip': '192.168.1.20',
              'source_port': 8600, 'destination_port': 9000}
    assert not matches('SDP-002', sessions=[session], streams=[stream])
