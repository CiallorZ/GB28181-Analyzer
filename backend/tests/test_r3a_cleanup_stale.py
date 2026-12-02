"""架构-②（第一步）：僵尸清理抽成启动/关闭共用的函数。"""
from app import main as main_mod
from app.models.entities import TaskStatus


def test_cleanup_stale_tasks_marks_analyzing_and_queued(db, make_task):
    analyzing = make_task(name='a', status=TaskStatus.ANALYZING)
    queued = make_task(name='q', status=TaskStatus.PENDING)
    queued.stage = '排队中'
    db.commit()
    done = make_task(name='d', status=TaskStatus.COMPLETED)
    pending_other = make_task(name='p', status=TaskStatus.PENDING)

    cleaned = main_mod._cleanup_stale_tasks('测试中断')
    assert cleaned == 2
    for t in (analyzing, queued):
        db.refresh(t)
        assert t.status == TaskStatus.FAILED
        assert t.error_message == '测试中断'
        assert t.stage == '已中断'
    for t in (done, pending_other):
        db.refresh(t)
        assert t.status in (TaskStatus.COMPLETED, TaskStatus.PENDING)


def test_cleanup_stale_tasks_never_raises(monkeypatch):
    """清理失败只记日志、不抛出（关闭路径的底线要求）。"""
    monkeypatch.setattr('app.core.db.session_scope', _boom_scope)
    assert main_mod._cleanup_stale_tasks('测试中断') == 0


class _BoomCtx:
    def __enter__(self):
        raise RuntimeError('db gone')

    def __exit__(self, *exc):
        return False


def _boom_scope():
    return _BoomCtx()
