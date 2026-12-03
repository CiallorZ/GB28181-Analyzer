#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""运行配置（环境变量优先，便于 Docker/本地切换）"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent   # backend/
PROJECT_DIR = BASE_DIR.parent                              # 仓库根目录

# .env 只是本地开发的便利：真实环境变量优先（override=False），
# 仓库根与 backend/ 两处都认，方便从根目录或 backend/ 启动。
load_dotenv(PROJECT_DIR / '.env')
load_dotenv(BASE_DIR / '.env')


def _env(key: str, default: str) -> str:
    return os.environ.get(key, default)


class Settings:
    # 服务
    HOST: str = _env('HOST', '127.0.0.1')
    PORT: int = int(_env('PORT', '8788'))
    DEBUG: bool = _env('DEBUG', '0') == '1'

    # 数据库：默认 SQLite，便于开箱即用；schema 与 PostgreSQL 兼容
    # 切 PG 时设 DATABASE_URL=postgresql+psycopg://user:pass@host/db
    DATABASE_URL: str = _env(
        'DATABASE_URL',
        'sqlite:///' + str((PROJECT_DIR / 'data' / 'analyzer.db').as_posix()),
    )

    # 存储
    DATA_DIR: Path = Path(_env('DATA_DIR', str(PROJECT_DIR / 'data')))
    UPLOAD_DIR: Path = DATA_DIR / 'uploads'
    REBUILD_DIR: Path = DATA_DIR / 'rebuilt'
    REPORT_DIR: Path = DATA_DIR / 'reports'
    LOG_DIR: Path = DATA_DIR / 'logs'
    BACKUP_DIR: Path = DATA_DIR / 'backups'

    # 上传限制
    MAX_UPLOAD_MB: int = int(_env('MAX_UPLOAD_MB', '2048'))
    ALLOWED_EXT = ('.pcap', '.pcapng', '.cap')

    # 并发
    MAX_CONCURRENT_TASKS: int = int(_env('MAX_CONCURRENT_TASKS', '2'))
    # 媒体重建的并行度。0 表示按 CPU 自动取（上限为 REBUILD_DEFAULT_WORKERS）——
    # ffmpeg 本身是多线程的，起太多进程反而互相抢核。
    REBUILD_WORKERS: int = int(_env('REBUILD_WORKERS', '0'))
    # 重建并行度的唯一默认常量（P2-18）：analyzer.py 的自动档与
    # rebuild.rebuild_streams_parallel 的 max_workers 默认值都取它，
    # 两处不再各写一个数字。
    REBUILD_DEFAULT_WORKERS: int = int(_env('REBUILD_DEFAULT_WORKERS', '3'))

    # 对外监听放行开关（P0-3）：HOST 为非回环且 ALLOWED_HOSTS 未显式配置时，
    # 只有 GB28181_ALLOW_EXTERNAL=1 才允许启动；否则启动即拒绝。
    ALLOW_EXTERNAL: bool = _env('GB28181_ALLOW_EXTERNAL', '0') == '1'
    # 是否显式配置过 ALLOWED_HOSTS（环境变量存在即视为显式配置）。
    ALLOWED_HOSTS_EXPLICIT: bool = bool(os.environ.get('ALLOWED_HOSTS'))
    # 可信代理白名单（P2-20，逗号分隔的 IP）：只有白名单内的来源发来的
    # X-Forwarded-Host/Proto 才会被信任；未配置时一律忽略转发头。
    TRUSTED_PROXIES: list = [
        h.strip() for h in _env('TRUSTED_PROXIES', '').split(',') if h.strip()
    ]
    # 是否开启 /docs 与 /openapi.json（P2-23），默认开启。
    ENABLE_DOCS: bool = _env('ENABLE_DOCS', '1') == '1'

    # ---- 任务保留策略 ----
    # KEEP_TASKS=0 表示不保留历史：刚完成的任务本次不删，下次触发清理时仍会清理原文件与重建产物
    # KEEP_TASKS=N 表示只保留最近 N 个任务
    KEEP_TASKS: int = int(_env('KEEP_TASKS', '5'))
    # 任务最大保留天数（0=不按时间清理）
    KEEP_DAYS: int = int(_env('KEEP_DAYS', '7'))
    # 磁盘占用上限（MB），超过则按最旧优先清理
    DISK_BUDGET_MB: int = int(_env('DISK_BUDGET_MB', '2048'))
    # 健康检查的磁盘剩余告警阈值（MB）：剩余空间低于该值即 degraded，而不是
    # 等到彻底写满（0 MB）才告警。默认 100 MB，可用环境变量 DISK_FREE_WARN_MB
    # 覆盖；health 接口会同时回显该阈值（disk_free_warn_mb）与降级原因。
    DISK_FREE_WARN_MB: int = int(_env('DISK_FREE_WARN_MB', '100'))
    # 是否保留上传的原始 pcap（关掉可省大量空间，但不能重新分析）
    KEEP_UPLOADS: bool = _env('KEEP_UPLOADS', '1') == '1'

    # 外部工具
    TSHARK_PATH: str = _env('TSHARK_PATH', '')
    FFMPEG_PATH: str = _env('FFMPEG_PATH', '')

    # Host 头白名单（逗号分隔，'*' 表示不限制）。
    # 默认：仅监听本机时只接受本机 Host；对外监听(HOST=0.0.0.0)时不限制，
    # 暴露到网络前请显式设置，例如 ALLOWED_HOSTS=analyzer.example.com
    ALLOWED_HOSTS: list = [
        h.strip() for h in os.environ['ALLOWED_HOSTS'].split(',') if h.strip()
    ] if os.environ.get('ALLOWED_HOSTS') else None   # None=按 HOST 取默认

    # 是否允许通过非本机请求修改工具路径。默认关闭；启用前应放在
    # 反向代理认证之后。桌面版与 TestClient 不受影响。
    ALLOW_REMOTE_SETTINGS: bool = _env('ALLOW_REMOTE_SETTINGS', '0') == '1'

    # CORS（前端 dev server）
    CORS_ORIGINS: list = _env(
        'CORS_ORIGINS',
        'http://localhost:5173,http://127.0.0.1:5173'
    ).split(',')


settings = Settings()
if settings.ALLOWED_HOSTS is None:
    from .security import default_allowed_hosts
    settings.ALLOWED_HOSTS = default_allowed_hosts(settings.HOST)

for d in (settings.DATA_DIR, settings.UPLOAD_DIR,
          settings.REBUILD_DIR, settings.REPORT_DIR,
          settings.LOG_DIR, settings.BACKUP_DIR):
    d.mkdir(parents=True, exist_ok=True)
