"""架构-②（第二步）：lifespan shutdown 清理运行中任务、子进程与线程池。"""
from fastapi.testclient import TestClient

from app import main as main_mod
from app.core import analysis_control
from app.main import app
from app.models.entities import TaskStatus
from app.services.task_runner import TaskRunner, runner as global_runner


def test_lifespan_exit_cancels_controls_and_fails_stale(db, make_task):
    """退出 context 时：Control 被取消，ANALYZING 任务置 FAILED。"""
    control = analysis_control.Control()
    with TestClient(app):
        task = make_task(name='run', status=TaskStatus.ANALYZING)
        analysis_control.active_tasks[task.id] = control
        assert control.cancelled is False
    assert control.cancelled is True
    db.refresh(task)
    assert task.status == TaskStatus.FAILED
    assert task.error_message == '分析进程中断（服务退出），请重新分析'
    analysis_control.active_tasks.pop(task.id, None)


def test_shutdown_step_failure_does_not_block_exit(monkeypatch):
    """shutdown 某步抛错时，其余步骤仍执行、进程仍退出。"""
    control = analysis_control.Control()
    analysis_control.active_tasks[999999] = control
    try:
        with TestClient(app):
            # 补丁只在退出阶段生效：入口的 _startup 也会调
            # _cleanup_stale_tasks，不能提前替换。
            monkeypatch.setattr(global_runner, 'shutdown',
                                lambda wait=False: (_ for _ in ()).throw(
                                    RuntimeError('pool gone')))
            monkeypatch.setattr(main_mod, '_cleanup_stale_tasks',
                                lambda msg: (_ for _ in ()).throw(
                                    RuntimeError('db gone')))
    finally:
        analysis_control.active_tasks.pop(999999, None)
    assert control.cancelled is True


def test_runner_accepts_submit_after_shutdown():
    """shutdown 后再次 submit 时重建线程池（TestClient 反复进出时需要）。"""
    local = TaskRunner(max_workers=1)
    done = []
    local.submit(1, lambda tid: done.append(tid), None)
    local.shutdown(wait=True)
    assert done == [1]
    assert local.submit(1, lambda tid: done.append(tid), None) is True
    local.shutdown(wait=True)
    assert done == [1, 1]
