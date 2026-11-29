#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""索引迁移：已有数据库也要补上模型里新增的索引。"""
from __future__ import annotations

from sqlalchemy import create_engine, inspect, text

from app.core import db as db_module
from app.models.entities import PacketIndex


def _table_names(conn):
    return set(inspect(conn).get_table_names())


def test_ensure_indexes_creates_missing_composite_index(tmp_path):
    """老库没有 ix_packet_flow 时必须补建，否则报文回填退化为全表扫描。"""
    old_engine = db_module.engine
    target = create_engine('sqlite:///' + (tmp_path / 'old.db').as_posix())
    try:
        # 造一个"旧结构"的库：有 packet_index，但只有旧索引。
        with target.begin() as conn:
            conn.execute(text(
                'create table packet_index ('
                'id integer primary key, task_id integer, packet_number integer)'))
            conn.execute(text(
                'create index ix_packet_task_number on packet_index '
                '(task_id, packet_number)'))
        db_module.engine = target
        created = db_module.ensure_indexes()

        with target.connect() as conn:
            # 复合索引在 SQLAlchemy 里是 expression-based，反射不可靠，
            # 直接查 sqlite_master。
            names = {row[0] for row in conn.execute(text(
                "select name from sqlite_master where type='index' "
                "and tbl_name='packet_index'"))}
        assert 'ix_packet_flow' in names
        assert 'packet_index.ix_packet_flow' in created
    finally:
        db_module.engine = old_engine
        target.dispose()


def test_ensure_indexes_is_idempotent(tmp_path):
    old_engine = db_module.engine
    target = create_engine('sqlite:///' + (tmp_path / 'idem.db').as_posix())
    try:
        db_module.engine = target
        db_module.ensure_columns()
        db_module.ensure_indexes()
        second = db_module.ensure_indexes()
        assert second == []
    finally:
        db_module.engine = old_engine
        target.dispose()


def test_model_declares_flow_index():
    names = {idx.name for idx in PacketIndex.__table__.indexes}
    assert 'ix_packet_flow' in names


def test_ensure_indexes_skips_non_sqlite(monkeypatch):
    monkeypatch.setattr(db_module.settings, 'DATABASE_URL', 'postgresql+psycopg://x/y')
    assert db_module.ensure_indexes() == []
