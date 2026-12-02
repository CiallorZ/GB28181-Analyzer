#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""索引迁移：已有数据库也要补上模型里新增的索引。"""
from __future__ import annotations

from sqlalchemy import create_engine, inspect, text

from app.core import db as db_module
from app.models.entities import Base, PacketIndex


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
        # R4：先补列再建索引。旧表只有 3 列时直接建 ix_packet_flow 会
        # 因 SQLite 双引号回退（缺失标识符当字符串字面量）建出无用的
        # 表达式索引还不报错；生产 init_db 里 ensure_columns 先跑，
        # 测试也要走同一顺序才算真验证。
        db_module.ensure_columns()
        created = db_module.ensure_indexes()

        with target.connect() as conn:
            # 复合索引在 SQLAlchemy 里是 expression-based，反射不可靠，
            # 直接查 sqlite_master。
            names = {row[0] for row in conn.execute(text(
                "select name from sqlite_master where type='index' "
                "and tbl_name='packet_index'"))}
            # 键列必须都是真实列（cid >= 0），不是表达式（cid == -2）。
            xinfo = list(conn.execute(
                text('PRAGMA index_xinfo(ix_packet_flow)')))
        assert 'ix_packet_flow' in names
        assert all(row[1] >= 0 and row[2] for row in xinfo if row[5] == 1), xinfo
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


# ---------------------------------------------------------------
# R3-P1-08：call_id / session_id / dialog_id 复合索引
# ---------------------------------------------------------------
def test_model_declares_r3_p1_08_indexes():
    """模型必须声明 R3-P1-08 的三个复合索引，否则旧库补建无从谈起。"""
    from app.models.entities import SipMessage

    packet_names = {idx.name for idx in PacketIndex.__table__.indexes}
    assert 'ix_packet_task_callid' in packet_names
    assert 'ix_packet_task_session' in packet_names
    sip_names = {idx.name for idx in SipMessage.__table__.indexes}
    assert 'ix_sip_task_dialog' in sip_names


def test_ensure_indexes_creates_r3_p1_08_indexes(tmp_path):
    """旧库只有旧索引时，ensure_indexes 必须把三个新索引补建出来。"""
    old_engine = db_module.engine
    target = create_engine('sqlite:///' + (tmp_path / 'old-r3.db').as_posix())
    try:
        with target.begin() as conn:
            conn.execute(text(
                'create table packet_index ('
                'id integer primary key, task_id integer, packet_number integer, '
                'call_id text, session_id integer)'))
            conn.execute(text(
                'create table sip_message ('
                'id integer primary key, task_id integer, timestamp real, '
                'dialog_id integer)'))
        db_module.engine = target
        created = db_module.ensure_indexes()

        with target.connect() as conn:
            packet_names = {row[0] for row in conn.execute(text(
                "select name from sqlite_master where type='index' "
                "and tbl_name='packet_index'"))}
            sip_names = {row[0] for row in conn.execute(text(
                "select name from sqlite_master where type='index' "
                "and tbl_name='sip_message'"))}
        assert 'ix_packet_task_callid' in packet_names
        assert 'ix_packet_task_session' in packet_names
        assert 'ix_sip_task_dialog' in sip_names
        assert 'packet_index.ix_packet_task_callid' in created
        assert 'packet_index.ix_packet_task_session' in created
        assert 'sip_message.ix_sip_task_dialog' in created
    finally:
        db_module.engine = old_engine
        target.dispose()


def test_explain_uses_r3_p1_08_indexes():
    """EXPLAIN QUERY PLAN 实测：task+call_id / task+session_id /
    task+dialog_id 必须走新复合索引，不再扫全任务再逐行过滤。

    仿照 review-3 §五 #6 的做法：3 任务 × 500 行 + ANALYZE。
    """
    from app.models.entities import SipMessage

    engine = create_engine('sqlite://')
    try:
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(PacketIndex.__table__.insert(), [
                {'task_id': t, 'file_id': 1, 'packet_number': i,
                 'call_id': 'call-%d-%d' % (t, i % 50),
                 'session_id': i % 20, 'protocol': 'SIP'}
                for t in range(1, 4) for i in range(500)])
            conn.execute(SipMessage.__table__.insert(), [
                {'task_id': t, 'timestamp': float(i), 'dialog_id': i % 100}
                for t in range(1, 4) for i in range(500)])
            conn.execute(text('ANALYZE'))
        with engine.connect() as conn:
            cases = [
                ('ix_packet_task_callid',
                 "select count(*) from packet_index "
                 "where task_id=2 and call_id='call-2-7'"),
                ('ix_packet_task_session',
                 "select count(*) from packet_index "
                 "where task_id=2 and session_id=5"),
                ('ix_sip_task_dialog',
                 "select count(*) from sip_message "
                 "where task_id=2 and dialog_id=7"),
            ]
            for index_name, query in cases:
                plan = ' '.join(row[3] for row in conn.execute(
                    text('EXPLAIN QUERY PLAN ' + query)))
                assert ('USING COVERING INDEX %s' % index_name) in plan, plan
    finally:
        engine.dispose()


# ---------------------------------------------------------------
# R4（R3-P2-17）：目的 IP / 时间范围复合索引 + 旧单列索引清理
# ---------------------------------------------------------------
LEGACY_PACKET_INDEXES = [
    'ix_packet_index_task_id', 'ix_packet_index_packet_number',
    'ix_packet_index_timestamp', 'ix_packet_index_source_ip',
    'ix_packet_index_destination_ip', 'ix_packet_index_call_id',
    'ix_packet_index_ssrc', 'ix_packet_index_session_id',
]

EXPECTED_PACKET_INDEXES = {
    'ix_packet_task_number', 'ix_packet_task_protocol',
    'ix_packet_task_srcport', 'ix_packet_task_dstport',
    'ix_packet_task_callid', 'ix_packet_task_session',
    'ix_packet_flow', 'ix_packet_task_dstip', 'ix_packet_task_time',
}


def test_model_declares_r4_p2_17_indexes():
    """模型声明 dstip/time 复合索引，且 PacketIndex 不再有单列索引。"""
    names = {idx.name for idx in PacketIndex.__table__.indexes}
    assert names == EXPECTED_PACKET_INDEXES, names
    assert 'ix_packet_task_dstip' in names
    assert 'ix_packet_task_time' in names
    assert all(not col.index for col in PacketIndex.__table__.columns)


def test_ensure_indexes_drops_legacy_single_column_indexes(tmp_path):
    """旧库：8 个单列索引还在时，ensure_indexes 建好复合索引后删掉它们。"""
    old_engine = db_module.engine
    target = create_engine('sqlite:///' + (tmp_path / 'old-r4.db').as_posix())
    try:
        Base.metadata.create_all(target)
        with target.begin() as conn:
            for legacy in LEGACY_PACKET_INDEXES:
                col = legacy.removeprefix('ix_packet_index_')
                conn.execute(text(
                    'CREATE INDEX "%s" ON packet_index ("%s")'
                    % (legacy, col)))
        db_module.engine = target
        created = db_module.ensure_indexes()
        with target.connect() as conn:
            names = {row[0] for row in conn.execute(text(
                "select name from sqlite_master where type='index' "
                "and tbl_name='packet_index'"))}
        assert not (set(LEGACY_PACKET_INDEXES) & names), names
        assert EXPECTED_PACKET_INDEXES <= names, names
        assert created == [], created  # 复合索引本来就有，只删旧索引
        # 幂等：第二遍无事可做。
        assert db_module.ensure_indexes() == []
    finally:
        db_module.engine = old_engine
        target.dispose()


def test_explain_uses_r4_p2_17_indexes():
    """EXPLAIN QUERY PLAN 实测：task+目的 IP / task+时间范围走新复合索引。"""
    engine = create_engine('sqlite://')
    try:
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(PacketIndex.__table__.insert(), [
                {'task_id': t, 'file_id': 1, 'packet_number': i,
                 'timestamp': float(i % 1000),
                 'destination_ip': '10.0.0.%d' % (i % 50),
                 'protocol': 'RTP'}
                for t in range(1, 4) for i in range(500)])
            conn.execute(text('ANALYZE'))
        with engine.connect() as conn:
            cases = [
                ('ix_packet_task_dstip',
                 "select count(*) from packet_index "
                 "where task_id=2 and destination_ip='10.0.0.7'"),
                ('ix_packet_task_time',
                 "select count(*) from packet_index "
                 "where task_id=2 and timestamp >= 100 and timestamp < 200"),
            ]
            for index_name, query in cases:
                plan = ' '.join(row[3] for row in conn.execute(
                    text('EXPLAIN QUERY PLAN ' + query)))
                assert ('USING COVERING INDEX %s' % index_name) in plan, plan
    finally:
        engine.dispose()
