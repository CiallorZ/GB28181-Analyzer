#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""错误分类：错误码落库并随任务返回，前端据此给出针对性建议。"""
from __future__ import annotations

from app.models.entities import TaskStatus
from app.services import errors


def test_catalog_covers_known_codes():
    for code in (errors.TOOL_MISSING, errors.CAPTURE_INVALID,
                 errors.SOURCE_MISSING, errors.BUDGET_EXCEEDED,
                 errors.UNSUPPORTED_INPUT, errors.CONFLICT,
                 errors.INTERNAL_ERROR):
        info = errors.error_info(code)
        assert info['hint'], code
        assert isinstance(info['retryable'], bool)


def test_unknown_code_falls_back_to_internal():
    assert errors.error_info('nope')['label'] == errors.ERROR_CATALOG[
        errors.INTERNAL_ERROR]['label']
    assert errors.error_info(None)['label'] == errors.ERROR_CATALOG[
        errors.INTERNAL_ERROR]['label']


def test_classify_message_detects_tool_missing():
    assert errors.classify_message('未找到 tshark，请安装 Wireshark') == errors.TOOL_MISSING


def test_classify_message_detects_source_missing():
    assert errors.classify_message('源文件已不存在（可能被保留策略清理）') == errors.SOURCE_MISSING


def test_classify_message_detects_budget():
    assert errors.classify_message('TCP 载荷预算已用尽') == errors.BUDGET_EXCEEDED


def test_classify_message_defaults_to_internal():
    assert errors.classify_message('KeyError: foo') == errors.INTERNAL_ERROR
    assert errors.classify_message('') == errors.INTERNAL_ERROR


def test_failed_task_exposes_code_and_hint(client, db, make_task):
    task = make_task()
    task.status = TaskStatus.FAILED
    task.stage = '解析失败'
    task.error_message = '未找到 tshark，请安装 Wireshark'
    task.error_code = errors.TOOL_MISSING
    db.commit()

    body = client.get('/api/v1/tasks/%d' % task.id).json()
    assert body['error_code'] == errors.TOOL_MISSING
    assert body['error_hint']
    assert body['error_retryable'] is True


def test_task_without_error_has_no_hint(client, db, make_task):
    task = make_task()
    task.status = TaskStatus.COMPLETED
    db.commit()

    body = client.get('/api/v1/tasks/%d' % task.id).json()
    assert body.get('error_code') is None
    assert body.get('error_hint') is None
