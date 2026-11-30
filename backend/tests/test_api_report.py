# -*- coding: utf-8 -*-
"""报告导出：内容、格式与状态门槛"""
from __future__ import annotations

from app.models.entities import (
    BusinessSession, DiagnosticEvent, DiagnosticSeverity, MediaStream,
    SipMessage, TaskStatus,
)


def _seed(db, task):
    task.status = TaskStatus.COMPLETED
    task.summary = {
        'packet_count': 126, 'session_count': 1, 'signal_success': 1,
        'signal_success_rate': 100.0, 'sessions_with_media': 1,
        'total_streams': 1, 'avg_first_media_latency': 0.24,
        'avg_jitter_ms': None,
        'diagnostics': {'critical': 0, 'warning': 1, 'info': 0},
    }
    s = BusinessSession(
        task_id=task.id, device_id='34020000001310000001',
        channel_id='34020000001320000001', session_type='live',
        start_time=0.0, end_time=5.0, signal_status='success',
        media_status='received', end_reason='NORMAL', diagnostic_count=1)
    db.add(s)
    db.flush()
    db.add(MediaStream(
        task_id=task.id, session_id=s.id, ssrc=0x1234, transport='UDP',
        start_time=0.24, end_time=4.9, packet_count=120, byte_count=96000,
        avg_bitrate=61.0, codec='H.264', width=1280, height=720))
    db.add(DiagnosticEvent(
        task_id=task.id, session_id=s.id, rule_id='SDP-003',
        severity=DiagnosticSeverity.WARNING, evidence_level='confirmed',
        title='SSRC 不一致', description='Subject 与 SDP 中的 SSRC 不同。',
        evidence={'subject': '00001234', 'sdp': '00005678'}))
    db.commit()
    return s


def test_markdown_report(client, db, make_task):
    task = make_task()
    _seed(db, task)
    r = client.get('/api/v1/tasks/%d/report' % task.id)
    assert r.status_code == 200
    assert r.headers['content-type'].startswith('text/markdown')
    assert 'attachment' in r.headers['content-disposition']
    body = r.text
    assert '# GB28181 抓包分析报告' in body
    assert 'SDP-003' in body and 'SSRC 不一致' in body
    assert '34020000001310000001' in body
    # 无法计算的指标必须留 "—"，不能写成 0
    assert 'RTP 平均抖动 | — ms' in body
    # 证据要落到报告里，而不是只给一句结论
    assert '00005678' in body


def test_markdown_report_shows_one_glance_conclusion(client, db, make_task):
    task = make_task()
    _seed(db, task)
    summary = dict(task.summary)
    summary['verdict'] = {
        'status': 'attention', 'confidence': 'suspected',
        'headline': '疑似媒体地址不一致，需复核',
        'lead_rule_ids': ['SDP-002'],
        'actions': ['核对抓包点是否覆盖媒体端口'],
        'stages': [{'label': '媒体链路', 'status': 'attention',
                    'summary': '抓包点未捕获匹配 RTP'}],
    }
    summary['root_cause'] = {
        'label': 'SDP 与实际媒体不一致', 'confidence': 'suspected',
        'chain': ['INVITE 收到 200 OK', '抓包点未见匹配 RTP'],
        'next_check': '核对抓包点端口',
    }
    task.summary = summary  # 重新赋值，SQLAlchemy 才会追踪 JSON 列变更
    db.commit()

    body = client.get('/api/v1/tasks/%d/report' % task.id).text
    assert '## 一、一眼结论' in body
    assert '疑似媒体地址不一致，需复核' in body
    assert '最可能的失败环节：**SDP 与实际媒体不一致**' in body
    assert '1. INVITE 收到 200 OK' in body
    assert '下一步：**核对抓包点端口**' in body
    assert '| 媒体链路 | 关注 | 抓包点未捕获匹配 RTP |' in body
    assert '1. 核对抓包点是否覆盖媒体端口' in body
    # 数字表仍然保留，章节编号顺延
    assert '## 二、结论摘要' in body
    assert '## 三、信令会话' in body


def test_markdown_report_lists_rtcp_peer_metrics_and_clock_offset(client, db, make_task):
    task = make_task()
    _seed(db, task)
    stream = db.query(MediaStream).filter(MediaStream.task_id == task.id).one()
    stream.extra = {'rtcp': {
        'fraction_lost_latest': 2.5, 'rtt_ms_latest': 40.0,
        'sr_clock_offset_seconds': 1.234}}
    db.commit()

    body = client.get('/api/v1/tasks/%d/report' % task.id).text

    assert '对端丢包' in body and '2.50%' in body
    assert '40.0 ms' in body
    # 时钟差必须写明不是 RTT，避免被当成时延
    assert '两端时钟差' in body and '不是 RTT' in body
    assert '1.234 s' in body


def test_json_report_matches_endpoints(client, db, make_task):
    task = make_task()
    _seed(db, task)
    r = client.get('/api/v1/tasks/%d/report?format=json' % task.id)
    assert r.status_code == 200
    body = r.json()
    assert body['task']['id'] == task.id
    assert body['summary']['packet_count'] == 126
    assert body['sessions'][0]['device_id'] == '34020000001310000001'
    assert body['streams'][0]['ssrc'] == 0x1234
    assert body['diagnostics'][0]['rule_id'] == 'SDP-003'


def test_report_requires_completed_task(client, db, make_task):
    task = make_task()          # 默认 PENDING
    r = client.get('/api/v1/tasks/%d/report' % task.id)
    assert r.status_code == 409


def test_report_rejects_unknown_format(client, db, make_task):
    task = make_task()
    _seed(db, task)
    assert client.get('/api/v1/tasks/%d/report?format=pdf'
                      % task.id).status_code == 422


def test_report_localizes_insufficient_evidence(client, db, make_task):
    task = make_task()
    session = _seed(db, task)
    db.add(DiagnosticEvent(task_id=task.id, session_id=session.id, rule_id='CAP-001',
                           severity=DiagnosticSeverity.INFO, evidence_level='insufficient',
                           title='观察窗口有限'))
    db.commit()
    response = client.get(f'/api/v1/tasks/{task.id}/report?format=md')
    assert response.status_code == 200
    assert '证据等级：证据不足' in response.text
    assert 'EvidenceLevel.' not in response.text


def _seed_two_sessions(db, task):
    """同一任务两场会话：只有一场异常。会话导出必须只含所指会话。"""
    task.status = TaskStatus.COMPLETED
    task.summary = {
        'packet_count': 126, 'session_count': 2, 'signal_success': 1,
        'signal_success_rate': 50.0, 'sessions_with_media': 1,
        'total_streams': 1, 'avg_first_media_latency': 0.24,
        'avg_jitter_ms': None,
        'diagnostics': {'critical': 1, 'warning': 0, 'info': 0},
    }
    bad = BusinessSession(
        task_id=task.id, device_id='34020000001310000001',
        channel_id='34020000001320000001', session_type='live',
        start_time=0.0, end_time=5.0, signal_status='failed',
        media_status='no_media', end_reason='ABNORMAL',
        diagnostic_count=1, critical_count=1, warning_count=0,
        call_ids=['bad-call'])
    good = BusinessSession(
        task_id=task.id, device_id='34020000001310000002',
        channel_id='34020000001320000002', session_type='live',
        start_time=6.0, end_time=9.0, signal_status='success',
        media_status='received', end_reason='NORMAL',
        diagnostic_count=0, critical_count=0, warning_count=0,
        call_ids=['good-call'])
    db.add_all([bad, good])
    db.flush()
    # 异常会话的报文里故意放一条原始鉴权头：导出绝不能带出它
    db.add(SipMessage(
        task_id=task.id, packet_id=10, timestamp=0.0, is_request=True,
        method='INVITE', call_id='bad-call', from_tag='f1', to_tag='',
        headers={'Authorization':
                 'Digest username="admin", response="SECRET123"'}))
    db.add(SipMessage(
        task_id=task.id, packet_id=11, timestamp=0.1, is_request=False,
        method='INVITE', status_code=500, call_id='bad-call',
        from_tag='f1', to_tag='t1'))
    db.add(SipMessage(
        task_id=task.id, packet_id=20, timestamp=6.0, is_request=True,
        method='INVITE', call_id='good-call', from_tag='f2', to_tag=''))
    db.add(SipMessage(
        task_id=task.id, packet_id=21, timestamp=6.1, is_request=False,
        method='INVITE', status_code=200, call_id='good-call',
        from_tag='f2', to_tag='t2'))
    db.add(DiagnosticEvent(
        task_id=task.id, session_id=bad.id, rule_id='SIG-001',
        severity=DiagnosticSeverity.CRITICAL, evidence_level='confirmed',
        title='信令失败', description='INVITE 收到 500。',
        related_packet_ids=[10, 11]))
    db.commit()
    return bad, good


def test_session_report_markdown_scoped_to_one_session(client, db, make_task):
    task = make_task()
    bad, _good = _seed_two_sessions(db, task)
    r = client.get('/api/v1/sessions/%d/report' % bad.id)
    assert r.status_code == 200
    assert r.headers['content-type'].startswith('text/markdown')
    assert 'attachment' in r.headers['content-disposition']
    body = r.text
    assert '# GB28181 会话摘要导出' in body
    assert '范围：session' in body
    # 会话身份与结论：只含异常那场
    assert '34020000001310000001' in body
    assert 'SIG-001' in body and '信令失败' in body
    assert '证据等级：已确认' in body
    assert '相关帧：#10, #11' in body
    # 原始帧号：只含异常会话的帧
    assert '| 10 |' in body and '| 11 |' in body
    assert '| 20 |' not in body and '| 21 |' not in body
    # 另一场会话的身份绝不出现
    assert '34020000001310000002' not in body
    # 抓包观察范围
    assert '抓包观察范围' in body
    # 原始报文头绝不进入导出
    assert 'SECRET123' not in body and 'Authorization' not in body


def test_session_report_json_payload(client, db, make_task):
    task = make_task()
    bad, _good = _seed_two_sessions(db, task)
    r = client.get('/api/v1/sessions/%d/report?format=json' % bad.id)
    assert r.status_code == 200
    body = r.json()
    assert body['scope'] == 'session'
    assert body['session']['id'] == bad.id
    assert body['session']['device_id'] == '34020000001310000001'
    assert body['session']['signal_status'] == 'failed'
    assert body['session']['call_ids'] == ['bad-call']
    assert body['session']['evidence_levels'] == {'confirmed': 1}
    assert [f['frame'] for f in body['frames']] == [10, 11]
    assert all('headers' not in f for f in body['frames'])
    assert 'SECRET123' not in r.text
    assert body['diagnostics'][0]['rule_id'] == 'SIG-001'
    assert body['diagnostics'][0]['evidence_level'] == 'confirmed'
    assert body['diagnostics'][0]['related_packet_ids'] == [10, 11]
    assert body['capture_scope']['filename'] is not None
    assert body['capture_scope']['packet_count'] is None


def test_session_report_requires_completed_task(client, db, make_task):
    task = make_task()          # 默认 PENDING
    s = BusinessSession(task_id=task.id, session_type='live', call_ids=[])
    db.add(s)
    db.commit()
    assert client.get('/api/v1/sessions/%d/report' % s.id).status_code == 409


def test_session_report_unknown_session(client):
    assert client.get('/api/v1/sessions/999999/report').status_code == 404


def test_session_report_rejects_unknown_format(client, db, make_task):
    task = make_task()
    bad, _good = _seed_two_sessions(db, task)
    assert client.get('/api/v1/sessions/%d/report?format=pdf'
                      % bad.id).status_code == 422


def test_markdown_report_sanitizes_dynamic_text(client, db, make_task):
    task = make_task()
    _seed(db, task)
    diag = db.query(DiagnosticEvent).filter(DiagnosticEvent.task_id == task.id).one()
    diag.title = '失败|标题`x`\n## 伪标题'
    diag.description = 'line1\n## 注入标题'
    db.commit()

    body = client.get('/api/v1/tasks/%d/report' % task.id).text
    # 换行被压成空格后，伪造的 ## 不再出现在行首；反引号被替换
    assert '\n## 伪标题' not in body
    assert '\n## 注入标题' not in body
    assert "失败|标题'x' ## 伪标题" in body  # 反引号已替换，换行已折叠
    assert '`' not in body
    assert 'line1 ## 注入标题' in body


def test_standalone_html_report_redacts_by_default(client, db, make_task):
    task = make_task()
    _seed(db, task)
    stream = db.query(MediaStream).filter_by(task_id=task.id).one()
    stream.source_ip, stream.source_port = '2001:db8::1', 50000
    stream.destination_ip, stream.destination_port = '10.12.0.18', 9000
    from app.models.entities import CaptureFile, SipMessage
    capture = db.query(CaptureFile).filter_by(task_id=task.id).one()
    capture.filename = '现场-192.168.1.10.pcapng'
    diag = db.query(DiagnosticEvent).filter_by(task_id=task.id).one()
    diag.description = ('Proxy-Authenticate: Basic realm="camera" '
                        '媒体 2001:db8::1:50000 发往 192.168.0.0/24')
    diag.evidence = {'Authorization': 'Bearer nested-secret',
                     'headers': 'Authentication-Info: nextnonce="abc"'}
    db.add(SipMessage(task_id=task.id, timestamp=0.5, is_request=True,
                      method='INVITE', call_id='call-1',
                      source_ip='10.12.0.18', destination_ip='192.168.1.10'))
    db.commit()
    response = client.get('/api/v1/tasks/%d/report?format=html' % task.id)
    assert response.status_code == 200
    assert response.headers['content-type'].startswith('text/html')
    assert 'attachment' in response.headers['content-disposition']
    body = response.text
    for raw in ('192.168.1.10', '10.12.0.18', '2001:db8::1',
                '2001:db8::1:50000', '192.168.0.0/24'):
        assert raw not in body
    for secret in ('nested-secret', 'nextnonce', 'camera'):
        assert secret not in body
    assert 'EP-A.pcapng' in body
    assert 'EP-A' in body or 'EP-B' in body
    assert '34020000001310000001' not in body
    assert '报告' in body and '<svg' in body
    assert 'src="http' not in body and 'href="http' not in body

    # 同一份样本：两种关断组合下认证值仍不出现，地址按开关保留。
    for query in ('redact_ip=false&redact_device=false',
                  'redact_ip=false&redact_device=true',
                  'redact_ip=true&redact_device=false'):
        combo = client.get('/api/v1/tasks/%d/report?format=html&%s'
                           % (task.id, query)).text
        for secret in ('nested-secret', 'nextnonce', 'camera'):
            assert secret not in combo
        if 'redact_ip=false' in query:
            assert '192.168.1.10' in combo
            assert '2001:db8::1' in combo
        else:
            assert '192.168.1.10' not in combo
            assert '2001:db8::1' not in combo

    open_body = client.get('/api/v1/tasks/%d/report?format=html&redact_ip=false&redact_device=false' % task.id).text
    assert '192.168.1.10' in open_body
    assert '34020000001310000001' in open_body
    assert '本次关闭了部分脱敏' in open_body
