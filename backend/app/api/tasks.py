#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M01 任务管理与文件上传"""
from __future__ import annotations

from pathlib import Path
import errno
import hashlib
import json
import logging
import os
import re
try:
    import resource
except ImportError:  # Windows：resource 是 Unix 专属标准库，导入即失败
    resource = None
import time
import uuid
from typing import Literal

from fastapi import (APIRouter, BackgroundTasks, Depends, File, HTTPException,
                     Response, UploadFile)
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from ..core import analysis_control
from ..core.audit import log_audit, read_audit
from ..core.config import settings
from ..core.db import SessionLocal, get_db
from ..core.security import looks_like_capture
from ..models.entities import (
    AnalysisTask, CaptureFile, DiagnosticEvent, TaskStatus, BusinessSession,
    MediaStream, SipMessage,
)
from ..parsers import capture
from ..services import analyzer, errors, report
from ..services.diagnosis import severity_order_clause
from ..services.task_runner import runner
from ..schemas import task as S

router = APIRouter(prefix='/tasks', tags=['tasks'])
log = logging.getLogger('gb28181.tasks')


def _peak_rss_kb() -> int:
    """峰值 RSS（KiB），报告导出基线用；Windows 上 resource 不可用时返回 0。"""
    if resource is None:
        return 0
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

_running = analysis_control.active_tasks
_run_lock = analysis_control.task_lock


# ---------------------------------------------------------------
# 上传
# ---------------------------------------------------------------
@router.post('/upload', response_model=S.UploadResult, status_code=201)
async def upload_file(file: UploadFile = File(...),
                      db: Session = Depends(get_db)):
    """上传抓包文件并创建分析任务"""
    name = os.path.basename(file.filename or 'upload.pcap')
    ext = os.path.splitext(name)[1].lower()
    if ext not in settings.ALLOWED_EXT:
        raise HTTPException(400, '只支持 %s 格式' % '、'.join(settings.ALLOWED_EXT))

    limit = settings.MAX_UPLOAD_MB * 1024 * 1024
    uid = uuid.uuid4().hex[:16]
    safe = re.sub(r'[^\w.\-]', '_', name)[:80] or 'upload.pcap'
    dest = settings.UPLOAD_DIR / ('%s_%s' % (uid, safe))

    # 流式落盘，不整包进内存
    size = 0
    sha = hashlib.sha256()
    try:
        with open(dest, 'wb') as out:
            first = True
            while True:
                chunk = await file.read(1 << 20)
                if not chunk:
                    break
                if first:
                    first = False
                    # 文件头不是 pcap/pcapng 魔数就别往下写，避免落盘垃圾数据
                    if not looks_like_capture(chunk):
                        raise HTTPException(
                            400, '文件内容不是有效的 pcap/pcapng 抓包文件'
                                 '（文件头魔数不匹配）')
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, '文件超过 %d MB 上限'
                                        % settings.MAX_UPLOAD_MB)
                sha.update(chunk)
                out.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    except OSError as e:
        # R3-P2-14：磁盘满与断点续传同口径返 507（可重试），而不是 500。
        dest.unlink(missing_ok=True)
        if e.errno == errno.ENOSPC:
            raise HTTPException(507, '剩余空间不足以保存上传文件，释放空间后可重试')
        raise HTTPException(500, '写入文件失败：%s' % e)
    except Exception as e:
        dest.unlink(missing_ok=True)
        raise HTTPException(500, '写入文件失败：%s' % e)

    except BaseException:
        # Cancellation also owns the partially written capture.
        dest.unlink(missing_ok=True)
        raise

    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, '上传的文件为空')

    return register_capture(db, name, dest, size, sha.hexdigest())


def register_capture(db, name, dest, size, checksum):
    ext = Path(name).suffix.lower()
    try:
        task = AnalysisTask(
            name=name,
            status=TaskStatus.PENDING,
            configuration={},
        )
        db.add(task)
        db.flush()

        cf = CaptureFile(
            task_id=task.id, filename=name,
            stored_path=str(dest), file_size=size,
            file_format=ext.lstrip('.'), checksum=checksum,
        )
        db.add(cf)
        db.commit()
    except Exception:
        db.rollback()
        dest.unlink(missing_ok=True)
        raise
    db.refresh(task)

    return S.UploadResult(task_id=task.id, file_id=cf.id,
                          filename=name, size=size)


# ---------------------------------------------------------------
# 任务列表 / 详情
# ---------------------------------------------------------------
@router.get('', response_model=S.TaskList)
def list_tasks(page: int = 1, page_size: int = 20,
               status: str | None = None,
               keyword: str | None = None,
               db: Session = Depends(get_db)):
    """任务列表。分页：page 从 1 起，page_size 上限 100（P2-1 各端上限
    保持现状，见各接口 docstring）。status 须为任务状态枚举之一，
    无效值返回 400 并提示可选值（P2-3），不再静默返回空列表。"""
    page = max(1, page)
    page_size = min(100, max(1, page_size))
    if status is not None and status not in {s.value for s in TaskStatus}:
        raise HTTPException(
            400, '无效的任务状态，可选：%s'
            % '、'.join(s.value for s in TaskStatus))

    stmt = select(AnalysisTask)
    if status:
        stmt = stmt.where(AnalysisTask.status == status)
    if keyword:
        stmt = stmt.where(AnalysisTask.name.contains(keyword))

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.options(selectinload(AnalysisTask.files))
        .order_by(AnalysisTask.created_at.desc(), AnalysisTask.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()

    return S.TaskList(
        total=total, page=page, page_size=page_size,
        items=[_task_brief(db, t) for t in rows],
    )


@router.get('/active-count')
def active_count(db: Session = Depends(get_db)):
    """Number of tasks that still own a worker or are queued for analysis."""
    count = db.scalar(
        select(func.count())
        .select_from(AnalysisTask)
        .where(
            (AnalysisTask.status == TaskStatus.ANALYZING) |
            ((AnalysisTask.status == TaskStatus.PENDING) & (AnalysisTask.stage == '排队中'))
        )
    )
    return {'count': int(count or 0)}


@router.get('/{task_id}', response_model=S.TaskDetail)
def get_task(task_id: int, db: Session = Depends(get_db)):
    task = db.get(AnalysisTask, task_id)
    if not task:
        raise HTTPException(404, '任务不存在')
    return _task_detail(db, task)


def _task_brief(db: Session, t: AnalysisTask) -> S.TaskBrief:
    cf = t.files[0] if t.files else None
    s = t.summary or {}
    info = errors.error_info(t.error_code) if t.error_code else None
    return S.TaskBrief(
        id=t.id, name=t.name, status=t.status, progress=t.progress,
        stage=t.stage, created_at=t.created_at,
        file_size=cf.file_size if cf else None,
        packet_count=cf.packet_count if cf else None,
        duration=cf.duration if cf else None,
        session_count=s.get('session_count'),
        diagnostic_count=(sum(s['diagnostics'].values())
                          if isinstance(s.get('diagnostics'), dict) else None),
        error_message=t.error_message,
        error_code=t.error_code,
        error_hint=info['hint'] if info else None,
        error_retryable=info['retryable'] if info else None,
    )


def _task_detail(db: Session, t: AnalysisTask) -> S.TaskDetail:
    cf = t.files[0] if t.files else None
    return S.TaskDetail(
        id=t.id, name=t.name, status=t.status, progress=t.progress,
        stage=t.stage, created_at=t.created_at,
        started_at=t.started_at, completed_at=t.completed_at,
        revision=t.revision if t.revision is not None else 0,
        error_message=t.error_message,
        error_code=t.error_code,
        error_hint=(errors.error_info(t.error_code)['hint']
                     if t.error_code else None),
        error_retryable=(errors.error_info(t.error_code)['retryable']
                         if t.error_code else None),
        configuration=t.configuration or {},
        summary=t.summary or {},
        file=S.FileInfo(
            id=cf.id, filename=cf.filename, file_size=cf.file_size,
            file_format=cf.file_format, checksum=cf.checksum,
            packet_count=cf.packet_count,
            capture_start=cf.capture_start, capture_end=cf.capture_end,
            duration=cf.duration, link_type=cf.link_type,
            ip_count=cf.ip_count, tcp_count=cf.tcp_count,
            udp_count=cf.udp_count, warnings=cf.warnings or [],
        ) if cf else None,
    )


# ---------------------------------------------------------------
# 启动 / 取消 / 删除
# ---------------------------------------------------------------
@router.get('/{task_id}/report')
def task_report(task_id: int, format: Literal['md', 'json', 'csv', 'html'] = 'md',
                redact_ip: bool = True, redact_device: bool = True,
                redact_credentials: bool = True,
                db: Session = Depends(get_db)):
    """导出分析报告：format 可选 md / json / csv / html，默认 md。

    报告只读已入库的结果，不重新分析 —— 同一个任务在页面与报告里
    必须给出同一组数字。
    """
    # R4（R3-P2-23）：报告导出是全量加载路径（会话/流/诊断/SIP 消息
    # 一次性进内存再拼串），记耗时/行数/峰值 RSS 增量作基线；分批取数
    # 或流式重建仍延后（见 review-4-backend），先有数再决定是否值得做。
    started = time.monotonic()
    rss0 = _peak_rss_kb()
    task = db.get(AnalysisTask, task_id)
    if not task:
        raise HTTPException(404, '任务不存在')
    if task.status != TaskStatus.COMPLETED:
        raise HTTPException(409, '任务尚未完成分析，暂不能导出报告')

    file = task.files[0] if task.files else None
    sessions = db.scalars(
        select(BusinessSession)
        .where(BusinessSession.task_id == task_id)
        .order_by(BusinessSession.start_time)).all()
    streams = db.scalars(
        select(MediaStream)
        .where(MediaStream.task_id == task_id)
        .order_by(MediaStream.id)).all()
    diagnostics = db.scalars(
        select(DiagnosticEvent)
        .where(DiagnosticEvent.task_id == task_id)
        .order_by(severity_order_clause(DiagnosticEvent.severity),
                  DiagnosticEvent.id)).all()

    def _log_export(fmt: str, extra: str = '') -> None:
        rss1 = _peak_rss_kb()
        log.info('报告导出：任务 #%s format=%s 会话 %d 条/流 %d 条/诊断 %d 条%s，'
                 '耗时 %.2f 秒，峰值 RSS 增量 %.1f MiB',
                 task_id, fmt, len(sessions), len(streams), len(diagnostics),
                 extra, time.monotonic() - started, (rss1 - rss0) / 1024)

    if format == 'json':
        payload = report.build_payload(task, file, sessions, streams,
                                       diagnostics)
        _log_export('json')
        return Response(
            json.dumps(payload, ensure_ascii=False, indent=2),
            media_type='application/json; charset=utf-8',
            headers={'Content-Disposition':
                     'attachment; filename="gb28181-report-%d.json"' % task_id})

    if format == 'csv':
        _log_export('csv')
        return Response(report.build_csv(diagnostics), media_type='text/csv',
                        headers={'Content-Disposition': f'attachment; filename="diagnostics-{task_id}.csv"'})
    if format == 'html':
        messages = db.scalars(
            select(SipMessage).where(SipMessage.task_id == task_id)
            .order_by(SipMessage.timestamp, SipMessage.id)).all()
        html = report.build_standalone_html(
            task, file, sessions, streams, diagnostics, messages,
            options={'ip': redact_ip, 'device': redact_device})
        _log_export('html', ' / SIP 消息 %d 条' % len(messages))
        return Response(html, media_type='text/html; charset=utf-8',
                        headers={'Content-Disposition':
                                 f'attachment; filename="gb28181-report-{task_id}.html"',
                                 'X-Report-Redacted': 'ip=%s;device=%s;credentials=always' % (
                                     int(redact_ip), int(redact_device))})
    if format != 'md':
        raise HTTPException(400, '不支持的格式，可选 md / json / csv / html')

    md = report.build_markdown(task, file, sessions, streams, diagnostics)
    _log_export('md')
    return Response(
        md, media_type='text/markdown; charset=utf-8',
        headers={'Content-Disposition':
                 'attachment; filename="gb28181-report-%d.md"' % task_id})


@router.post('/{task_id}/analyze', response_model=S.TaskBrief)
def start_analyze(task_id: int, bg: BackgroundTasks,
                  db: Session = Depends(get_db)):
    task = db.get(AnalysisTask, task_id)
    if not task:
        raise HTTPException(404, '任务不存在')

    # 源文件不在了就直接拒绝。若放行，worker 会先把上一次的结果全部删掉，
    # 再因为文件缺失失败 —— 用户等于白丢一份分析结果。
    if not task.files:
        raise HTTPException(409, '任务没有关联抓包文件')
    if task.status == TaskStatus.COMPLETED and not (
        capture.TSHARK and os.path.isfile(capture.TSHARK)
    ):
        raise HTTPException(409, '未找到 tshark，已保留现有分析结果。请安装 Wireshark 后重启工作台。')

    with _run_lock:
        # 只要本进程还有该任务的 worker 在跑，就一律拒绝 ——
        # 不能只看 DB 状态：worker 启动后有一小段时间状态仍是 PENDING，
        # 此时再点一次会起第二个线程，两个线程同时删同一批结果。
        if task_id in _running:
            raise HTTPException(409, '任务正在分析中')

        # 保留策略正在搬移/删除这个任务的抓包文件时不能启动分析：
        # worker 会去读一个正在被移走的文件，结果必然是「文件不存在」。
        if task_id in analysis_control.purging_tasks:
            raise HTTPException(409, '任务正在清理中，请稍后重试')

        missing = [cf.filename for cf in task.files
                   if not cf.stored_path or not os.path.isfile(cf.stored_path)]
        if missing:
            raise HTTPException(
                409, '源文件已不存在（可能被保留策略清理）：%s，请重新上传'
                     % '、'.join(missing))

        running = sum(1 for v in _running.values() if v)
        if running >= settings.MAX_CONCURRENT_TASKS:
            raise HTTPException(429, '同时分析的任务过多（上限 %d）'
                                % settings.MAX_CONCURRENT_TASKS)
        # 占位必须与"检查"在同一把锁内完成，否则两个并发请求都能通过检查
        control = analysis_control.Control()
        _running[task_id] = control

        try:
            task.status = TaskStatus.PENDING
            task.progress = 0
            task.stage = '排队中'
            task.error_message = None
            db.commit()
        except BaseException:
            _running.pop(task_id, None)
            raise

        try:
            # 交给运行器：池有空位立刻开始，否则真实排队等待。
            # 这样「排队中」是真实状态，槽位也由池统一回收。
            accepted = runner.submit(task_id, _worker, control)
        except BaseException as exc:
            _running.pop(task_id, None)
            try:
                task.status = TaskStatus.FAILED
                task.stage = '启动失败'
                task.error_message = '无法启动分析线程：%s: %s' % (type(exc).__name__, exc)
                db.commit()
            except Exception:
                db.rollback()
            raise
        if not accepted:
            # 队列已满：拒绝而不是无限堆积。
            _running.pop(task_id, None)
            raise HTTPException(429, '排队中的分析任务过多，请稍后重试')

    db.refresh(task)
    return _task_brief(db, task)


def _worker(task_id: int):
    """后台分析线程 —— 不阻塞 HTTP 请求"""
    db = None
    token = None
    try:
        db = SessionLocal()
        token = analysis_control.current.set(_running.get(task_id) or analysis_control.Control())
        analyzer.run_analysis(db, task_id)
    except analysis_control.Cancelled:
        pass          # 取消是正常终态，run_analysis 已处理
    except Exception as exc:
        # run_analysis 内部的 try 会写失败状态；这里只兜底进入流水线之前
        # 的异常（任务加载、初始状态提交、旧结果删除等），否则任务会
        # 永远停在 PENDING/ANALYZING，页面和 active-count 都显示仍在跑。
        log.exception('任务 #%s 工作线程异常', task_id)
        _mark_worker_failed(task_id, exc)
    finally:
        if token is not None:
            analysis_control.current.reset(token)
        if db is not None:
            db.close()
        with _run_lock:
            _running.pop(task_id, None)


def _mark_worker_failed(task_id: int, exc: Exception):
    """用干净的会话兜底写失败状态；不覆盖取消或已写入的终态。"""
    session = None
    try:
        session = SessionLocal()
        session.execute(update(AnalysisTask).where(
            AnalysisTask.id == task_id,
            # 只兜底还没进入终态的任务：CANCELLED 必须保留，
            # run_analysis 已写的 FAILED（解析失败/分析异常）也更具体，不应覆盖。
            AnalysisTask.status.in_((TaskStatus.PENDING, TaskStatus.ANALYZING)),
        ).values(
            status=TaskStatus.FAILED,
            stage='工作线程异常',
            error_message='%s: %s' % (type(exc).__name__, exc),
        ))
        session.commit()
    except Exception:
        if session is not None:
            try:
                session.rollback()
            except Exception:
                pass
        log.exception('任务 #%s 写入工作线程失败状态出错', task_id)
    finally:
        if session is not None:
            session.close()


@router.post('/{task_id}/cancel', response_model=S.TaskBrief)
def cancel_task(task_id: int, db: Session = Depends(get_db)):
    """取消指定任务并结束其正在运行的解析与重建进程。

    P2-30：状态提交在锁内完成，kill 移出锁外——kill 若阻塞不再
    holding _run_lock，其他任务的启动/取消不会被拖住。
    """
    control = None
    with _run_lock:
        task = db.get(AnalysisTask, task_id)
        if not task:
            raise HTTPException(404, '任务不存在')
        changed = db.execute(update(AnalysisTask).where(
            AnalysisTask.id == task_id,
            AnalysisTask.status.notin_((TaskStatus.COMPLETED, TaskStatus.FAILED)),
        ).values(status=TaskStatus.CANCELLED, stage='已取消')).rowcount
        if not changed:
            raise HTTPException(409, '任务已结束，无法取消')
        db.commit()
        control = _running.get(task_id)
    if control:
        control.cancel()
    # 还没轮到执行的任务要真的从队列里撤掉，否则它稍后仍会启动。
    # runner.cancel 自带内部锁（与 submit 串行化），不需要 _run_lock；
    # control 已先取消，即使队列任务刚好已启动也会在检查点退出。
    runner.cancel(task_id)
    if not runner.is_running(task_id):
        # 排队任务已被撤掉且永远不会启动：立即释放 _running 占位，
        # 否则同一任务重试会一直报 409「任务正在分析中」，
        # 新任务也会被 start_analyze 的 _running 计数挡在并发上限之外，
        # 直到运行中的任务结束。身份核对：并发重提交已换成新 Control
        # 时不动它（此时 _run_lock 串行化了准入检查，实际上重提交
        # 要等占位释放后才能通过，这里是第二道防线）。
        with _run_lock:
            if _running.get(task_id) is control:
                _running.pop(task_id, None)
    db.refresh(task)
    return _task_brief(db, task)


@router.delete('/{task_id}', status_code=204)
def delete_task(task_id: int, db: Session = Depends(get_db)):
    from ..services import retention

    task = db.get(AnalysisTask, task_id)
    if not task:
        raise HTTPException(404, '任务不存在')
    # worker 正在跑时删除，会让它写回一堆已不存在的行（外键报错/脏状态）
    with _run_lock:
        if task_id in _running:
            raise HTTPException(409, '任务正在分析中，请先取消再删除')
        # N-P2-7：单任务删除写审计。删前先数好原始抓包与占用——删完之后
        # 就无从知道“删了哪个任务、是否含原始抓包”；只在彻底删除成功后记一条。
        existing_files = [cf for cf in task.files
                          if cf.stored_path and os.path.isfile(cf.stored_path)]
        freed_mb = round(retention._task_size(task) / 1024 / 1024, 2)
        # 原子登记「清理中」：和 analyze 的准入检查在同一把锁内完成，
        # analyze 要么先拿到锁（这里看到它在跑就拒绝删除），
        # 要么在准入时看到 purging_tasks 而拒绝启动。
        analysis_control.purging_tasks.add(task_id)
    try:
        # 统一走保留策略的彻底删除：上传的抓包、rebuilt/<id> 预览与
        # 数据库记录一起清理。只删数据库会让预览视频永久留在磁盘上。
        #
        # 文件搬运是慢操作，必须放在 _run_lock 之外（由 retention 的
        # retention_lock 串行化），否则一次删除会把任务准入堵住。
        # _run_lock 不可重入：这段代码绝不能再取它。
        if not retention.delete_task_completely(db, task_id):
            raise HTTPException(404, '任务不存在')
        log_audit(trigger='delete', task_id=task_id,
                  reason='删除任务（含原始抓包）' if existing_files
                  else '删除任务（无原始抓包）',
                  removed=len(existing_files), freed_mb=freed_mb)
    finally:
        with _run_lock:
            analysis_control.purging_tasks.discard(task_id)
    return None


# ---------------------------------------------------------------
# 概览（M10）
# ---------------------------------------------------------------
@router.get('/{task_id}/overview', response_model=S.Overview)
def get_overview(task_id: int, db: Session = Depends(get_db)):
    task = db.get(AnalysisTask, task_id)
    if not task:
        raise HTTPException(404, '任务不存在')

    from ..models.entities import SipMessage

    message_fields = (SipMessage.is_request, SipMessage.method, SipMessage.status_code)
    message_counts = db.execute(
        select(*message_fields, func.count())
        .where(SipMessage.task_id == task_id).group_by(*message_fields)
    )
    method_dist = {}
    code_dist = {}
    for is_request, method, status_code, count in message_counts:
        if method and is_request:
            method_dist[method] = method_dist.get(method, 0) + count
        elif status_code:
            code = str(status_code)
            code_dist[code] = code_dist.get(code, 0) + count

    sev_dist = dict(db.execute(
        select(DiagnosticEvent.severity, func.count())
        .where(DiagnosticEvent.task_id == task_id).group_by(DiagnosticEvent.severity)
    ).tuples().all())
    sig_dist = {}
    med_dist = {}
    type_dist = {}
    session_fields = (BusinessSession.signal_status, BusinessSession.media_status,
                      BusinessSession.session_type)
    for signal, media, session_type, count in db.execute(
        select(*session_fields, func.count())
        .where(BusinessSession.task_id == task_id).group_by(*session_fields)
    ):
        sig_dist[signal] = sig_dist.get(signal, 0) + count
        med_dist[media] = med_dist.get(media, 0) + count
        type_dist[session_type] = type_dist.get(session_type, 0) + count

    return S.Overview(
        task_id=task.id,
        summary=task.summary or {},
        method_distribution=method_dist,
        code_distribution=code_dist,
        severity_distribution=sev_dist,
        signal_distribution=sig_dist,
        media_distribution=med_dist,
        session_types=type_dist,
    )


# ---------------------------------------------------------------
# 存储管理
# ---------------------------------------------------------------
@router.get('/storage/usage')
def storage_usage(db: Session = Depends(get_db)):
    """磁盘占用与保留策略

    purge_preview：下次 auto_purge 会清理的任务 [{task_id, reason}]，
    只计算不删除，供前端做“将被清理”提示（P0-1）。
    max_upload_mb：后端唯一上传上限（P1-4），前端据此校验。
    """
    from ..services import retention
    return {
        'usage': retention.total_disk_usage(),
        'policy': {
            'keep_tasks': settings.KEEP_TASKS,
            'keep_days': settings.KEEP_DAYS,
            'disk_budget_mb': settings.DISK_BUDGET_MB,
            'keep_uploads': settings.KEEP_UPLOADS,
        },
        'max_upload_mb': settings.MAX_UPLOAD_MB,
        'purge_preview': retention.purge_preview(db),
    }


@router.get('/storage/audit')
def storage_audit(limit: int = 50):
    """最近的清理审计条目（时间倒序，默认 50 条，上限 500）。"""
    return {'items': read_audit(limit)}


@router.post('/storage/purge')
def storage_purge(keep: int | None = None, db: Session = Depends(get_db)):
    """手动清理：只保留最近 N 个任务的媒体文件

    keep 为空时按当前策略执行。每次实际清理写审计日志（trigger=manual）。
    """
    from ..services import retention
    return retention.auto_purge(db, keep_tasks=None if keep is None else max(0, keep),
                                trigger='manual')


@router.delete('/storage/all')
def storage_purge_all(db: Session = Depends(get_db)):
    """清空所有任务的媒体文件（保留数据库统计）"""
    from ..services import retention
    from sqlalchemy import select as _select
    tasks = db.scalars(_select(AnalysisTask)).all()
    total = {'removed': 0, 'freed_mb': 0, 'tasks': 0}
    for t in tasks:
        r = retention.purge_task_media(db, t.id, drop_task=False)
        if r['removed']:
            total['removed'] += r['removed']
            total['freed_mb'] = round(total['freed_mb'] + r['freed_mb'], 2)
            total['tasks'] += 1
            log_audit(trigger='delete-all', task_id=t.id, reason='清空全部存储',
                      removed=r['removed'], freed_mb=r['freed_mb'])
    # SQLite 需要 VACUUM 才能真正回收磁盘
    total['vacuum'] = retention.vacuum_db(db)
    total['usage'] = retention.total_disk_usage()
    return total
