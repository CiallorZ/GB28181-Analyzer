#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R3-P1-09：会话 SIP / 时间线分页；导出保持全量。"""
from __future__ import annotations

from app.models.entities import (
    BusinessSession, DiagnosticEvent, MediaStream, SipMessage, TaskStatus,
)


def _seed_session(db, task, n_messages, call_id='c1'):
    session = BusinessSession(task_id=task.id, session_type='live',
                              call_ids=[call_id])
    db.add(session)
    db.flush()
    db.add_all([
        SipMessage(task_id=task.id, packet_id=i + 1, timestamp=float(i),
                   is_request=True, method='INVITE', call_id=call_id)
        for i in range(n_messages)])
    db.commit()
    return session


def test_session_sip_paginates(client, db, make_task):
    """session_sip 分页返回：5 条按 2 条一页正好 2/2/1，total 恒为 5。"""
    task = make_task()
    session = _seed_session(db, task, 5)

    r1 = client.get(f'/api/v1/sessions/{session.id}/sip',
                    params={'page': 1, 'page_size': 2})
    assert r1.status_code == 200
    assert [m['packet_id'] for m in r1.json()['items']] == [1, 2]
    assert r1.json()['total'] == 5
    r2 = client.get(f'/api/v1/sessions/{session.id}/sip',
                    params={'page': 2, 'page_size': 2})
    assert [m['packet_id'] for m in r2.json()['items']] == [3, 4]
    r3 = client.get(f'/api/v1/sessions/{session.id}/sip',
                    params={'page': 3, 'page_size': 2})
    assert [m['packet_id'] for m in r3.json()['items']] == [5]


def test_session_sip_page_size_capped_at_500(client, db, make_task):
    """page_size 上限 500（与前端 MESSAGE_ROW_LIMIT 封顶对齐），
    传 999 也只按 500 算。"""
    task = make_task()
    session = _seed_session(db, task, 1)

    r = client.get(f'/api/v1/sessions/{session.id}/sip',
                   params={'page_size': 999})
    assert r.status_code == 200
    assert r.json()['page_size'] == 500


def test_session_sip_default_returns_first_500_window(client, db, make_task):
    """不传参时默认取前 500 条（旧前端行为不变），total 仍报全量。"""
    task = make_task()
    session = _seed_session(db, task, 3)

    r = client.get(f'/api/v1/sessions/{session.id}/sip')
    assert r.status_code == 200
    assert r.json()['page_size'] == 500
    assert r.json()['total'] == 3
    assert len(r.json()['items']) == 3


def test_session_timeline_defaults_to_30_and_pages(client, db, make_task):
    """时间线默认 30 条；35 条 SIP + 2 个媒体事件 + 1 条诊断 = 38 条，
    第 2 页只剩 8 条——“显示全部”改为分页追加，不再一次全量。"""
    task = make_task()
    session = _seed_session(db, task, 35)
    db.add(MediaStream(task_id=task.id, session_id=session.id, ssrc=7,
                       transport='UDP', start_time=100.0, end_time=101.0,
                       packet_count=10))
    db.add(DiagnosticEvent(task_id=task.id, session_id=session.id,
                           rule_id='T-001', severity='warning',
                           timestamp=50.0, title='测试诊断'))
    db.commit()

    r1 = client.get(f'/api/v1/sessions/{session.id}/timeline')
    assert r1.status_code == 200
    assert r1.json()['page_size'] == 30
    assert r1.json()['total'] == 38
    assert len(r1.json()['items']) == 30
    assert r1.json()['items'][0]['timestamp'] == 0.0
    r2 = client.get(f'/api/v1/sessions/{session.id}/timeline',
                    params={'page': 2})
    assert len(r2.json()['items']) == 8
    assert r2.json()['items'][-1]['timestamp'] == 101.0
    # 两页合起来与旧全量行为一致：时间升序、无重复、无遗漏。
    stamps = ([e['timestamp'] for e in r1.json()['items']]
              + [e['timestamp'] for e in r2.json()['items']])
    assert stamps == sorted(stamps)
    assert len(stamps) == 38


def test_session_report_still_exports_everything(client, db, make_task):
    """导出保持全量：分页只影响 /sip 与 /timeline，不影响 /report。"""
    task = make_task(status=TaskStatus.COMPLETED)
    session = _seed_session(db, task, 5)

    r = client.get(f'/api/v1/sessions/{session.id}/report',
                   params={'format': 'json'})
    assert r.status_code == 200
    assert len(r.json()['frames']) == 5
