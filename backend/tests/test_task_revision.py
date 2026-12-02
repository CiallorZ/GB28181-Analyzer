# -*- coding: utf-8 -*-
"""B-03 任务缓存版本号 + B-06a 取消窗口期 checkpoint 回归。

revision：每次成功完成分析时与 completed_at 同一事务内 +1；
旧库缺列时由 init_db 的补字段逻辑（ensure_columns）加上。
B-06a：run_analysis 删旧结果前必须再 checkpoint 一次。
"""
from __future__ import annotations

from sqlalchemy import inspect, text

from app.core import analysis_control
from app.core.db import ensure_columns, engine
from app.models.entities import AnalysisTask, TaskStatus
from app.services import analyzer


def _run_twice(db, make_task, monkeypatch):
    """_run 用空实现代替：只走 run_analysis 的状态机与完成提交。"""
    task = make_task(path=__file__)
    monkeypatch.setattr(analyzer, '_run', lambda session, row: None)
    analyzer.run_analysis(db, task.id)
    db.expire_all()
    first = db.get(AnalysisTask, task.id)
    assert first.status == TaskStatus.COMPLETED
    assert first.completed_at is not None
    first_revision = first.revision
    analyzer.run_analysis(db, task.id)
    db.expire_all()
    second = db.get(AnalysisTask, task.id)
    return task, first_revision, second


def test_revision_increments_on_repeated_completion(db, make_task, monkeypatch):
    task, first_revision, second = _run_twice(db, make_task, monkeypatch)
    assert first_revision == 1
    assert second.revision == 2
    assert second.status == TaskStatus.COMPLETED


def test_task_detail_exposes_revision(client, db, make_task, monkeypatch):
    task, _first, second = _run_twice(db, make_task, monkeypatch)
    assert second.revision == 2
    body = client.get('/api/v1/tasks/%d' % task.id).json()
    assert body['revision'] == 2
    assert body['completed_at'] is not None


def test_revision_column_added_to_legacy_db(db, make_task):
    """旧库缺 revision 列时，ensure_columns 按既有补字段模式加上。"""
    task = make_task(path=__file__)
    assert db.get(AnalysisTask, task.id).revision == 0
    with engine.begin() as conn:
        conn.execute(text('ALTER TABLE analysis_task DROP COLUMN revision'))
    cols = {c['name'] for c in inspect(engine).get_columns('analysis_task')}
    assert 'revision' not in cols

    changed = ensure_columns()

    assert 'analysis_task.revision' in changed
    cols = {c['name'] for c in inspect(engine).get_columns('analysis_task')}
    assert 'revision' in cols
    db.expire_all()
    assert db.get(AnalysisTask, task.id).revision == 0


def test_checkpoint_runs_before_old_results_are_deleted(db, make_task,
                                                        monkeypatch):
    """B-06a：删除旧结果前至少已有两次 checkpoint（文件检查后 + 删除前）。"""
    task = make_task(path=__file__)
    monkeypatch.setattr(analyzer, '_run', lambda session, row: None)
    calls = {'checkpoints': 0, 'at_first_delete': None}
    original_checkpoint = analysis_control.checkpoint

    def counting_checkpoint():
        calls['checkpoints'] += 1
        return original_checkpoint()

    monkeypatch.setattr(analysis_control, 'checkpoint', counting_checkpoint)
    from sqlalchemy import delete as sa_delete

    def spy_delete(*args, **kwargs):
        if calls['at_first_delete'] is None:
            calls['at_first_delete'] = calls['checkpoints']
        return sa_delete(*args, **kwargs)

    monkeypatch.setattr(analyzer, 'delete', spy_delete)

    analyzer.run_analysis(db, task.id)

    assert calls['at_first_delete'] is not None
    assert calls['at_first_delete'] >= 2
