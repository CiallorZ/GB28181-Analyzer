"""第三轮后端加固 R3-P2-12：启动期 init_db() 失败时 degraded 启动而非退出。"""
from sqlalchemy.exc import OperationalError

from app import main as main_mod


def test_startup_survives_disk_full_init_db(monkeypatch, caplog):
    """磁盘满导致 init_db() 抛 OperationalError 时，服务仍能启动。"""

    def boom():
        raise OperationalError(
            'database or disk is full', None,
            Exception('database or disk is full'))

    monkeypatch.setattr(main_mod, 'init_db', boom)
    monkeypatch.setattr(main_mod, 'DB_STARTUP_ERROR', None)
    try:
        with caplog.at_level('ERROR', logger='gb28181'):
            main_mod._startup()  # 不应抛出
        assert 'database or disk is full' in (main_mod.DB_STARTUP_ERROR or '')
    finally:
        monkeypatch.setattr(main_mod, 'DB_STARTUP_ERROR', None)
    assert any('degraded' in r.message and '数据库初始化失败' in r.message
               for r in caplog.records)


def test_health_reports_db_startup_error(client, monkeypatch):
    monkeypatch.setattr(main_mod, 'DB_STARTUP_ERROR', 'database or disk is full')
    try:
        resp = client.get('/api/v1/health')
    finally:
        monkeypatch.setattr(main_mod, 'DB_STARTUP_ERROR', None)
    assert resp.status_code == 200
    assert resp.json()['db_startup_error'] == 'database or disk is full'
