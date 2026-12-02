"""第四轮后端复查 R3-P1-02/M-03 收紧：删除旧结果前重读任务状态。

run_analysis 在删除旧结果、提交之前，用独立会话再读一次任务状态：
取消端写 CANCELLED 是另一连接上的独立提交；本会话的删除事务快照
取自首条语句，同一会话重读看不到中途提交的取消，必须用新会话读
最新已提交状态。读到已取消就回滚、保留旧结果。

残留窗口（实测见 test_cancel_blocked_by_delete_write_lock）：
取消恰落在删除执行期间时，它的写会被删除事务的写锁挡住、提交被
推迟到删除提交之后，重读看不见，旧结果仍会丢。彻底归零需分阶段
提交/带版本号的结果写，冻结期不做。
"""
from sqlalchemy import create_engine, text, update
from sqlalchemy.orm import Session as SASession

from app.core import db as db_module
from app.models.entities import (
    AnalysisTask, BusinessSession, SipMessage, TaskStatus)
from app.services import analyzer


def _seed_old_results(db, task):
    db.add(SipMessage(task_id=task.id, timestamp=1.0, method='INVITE',
                      call_id='old-call'))
    db.add(BusinessSession(task_id=task.id, session_type='live',
                           call_ids=['old-call']))
    db.commit()


def _count_old(db, task_id):
    n_sip = db.query(SipMessage).filter_by(task_id=task_id).count()
    n_ses = db.query(BusinessSession).filter_by(task_id=task_id).count()
    return n_sip, n_ses


def _cancel_via_own_session(task_id):
    """模拟取消端点：独立会话写 CANCELLED 并提交。"""
    s = SASession(db_module.engine)
    try:
        s.execute(update(AnalysisTask).where(AnalysisTask.id == task_id)
                  .values(status=TaskStatus.CANCELLED))
        s.commit()
    finally:
        s.close()


def _real_task(make_task, tmp_path):
    p = tmp_path / 'x.pcap'
    p.write_bytes(b'\xd4\xc3\xb2\xa1' + b'\x00' * 100)
    return make_task(path=str(p), status=TaskStatus.PENDING)


def test_cancel_before_first_delete_keeps_old_results(db, make_task,
                                                      monkeypatch, tmp_path):
    """取消落在 ANALYZING 提交之后、首条删除之前：旧结果必须保留。"""
    task = _real_task(make_task, tmp_path)
    _seed_old_results(db, task)
    monkeypatch.setattr(analyzer, '_run', lambda _db, _task: None)

    real_execute = db.execute
    fired = {'n': 0}

    def _hooked(statement, *args, **kwargs):
        # 首条流 ID 查询是删除事务的第一条读语句：此时尚无写锁，
        # 取消能立即提交；随后删除执行、重读必须看到 CANCELLED。
        if fired['n'] == 0 and 'media_stream' in str(statement):
            fired['n'] += 1
            _cancel_via_own_session(task.id)
        return real_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db, 'execute', _hooked)
    analyzer.run_analysis(db, task.id)

    assert fired['n'] == 1
    assert db.get(AnalysisTask, task.id).status == TaskStatus.CANCELLED
    assert _count_old(db, task.id) == (1, 1), '旧结果应被回滚保留'


def test_no_cancel_replaces_old_results(db, make_task, monkeypatch, tmp_path):
    """无取消时正常完成：旧结果被新分析替换（对照组）。"""
    task = _real_task(make_task, tmp_path)
    _seed_old_results(db, task)
    monkeypatch.setattr(analyzer, '_run', lambda _db, _task: None)
    analyzer.run_analysis(db, task.id)
    assert db.get(AnalysisTask, task.id).status == TaskStatus.COMPLETED
    assert _count_old(db, task.id) == (0, 0)


def test_cancel_blocked_by_delete_write_lock(db, make_task, monkeypatch,
                                               tmp_path):
    """实证残留窗口：删除执行期间，并发取消的写会被写锁挡住。

    在第二条删除语句处，用短超时（0.5 秒）的独立引擎尝试写 CANCELLED：
    必须报 database is locked——说明取消的提交会被推迟到删除提交之后，
    重读看不见它，旧结果仍会丢（本轮不修，见模块 docstring）。
    """
    from sqlalchemy.exc import OperationalError

    task = _real_task(make_task, tmp_path)
    _seed_old_results(db, task)
    monkeypatch.setattr(analyzer, '_run', lambda _db, _task: None)

    real_execute = db.execute
    state = {'deletes': 0, 'blocked': False}

    def _hooked(statement, *args, **kwargs):
        if str(statement).startswith('DELETE FROM'):
            state['deletes'] += 1
            if state['deletes'] == 2:
                fast = create_engine(
                    db_module.engine.url,
                    connect_args={'check_same_thread': False, 'timeout': 0.5})
                try:
                    s = SASession(fast)
                    try:
                        s.execute(text(
                            "UPDATE analysis_task SET status='cancelled' "
                            "WHERE id=:tid"), {'tid': task.id})
                        s.commit()
                    finally:
                        s.close()
                except OperationalError as e:
                    if 'database is locked' in str(e):
                        state['blocked'] = True
                    else:
                        raise
                finally:
                    fast.dispose()
        return real_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db, 'execute', _hooked)
    analyzer.run_analysis(db, task.id)
    assert state['deletes'] >= 2
    assert state['blocked'] is True
    # 取消没提交成功，分析照常完成（旧结果被替换——残留窗口的代价）。
    assert db.get(AnalysisTask, task.id).status == TaskStatus.COMPLETED
