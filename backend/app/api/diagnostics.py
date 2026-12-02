#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M09 诊断查询 / M12 报文查看"""
from __future__ import annotations

import binascii
import copy
import os
import subprocess
from collections import OrderedDict
from xml.etree import ElementTree

from fastapi import APIRouter, Depends, HTTPException
from pydantic import FiniteFloat
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.db import get_db
from ..models.entities import (AnalysisTask, DiagnosticEvent, DiagnosticSeverity,
                               PacketIndex)
from ..parsers import capture
from ..services.diagnosis import RULES, severity_order_clause
from ..schemas import task as S

router = APIRouter(tags=['diagnostics'])


@router.get('/tasks/{task_id}/diagnostics', response_model=S.DiagnosticList)
def list_diagnostics(task_id: int, page: int = 1, page_size: int = 50,
                     severity: str | None = None,
                     rule_id: str | None = None,
                     db: Session = Depends(get_db)):
    """诊断列表。分页：page 从 1 起，page_size 上限 200（P2-1 各端上限
    保持现状）。severity / rule_id 用枚举校验，无效值返回 400 并提示
    可选值（P2-3），不再静默返回空列表。"""
    page = max(1, page)
    page_size = min(200, max(1, page_size))
    if severity is not None and severity not in {s.value for s in DiagnosticSeverity}:
        raise HTTPException(
            400, '无效的严重度，可选：%s'
            % '、'.join(s.value for s in DiagnosticSeverity))
    if rule_id is not None and rule_id not in RULES:
        raise HTTPException(
            400, '无效的规则编号，可选：%s' % '、'.join(sorted(RULES)))

    stmt = select(DiagnosticEvent).where(DiagnosticEvent.task_id == task_id)
    if severity:
        stmt = stmt.where(DiagnosticEvent.severity == severity)
    if rule_id:
        stmt = stmt.where(DiagnosticEvent.rule_id == rule_id)

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(severity_order_clause(DiagnosticEvent.severity),
                      DiagnosticEvent.timestamp, DiagnosticEvent.id)
        .offset((page - 1) * page_size).limit(page_size)).all()

    return S.DiagnosticList(
        total=total, page=page, page_size=page_size,
        items=[S.DiagnosticOut.model_validate(r) for r in rows])


@router.get('/tasks/{task_id}/rule-stats')
def rule_stats(task_id: int, db: Session = Depends(get_db)):
    """规则命中统计 —— 便于看哪类问题最突出

    P2-15：改 SQL GROUP BY 聚合，不再全量拉行回 Python 计数。
    """
    by_rule = dict(db.execute(
        select(DiagnosticEvent.rule_id, func.count())
        .where(DiagnosticEvent.task_id == task_id)
        .group_by(DiagnosticEvent.rule_id)).all())
    by_sev = dict(db.execute(
        select(DiagnosticEvent.severity, func.count())
        .where(DiagnosticEvent.task_id == task_id)
        .group_by(DiagnosticEvent.severity)).all())
    by_evidence = dict(db.execute(
        select(DiagnosticEvent.evidence_level, func.count())
        .where(DiagnosticEvent.task_id == task_id)
        .group_by(DiagnosticEvent.evidence_level)).all())
    total = sum(by_rule.values())
    return {
        'by_rule': by_rule, 'by_severity': by_sev,
        'by_evidence': by_evidence, 'total': total,
    }


# ---------------------------------------------------------------
# M12 报文查看
# ---------------------------------------------------------------
@router.get('/tasks/{task_id}/packets', response_model=S.PacketList)
def list_packets(task_id: int, page: int = 1, page_size: int = 100,
                 ip: str | None = None, port: int | None = None,
                 protocol: str | None = None,
                 call_id: str | None = None,
                 session_id: int | None = None,
                 number_from: int | None = None,
                 number_to: int | None = None,
                 time_from: FiniteFloat | None = None, time_to: FiniteFloat | None = None,
                 descending: bool = False,
                 db: Session = Depends(get_db)):
    """报文列表。分页：page 从 1 起，page_size 上限 500（P2-1 各端上限
    保持现状）。protocol 按大写归一后比对。"""
    page = max(1, page)
    # 报文表前端使用定高虚拟列表，允许一次加载 50k 行的窗口；
    # 普通调用仍按自身 page_size 取数。
    page_size = min(50000, max(1, page_size))

    stmt = select(PacketIndex).where(PacketIndex.task_id == task_id)
    if ip:
        stmt = stmt.where((PacketIndex.source_ip == ip) |
                          (PacketIndex.destination_ip == ip))
    if port:
        stmt = stmt.where((PacketIndex.source_port == port) |
                          (PacketIndex.destination_port == port))
    if protocol:
        stmt = stmt.where(PacketIndex.protocol == protocol.upper())
    if call_id:
        stmt = stmt.where(PacketIndex.call_id == call_id)
    if session_id is not None:
        stmt = stmt.where(PacketIndex.session_id == session_id)
    if number_from is not None:
        stmt = stmt.where(PacketIndex.packet_number >= number_from)
    if number_to is not None:
        stmt = stmt.where(PacketIndex.packet_number <= number_to)

    if time_from is not None and time_to is not None and time_from > time_to:
        # P1-8：业务错误用 400，422 只留给参数校验。
        raise HTTPException(400, '起始时间不能晚于结束时间')
    if time_from is not None:
        stmt = stmt.where(PacketIndex.timestamp >= time_from)
    if time_to is not None:
        stmt = stmt.where(PacketIndex.timestamp <= time_to)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(PacketIndex.packet_number.desc() if descending else PacketIndex.packet_number)
        .offset((page - 1) * page_size).limit(page_size)).all()

    return S.PacketList(
        total=total, page=page, page_size=page_size,
        items=[S.PacketOut.model_validate(r) for r in rows])


@router.get('/packets/{packet_id}', response_model=S.PacketDetail)
def get_packet(packet_id: int, db: Session = Depends(get_db)):
    row = db.get(PacketIndex, packet_id)
    if not row:
        raise HTTPException(404, '报文不存在')

    detail = S.PacketDetail.model_validate(row)
    task = db.get(AnalysisTask, row.task_id)
    if task and task.files:
        path = task.files[0].stored_path
        try:
            # 有帧偏移时直接定位读取；老任务没有偏移则回退到全量扫描。
            raw, fell_back = capture.extract_raw_packet_at(
                path, row.packet_number,
                getattr(row, 'file_offset', 0) or 0,
                getattr(row, 'raw_length', 0) or 0)
        except capture.CaptureError as exc:
            raise HTTPException(503, f"无法读取报文字节：{exc}。请在系统设置中检查 TShark。") from exc
        if raw:
            detail.raw_hex = binascii.hexlify(raw).decode()
        # R3-P1-10：回退到全量扫描时在响应里标注，引导重分析拿偏移。
        if fell_back:
            detail.raw_note = '无偏移回退全量扫描'
        layers = _build_layers(row.task_id, path, row.packet_number, raw)
        detail.layers = layers
    return detail


# R3-P1-10：PDML 协议树进程内小缓存。点开一条报文就要扫一遍整份
# 抓包，连续点多条时延迟线性累加；同一 (task_id, packet_number)
# 的 PDML 结果不变，缓存 128 条。只缓存解析成功的非空结果，
# tshark 失败时不缓存，下次点击可重试；返回深拷贝，调用方改动
# 不污染缓存。
# R5-B-02：键只含 (task_id, packet_number) 时，同一任务换文件重分析
# 后仍返回旧文件的协议树。键里再加文件路径 + 大小/mtime 指纹：换文件
# （不同路径）与同路径覆写（大小/mtime 变了）都失效；stat 失败时退化
# 到只含路径的键，仍比旧键正确。
_LAYERS_CACHE: OrderedDict = OrderedDict()
LAYERS_CACHE_MAX = 128


def _file_fingerprint(path: str) -> tuple[int, int] | None:
    """文件身份指纹（大小，mtime_ns），stat 失败返回 None。"""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns)


def _build_layers(task_id: int, path: str, number: int,
                  raw: bytes | None = None) -> list[dict]:
    """按 (task_id, path, packet_number, 文件指纹) 缓存的 PDML 协议树读取。"""
    key = (task_id, path, number, _file_fingerprint(path))
    cached = _LAYERS_CACHE.get(key)
    if cached is not None:
        _LAYERS_CACHE.move_to_end(key)
        return copy.deepcopy(cached)
    layers = _build_layers_uncached(path, number, raw)
    if layers:
        _LAYERS_CACHE[key] = copy.deepcopy(layers)
        while len(_LAYERS_CACHE) > LAYERS_CACHE_MAX:
            _LAYERS_CACHE.popitem(last=False)
    return layers


def _build_layers_uncached(path: str, number: int,
                           raw: bytes | None = None) -> list[dict]:
    """Use TShark's declared positions and verify them against the captured bytes."""
    from ..core import analysis_control
    if not capture.TSHARK:
        return []
    try:
        # 走 analysis_control.run，进程可被取消、不会脱离取消机制。
        result = analysis_control.run(
            [capture.TSHARK, '-r', path, '-Y', f'frame.number=={number}', '-T', 'pdml'],
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            capture_output=True, timeout=60, check=True)
        packet = ElementTree.fromstring(result.stdout).find('packet')
    except (OSError, subprocess.SubprocessError, ElementTree.ParseError):
        return []
    if packet is None:
        return []

    layers = []
    for proto in packet.findall('proto'):
        if proto.get('name') == 'geninfo':
            continue
        fields = []
        for node in proto.iter('field'):
            if node.get('hide') == 'yes':
                continue
            label = node.get('showname') or node.get('show') or node.get('name')
            if not label:
                continue
            name, _, value = label.partition(': ')
            field = {'name': name, 'value': value[:300], 'indent': 2}
            span = _verified_field_span(node, raw)
            if span:
                field['offset'], field['size'] = span
            fields.append(field)
            if len(fields) == 80:
                break
        layers.append({'name': proto.get('showname') or proto.get('name', ''), 'fields': fields})
        if len(layers) == 20:
            break
    return layers


def _verified_field_span(node: ElementTree.Element, raw: bytes | None) -> tuple[int, int] | None:
    if not raw:
        return None
    try:
        offset = int(node.get('pos', ''))
        size = int(node.get('size', ''))
        value = bytes.fromhex(node.get('unmaskedvalue') or node.get('value', ''))
    except ValueError:
        return None
    if offset >= 0 and 0 < size == len(value) and raw[offset:offset + size] == value:
        return offset, size
    return None


# ---------------------------------------------------------------
# M08-04 媒体文件服务
# ---------------------------------------------------------------
def _safe_media_path(path: str | None) -> str | None:
    """校验媒体文件路径在允许目录内

    数据库里的路径理论上可信，但如果 DB 被篡改或迁移出错，
    不校验就可能读到任意文件。这里强制限定在 REBUILD_DIR 下。
    """
    if not path:
        return None
    try:
        real = os.path.realpath(path)
        base = os.path.realpath(str(settings.REBUILD_DIR))
        if os.path.commonpath([real, base]) != base:
            return None
        if not os.path.isfile(real):
            return None
        return real
    except (ValueError, OSError):
        return None

@router.get('/streams/{stream_id}/video')
def stream_video(stream_id: int, db: Session = Depends(get_db)):
    """返回重建后的 MP4（支持 Range，浏览器可拖动进度）"""
    from fastapi.responses import FileResponse
    from ..models.entities import MediaStream
    row = db.get(MediaStream, stream_id)
    if not row:
        raise HTTPException(404, '流不存在')
    real = _safe_media_path(row.rebuilt_path)
    if not real:
        raise HTTPException(404, row.rebuild_error or '该流未成功重建视频')
    return FileResponse(real, media_type='video/mp4',
                        filename='stream-%d.mp4' % stream_id)


@router.get('/streams/{stream_id}/poster')
def stream_poster(stream_id: int, db: Session = Depends(get_db)):
    """返回关键帧封面图"""
    from fastapi.responses import FileResponse
    from ..models.entities import MediaStream
    row = db.get(MediaStream, stream_id)
    if not row:
        raise HTTPException(404, '流不存在')
    # 封面路径约定：与 mp4 同目录同名 .jpg
    if row.rebuilt_path:
        real = _safe_media_path(os.path.splitext(row.rebuilt_path)[0] + '.jpg')
        if real:
            return FileResponse(real, media_type='image/jpeg')
    raise HTTPException(404, '该流没有封面图')


@router.get('/streams/{stream_id}/rebuild-info')
def rebuild_info(stream_id: int, db: Session = Depends(get_db)):
    """重建详情（供前端展示失败原因）"""
    from ..models.entities import MediaStream
    row = db.get(MediaStream, stream_id)
    if not row:
        raise HTTPException(404, '流不存在')
    rb = (row.extra or {}).get('rebuild') or {}
    return {
        'stream_id': row.id,
        'ok': bool(rb.get('ok')),
        'has_video': bool(row.rebuilt_path),
        'has_poster': bool(rb.get('poster')),
        'aligned': bool(rb.get('aligned')),
        'duration': rb.get('duration'),
        'ps_bytes': rb.get('ps_bytes'),
        'codec': row.codec,
        'width': row.width,
        'height': row.height,
        'fps': row.fps,
        'frame_count': row.frame_count,
        'error': rb.get('error') or row.rebuild_error,
    }
