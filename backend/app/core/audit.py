#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""清理审计日志（P0-1）

每次清理（自动 / 手动 / 清空全部 / 单任务删除）都在 DATA_DIR/audit.log 里
追加一行 JSON，记录时间、触发方、任务 id、原因、删除文件数与释放 MB，
供前端与人工复核“文件是什么时候、因为什么被删的”。只追加、不改写历史；
文件不存在时读取返回空列表。

轮转：audit.log 超过 AUDIT_MAX_BYTES（默认 5 MiB，与 analyzer.log 的
RotatingFileHandler 同口径）时，写入前把旧文件依次后移为 audit.log.1…
audit.log.N（最多保留 AUDIT_BACKUP_COUNT 份），再从头写新文件；
read_audit 会按新→旧的顺序跨所有轮转文件读，直到凑够 limit 条，
所以 GET /storage/audit 在轮转后仍能读到近期记录。
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from .config import settings

log = logging.getLogger('gb28181.audit')
_lock = threading.Lock()

# 单个审计文件上限（字节）与保留的轮转份数；超过上限写入时轮转。
# 审计条目约 200 字节/条，5 MiB 约 2.5 万条，日常清理频率下足够用很久，
# 上限只是防止长期运行无界增长。
AUDIT_MAX_BYTES = 5 * 1024 * 1024
AUDIT_BACKUP_COUNT = 3


def audit_path() -> Path:
    return settings.DATA_DIR / 'audit.log'


def _rotated_paths() -> list[Path]:
    """新→旧顺序的审计文件列表：audit.log、audit.log.1、…"""
    base = audit_path()
    return [base] + [base.with_name(base.name + '.%d' % i)
                     for i in range(1, AUDIT_BACKUP_COUNT + 1)]


def _rotate_locked() -> None:
    """在 _lock 内调用：audit.log 超限时依次后移，腾出新文件。"""
    base = audit_path()
    try:
        if not base.is_file() or base.stat().st_size < AUDIT_MAX_BYTES:
            return
    except OSError:
        return
    try:
        # 从最旧往新移：.N 丢弃，.N-1→.N，…，.1→.2，最后 audit.log→.1。
        for i in range(AUDIT_BACKUP_COUNT, 0, -1):
            src = base.with_name(base.name + '.%d' % i)
            if not src.is_file():
                continue
            if i == AUDIT_BACKUP_COUNT:
                src.unlink()  # 最旧一份丢弃
            else:
                os.replace(src, base.with_name(base.name + '.%d' % (i + 1)))
        if base.is_file():
            os.replace(base, base.with_name(base.name + '.1'))
    except OSError as exc:
        log.warning('审计日志轮转失败：%s', exc)


def log_audit(*, trigger: str, task_id: int | None, reason: str,
              removed: int = 0, freed_mb: float = 0.0,
              upload_only: bool = False) -> dict:
    """追加一条审计记录。trigger 取 auto / manual / delete-all / delete
    （delete 为单任务删除）四者之一。写入前若 audit.log 已超限先轮转。"""
    entry = {
        'time': datetime.now(timezone.utc).isoformat(),
        'trigger': trigger,
        'task_id': task_id,
        'reason': reason,
        'removed': int(removed),
        'freed_mb': round(float(freed_mb), 2),
        'upload_only': bool(upload_only),
    }
    try:
        with _lock:
            _rotate_locked()
            with open(audit_path(), 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    except OSError as exc:
        log.warning('写入清理审计日志失败：%s', exc)
    return entry


def read_audit(limit: int = 50) -> list[dict]:
    """返回最近 limit 条审计记录（时间倒序）。文件损坏的行会被跳过。

    按新→旧顺序跨 audit.log 与各轮转文件读，直到凑够 limit 条，
    因此轮转后仍能读到近期记录；读与写共用同一把锁，避免读到轮转一半的文件。
    """
    limit = max(1, min(500, limit))
    entries = []
    with _lock:
        for path in _rotated_paths():
            if len(entries) >= limit or not path.is_file():
                continue
            try:
                lines = path.read_text(encoding='utf-8').splitlines()
            except OSError:
                continue
            for line in reversed(lines):
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict):
                    entries.append(item)
                if len(entries) >= limit:
                    break
    return entries
