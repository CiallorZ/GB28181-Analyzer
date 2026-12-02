#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GB28181 Analyzer — FastAPI 入口

API 统一前缀 /api/v1/，自动生成 OpenAPI 文档（/docs）。
"""
from __future__ import annotations

import logging
import os
import shutil
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import OperationalError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .api import ai, comparisons, diagnostics, evidence, intake, sessions, tasks
from .api import settings as settings_api
from .core.config import settings
from .core.db import backup_before_upgrade, init_db
from .core.logging import configure_logging
from .core import toolchain
from .core.security import forwarded_headers_trusted, is_external_listen, origin_allowed
from .parsers import capture

LOG_PATH = configure_logging(settings.LOG_DIR, settings.DEBUG)
log = logging.getLogger('gb28181')

# R3-P2-12：启动期数据库初始化失败时的原因（None 表示初始化成功）。
# 磁盘满时服务以 degraded 状态启动而不是直接退出，health 会带上该字段。
DB_STARTUP_ERROR: str | None = None


def validate_startup_security() -> None:
    """启动安全校验，不满足即拒绝启动（SystemExit）。

    P0-3：HOST 为非回环（对外监听）且 ALLOWED_HOSTS 未显式配置（仍为
    默认 ['*']）时，默认拒绝启动——本服务无鉴权，对外裸奔会把抓包、
    AI Key 与删除接口全部暴露。显式放行方法（二选一）：
      1. 设置环境变量 ALLOWED_HOSTS=<允许的 Host，逗号分隔>；
      2. 设置环境变量 GB28181_ALLOW_EXTERNAL=1（显式放行，启动日志会
         打一条醒目警告；仍建议同时配好 ALLOWED_HOSTS 与反向代理鉴权）。
    P2-21：CORS_ORIGINS 含 '*' 且 allow_credentials=True 时同样拒绝启动，
    该组合下浏览器会把凭据发给任意源，与凭据保护冲突。
    """
    if '*' in settings.CORS_ORIGINS:
        raise SystemExit(
            '拒绝启动：CORS_ORIGINS 包含 *，与 allow_credentials=True 冲突，'
            '浏览器会把凭据发给任意来源。请把 CORS_ORIGINS 改为明确的前端'
            '地址（如 http://localhost:5173），不要用 *。')
    # N-P2-6：只要列表里含 '*' 就视为未限制，不能只拦恰好等于 ['*']，
    # 否则 ALLOWED_HOSTS=*,example.com 会绕过守卫、实际仍放行全部 Host。
    if is_external_listen(settings.HOST) and '*' in settings.ALLOWED_HOSTS \
            and not settings.ALLOWED_HOSTS_EXPLICIT:
        if not settings.ALLOW_EXTERNAL:
            raise SystemExit(
                '拒绝启动：服务监听在非回环地址 %s，但 ALLOWED_HOSTS 未显式配置'
                '（默认放行全部 Host），且本服务无鉴权，对外暴露会裸奔。'
                '显式放行方法：设置 ALLOWED_HOSTS=<允许的 Host，逗号分隔>，'
                '或设置环境变量 GB28181_ALLOW_EXTERNAL=1（仅在确认网络可信、'
                '且已在反向代理前加鉴权时使用）。' % settings.HOST)
        log.warning(
            '！！！对外监听警告：服务监听在 %s 且 ALLOWED_HOSTS 为 *，'
            '已由 GB28181_ALLOW_EXTERNAL=1 显式放行。本服务无鉴权，'
            '请务必只在可信网络暴露，并在反向代理前加鉴权与 TLS。',
            settings.HOST)


def _cleanup_stale_tasks(error_message: str) -> int:
    """把仍处于 ANALYZING / 排队 PENDING 的任务置 FAILED，返回清理数。

    架构-②：启动与关闭共用。启动时清理上次异常退出的残留；关闭时
    清理本次未完成的任务。失败只记日志、不抛出——关闭路径绝不能
    因为清理失败而阻塞退出。
    """
    from sqlalchemy import select as _select
    from .core.db import session_scope
    from .models.entities import AnalysisTask, TaskStatus
    try:
        with session_scope() as s:
            stale = s.scalars(_select(AnalysisTask).where(
                (AnalysisTask.status == TaskStatus.ANALYZING) |
                ((AnalysisTask.status == TaskStatus.PENDING) &
                 (AnalysisTask.stage == '排队中')))).all()
            for t in stale:
                t.status = TaskStatus.FAILED
                t.error_message = error_message
                t.stage = '已中断'
            if stale:
                log.warning('清理了 %d 个中断的分析任务', len(stale))
            return len(stale)
    except Exception as e:
        log.error('清理僵尸任务失败：%s', e)
        return 0


def _startup():
    global DB_STARTUP_ERROR
    validate_startup_security()
    if is_external_listen(settings.HOST):
        log.warning(
            '服务对外监听于 %s（ALLOWED_HOSTS=%s），请确认网络可信且已加鉴权。',
            settings.HOST, ','.join(settings.ALLOWED_HOSTS))
    try:
        backup = backup_before_upgrade()
        if backup:
            log.info('数据库升级前备份：%s', backup)
    except Exception as exc:
        log.exception('数据库升级前备份失败：%s', exc)
    # R3-P2-12：磁盘满时 init_db() 抛 OperationalError，旧代码直接穿出
    # lifespan、服务起不来。这里记明确日志并以 degraded 状态继续启动
    # （健康检查会报数据库不可写），不要直接退出。
    db_ready = True
    try:
        init_db()
    except OperationalError as exc:
        db_ready = False
        DB_STARTUP_ERROR = str(exc)
        log.error('数据库初始化失败（%s），服务以 degraded 状态启动：'
                  '请释放磁盘空间后重启，分析与上传暂不可用', exc)

    # 清理上次异常退出遗留的 analyzing 任务，否则会一直显示"分析中"
    _cleanup_stale_tasks('分析进程中断（服务重启），请重新分析')

    # 启动时按保留策略清理磁盘
    try:
        from .services import retention
        from .core.db import session_scope
        with session_scope() as _s:
            r = retention.auto_purge(_s)
        if r['actions']:
            log.info('启动清理：%d 个任务被清理，当前占用 %.1f MB',
                     len(r['actions']), r['usage']['total_mb'])
        if r.get('reconciliation', {}).get('restored'):
            log.info('隔离区恢复：%d 个任务的文件', r['reconciliation']['restored'])
        if r.get('orphan_resumes'):
            log.info('清理了 %d 个超时断点续传目录', r['orphan_resumes'])
    except Exception as e:
        log.warning('启动清理失败：%s', e)

    if db_ready:
        log.info('数据库已就绪：%s', settings.DATABASE_URL)
    else:
        log.warning('数据库未就绪（degraded 启动）：%s', settings.DATABASE_URL)
    log.info('tshark: %s', capture.TSHARK or '未找到')
    log.info('ffmpeg: %s', capture.FFMPEG or '未找到')
    if not capture.TSHARK:
        log.warning('未找到 tshark，分析功能将不可用')


def _shutdown():
    """架构-②：正常退出时清理（Ctrl+C、关窗经 stdin 信号、uvicorn 停服）。

    顺序：取消全部运行中任务（Control.cancel 会 kill 登记的 tshark /
    ffmpeg 子进程）→ 关闭分析线程池（wait=False，绝不能卡住退出）→
    把仍 ANALYZING / 排队 PENDING 的任务置 FAILED（复用启动时的僵尸
    清理）。每步各自 try/except，任何一步失败都不阻塞退出。
    注意：这不是 SIGKILL 场景——宿主直接杀进程树时任何 Python 层面的
    shutdown 钩子都跑不到，CHANGELOG 只写“正常退出时清理”。
    """
    try:
        from .core import analysis_control
        for control in list(analysis_control.active_tasks.values()):
            try:
                control.cancel()
            except Exception:
                log.exception('shutdown 取消运行中任务失败')
    except Exception:
        log.exception('shutdown 取消运行中任务失败')
    try:
        from .services.task_runner import runner
        runner.shutdown(wait=False)
    except Exception:
        log.exception('shutdown 关闭分析线程池失败')
    try:
        _cleanup_stale_tasks('分析进程中断（服务退出），请重新分析')
    except Exception:
        log.exception('shutdown 清理中断任务失败')


@asynccontextmanager
async def lifespan(app: FastAPI):
    _startup()
    yield
    _shutdown()


app = FastAPI(
    title='GB28181 Analyzer',
    description='GB/T 28181 视联网协议分析与流媒体质量诊断平台',
    version=__version__,
    # P2-23：ENABLE_DOCS=0 时关闭 /docs 与 /openapi.json。
    docs_url='/api/v1/docs' if settings.ENABLE_DOCS else None,
    openapi_url='/api/v1/openapi.json' if settings.ENABLE_DOCS else None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
)

# Origin 校验：状态变更请求若带 Origin，必须同源或在 CORS 白名单内。
# 无 body 的 POST（分析/取消/删除/清理）属于"简单请求"，浏览器不会预检，
# 仅靠 CORS 挡不住第三方页面发起的 CSRF。
_SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')


@app.middleware('http')
async def _origin_guard(request: Request, call_next):
    if request.method not in _SAFE_METHODS:
        origin = request.headers.get('origin')
        if origin:
            hosts = [request.headers.get('host', '')]
            protos = [request.url.scheme]
            # P2-20：只有直连来源在 TRUSTED_PROXIES 白名单内时才信任转发头；
            # 未配置白名单时忽略 X-Forwarded-Host/Proto，用直连 host/proto 校验。
            client_host = request.client.host if request.client else None
            if forwarded_headers_trusted(client_host, settings.TRUSTED_PROXIES):
                if request.headers.get('x-forwarded-host'):
                    hosts.append(request.headers['x-forwarded-host'].split(',')[0].strip())
                if request.headers.get('x-forwarded-proto'):
                    protos.append(request.headers['x-forwarded-proto'].split(',')[0].strip())
            if not origin_allowed(origin, hosts, protos, settings.CORS_ORIGINS):
                return JSONResponse(
                    status_code=403,
                    content={'error': '跨站请求被拒绝（Origin 不在允许范围）',
                             'status': 403, 'code': 'forbidden'})
    return await call_next(request)


# Host 头校验（防 DNS rebinding）。最后添加 = 最先执行。
if settings.ALLOWED_HOSTS and settings.ALLOWED_HOSTS != ['*']:
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=settings.ALLOWED_HOSTS)

API = '/api/v1'
app.include_router(tasks.router, prefix=API)
app.include_router(sessions.router, prefix=API)
app.include_router(diagnostics.router, prefix=API)
app.include_router(evidence.router, prefix=API)
app.include_router(intake.router, prefix=API)
app.include_router(comparisons.router, prefix=API)
app.include_router(ai.router, prefix=API)
app.include_router(settings_api.router, prefix=API)


@app.get(API + '/health')
def health():
    """健康检查 —— 同时反映外部依赖状态

    P2-19：status 分 ok / degraded，tshark 缺失即 degraded；并探测磁盘
    剩余、进行中的分析数与数据库可写性。磁盘剩余低于 DISK_FREE_WARN_MB
    （默认 100 MB，可用环境变量覆盖）即 degraded，不再等到 0 MB 才告警；
    阈值与降级原因随 health 一起返回（disk_free_warn_mb / degraded_reasons）。
    P2-23：不再回显工具绝对路径、DATA_DIR 与日志路径，只留可用性布尔值。
    P0-3：回显是否对外监听，以及对外监听且无鉴权时的中文安全警告。
    P1-4：下发后端唯一上传上限 max_upload_mb，供前端上传前校验。
    """
    from .core import analysis_control
    from .core import db as _db_mod
    tools = toolchain.status()['tools']
    deps = {name: bool(tools[name]['available'])
            for name in ('tshark', 'capinfos', 'ffmpeg', 'ffprobe', 'dumpcap')}
    try:
        disk_free_mb = round(shutil.disk_usage(settings.DATA_DIR).free / 1024 / 1024, 1)
    except OSError:
        disk_free_mb = None
    db_writable = False
    try:
        from sqlalchemy import text as _text
        from .core.db import engine as _engine
        with _engine.connect() as _conn:
            _conn.execute(_text('SELECT 1'))
        db_writable = os.access(settings.DATA_DIR, os.W_OK)
    except Exception:
        db_writable = False
    external = is_external_listen(settings.HOST)
    degraded_reasons = []
    if not deps['tshark']:
        degraded_reasons.append('tshark 缺失')
    if db_writable is False:
        degraded_reasons.append('数据库不可写')
    if disk_free_mb is not None and disk_free_mb < settings.DISK_FREE_WARN_MB:
        degraded_reasons.append(
            '磁盘剩余 %.1f MB，低于告警阈值 %d MB' % (disk_free_mb, settings.DISK_FREE_WARN_MB))
    degraded = bool(degraded_reasons)
    warning = None
    if external:
        warning = ('服务正在对外监听且无鉴权，请只在可信网络暴露，'
                   '并在反向代理前加鉴权与 TLS。')
    return {
        'status': 'degraded' if degraded else 'ok',
        'version': __version__,
        'dependencies': deps,
        'database': settings.DATABASE_URL.split('://')[0],
        # R3-P2-11：写锁冲突累计次数（排障用；只读计数，不含敏感信息）。
        'db_locked_count': _db_mod.db_locked_count,
        # R3-P2-12：启动期数据库初始化失败的原因（成功时为 None）。
        'db_startup_error': DB_STARTUP_ERROR,
        'max_upload_mb': settings.MAX_UPLOAD_MB,
        'disk_free_mb': disk_free_mb,
        'disk_free_warn_mb': settings.DISK_FREE_WARN_MB,
        'degraded_reasons': degraded_reasons,
        'active_analyses': len(analysis_control.active_tasks),
        'db_writable': db_writable,
        'external_listen': external,
        'security_warning': warning,
    }


@app.get(API + '/rules')
def list_rules():
    """诊断规则清单 —— 含实现状态，避免把「未实现」误读成「未命中」"""
    from .services.diagnosis import RULES, rule_catalog
    rules = rule_catalog()
    return {'rules': rules, 'total': len(RULES),
            'implemented': sum(1 for r in rules if r['implemented'])}


# ---------------- 统一错误响应 ----------------
# 统一错误体 {error, status, code}（P1-8）；422 只留给参数校验，
# 业务错误改用 400/409 等状态码。
@app.exception_handler(StarletteHTTPException)
async def _http_err(_req: Request, exc: StarletteHTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={'error': exc.detail, 'status': exc.status_code,
                 'code': 'http_error'},
    )


@app.exception_handler(RequestValidationError)
async def _validation_err(_req: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={'error': '请求参数无效', 'status': 422,
                 'code': 'validation_error', 'detail': exc.errors()},
    )


@app.exception_handler(Exception)
async def _unhandled_err(_req: Request, exc: Exception):
    """R3-P1-01：兜底全部未预料异常，走统一错误体。

    不回显异常原文（避免泄漏路径与内部细节）；DEBUG 模式下可附 detail。
    """
    log.exception('未处理异常：%s', exc)
    content = {'error': '服务内部错误，请稍后重试', 'status': 500,
               'code': 'internal_error'}
    if settings.DEBUG:
        content['detail'] = '%s: %s' % (type(exc).__name__, exc)
    return JSONResponse(status_code=500, content=content)


def run():
    validate_startup_security()
    import uvicorn
    uvicorn.run('app.main:app', host=settings.HOST, port=settings.PORT,
                reload=settings.DEBUG, log_level='info')


if __name__ == '__main__':
    run()
