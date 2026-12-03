"""第四轮后端复查 R3-P2-22：auto_purge 全量加载收口。

两点低成本收口：
1. 磁盘预算分支用本次实际释放量增量扣减，不再每删一个任务就重走
   一遍 DATA_DIR（purge_preview 同口径；返回值仍以最后一次全量
   统计为准）。
2. 任务列表一次 selectinload(AnalysisTask.files) 预取，不再每任务
   各发一次 files 懒加载查询（N+1）。
"""
from sqlalchemy import event

from app.core import db as db_module
from app.models.entities import AnalysisTask, TaskStatus
from app.services import retention


def _make_task_with_file(db, make_task, tmp_path, name, size=1024):
    p = tmp_path / ('%s.pcap' % name)
    p.write_bytes(b'\x00' * size)
    return make_task(name=name, path=str(p), status=TaskStatus.COMPLETED)


def test_disk_budget_counts_disk_usage_once_per_run(
        db, make_task, monkeypatch, tmp_path):
    """磁盘预算分支：total_disk_usage 只在分支入口与最终返回各调一次，
    每删一个任务不再重走 DATA_DIR（之前是每删一次调一次）。"""
    t1 = _make_task_with_file(db, make_task, tmp_path, 't1')
    t2 = _make_task_with_file(db, make_task, tmp_path, 't2')
    monkeypatch.setattr(retention.settings, 'DISK_BUDGET_MB', 10)
    calls = {'n': 0}
    real_usage = retention.total_disk_usage

    def _counting():
        calls['n'] += 1
        usage = real_usage()
        # 强制超预算：真实用量只有几 KB，改写 total_mb 触发分支。
        usage['total_mb'] = 100.0
        return usage

    monkeypatch.setattr(retention, 'total_disk_usage', _counting)
    result = retention.auto_purge(db)
    reasons = [a['reason'] for a in result['actions']]
    assert reasons.count('磁盘预算') == 2, result['actions']
    assert calls['n'] == 2, calls  # 入口 1 次 + 最终返回 1 次
    assert db.get(AnalysisTask, t1.id).configuration.get('media_purged')
    assert db.get(AnalysisTask, t2.id).configuration.get('media_purged')


def test_tasks_files_prefetched_with_selectinload(
        db, make_task, monkeypatch, tmp_path):
    """任务列表 + files 一次预取：访问全部任务的 files 只发一条
    capture_file 查询（之前每任务一条，N+1）。"""
    for name in ('a', 'b', 'c'):
        _make_task_with_file(db, make_task, tmp_path, name)
    monkeypatch.setattr(retention.settings, 'DISK_BUDGET_MB', 100000)
    seen = []

    def _before(conn, cursor, statement, params, context, executemany):
        if 'FROM capture_file' in statement:
            seen.append(statement)

    event.listen(db_module.engine, 'before_cursor_execute', _before)
    try:
        retention.auto_purge(db)
    finally:
        event.remove(db_module.engine, 'before_cursor_execute', _before)
    assert len(seen) == 1, seen
    assert 'IN (' in seen[0] or 'IN(' in seen[0].replace(' ', ''), seen[0]
