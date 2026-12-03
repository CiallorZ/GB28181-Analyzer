#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""报告载荷与导出格式的回归守卫。

A10 之后，报告服务不再借助 app.schemas 拼 JSON，也不再由接口层拼
CSV / HTML。这里的用例盯住两件事：
  1. JSON 载荷的字段和值与旧的（Pydantic 契约）实现完全一致；
  2. CSV / HTML 导出里仍然带着设备 ID 与诊断规则 ID。
"""
from __future__ import annotations

from app.models.entities import (
    BusinessSession, DiagnosticEvent, DiagnosticSeverity, MediaStream,
    TaskStatus,
)
from app.services import report

DEVICE_ID = '34020000001310000001'
CHANNEL_ID = '34020000001320000001'
RULE_ID = 'SDP-003'


def _seed(db, task):
    task.status = TaskStatus.COMPLETED
    task.summary = {
        'packet_count': 126, 'session_count': 1, 'signal_success': 1,
        'signal_success_rate': 100.0, 'sessions_with_media': 1,
        'total_streams': 1, 'avg_first_media_latency': 0.24,
        'avg_jitter_ms': None,
        'diagnostics': {'critical': 0, 'warning': 1, 'info': 0},
    }
    session = BusinessSession(
        task_id=task.id, device_id=DEVICE_ID, channel_id=CHANNEL_ID,
        session_type='live', start_time=0.0, end_time=5.0,
        signal_status='success', media_status='received', end_reason='NORMAL',
        diagnostic_count=1)
    db.add(session)
    db.flush()
    db.add(MediaStream(
        task_id=task.id, session_id=session.id, ssrc=0x1234, transport='UDP',
        start_time=0.24, end_time=4.9, packet_count=120, byte_count=96000,
        avg_bitrate=61.0, codec='H.264', width=1280, height=720))
    db.add(DiagnosticEvent(
        task_id=task.id, session_id=session.id, rule_id=RULE_ID,
        severity=DiagnosticSeverity.WARNING, evidence_level='confirmed',
        title='SSRC 不一致', description='Subject 与 SDP 中的 SSRC 不同。',
        evidence={'subject': '00001234', 'sdp': '00005678'},
        recommendations=['要求厂商在 Subject 与 SDP y= 中填同一 SSRC']))
    db.commit()
    db.refresh(session)
    return session


def test_json_payload_has_expected_top_level_keys(client, db, make_task):
    task = make_task()
    _seed(db, task)
    body = client.get('/api/v1/tasks/%d/report?format=json' % task.id).json()
    assert set(body) == {'task', 'file', 'summary', 'sessions', 'streams',
                         'diagnostics', 'capture_scope'}
    assert body['task']['id'] == task.id
    assert body['task']['status'] == TaskStatus.COMPLETED
    assert body['summary']['packet_count'] == 126
    assert body['file']['filename'] == task.files[0].filename
    assert len(body['sessions']) == len(body['streams']) == 1
    assert len(body['diagnostics']) == 1


def test_json_payload_session_matches_api_contract(client, db, make_task):
    """会话字段与 /api/v1/sessions 的契约逐字段一致。"""
    from app.schemas import task as S

    task = make_task()
    session = _seed(db, task)
    body = client.get('/api/v1/tasks/%d/report?format=json' % task.id).json()

    brief = body['sessions'][0]
    assert brief == S.SessionBrief.model_validate(session).model_dump()
    assert set(brief) == {
        'id', 'device_id', 'channel_id', 'session_type', 'start_time',
        'end_time', 'total_duration', 'signal_status', 'media_status',
        'end_reason', 'diagnostic_count', 'critical_count', 'warning_count',
        'media_stream_count',
    }
    assert brief['device_id'] == DEVICE_ID
    assert brief['channel_id'] == CHANNEL_ID
    assert brief['signal_status'] == 'success'
    assert brief['media_status'] == 'received'
    assert brief['end_reason'] == 'normal'
    assert brief['start_time'] == 0.0
    assert brief['end_time'] == 5.0


def test_json_payload_streams_and_diagnostics_match_contract(client, db,
                                                             make_task):
    from app.schemas import task as S

    task = make_task()
    _seed(db, task)
    body = client.get('/api/v1/tasks/%d/report?format=json' % task.id).json()

    stream = db.query(MediaStream).filter(
        MediaStream.task_id == task.id).one()
    diagnostic = db.query(DiagnosticEvent).filter(
        DiagnosticEvent.task_id == task.id).one()
    assert body['streams'][0] == S.StreamOut.model_validate(stream).model_dump()
    assert body['diagnostics'][0] == (
        S.DiagnosticOut.model_validate(diagnostic).model_dump())
    assert body['diagnostics'][0]['severity'] == 'warning'
    assert body['diagnostics'][0]['evidence_level'] == 'confirmed'
    assert body['diagnostics'][0]['rule_id'] == RULE_ID


def test_html_report_contains_device_and_rule(client, db, make_task):
    task = make_task()
    _seed(db, task)
    response = client.get(
        '/api/v1/tasks/%d/report?format=html&redact_device=false' % task.id)
    assert response.status_code == 200
    assert response.headers['content-type'].startswith('text/html')
    assert 'gb28181-report-%d.html' % task.id in response.headers['content-disposition']
    body = response.text
    assert DEVICE_ID in body
    assert RULE_ID in body
    assert 'SSRC 不一致' in body


def test_csv_report_contains_rule(client, db, make_task):
    task = make_task()
    _seed(db, task)
    response = client.get('/api/v1/tasks/%d/report?format=csv' % task.id)
    assert response.status_code == 200
    assert response.headers['content-type'].startswith('text/csv')
    assert 'diagnostics-%d.csv' % task.id in response.headers['content-disposition']
    text = response.content.decode('utf-8-sig')
    assert text.splitlines()[0] == '规则,严重度,诊断,建议'
    assert RULE_ID in text
    assert 'SSRC 不一致' in text
    # CSV 契约里没有设备列，设备 ID 由 JSON / HTML / Markdown 承载。
    assert DEVICE_ID not in text


def test_report_service_does_not_import_schemas():
    """服务层不得反向依赖 HTTP 契约层（分层守卫的补充断言）。"""
    import ast
    from pathlib import Path

    source = Path(report.__file__).read_text(encoding='utf-8')
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            assert 'schemas' not in node.module
