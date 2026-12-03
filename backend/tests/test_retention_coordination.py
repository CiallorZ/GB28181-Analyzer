"""Cleanup and failed upload must preserve active analysis inputs."""
import asyncio
import errno
import threading
from datetime import timedelta

import pytest

from app.api import tasks
from app.core import analysis_control
from app.core.config import settings
from app.core.timeutil import utcnow
from app.models.entities import TaskStatus
from app.services import retention


@pytest.mark.parametrize('policy', ['count', 'age', 'budget', 'manual'])
def test_cleanup_preserves_reserved_inputs(client, db, make_task, tmp_path, monkeypatch, policy):
    active_source = tmp_path / 'active.pcap'
    old_source = tmp_path / 'old.pcap'
    for source in (active_source, old_source):
        source.write_bytes(b'capture')
    active = make_task(path=active_source)
    old = make_task(path=old_source, status=TaskStatus.COMPLETED)
    active.created_at = utcnow() - timedelta(days=5)
    old.created_at = utcnow() - timedelta(days=4)
    survivor = make_task(name='new', status=TaskStatus.COMPLETED)
    db.commit()
    monkeypatch.setattr(settings, 'KEEP_TASKS', 1 if policy == 'count' else 50)
    monkeypatch.setattr(settings, 'KEEP_DAYS', 1 if policy == 'age' else 0)
    if policy == 'budget':
        monkeypatch.setattr(settings, 'DISK_BUDGET_MB', 1)
        monkeypatch.setattr(retention, 'total_disk_usage', lambda: {'total_mb': 2})
    tasks._running[active.id] = analysis_control.Control()
    if policy == 'manual':
        assert client.delete('/api/v1/tasks/storage/all').status_code == 200
    else:
        retention.auto_purge(db)
    assert active_source.exists()
    assert not old_source.exists()
    db.expire_all()
    assert not db.get(type(active), active.id).configuration.get('media_purged')
    assert db.get(type(survivor), survivor.id) is not None


def test_resume_directories_count_toward_upload_usage(tmp_path, monkeypatch):
    uploads = tmp_path / 'uploads'
    resume = uploads / ('.resume-' + 'a' * 64)
    resume.mkdir(parents=True)
    (uploads / 'capture.pcap').write_bytes(bytes(1024**2))
    (resume / 'manifest').write_bytes(b'{}')
    (resume / '0').write_bytes(bytes(2 * 1024**2))
    monkeypatch.setattr(settings, 'UPLOAD_DIR', uploads)
    monkeypatch.setattr(settings, 'REBUILD_DIR', tmp_path / 'rebuilt')

    usage = retention.total_disk_usage()
    assert usage['uploads_mb'] == 3.0


@pytest.mark.parametrize('failure,status', [
    # R3-P2-14：磁盘满与断点续传同口径返 507（旧期望 500 已过时）。
    (asyncio.CancelledError(), None), (OSError(errno.ENOSPC, 'disk full'), 507),
])
def test_upload_failure_removes_partial_file(db, tmp_path, monkeypatch, failure, status):
    from fastapi import HTTPException
    from sqlalchemy import func, select

    from app.models.entities import AnalysisTask

    class Upload:
        filename = 'truncated.pcap'
        reads = 0

        async def read(self, _):
            self.reads += 1
            if self.reads == 1:
                return b'\xd4\xc3\xb2\xa1' + b'\0' * 20
            raise failure

    monkeypatch.setattr(settings, 'UPLOAD_DIR', tmp_path)
    with pytest.raises(HTTPException if status else asyncio.CancelledError) as caught:
        asyncio.run(tasks.upload_file(Upload(), db))
    if status:
        assert caught.value.status_code == status
    assert list(tmp_path.iterdir()) == []
    assert db.scalar(select(func.count()).select_from(AnalysisTask)) == 0


def test_retention_lock_does_not_block_task_admission(db, make_task):
    """清理持有 retention_lock 时，任务准入必须照样能走。

    以前清理和准入共用一把 task_lock，一次 purge 就能把 analyze/cancel/delete
    全堵住；现在两把锁分开，准入只碰 task_lock。
    """
    task = make_task()
    started = threading.Event()
    release = threading.Event()

    def _hold_retention_lock():
        with analysis_control.retention_lock:
            started.set()
            release.wait(5)

    holder = threading.Thread(target=_hold_retention_lock, daemon=True)
    holder.start()
    try:
        assert started.wait(5), '清理线程没有拿到 retention_lock'
        # 模拟 analyze 的准入：只取 task_lock。
        # 如果准入也要等 retention_lock，这里就会一直卡住。
        acquired = threading.Event()

        def _admit():
            with analysis_control.task_lock:
                analysis_control.active_tasks[task.id] = analysis_control.Control()
                acquired.set()

        admitter = threading.Thread(target=_admit, daemon=True)
        admitter.start()
        assert acquired.wait(5), '清理期间任务准入被挡住了'
        admitter.join(5)
    finally:
        release.set()
        holder.join(5)
        with analysis_control.task_lock:
            analysis_control.active_tasks.pop(task.id, None)


def test_purge_does_not_hold_task_lock_during_slow_work(db, make_task,
                                                        monkeypatch):
    """清理的慢操作（搬文件）期间不得占着 task_lock。"""
    task = make_task(status=TaskStatus.COMPLETED)
    blocked = threading.Event()
    release = threading.Event()

    def _fake_locked(*_args, **_kwargs):
        blocked.set()
        release.wait(5)
        return {'removed': 0, 'freed_mb': 0}

    monkeypatch.setattr(retention, '_purge_task_media_locked', _fake_locked)
    errors = []

    def _purge():
        from app.core.db import SessionLocal
        session = SessionLocal()
        try:
            retention.purge_task_media(session, task.id)
        except Exception as exc:      # pragma: no cover - 出错时给出可读信息
            errors.append(exc)
        finally:
            session.close()

    worker = threading.Thread(target=_purge, daemon=True)
    worker.start()
    try:
        assert blocked.wait(5), '清理没有进入慢操作阶段'
        acquired = threading.Event()

        def _take_task_lock():
            with analysis_control.task_lock:
                acquired.set()

        holder = threading.Thread(target=_take_task_lock, daemon=True)
        holder.start()
        assert acquired.wait(5), '清理的慢操作占住了 task_lock'
        holder.join(5)
    finally:
        release.set()
        worker.join(5)
    assert not errors, errors


def test_delete_task_does_not_deadlock_with_retention(db, make_task):
    """删除任务（持有 task_lock 之外的清理）不会自死锁。"""
    task = make_task(status=TaskStatus.COMPLETED)
    done = threading.Event()
    errors = []

    def _delete():
        from app.core.db import SessionLocal
        session = SessionLocal()
        try:
            tasks.delete_task(task.id, session)
        except Exception as exc:      # pragma: no cover
            errors.append(exc)
        finally:
            session.close()
            done.set()

    worker = threading.Thread(target=_delete, daemon=True)
    worker.start()
    assert done.wait(10), '删除任务卡住了（疑似锁顺序问题）'
    assert not errors, errors
