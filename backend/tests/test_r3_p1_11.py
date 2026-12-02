#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R3-P1-11：码率序列封顶降采样 + 会话级流数上限。"""
from __future__ import annotations

from app.models.entities import BusinessSession, MediaMetric, MediaStream


def _seed_metrics(db, task, session_id=None, n_points=10, n_streams=1):
    """n_streams 条流，每条 n_points 个码率点（t=0..n-1，v=100+t）。"""
    streams = []
    for k in range(n_streams):
        st = MediaStream(task_id=task.id, session_id=session_id, ssrc=k + 1,
                         start_time=0, end_time=float(n_points))
        db.add(st)
        db.flush()
        db.add_all([
            MediaMetric(stream_id=st.id, timestamp=float(t),
                        bitrate=100.0 + t, jitter=float(t))
            for t in range(n_points)])
        streams.append(st)
    db.commit()
    return streams


def test_task_metrics_downsamples_over_max_points(client, db, make_task):
    """默认 1,200 点/流：2,500 点的流降采样到 1,200 桶，
    首桶 t=1.0、v=101.0，末桶 t=2498.0、v=2598.0。"""
    task = make_task()
    streams = _seed_metrics(db, task, n_points=2500)

    r = client.get(f'/api/v1/tasks/{task.id}/media-metrics',
                   params=[('stream_id', streams[0].id)])
    assert r.status_code == 200
    item, = r.json()['items']
    assert len(item['bitrate_series']) == 1200
    assert item['downsampled'] is True
    assert item['bitrate_series'][0] == {'t': 1.0, 'v': 101.0}
    assert item['bitrate_series'][-1] == {'t': 2498.0, 'v': 2598.0}


def test_task_metrics_downsample_exact(client, db, make_task):
    """用真实流 id 查：max_points=10 时 25 点降为 10 桶，
    每桶 2~3 个点取均值；downsampled 为真。"""
    task = make_task()
    streams = _seed_metrics(db, task, n_points=25)

    r = client.get(f'/api/v1/tasks/{task.id}/media-metrics',
                   params=[('stream_id', streams[0].id),
                           ('max_points', 10)])
    assert r.status_code == 200
    item, = r.json()['items']
    assert len(item['bitrate_series']) == 10
    assert item['downsampled'] is True
    # 首桶含 t=0,1,2：均值 t=1.0、v=101.0；末桶含 t=22,23,24：t=23.0。
    assert item['bitrate_series'][0] == {'t': 1.0, 'v': 101.0}
    assert item['bitrate_series'][-1] == {'t': 23.0, 'v': 123.0}
    assert item['bitrate_series'] == sorted(
        item['bitrate_series'], key=lambda p: p['t'])


def test_task_metrics_under_limit_untouched(client, db, make_task):
    """点数未超限时原样返回，downsampled 为假。"""
    task = make_task()
    streams = _seed_metrics(db, task, n_points=5)

    r = client.get(f'/api/v1/tasks/{task.id}/media-metrics',
                   params=[('stream_id', streams[0].id)])
    assert r.status_code == 200
    item, = r.json()['items']
    assert item['bitrate_series'] == [
        {'t': float(t), 'v': 100.0 + t} for t in range(5)]
    assert item['downsampled'] is False


def test_session_metrics_rejects_over_12_streams_without_filter(client, db, make_task):
    """会话 13 条流且未传 stream_id 时报 422，提示按流筛选；
    传 stream_id 后只返回选中的流。"""
    task = make_task()
    session = BusinessSession(task_id=task.id, session_type='live')
    db.add(session)
    db.flush()
    streams = _seed_metrics(db, task, session_id=session.id,
                            n_points=2, n_streams=13)

    r = client.get(f'/api/v1/sessions/{session.id}/metrics')
    assert r.status_code == 422
    assert '12' in r.json()['error']
    assert 'stream_id' in r.json()['error']

    r = client.get(f'/api/v1/sessions/{session.id}/metrics',
                   params=[('stream_id', streams[0].id),
                           ('stream_id', streams[1].id)])
    assert r.status_code == 200
    assert {item['stream_id'] for item in r.json()['items']} == {
        streams[0].id, streams[1].id}


def test_session_metrics_12_streams_ok(client, db, make_task):
    """12 条流正好在上限内，不报错。"""
    task = make_task()
    session = BusinessSession(task_id=task.id, session_type='live')
    db.add(session)
    db.flush()
    _seed_metrics(db, task, session_id=session.id,
                  n_points=1, n_streams=12)

    r = client.get(f'/api/v1/sessions/{session.id}/metrics')
    assert r.status_code == 200
    assert len(r.json()['items']) == 12
