#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""错误分类目录（单一事实来源）。

分析失败时，界面需要区分「这是环境问题，去装工具」「这是抓包本身的问题，
换一份抓包」还是「这是本工具的缺陷，请反馈」。只靠中文文案匹配既脆弱又
无法国际化，因此错误在产生处就带上机器可读的 code。

`hint` 是给用户看的处置建议，`retryable` 表示换一份输入或补齐环境后重试
是否有意义。
"""
from __future__ import annotations

# 缺少外部工具：装好依赖后重试即可。
TOOL_MISSING = 'tool_missing'
# 抓包文件本身有问题：格式不对、损坏、不是有效抓包。
CAPTURE_INVALID = 'capture_invalid'
# 源文件已被保留策略清理或找不到。
SOURCE_MISSING = 'source_missing'
# 超出分析预算（时间、内存、载荷上限）。
BUDGET_EXCEEDED = 'budget_exceeded'
# 输入不被支持（扩展名、格式参数）。
UNSUPPORTED_INPUT = 'unsupported_input'
# 状态冲突：任务正在跑、正在清理、状态不对。
CONFLICT = 'conflict'
# 工具或平台内部缺陷。
INTERNAL_ERROR = 'internal_error'

ERROR_CATALOG = {
    TOOL_MISSING: {
        'label': '缺少运行依赖',
        'hint': '请在「系统设置 → 运行依赖」中安装或指定 TShark / FFmpeg，然后重新分析。',
        'retryable': True,
    },
    CAPTURE_INVALID: {
        'label': '抓包文件无法解析',
        'hint': '请确认文件是完整的 PCAP/PCAPNG，或换一份抓包重试。',
        'retryable': True,
    },
    SOURCE_MISSING: {
        'label': '源文件已不可用',
        'hint': '原始抓包已被保留策略清理，请重新上传后再分析。',
        'retryable': True,
    },
    BUDGET_EXCEEDED: {
        'label': '超出分析预算',
        'hint': '抓包过大或载荷过多，可缩小时间窗后再试。',
        'retryable': True,
    },
    UNSUPPORTED_INPUT: {
        'label': '输入不受支持',
        'hint': '请改用 PCAP、PCAPNG 或 CAP 格式的文件。',
        'retryable': True,
    },
    CONFLICT: {
        'label': '任务状态冲突',
        'hint': '任务当前不可执行该操作，请稍后重试。',
        'retryable': True,
    },
    INTERNAL_ERROR: {
        'label': '分析异常',
        'hint': '这是分析引擎的问题，请附带任务编号反馈。',
        'retryable': False,
    },
}


def error_info(code: str | None) -> dict:
    """返回错误分类信息；未知 code 归为内部错误。"""
    return ERROR_CATALOG.get(code or '', ERROR_CATALOG[INTERNAL_ERROR])


def classify_message(message: str | None) -> str:
    """在没有显式 code 时，从文案推断分类（兜底用）。

    只在确实无法在产生处判定时使用；优先在抛出点显式指定 code。
    """
    text = (message or '').lower()
    if not text:
        return INTERNAL_ERROR
    if '未找到 tshark' in text or '未找到 ffmpeg' in text or '未找到 capinfos' in text:
        return TOOL_MISSING
    if '源文件已不存在' in text or '没有关联抓包文件' in text:
        return SOURCE_MISSING
    if '预算' in text or '上限' in text:
        return BUDGET_EXCEEDED
    if '无法解析' in text or '损坏' in text or '不是有效的' in text:
        return CAPTURE_INVALID
    if '只支持' in text:
        return UNSUPPORTED_INPUT
    return INTERNAL_ERROR
