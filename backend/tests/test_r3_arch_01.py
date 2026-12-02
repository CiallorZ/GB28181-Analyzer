#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""架构-①(1)：后端时间戳统一序列化为 UTC 带 Z。

DB 存 naive UTC；裸 isoformat() 会被浏览器按本地时区解析，
Asia/Shanghai 下任务创建时间显示差 8 小时。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.core.timeutil import utc_iso_z, utcnow
from app.models.entities import TaskStatus


def test_utc_iso_z_naive_utc_gets_z():
    # 本用例正是测 naive UTC 输入
    assert utc_iso_z(datetime(2026, 12, 1, 8, 26, 37)) == '2026-12-01T08:26:37Z'  # noqa: DTZ001


def test_utc_iso_z_aware_converts_to_utc():
    # 带时区的 +08:00 先转 UTC 再去 tzinfo，不直接贴 Z。
    value = datetime(2026, 12, 1, 16, 26, 37, tzinfo=timezone(timedelta(hours=8)))
    assert utc_iso_z(value) == '2026-12-01T08:26:37Z'


def test_utc_iso_z_none_stays_none():
    assert utc_iso_z(None) is None


def test_task_detail_timestamps_end_with_z(client, db, make_task):
    """任务详情的 created_at / started_at / completed_at 以 Z 结尾，
    且文件 capture_start / capture_end 同口径。"""
    task = make_task(status=TaskStatus.COMPLETED)
    task.started_at = utcnow()
    task.completed_at = utcnow()
    file = task.files[0]
    file.capture_start = datetime(2026, 11, 30, 10, 0, 0, tzinfo=timezone.utc)
    file.capture_end = datetime(2026, 11, 30, 10, 5, 0, tzinfo=timezone.utc)
    db.commit()

    r = client.get(f'/api/v1/tasks/{task.id}')
    assert r.status_code == 200
    body = r.json()
    for field in ('created_at', 'started_at', 'completed_at'):
        assert body[field].endswith('Z'), field
    assert body['file']['capture_start'].endswith('Z')
    assert body['file']['capture_end'].endswith('Z')
    # 反向锁定：不得回归为无后缀的 naive 格式。
    assert body['created_at'] == body['created_at'].replace('+00:00', 'Z')


def test_task_list_timestamps_end_with_z(client, db, make_task):
    """任务列表（TaskBrief）的 created_at 同样带 Z。"""
    task = make_task()
    r = client.get('/api/v1/tasks')
    assert r.status_code == 200
    items = r.json()['items']
    assert items and items[0]['id'] == task.id
    assert items[0]['created_at'].endswith('Z')


def test_report_payload_timestamps_end_with_z(client, db, make_task):
    """架构-①(2)：导出 JSON 载荷里的 completed_at / capture_start /
    capture_end 同样带 Z，不再是裸 isoformat()。"""
    from app.models.entities import BusinessSession
    from app.services import report

    task = make_task(status=TaskStatus.COMPLETED)
    task.completed_at = utcnow()
    file = task.files[0]
    file.capture_start = datetime(2026, 11, 30, 10, 0, 0, tzinfo=timezone.utc)
    file.capture_end = datetime(2026, 11, 30, 10, 5, 0, tzinfo=timezone.utc)
    session = BusinessSession(task_id=task.id, session_type='live',
                              start_time=0.0, end_time=5.0)
    db.add(session)
    db.commit()

    payload = report.build_payload(task, file, [], [], [])
    assert payload['task']['completed_at'].endswith('Z')
    r = client.get(f'/api/v1/tasks/{task.id}/report?format=json')
    assert r.status_code == 200
    assert r.json()['task']['completed_at'].endswith('Z')
    r = client.get(f'/api/v1/sessions/{session.id}/report?format=json')
    assert r.status_code == 200
    body = r.json()
    assert body['task']['completed_at'].endswith('Z')
    assert body['capture_scope']['capture_start'].endswith('Z')
    assert body['capture_scope']['capture_end'].endswith('Z')
    """对比指纹的 completed_at（原漏网点）与快照 created_at 以 Z 结尾。"""
    pair = {}
    for side in 'ab':
        task = make_task(side, status=TaskStatus.COMPLETED)
        task.completed_at = utcnow()
        pair['task_%s_id' % side] = task.id
    db.commit()

    r = client.post('/api/v1/comparisons', json=pair)
    assert r.status_code == 201
    data = r.json()
    assert data['created_at'].endswith('Z')
    for side in 'ab':
        completed = data['fingerprint'][side]['completed_at']
        assert completed is not None and completed.endswith('Z'), side
    listing = client.get('/api/v1/comparisons').json()
    assert listing['items'][0]['created_at'].endswith('Z')
