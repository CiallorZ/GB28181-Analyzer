#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M05 / M06 会话查询与信令时序"""
from __future__ import annotations

import json
from collections import defaultdict
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..models.entities import (
    AnalysisTask, BusinessSession, DiagnosticEvent, MediaMetric, MediaStream,
    MediaStatus, SignalStatus, SipDialog, SipMessage, TaskStatus,
)
from ..schemas import task as S
from ..services import report
from ..services.analyzer import mask_sensitive_headers
from ..services.diagnosis import severity_order_clause

router = APIRouter(tags=['sessions'])


def _session_dialogs(db: Session, session_id: int) -> list[SipDialog]:
    """会话名下已入库的 Dialog（按 SipDialog.session_id 关联）。"""
    return list(db.scalars(
        select(SipDialog).where(SipDialog.session_id == session_id)
        .order_by(SipDialog.id)).all())


def _session_sip_stmt(db: Session, row: BusinessSession,
                      dialogs: list[SipDialog] | None = None):
    """会话 SIP 证据范围的 select 语句（不执行），供分页/计数复用。

    精确路径：只取 dialog_id 属于本会话 Dialog 的报文 —— 同一 Call-ID
    分叉出多个 Dialog 时，各 Dialog 的独有报文互不串扰。
    兜底路径：dialog_id 为空的报文（解析时未能归属 Dialog，或旧库行）
    只有同时满足下面两条之一才按 Call-ID 补入：
      * 是创建 Dialog 前的请求（To-Tag 为空，如 INVITE），属于分叉前
        的共享报文，不专属于任一 Dialog；无 To-Tag 的响应（如 100
        Trying）不属于此类，不补入；
      * 其 To-Tag 与本会话某个 Dialog 一致，或该 Call-ID 在本任务内
        只对应一个 Dialog（无分叉，不会错归属）。
    若会话名下没有任何 Dialog 行（旧库），退回原 Call-ID 查询，
    保持与旧数据的兼容。
    """
    call_ids = row.call_ids or []
    if dialogs is None:
        dialogs = _session_dialogs(db, row.id)
    base = (select(SipMessage)
            .where(SipMessage.task_id == row.task_id)
            .order_by(SipMessage.timestamp, SipMessage.id))
    if not dialogs:
        if not call_ids:
            return base.where(False)
        return base.where(SipMessage.call_id.in_(call_ids))
    dialog_ids = [d.id for d in dialogs]
    dialog_tags = {d.to_tag for d in dialogs if d.to_tag}
    forked = set(db.scalars(
        select(SipDialog.call_id)
        .where(SipDialog.task_id == row.task_id)
        .group_by(SipDialog.call_id)
        .having(func.count(SipDialog.id) > 1)).all())
    safe_call_ids = [c for c in call_ids if c not in forked]
    tag_ok = [and_(SipMessage.is_request.is_(True),
                   or_(SipMessage.to_tag.is_(None), SipMessage.to_tag == ''))]
    if dialog_tags:
        tag_ok.append(SipMessage.to_tag.in_(dialog_tags))
    if safe_call_ids:
        tag_ok.append(SipMessage.call_id.in_(safe_call_ids))
    fallback = and_(
        SipMessage.dialog_id.is_(None),
        SipMessage.call_id.in_(call_ids),
        or_(*tag_ok),
    )
    return base.where(or_(
        SipMessage.dialog_id.in_(dialog_ids), fallback))


def _session_sip_messages(db: Session, row: BusinessSession,
                          dialogs: list[SipDialog] | None = None
                          ) -> list[SipMessage]:
    """会话 SIP 证据范围：Dialog 隔离，时序 / 检查器 / 会话导出共用。

    导出与报告需要全量，走这里；分页读取走 _session_sip_stmt。
    """
    return list(db.scalars(_session_sip_stmt(db, row, dialogs)).all())


@router.get('/tasks/{task_id}/sessions', response_model=S.SessionList)
def list_sessions(task_id: int, page: int = 1, page_size: int = 20,
                  signal_status: str | None = None,
                  media_status: str | None = None,
                  device_id: str | None = None,
                  db: Session = Depends(get_db)):
    """会话列表。分页：page 从 1 起，page_size 上限 200（P2-1 各端上限
    保持现状）。signal_status / media_status 用枚举校验，无效值返回
    400 并提示可选值（P2-3）。"""
    page = max(1, page)
    page_size = min(200, max(1, page_size))
    if signal_status is not None and signal_status not in {s.value for s in SignalStatus}:
        raise HTTPException(
            400, '无效的信令状态，可选：%s'
            % '、'.join(s.value for s in SignalStatus))
    if media_status is not None and media_status not in {s.value for s in MediaStatus}:
        raise HTTPException(
            400, '无效的媒体状态，可选：%s'
            % '、'.join(s.value for s in MediaStatus))

    stmt = select(BusinessSession).where(BusinessSession.task_id == task_id)
    if signal_status:
        stmt = stmt.where(BusinessSession.signal_status == signal_status)
    if media_status:
        stmt = stmt.where(BusinessSession.media_status == media_status)
    if device_id:
        stmt = stmt.where(BusinessSession.device_id.contains(device_id))

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(BusinessSession.start_time)
        .offset((page - 1) * page_size).limit(page_size)).all()

    return S.SessionList(total=total, page=page, page_size=page_size,
                         items=[S.SessionBrief.model_validate(r) for r in rows])


@router.get('/sessions/{session_id}', response_model=S.SessionDetail)
def get_session(session_id: int, db: Session = Depends(get_db)):
    row = db.get(BusinessSession, session_id)
    if not row:
        raise HTTPException(404, '会话不存在')
    return S.SessionDetail.model_validate(row)


@router.get('/sessions/{session_id}/source')
def session_source(session_id: int, db: Session = Depends(get_db)):
    task_id = db.scalar(select(BusinessSession.task_id).where(BusinessSession.id == session_id))
    if task_id is None:
        raise HTTPException(404, '会话不存在')
    return {'task_id': task_id}


@router.get('/sessions/{session_id}/sip')
def session_sip(session_id: int, page: int = 1, page_size: int = 500,
                db: Session = Depends(get_db)):
    """会话关联的 SIP 消息（M06 时序图数据源）

    证据范围与 /timeline、会话导出共用 _session_sip_messages：
    按 Dialog 隔离，同一 Call-ID 分叉时独有报文不串会话。

    R3-P1-09：分页返回，page_size 上限 500（与前端 SipView 的
    MESSAGE_ROW_LIMIT 封顶对齐）；默认取前 500 条，旧前端不传参时
    行为不变。导出（/report）保持全量，不走这里。
    """
    page = max(1, page)
    page_size = min(500, max(1, page_size))
    row = db.get(BusinessSession, session_id)
    if not row:
        raise HTTPException(404, '会话不存在')

    dialogs = _session_dialogs(db, session_id)
    if not dialogs and not (row.call_ids or []):
        return {'items': [], 'dialog_ids': [], 'total': 0,
                'page': page, 'page_size': page_size,
                'note': '该会话未关联到 SIP 消息'}

    stmt = _session_sip_stmt(db, row, dialogs)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    msgs = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()

    items = []
    for m in msgs:
        items.append({
            'id': m.id,
            'packet_id': m.packet_id,
            'timestamp': m.timestamp,
            'is_request': m.is_request,
            'method': m.method,
            'status_code': m.status_code,
            'call_id': m.call_id,
            'dialog_id': m.dialog_id,
            'from_tag': m.from_tag,
            'to_tag': m.to_tag,
            'cseq': ('%s %s' % (m.cseq_number, m.cseq_method)
                     if m.cseq_number is not None else None),
            'source_ip': m.source_ip,
            'source_port': m.source_port,
            'destination_ip': m.destination_ip,
            'destination_port': m.destination_port,
            'gb_command': m.gb_command,
            'device_id': m.device_id,
            'sdp': m.sdp,
            # P1-6：旧库里已入库的鉴权头在输出时再打码一次（新入库的
            # 已在 analyzer._load_sip 打码，这里是纵深防御）。
            'headers': mask_sensitive_headers(m.headers),
            'body_preview': (m.body or '')[:400],
        })
    return {'items': items, 'dialog_ids': [d.id for d in dialogs],
            'total': total, 'page': page, 'page_size': page_size}


@router.get('/sessions/{session_id}/report')
def session_report(session_id: int,
                   format: Literal['md', 'json'] = 'md',
                   db: Session = Depends(get_db)):
    """会话级导出（P1 产品走查 v1.4.6）：只含本会话的证据范围。

    与 /sip、/timeline 共用 _session_sip_messages 的 Dialog 隔离查询，
    所以两场会话只有一场异常时，导出该会话得到正确的结论与帧号。
    只含结构化字段，不带原始报文头 / 正文，Authorization 从不进入导出。
    任务级报告仍在 /tasks/{task_id}/report。
    """
    row = db.get(BusinessSession, session_id)
    if not row:
        raise HTTPException(404, '会话不存在')
    task = db.get(AnalysisTask, row.task_id)
    if not task or task.status != TaskStatus.COMPLETED:
        raise HTTPException(409, '任务尚未完成分析，暂不能导出报告')

    file = task.files[0] if task.files else None
    dialogs = _session_dialogs(db, session_id)
    messages = _session_sip_messages(db, row, dialogs)
    streams = db.scalars(
        select(MediaStream).where(MediaStream.session_id == session_id)
        .order_by(MediaStream.id)).all()
    diagnostics = db.scalars(
        select(DiagnosticEvent)
        .where(DiagnosticEvent.session_id == session_id)
        .order_by(severity_order_clause(DiagnosticEvent.severity),
                  DiagnosticEvent.id)).all()

    if format == 'json':
        payload = report.build_session_payload(
            task, file, row, dialogs, messages, streams, diagnostics)
        return Response(
            json.dumps(payload, ensure_ascii=False, indent=2),
            media_type='application/json; charset=utf-8',
            headers={'Content-Disposition':
                     'attachment; filename="gb28181-session-%d.json"'
                     % session_id})
    md = report.build_session_markdown(
        task, file, row, dialogs, messages, streams, diagnostics)
    return Response(
        md, media_type='text/markdown; charset=utf-8',
        headers={'Content-Disposition':
                 'attachment; filename="gb28181-session-%d.md"' % session_id})


@router.get('/sessions/{session_id}/timeline')
def session_timeline(session_id: int, page: int = 1, page_size: int = 30,
                     db: Session = Depends(get_db)):
    """会话时间线：SIP 消息 + 媒体关键事件（M06 要求）

    R3-P1-09：默认 30 条；“显示全部”改为分页追加（前端按 page 逐页
    取），不再一次全量。SIP 只取到本页末尾为止的最早 page*page_size
    条：合并排序后的前 page*page_size 项只可能含这些 SIP（其余 SIP
    的时间戳都不比它们早）与全部媒体/诊断事件，所以切片精确；
    total 为 SIP 总数 + 媒体事件数 + 有时间的诊断事件数。
    """
    page = max(1, page)
    page_size = min(500, max(1, page_size))
    row = db.get(BusinessSession, session_id)
    if not row:
        raise HTTPException(404, '会话不存在')

    events = []

    # SIP 消息（与 /sip、会话导出同一证据范围：Dialog 隔离）
    sip_stmt = _session_sip_stmt(db, row)
    sip_total = db.scalar(select(func.count()).select_from(sip_stmt.subquery())) or 0
    for m in db.scalars(sip_stmt.limit(page * page_size)).all():
        label = m.method if m.is_request else str(m.status_code or '')
        events.append({
            'type': 'sip',
            'timestamp': m.timestamp,
            'label': label,
            'detail': ('%s → %s' % (m.source_ip, m.destination_ip)),
            'packet_id': m.packet_id,
            'session_message_id': m.id,
            'dialog_id': m.dialog_id,
            'severity': 'normal',
        })

    # 媒体事件
    streams = db.scalars(
        select(MediaStream).where(MediaStream.session_id == session_id)).all()
    media_events = 0
    for st in streams:
        ssrc = f'{st.ssrc:08x}' if st.ssrc is not None else '未知'
        events.append({
            'type': 'media',
            'timestamp': st.start_time,
            'label': 'RTP 首包',
            'detail': f'SSRC={ssrc} {st.transport}',
            'stream_id': st.id,
            'severity': 'normal',
        })
        events.append({
            'type': 'media',
            'timestamp': st.end_time,
            'label': 'RTP 末包',
            'detail': f'SSRC={ssrc}',
            'stream_id': st.id,
            'severity': 'normal',
        })
        media_events += 2
    # 诊断事件
    diag_events = 0
    for d in db.scalars(
            select(DiagnosticEvent)
            .where(DiagnosticEvent.session_id == session_id)).all():
        if d.timestamp is None:
            continue
        events.append({
            'type': 'diagnostic',
            'timestamp': d.timestamp,
            'label': d.title,
            'detail': d.description[:160],
            'rule_id': d.rule_id,
            'severity': d.severity,
            'diagnostic_id': d.id,
            'related_packet_ids': d.related_packet_ids or [],
        })
        diag_events += 1

    events = [e for e in events if e.get('timestamp') is not None]
    events.sort(key=lambda e: e['timestamp'])
    total = sip_total + media_events + diag_events
    page_items = events[(page - 1) * page_size:page * page_size]
    return {'items': page_items, 'session_id': session_id,
            'total': total, 'page': page, 'page_size': page_size}


@router.get('/sessions/{session_id}/media', response_model=S.StreamList)
def session_media(session_id: int, db: Session = Depends(get_db)):
    rows = db.scalars(
        select(MediaStream).where(MediaStream.session_id == session_id)
        .order_by(MediaStream.start_time)).all()
    return S.StreamList(total=len(rows),
                        items=_without_frame_index(
                            [S.StreamOut.model_validate(r) for r in rows]))


@router.get('/sessions/{session_id}/metrics')
def session_metrics(session_id: int,
                    stream_id: Annotated[list[int] | None, Query(max_length=12)] = None,
                    max_points: int = Query(1200, ge=1, le=10000),
                    db: Session = Depends(get_db)):
    """媒体指标时间序列（M07-04 图表数据）

    R3-P1-11：max_points 默认 1,200 点/流，超限按时间桶聚合降采样；
    单次最多 12 条流（与 task_metrics 同口径），会话流数超限且未用
    stream_id 筛选时报 422，提示按流筛选。

    R5-B-05：不存在的会话先报 404（与 session_sip 同款守卫），不再
    返回 200 空列表。
    """
    if db.get(BusinessSession, session_id) is None:
        raise HTTPException(404, '会话不存在')
    streams = db.scalars(
        select(MediaStream).where(MediaStream.session_id == session_id)
        .order_by(MediaStream.id)).all()
    if stream_id is not None:
        wanted = set(stream_id)
        streams = [s for s in streams if s.id in wanted]
    elif len(streams) > 12:
        raise HTTPException(
            422, '该会话共 %d 条媒体流，超过单次返回上限 12 条，'
                 '请用 stream_id 参数按流筛选' % len(streams))
    return {'items': _metric_series(db, streams, max_points=max_points)}


@router.get('/tasks/{task_id}/media-metrics')
def task_metrics(task_id: int, stream_id: Annotated[list[int], Query(min_length=1, max_length=12)],
                 max_points: int = Query(1200, ge=1, le=10000),
                 db: Session = Depends(get_db)):
    """批量读取总览趋势，包含尚未关联到信令的 RTP 流。

    R3-P1-11：max_points 默认 1,200 点/流，超限按时间桶聚合降采样。
    """
    streams = db.scalars(select(MediaStream).where(
        MediaStream.task_id == task_id, MediaStream.id.in_(stream_id),
    ).order_by(MediaStream.id)).all()
    return {'items': _metric_series(db, streams, max_points=max_points)}


def _downsample_points(points: list[dict], max_points: int):
    """时间桶聚合降采样（R3-P1-11）。

    1 小时流 = 3,600 点/流，12 流同图约 43,000 点；ECharts 无 sampling
    时逐点渲染会卡。点数超限时按时间分桶，桶内取时间与值的均值，
    保留趋势形状；返回 (points, downsampled)。
    """
    if len(points) <= max_points:
        return points, False
    t0 = points[0]['t']
    t1 = points[-1]['t']
    if t1 <= t0:
        return points[:max_points], True
    buckets: dict[int, list] = {}
    span = t1 - t0
    for p in points:
        idx = min(max_points - 1, int((p['t'] - t0) / span * max_points))
        buckets.setdefault(idx, []).append(p)
    out = [{'t': sum(i['t'] for i in items) / len(items),
            'v': sum(i['v'] for i in items) / len(items)}
           for items in (buckets[i] for i in sorted(buckets))]
    return out, True


def _metric_series(db: Session, streams, max_points: int = 1200):
    if not streams:
        return []
    metrics_by_stream = defaultdict(list)
    stmt = (
        select(MediaMetric.stream_id, MediaMetric.timestamp, MediaMetric.bitrate, MediaMetric.jitter)
        .where(MediaMetric.stream_id.in_([stream.id for stream in streams]))
        .order_by(MediaMetric.stream_id, MediaMetric.timestamp, MediaMetric.id)
    )
    for row in db.execute(stmt):
        metrics_by_stream[row.stream_id].append(row)

    out = []
    for st in streams:
        metrics = metrics_by_stream[st.id]
        bitrate, bitrate_down = _downsample_points(
            [{'t': m.timestamp, 'v': m.bitrate}
             for m in metrics if m.bitrate is not None],
            max_points)
        jitter, jitter_down = _downsample_points(
            [{'t': m.timestamp, 'v': m.jitter}
             for m in metrics if m.jitter is not None],
            max_points)
        out.append({
            'stream_id': st.id,
            'ssrc': f'{st.ssrc:08x}' if st.ssrc is not None else None,
            'transport': st.transport,
            'clock_rate': st.clock_rate,
            'bitrate_series': bitrate,
            'jitter_series': jitter,
            # 降采样后为真：前端可据此提示“已按时间聚合降采样”。
            'downsampled': bitrate_down or jitter_down,
            'extra': st.extra or {},
        })
    return out


@router.get('/sessions/{session_id}/diagnostics',
            response_model=S.DiagnosticList)
def session_diagnostics(session_id: int, page: int = 1, page_size: int = 50,
                        db: Session = Depends(get_db)):
    """会话诊断。P2-1：加分页（page 从 1 起，page_size 上限 200，
    与任务诊断列表一致），不再全量返回。"""
    page = max(1, page)
    page_size = min(200, max(1, page_size))
    stmt = (select(DiagnosticEvent)
            .where(DiagnosticEvent.session_id == session_id)
            .order_by(severity_order_clause(DiagnosticEvent.severity),
                      DiagnosticEvent.timestamp))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return S.DiagnosticList(
        total=total, page=page, page_size=page_size,
        items=[S.DiagnosticOut.model_validate(r) for r in rows])

# ---------------------------------------------------------------
# 任务级媒体流（M07）
# ---------------------------------------------------------------
def _without_frame_index(items):
    """帧索引只在媒体质量接口按需返回，避免工作台/会话列表被大数组拖慢。"""
    for item in items:
        extra = getattr(item, 'extra', None)
        if isinstance(extra, dict):
            extra.pop('frame_index', None)
    return items


@router.get('/tasks/{task_id}/media', response_model=S.StreamList)
def task_media(task_id: int, page: int = 1, page_size: int = 50,
               only_rebuilt: bool = False,
               db: Session = Depends(get_db)):
    """按任务列出所有媒体流

    为什么需要这个接口：
      有些抓包只有媒体没有信令（例如纯 RTP 码流包），
      这些流无法关联到业务会话（session_id 为空）。
      如果前端只按会话取流，这类包就完全看不到结果。
      这里提供任务级视图，让「无信令但有媒体」的场景也能展示。

    P2-1：加分页（page 从 1 起，page_size 上限 200），不再全量返回。
    """
    page = max(1, page)
    page_size = min(200, max(1, page_size))
    stmt = select(MediaStream).where(MediaStream.task_id == task_id)
    if only_rebuilt:
        stmt = stmt.where(MediaStream.rebuilt_path.isnot(None))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(MediaStream.packet_count.desc(), MediaStream.id)
                      .offset((page - 1) * page_size).limit(page_size)).all()
    return S.StreamList(total=total, page=page, page_size=page_size,
                        items=_without_frame_index(
                            [S.StreamOut.model_validate(r) for r in rows]))


@router.get('/tasks/{task_id}/media-quality')
def task_media_quality(task_id: int, db: Session = Depends(get_db)):
    """One task-scoped read of streams and one ordered read of their chart points."""
    st = MediaStream
    rows = db.execute(select(
        st.id, st.session_id, st.ssrc, st.transport, st.start_time, st.packet_count, st.byte_count,
        st.avg_bitrate, st.jitter_avg, st.jitter_max, st.seq_gap_packets,
        st.out_of_order_count, st.duplicate_count, st.max_gap, st.duration, st.extra,
        st.source_port, st.destination_port, st.codec, st.width, st.height,
        st.frame_count, st.rebuild_error,
        st.rebuilt_path.is_not(None).label('has_rebuilt_video'),
    ).where(st.task_id == task_id).order_by(st.packet_count.desc(), st.id)).mappings()
    streams = {}
    for row in rows:
        item = dict(row)
        extra = item.pop('extra') or {}
        item['gaps'] = extra.get('seq_gap_events', [])
        item['extra'] = {key: extra[key] for key in ('rtcp', 'rebuild', 'frame_index') if key in extra}
        item.update(bitrate=[], jitter=[])
        streams[item['id']] = item
    if streams:
        m = MediaMetric
        points = select(m.stream_id, m.timestamp, m.bitrate, m.jitter).join(
            st, st.id == m.stream_id).where(st.task_id == task_id).order_by(
            m.stream_id, m.timestamp, m.id)
        for stream_id, timestamp, bitrate, jitter in db.execute(points):
            if bitrate is not None:
                streams[stream_id]['bitrate'].append((timestamp, bitrate))
            if jitter is not None:
                streams[stream_id]['jitter'].append((timestamp, jitter))
    return {'items': list(streams.values())}


@router.get('/tasks/{task_id}/media-stats')
def task_media_stats(task_id: int, db: Session = Depends(get_db)):
    """媒体流统计（用于概览展示）"""
    rows = db.scalars(
        select(MediaStream).where(MediaStream.task_id == task_id)).all()
    if not rows:
        return {
            'total': 0, 'rebuilt': 0, 'total_packets': 0,
            'total_bitrate': 0, 'avg_jitter': None,
            'resolutions': {}, 'codecs': {},
            'has_signal': False,
        }

    rebuilt = [r for r in rows if r.rebuilt_path]
    brs = [r.avg_bitrate for r in rows if r.avg_bitrate is not None]
    jts = [r.jitter_avg for r in rows if r.jitter_avg is not None]

    res = {}
    for r in rows:
        if r.width and r.height:
            k = '%dx%d' % (r.width, r.height)
            res[k] = res.get(k, 0) + 1

    codecs = {}
    for r in rows:
        if r.codec:
            codecs[r.codec] = codecs.get(r.codec, 0) + 1

    # 是否有信令（决定前端如何展示）
    from ..models.entities import SipMessage
    sip_count = db.scalar(
        select(func.count()).select_from(SipMessage)
        .where(SipMessage.task_id == task_id)) or 0

    return {
        'total': len(rows),
        'rebuilt': len(rebuilt),
        'total_packets': sum(r.packet_count for r in rows),
        'total_bitrate': round(sum(brs), 1) if brs else 0,
        'avg_jitter': round(sum(jts) / len(jts), 2) if jts else None,
        'resolutions': res,
        'codecs': codecs,
        'has_signal': sip_count > 0,
        'sip_count': sip_count,
    }
