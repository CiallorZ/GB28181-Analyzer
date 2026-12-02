"""第四轮后端复查 R3-P2-08：COMPLETED 被取消守卫挡住时的日志。

口径不变（终态仍是 CANCELLED，验收②“取消后状态不被完成覆盖”）：
只补一条日志——_run 已完成、summary 已完整入库时，说明结果已存库、
只是被终态藏住。summary 不完整（取消发生在 _run 中途）时不记。
"""
from sqlalchemy import update

from app.models.entities import AnalysisTask, TaskStatus
from app.services import analyzer


def _set_status_and_summary(db, task, status, summary):
    db.execute(update(AnalysisTask).where(AnalysisTask.id == task.id)
               .values(status=status, summary=summary))
    db.commit()


def test_blocked_completed_with_full_summary_logs(db, make_task, caplog):
    """已取消 + summary 完整：记“结果已入库、终态保持 CANCELLED”。"""
    import logging
    task = make_task(status=TaskStatus.CANCELLED)
    _set_status_and_summary(db, task, TaskStatus.CANCELLED,
                            {'packet_count': 10, 'session_count': 1})
    with caplog.at_level(logging.INFO, logger='gb28181'):
        changed = analyzer._update_active(
            db, task.id, status=TaskStatus.COMPLETED, progress=100)
    assert changed is False
    assert db.get(AnalysisTask, task.id).status == TaskStatus.CANCELLED
    assert any('分析结果已完整入库' in r.message and '终态保持 CANCELLED' in r.message
               for r in caplog.records), [r.message for r in caplog.records]


def test_blocked_completed_without_summary_does_not_log(db, make_task, caplog):
    """已取消 + summary 为空（取消发生在 _run 中途）：不记结果入库日志。"""
    import logging
    task = make_task(status=TaskStatus.CANCELLED)
    with caplog.at_level(logging.INFO, logger='gb28181'):
        changed = analyzer._update_active(
            db, task.id, status=TaskStatus.COMPLETED, progress=100)
    assert changed is False
    assert not any('分析结果已完整入库' in r.message
                   for r in caplog.records)


def test_completed_succeeds_when_not_cancelled(db, make_task, caplog):
    """未取消时 COMPLETED 正常写入，不记取消日志（对照组）。"""
    import logging
    task = make_task(status=TaskStatus.ANALYZING)
    _set_status_and_summary(db, task, TaskStatus.ANALYZING,
                            {'packet_count': 10, 'session_count': 1})
    with caplog.at_level(logging.INFO, logger='gb28181'):
        changed = analyzer._update_active(
            db, task.id, status=TaskStatus.COMPLETED, progress=100)
    assert changed is True
    assert db.get(AnalysisTask, task.id).status == TaskStatus.COMPLETED
    assert not any('已取消' in r.message for r in caplog.records)
