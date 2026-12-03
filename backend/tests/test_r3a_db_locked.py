"""第三轮后端加固 R3-P2-11：database is locked 有限重试 + health 暴露计数。"""
import pytest
from sqlalchemy.exc import OperationalError

from app.core import db as db_mod
from app.services import analyzer


def _locked_error():
    return OperationalError('database is locked', None, Exception('database is locked'))


def test_retry_succeeds_on_second_attempt(monkeypatch):
    monkeypatch.setattr(db_mod.time, 'sleep', lambda _s: None)
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 2:
            raise _locked_error()
        return 'ok'

    assert db_mod.retry_on_db_locked(flaky) == 'ok'
    assert len(calls) == 2


def test_retry_gives_up_after_three_attempts(monkeypatch):
    monkeypatch.setattr(db_mod.time, 'sleep', lambda _s: None)
    calls = []

    def always_locked():
        calls.append(1)
        raise _locked_error()

    with pytest.raises(OperationalError):
        db_mod.retry_on_db_locked(always_locked)
    assert len(calls) == 3


def test_retry_does_not_retry_other_errors(monkeypatch):
    monkeypatch.setattr(db_mod.time, 'sleep', lambda _s: None)
    calls = []

    def boom():
        calls.append(1)
        raise ValueError('not a lock')

    with pytest.raises(ValueError):
        db_mod.retry_on_db_locked(boom)
    assert len(calls) == 1


def test_update_active_retries_on_db_locked(db, make_task, monkeypatch):
    """_mark_failed/_update_active 至少重试一次：第一次写锁冲突后成功。"""
    monkeypatch.setattr(db_mod.time, 'sleep', lambda _s: None)
    task = make_task()
    real_execute = db.execute
    calls = {'n': 0}

    def flaky_execute(*args, **kwargs):
        calls['n'] += 1
        if calls['n'] == 1:
            raise _locked_error()
        return real_execute(*args, **kwargs)

    monkeypatch.setattr(db, 'execute', flaky_execute)
    assert analyzer._update_active(db, task.id, stage='重试后写入') is True
    assert calls['n'] == 2
    db.refresh(task)
    assert task.stage == '重试后写入'


def test_health_exposes_db_locked_count(client):
    resp = client.get('/api/v1/health')
    assert resp.status_code == 200
    assert isinstance(resp.json()['db_locked_count'], int)
