#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""数据库会话管理"""
from __future__ import annotations

import logging
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (Boolean, Float, Integer, String, Text, create_engine,
                        event, inspect, text)
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

from ..models.entities import Base
from .config import settings

log = logging.getLogger('gb28181.db')

# P2-17：'database is locked' 计数（日志里可查，供 /health 之外的排障用）。
db_locked_count = 0

connect_args = {}
if settings.DATABASE_URL.startswith('sqlite'):
    # SQLite 允许多线程访问，配合 WAL 提升并发写入
    connect_args = {'check_same_thread': False, 'timeout': 30}

# P2-17 连接池选型（显式配置，不改并发模型）：
# 单文件 SQLite + WAL，写操作同一时刻只能一个连接持有写锁；连接数无界
# 只会让更多线程在 30s 超时里排队抢锁。QueuePool(pool_size=5,
# max_overflow=0) 把并发连接数封顶在 5（HTTP 线程 + 分析线程 + 后台
# 任务够用），超出的请求在池里排队而不是新建连接去抢写锁；
# pool_pre_ping 剔除失效连接。PG 沿用同一池配置（默认 QueuePool 语义）。
engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    poolclass=QueuePool,
    pool_size=5,
    max_overflow=0,
    pool_pre_ping=True,
    echo=False,
)


@event.listens_for(engine, 'handle_error')
def _count_db_locked(context):
    """捕获 'database is locked'：记警告日志 + 计数，不改写重试逻辑。"""
    global db_locked_count
    try:
        msg = str(context.original_exception or context.sqlalchemy_exception or '')
    except Exception:
        return
    if 'database is locked' in msg:
        db_locked_count += 1
        log.warning('数据库写锁冲突（database is locked），累计 %d 次：%s',
                    db_locked_count, msg[:200])


def is_db_locked(exc: BaseException) -> bool:
    """该异常是否由 SQLite 写锁冲突引起。"""
    return 'database is locked' in str(exc)


def retry_on_db_locked(fn, *, attempts: int = 3, base_delay: float = 0.5):
    """R3-P2-11：写操作遇 database is locked 时有限重试（指数退避）。

    总等待约 base_delay * (2**attempts - 1)（默认 0.5+1.0=1.5 秒），
    远小于 SQLite 30 秒的 busy 超时；超过 attempts 次即原样抛出。
    只重试锁冲突，其他异常立即抛出。
    """
    delay = base_delay
    for attempt in range(attempts):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - 按类型分流后重抛
            if not is_db_locked(exc) or attempt == attempts - 1:
                raise
            log.warning('数据库写锁冲突，第 %d/%d 次重试（%.1f 秒后）',
                        attempt + 1, attempts, delay)
            time.sleep(delay)
            delay *= 2

if settings.DATABASE_URL.startswith('sqlite'):
    @event.listens_for(engine, 'connect')
    def _sqlite_pragma(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute('PRAGMA journal_mode=WAL')
        cur.execute('PRAGMA synchronous=NORMAL')
        cur.execute('PRAGMA foreign_keys=ON')
        cur.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False,
                            autocommit=False, expire_on_commit=False)


def ensure_columns() -> list[str]:
    """Add simple scalar columns declared on models but missing on disk.

    The project keeps its single-file deployment model. This is not a full
    migration tool: it never drops or rewrites data, and skips required
    columns and JSON/date types where a safe default cannot be inferred.

    注意（P2-24）：PostgreSQL 下本函数与 backup_before_upgrade 直接短路
    返回——PG 路径未验证，不要把它当作已验证的 PG 迁移；生产切 PG 前
    须先在 PG 上实测建表与增量列。
    """
    if not settings.DATABASE_URL.startswith('sqlite'):
        # PG 短路：未验证，见上文 docstring。
        return []
    changed = []
    with engine.begin() as connection:
        inspector = inspect(connection)
        tables = set(inspector.get_table_names())
        for table in Base.metadata.sorted_tables:
            if table.name not in tables:
                continue
            existing = {column['name'] for column in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                default = None
                nullable = column.nullable
                if column.default is not None and not column.default.is_callable:
                    default = column.default.arg
                if not isinstance(column.type, (Boolean, Integer, Float, String, Text)):
                    # Only fill simple scalar columns; never guess JSON or dates.
                    log.warning('迁移跳过 %s.%s：不支持的类型 %s（JSON/日期等不自动补列）',
                                table.name, column.name, type(column.type).__name__)
                    continue
                if not nullable and default is None:
                    # Never guess a value for a required field.
                    log.warning('迁移跳过 %s.%s：非空列且无默认值，无法安全补列',
                                table.name, column.name)
                    continue
                sql = 'ALTER TABLE "%s" ADD COLUMN "%s" %s' % (
                    table.name, column.name,
                    column.type.compile(dialect=engine.dialect),
                )
                if not nullable:
                    sql += ' NOT NULL'
                if default is not None:
                    literal = column.type.literal_processor(engine.dialect)(default)
                    sql += ' DEFAULT %s' % literal
                connection.execute(text(sql))
                changed.append('%s.%s' % (table.name, column.name))
    return changed


def ensure_indexes() -> list[str]:
    """Create indexes declared on models but missing on an existing database.

    `create_all` only creates indexes for tables it creates, so a database
    created before an index was added never gets it. Without the composite
    index on packet_index, linking packets to media streams degrades to a
    full scan per stream.
    """
    if not settings.DATABASE_URL.startswith('sqlite'):
        return []
    created = []
    with engine.begin() as connection:
        inspector = inspect(connection)
        tables = set(inspector.get_table_names())
        # 直接查 sqlite_master：SQLAlchemy 反射复合索引时会加表名前缀，
        # 与库里实际存的名字对不上，会导致每次启动都重复建索引。
        existing_indexes = {
            row[0] for row in connection.execute(text(
                "select name from sqlite_master where type='index'"))}
        for table in Base.metadata.sorted_tables:
            if table.name not in tables:
                continue
            existing_cols = {c['name'] for c in inspector.get_columns(table.name)}
            for index in table.indexes:
                if index.name in existing_indexes:
                    continue
                columns = [c.name for c in index.columns]
                if not columns:
                    continue
                if not set(columns) <= existing_cols:
                    # R4（R4-B-09）：双引号标识符在列不存在时会被 SQLite
                    # 当字符串字面量，建出无用的表达式索引还不报错。
                    # 缺列时跳过并告警，等 ensure_columns 补列后再建；
                    # init_db 里 ensure_columns 先跑，生产路径不受影响。
                    log.warning(
                        '跳过索引 %s.%s：缺少列 %s（先补列再建索引）',
                        table.name, index.name,
                        sorted(set(columns) - existing_cols))
                    continue
                connection.execute(text(
                    'CREATE INDEX IF NOT EXISTS "%s" ON "%s" (%s)'
                    % (index.name, table.name, ', '.join('"%s"' % c for c in columns))))
                existing_indexes.add(index.name)
                created.append('%s.%s' % (table.name, index.name))
        # R4（R3-P2-17）：清掉 PacketIndex 的旧单列索引。模型里的
        # index=True 已去掉（新库不再建），但旧库里已有的要在这里删。
        # 先建后删——只有替代复合索引已存在才删对应的单列索引；ssrc
        # 单列索引无任何查询使用（见 review-4-backend），直接删。
        # 删除失败只记警告，不影响启动；返回的 created 只含新建索引。
        legacy_packet_indexes = {
            'ix_packet_index_task_id': 'ix_packet_task_number',
            'ix_packet_index_packet_number': 'ix_packet_task_number',
            'ix_packet_index_timestamp': 'ix_packet_task_time',
            'ix_packet_index_source_ip': 'ix_packet_flow',
            'ix_packet_index_destination_ip': 'ix_packet_task_dstip',
            'ix_packet_index_call_id': 'ix_packet_task_callid',
            'ix_packet_index_session_id': 'ix_packet_task_session',
            'ix_packet_index_ssrc': None,
        }
        for legacy, replacement in legacy_packet_indexes.items():
            if legacy not in existing_indexes:
                continue
            if replacement is not None and replacement not in existing_indexes:
                continue
            try:
                connection.execute(text(
                    'DROP INDEX IF EXISTS "%s"' % legacy))
                existing_indexes.discard(legacy)
                log.info('删除旧单列索引 packet_index.%s', legacy)
            except Exception:
                log.warning('删除旧单列索引 packet_index.%s 失败',
                            legacy, exc_info=True)
    return created


def init_db():
    """Create missing tables, then add safe additive columns and indexes."""
    Base.metadata.create_all(engine)
    ensure_columns()
    ensure_indexes()


def backup_sqlite(path: Path, backup_dir: Path, marker: Path,
                  version: str, keep: int = 5) -> Path | None:
    """在应用版本变化前，用 SQLite 在线备份 API 复制现有数据库。"""
    path = Path(path)
    backup_dir = Path(backup_dir)
    marker = Path(marker)
    if not path.is_file():
        marker.write_text(version, encoding='utf-8')
        return None
    if marker.is_file() and marker.read_text(encoding='utf-8').strip() == version:
        return None

    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
    safe_version = ''.join(ch for ch in version if ch.isalnum() or ch in '.-_')
    target = backup_dir / f'analyzer-{safe_version}-{stamp}.db'
    with sqlite3.connect(path) as source, sqlite3.connect(target) as destination:
        source.backup(destination)
    marker.write_text(version, encoding='utf-8')
    for old in sorted(backup_dir.glob('analyzer-*.db'), reverse=True)[keep:]:
        try:
            old.unlink()
        except OSError:
            pass
    return target


def backup_before_upgrade() -> Path | None:
    if not settings.DATABASE_URL.startswith('sqlite:///'):
        return None
    from .. import __version__
    from .config import settings as current
    db_path = Path(current.DATABASE_URL.removeprefix('sqlite:///'))
    return backup_sqlite(
        db_path, current.BACKUP_DIR, current.DATA_DIR / 'db-version.txt',
        __version__,
    )


@contextmanager
def session_scope():
    db = SessionLocal()
    try:
        yield db
        # R3-P2-11：提交撞写锁时重试，而不是直接把锁冲突抛给调用方。
        retry_on_db_locked(db.commit)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_db():
    """FastAPI 依赖"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
