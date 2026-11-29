#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""清理审计日志（P0-1）

每次清理（自动 / 手动 / 清空全部）都在 DATA_DIR/audit.log 里追加一行 JSON，
记录时间、触发方、任务 id、原因、删除文件数与释放 MB，供前端与人工复核
“文件是什么时候、因为什么被删的”。只追加、不改写历史；文件不存在时
读取返回空列表。
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path

from .config import settings

log = logging.getLogger('gb28181.audit')
_lock = threading.Lock()


def audit_path() -> Path:
    return settings.DATA_DIR / 'audit.log'


def log_audit(*, trigger: str, task_id: int | None, reason: str,
              removed: int = 0, freed_mb: float = 0.0,
              upload_only: bool = False) -> dict:
    """追加一条审计记录。trigger 取 auto / manual / delete-all 三者之一。"""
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
            with open(audit_path(), 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    except OSError as exc:
        log.warning('写入清理审计日志失败：%s', exc)
    return entry


def read_audit(limit: int = 50) -> list[dict]:
    """返回最近 limit 条审计记录（时间倒序）。文件损坏的行会被跳过。"""
    limit = max(1, min(500, limit))
    path = audit_path()
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except OSError:
        return []
    entries = []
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
