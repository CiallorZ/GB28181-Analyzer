# -*- coding: utf-8 -*-
"""P1 产品走查 v1.4.6：第 4 项 —— 同一 Call-ID 多 Dialog 的会话证据归属。

构造同一 Call-ID 下两个 Dialog 的数据：两个 Dialog 各有独有报文，
另有一条分叉前共享的 INVITE（dialog_id 为空、To-Tag 为空）。
断言 /sip 与 /timeline 各自只返回本会话的证据范围，互不串扰；
会话导出与它们共用同一范围。
"""
from __future__ import annotations

from app.models.entities import (
    BusinessSession, SipDialog, SipMessage, TaskStatus,
)


def _seed_fork(db, task):
    """同一 Call-ID、两个 Dialog、两场会话。"""
    s1 = BusinessSession(
        task_id=task.id, device_id='34020000001310000001',
        channel_id='34020000001320000001', session_type='live',
        start_time=0.0, end_time=5.0, signal_status='success',
        media_status='received', call_ids=['fork-call-1'])
    s2 = BusinessSession(
        task_id=task.id, device_id='34020000001310000002',
        channel_id='34020000001320000002', session_type='live',
        start_time=0.0, end_time=5.0, signal_status='failed',
        media_status='no_media', call_ids=['fork-call-1'])
    db.add_all([s1, s2])
    db.flush()
    d1 = SipDialog(task_id=task.id, call_id='fork-call-1',
                   from_tag='from-1', to_tag='to-a', method='INVITE',
                   start_time=0.0, session_id=s1.id)
    d2 = SipDialog(task_id=task.id, call_id='fork-call-1',
                   from_tag='from-1', to_tag='to-b', method='INVITE',
                   start_time=0.0, session_id=s2.id)
    db.add_all([d1, d2])
    db.flush()
    msgs = [
        # 分叉前共享的 INVITE：无 To-Tag、未归属 Dialog，两场会话都应看到
        SipMessage(task_id=task.id, packet_id=1, timestamp=0.0,
                   is_request=True, method='INVITE', call_id='fork-call-1',
                   from_tag='from-1', to_tag='', dialog_id=None),
        # Dialog 1 独有：180 / 200（To-Tag to-a），帧 10、11
        SipMessage(task_id=task.id, packet_id=10, timestamp=0.1,
                   is_request=False, method='INVITE', status_code=180,
                   call_id='fork-call-1', from_tag='from-1', to_tag='to-a',
                   dialog_id=d1.id),
        SipMessage(task_id=task.id, packet_id=11, timestamp=0.2,
                   is_request=False, method='INVITE', status_code=200,
                   call_id='fork-call-1', from_tag='from-1', to_tag='to-a',
                   dialog_id=d1.id),
        # Dialog 2 独有：486（To-Tag to-b），帧 20
        SipMessage(task_id=task.id, packet_id=20, timestamp=0.15,
                   is_request=False, method='INVITE', status_code=486,
                   call_id='fork-call-1', from_tag='from-1', to_tag='to-b',
                   dialog_id=d2.id),
        # 未归属 Dialog 的分叉响应：To-Tag 指向 Dialog 2，只能进会话 2
        SipMessage(task_id=task.id, packet_id=21, timestamp=0.16,
                   is_request=False, method='INVITE', status_code=487,
                   call_id='fork-call-1', from_tag='from-1', to_tag='to-b',
                   dialog_id=None),
        # 分叉呼叫里无 To-Tag 的响应：100 Trying（帧 22），两场会话都不应看到
        SipMessage(task_id=task.id, packet_id=22, timestamp=0.17,
                   is_request=False, method='INVITE', status_code=100,
                   call_id='fork-call-1', from_tag='from-1', to_tag='',
                   dialog_id=None),
    ]
    db.add_all(msgs)
    db.commit()
    return s1, s2, d1, d2


def test_forked_dialogs_do_not_leak_across_sessions(client, db, make_task):
    task = make_task()
    s1, s2, d1, d2 = _seed_fork(db, task)

    r1 = client.get(f'/api/v1/sessions/{s1.id}/sip')
    assert r1.status_code == 200
    body1 = r1.json()
    assert {item['packet_id'] for item in body1['items']} == {1, 10, 11}
    assert body1['dialog_ids'] == [d1.id]
    by_frame = {item['packet_id']: item for item in body1['items']}
    assert by_frame[10]['dialog_id'] == d1.id
    assert by_frame[11]['dialog_id'] == d1.id

    r2 = client.get(f'/api/v1/sessions/{s2.id}/sip')
    assert r2.status_code == 200
    body2 = r2.json()
    assert {item['packet_id'] for item in body2['items']} == {1, 20, 21}
    assert body2['dialog_ids'] == [d2.id]


def test_forked_dialogs_timeline_uses_same_evidence_scope(
        client, db, make_task):
    task = make_task()
    s1, s2, _d1, _d2 = _seed_fork(db, task)

    t1 = client.get(f'/api/v1/sessions/{s1.id}/timeline').json()['items']
    assert {e['packet_id'] for e in t1 if e['type'] == 'sip'} == {1, 10, 11}
    t2 = client.get(f'/api/v1/sessions/{s2.id}/timeline').json()['items']
    assert {e['packet_id'] for e in t2 if e['type'] == 'sip'} == {1, 20, 21}


def test_session_report_uses_dialog_scope_for_forked_call_id(
        client, db, make_task):
    task = make_task()
    task.status = TaskStatus.COMPLETED
    db.commit()
    s1, _s2, _d1, _d2 = _seed_fork(db, task)

    body = client.get(f'/api/v1/sessions/{s1.id}/report').text
    assert '| 10 |' in body and '| 11 |' in body
    assert '| 20 |' not in body and '| 21 |' not in body
    assert '34020000001310000002' not in body


def test_session_without_dialog_rows_falls_back_to_call_id(
        client, db, make_task):
    """旧库：会话有 call_ids 但没有任何 Dialog 行，仍按 Call-ID 返回。"""
    task = make_task()
    s = BusinessSession(task_id=task.id, session_type='live',
                        call_ids=['legacy-call'])
    db.add(s)
    db.flush()
    db.add(SipMessage(task_id=task.id, packet_id=5, timestamp=0.0,
                      is_request=True, method='INVITE',
                      call_id='legacy-call', from_tag='f', to_tag=''))
    db.add(SipMessage(task_id=task.id, packet_id=6, timestamp=0.1,
                      is_request=False, method='INVITE', status_code=200,
                      call_id='legacy-call', from_tag='f', to_tag='t',
                      dialog_id=None))
    db.commit()

    r = client.get(f'/api/v1/sessions/{s.id}/sip')
    assert r.status_code == 200
    assert {item['packet_id'] for item in r.json()['items']} == {5, 6}


def test_unmatched_message_kept_when_call_id_has_single_dialog(
        client, db, make_task):
    """该 Call-ID 在本任务内只对应一个 Dialog，未归属的报文按 Call-ID 补入。"""
    task = make_task()
    s = BusinessSession(task_id=task.id, session_type='live',
                        call_ids=['solo-call'])
    db.add(s)
    db.flush()
    d = SipDialog(task_id=task.id, call_id='solo-call',
                  from_tag='f', to_tag='t', method='INVITE',
                  start_time=0.0, session_id=s.id)
    db.add(d)
    db.flush()
    db.add(SipMessage(task_id=task.id, packet_id=7, timestamp=0.0,
                      is_request=True, method='INVITE', call_id='solo-call',
                      from_tag='f', to_tag=''))
    db.add(SipMessage(task_id=task.id, packet_id=8, timestamp=0.1,
                      is_request=False, method='INVITE', status_code=200,
                      call_id='solo-call', from_tag='f', to_tag='t',
                      dialog_id=None))
    db.commit()

    r = client.get(f'/api/v1/sessions/{s.id}/sip')
    assert r.status_code == 200
    assert {item['packet_id'] for item in r.json()['items']} == {7, 8}


def test_session_without_call_ids_reports_no_messages(client, db, make_task):
    task = make_task()
    s = BusinessSession(task_id=task.id, session_type='live', call_ids=[])
    db.add(s)
    db.commit()

    r = client.get(f'/api/v1/sessions/{s.id}/sip')
    assert r.status_code == 200
    assert r.json()['items'] == []
    assert 'note' in r.json()
