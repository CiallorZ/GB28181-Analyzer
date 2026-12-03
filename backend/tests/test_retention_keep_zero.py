# -*- coding: utf-8 -*-
"""B-06c：KEEP_TASKS=0 时 auto_purge 不得自清本次刚完成的任务。"""
from __future__ import annotations

import logging

from app.core.config import settings
from app.models.entities import TaskStatus
from app.services import retention


def _seed_two_completed(db, make_task, monkeypatch, tmp_path):
    uploads = tmp_path / 'uploads'
    uploads.mkdir()
    old_file = uploads / 'old.pcap'
    old_file.write_bytes(b'old-capture')
    new_file = uploads / 'new.pcap'
    new_file.write_bytes(b'new-capture')
    monkeypatch.setattr(settings, 'UPLOAD_DIR', uploads)
    monkeypatch.setattr(settings, 'REBUILD_DIR', tmp_path / 'rebuilt')
    monkeypatch.setattr(settings, 'DATA_DIR', tmp_path / 'data')
    old = make_task(name='old', path=str(old_file), status=TaskStatus.COMPLETED)
    new = make_task(name='new', path=str(new_file), status=TaskStatus.COMPLETED)
    return old, new, old_file, new_file


def test_keep_tasks_zero_excludes_just_finished_task(
        db, make_task, monkeypatch, tmp_path, caplog):
    old, new, old_file, new_file = _seed_two_completed(
        db, make_task, monkeypatch, tmp_path)
    with caplog.at_level(logging.WARNING, logger='gb28181.retention'):
        result = retention.auto_purge(db, keep_tasks=0,
                                      exclude_task_id=new.id)

    assert not old_file.exists()
    assert new_file.exists()
    assert new.configuration.get('media_purged') is not True
    assert any('KEEP_TASKS=0' in r.getMessage() for r in caplog.records)
    assert not any(a['task_id'] == new.id for a in result['actions'])
    assert any(a['task_id'] == old.id for a in result['actions'])


def test_keep_tasks_zero_without_exclusion_purges_all(
        db, make_task, monkeypatch, tmp_path):
    _old, _new, old_file, new_file = _seed_two_completed(
        db, make_task, monkeypatch, tmp_path)
    retention.auto_purge(db, keep_tasks=0)
    assert not old_file.exists()
    assert not new_file.exists()

def test_exclude_task_id_protects_upload_only_and_disk_branches(
        db, make_task, monkeypatch, tmp_path):
    """M-11：exclude 在本次调用内全局有效——KEEP_UPLOADS=0 与磁盘预算
    分支同样跳过刚完成的任务（只清旧任务），下次无 exclude 触发时仍会清。"""
    old, new, old_file, new_file = _seed_two_completed(
        db, make_task, monkeypatch, tmp_path)
    monkeypatch.setattr(settings, 'KEEP_UPLOADS', False)
    monkeypatch.setattr(settings, 'DISK_BUDGET_MB', 0)
    # 磁盘占用直接 stub 成超预算（种子文件只有几十字节，算不出 MB 级占用）。
    monkeypatch.setattr(
        retention, 'total_disk_usage',
        lambda: {'total_mb': 100.0, 'uploads_mb': 0.0,
                 'rebuilt_mb': 0.0, 'db_mb': 0.0})
    result = retention.auto_purge(db, keep_tasks=5,
                                  exclude_task_id=new.id)
    assert new_file.exists()
    assert not old_file.exists()
    assert not any(a['task_id'] == new.id for a in result['actions'])
    assert any(a['task_id'] == old.id for a in result['actions'])
