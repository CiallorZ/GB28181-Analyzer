#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""诊断规则元数据（单一事实来源）。

之前规则名、阶段归属、根因相关性分散在 `diagnosis.py` 与 `root_cause.py`
三处，新增规则必须同时改多个地方，容易出现语义漂移（例如 MED-001 在阶段
划分里属于「媒体链路」，在根因推理里却按协商类规则处理）。

这里集中定义每条规则的元数据，其余模块只读取，不再各自维护映射：

    stage    —— 结论阶段（signal / negotiation / media / codec / capture）
    family   —— 同族规则的细分（quality / codec / gap 等），供根因推理细分
    root     —— 是否参与根因链判定，以及参与哪一类失败环节

规则名同样集中在这里，`diagnosis.RULES` 作为兼容别名继续导出，
避免破坏既有导入路径。

    stage    —— 结论阶段（signal / negotiation / media / codec / capture）
    family   —— 同族规则的细分（quality / codec / gap 等），供根因推理细分
    root     —— 是否参与根因链判定，以及参与哪一类失败环节
"""
from __future__ import annotations

# 规则 ID -> 规则名（人类可读）
RULE_NAMES = {
    'SIP-001': 'INVITE 超时无响应',
    'SIP-002': 'REGISTER 超时无响应',
    'SIP-003': 'SIP 失败响应',
    'SIP-004': 'SIP 异常重传',
    'SIP-005': '请求与响应无法关联',
    'SIP-006': 'SIP 消息结构异常',
    'SIP-007': '会话非正常结束',
    'SIP-008': 'BYE 结束异常',
    'SIP-009': '业务流正常完成',
    'SIP-010': '请求超时无响应',
    'SDP-001': 'SDP 媒体地址异常',
    'SDP-002': 'SDP 协商与实际媒体不匹配',
    'SDP-003': 'SSRC 不一致',
    'SDP-004': 'SDP 结构异常',
    'SDP-005': '协商 SSRC 与实际媒体 SSRC 不一致',
    'MED-001': '信令成功但未发现 RTP',
    'MED-002': 'RTP 序号缺口',
    'MED-003': 'RTP 抖动异常',
    'MED-004': '媒体长时间静默',
    'MED-005': 'RTP 时间戳异常',
    'MED-006': '媒体码率异常下降',
    'MED-007': 'BYE 后仍有媒体传输',
    'MED-008': '抓到 RTP 但无法解码',
    'MED-009': 'RTCP 报告对端丢包偏高',
    'MED-010': '关键帧间隔异常',
    'MED-011': '视频码流中始终没有关键帧',
    'MED-012': '视频码流缺少参数集（SPS/PPS）',
    'MED-013': '只收到音频码流，没有视频码流',
    'CAP-001': '抓包不完整',
}

# 阶段顺序固定，便于前端按层展示。
STAGE_ORDER = ('signal', 'negotiation', 'media', 'codec', 'capture')

STAGE_LABELS = {
    'signal': '信令事务',
    'negotiation': 'SDP 协商',
    'media': '媒体链路',
    'codec': '编码与画面',
    'capture': '抓包范围',
    'other': '其他',
}

# 根因链关注的失败环节，与 root_cause.failure_stage 对应。
ROOT_STAGES = ('signaling', 'negotiation', 'media_path', 'media_quality',
               'codec', 'capture_scope')

# 每条规则：(阶段, 细分族, 根因环节)
#   阶段 —— 结论阶段
#   族   —— 同阶段内的细分，决定根因推理走哪条路径
#   根因 —— 参与根因链的环节；None 表示该规则只作提示，不指向失败环节
_RULE_META = {
    # ---- 信令 ----
    'SIP-001': ('signal', 'timeout', 'signaling'),
    'SIP-002': ('signal', 'timeout', 'signaling'),
    'SIP-003': ('signal', 'failure', 'signaling'),
    'SIP-004': ('signal', 'retransmit', 'signaling'),
    'SIP-005': ('signal', 'unmatched', 'signaling'),
    'SIP-006': ('signal', 'malformed', 'signaling'),
    'SIP-007': ('signal', 'abnormal_end', 'signaling'),
    'SIP-008': ('signal', 'bye', 'signaling'),
    'SIP-009': ('signal', 'completed', None),
    'SIP-010': ('signal', 'timeout', 'signaling'),
    # ---- 协商 ----
    'SDP-001': ('negotiation', 'address', 'negotiation'),
    'SDP-002': ('negotiation', 'mismatch', 'negotiation'),
    'SDP-003': ('negotiation', 'ssrc', 'negotiation'),
    'SDP-004': ('negotiation', 'malformed', 'negotiation'),
    'SDP-005': ('negotiation', 'ssrc', 'negotiation'),
    # ---- 媒体 ----
    'MED-001': ('media', 'no_rtp', 'media_path'),
    'MED-002': ('media', 'gap', 'media_quality'),
    'MED-003': ('media', 'jitter', 'media_quality'),
    'MED-004': ('media', 'silence', 'media_quality'),
    'MED-005': ('media', 'timestamp', 'media_quality'),
    'MED-006': ('media', 'bitrate', 'media_quality'),
    'MED-007': ('media', 'after_bye', 'media_quality'),
    'MED-009': ('media', 'peer_loss', 'media_quality'),
    # ---- 编码 ----
    'MED-008': ('codec', 'decode', 'codec'),
    'MED-010': ('codec', 'keyframe', 'codec'),
    'MED-011': ('codec', 'keyframe', 'codec'),
    'MED-012': ('codec', 'params', 'codec'),
    'MED-013': ('codec', 'decode', 'codec'),
    # ---- 抓包范围 ----
    'CAP-001': ('capture', 'scope', 'capture_scope'),
}


def rule_meta(rule_id: str) -> tuple:
    """返回 (stage, family, root_stage)；未知规则返回 ('other', 'unknown', None)。"""
    return _RULE_META.get(str(rule_id or ''), ('other', 'unknown', None))


def stage_of(rule_id: str) -> str:
    """规则所属阶段；未知规则归入「其他」。"""
    stage = rule_meta(rule_id)[0]
    return stage if stage in STAGE_LABELS else 'other'


def family_of(rule_id: str) -> str:
    """规则细分族，用于根因推理区分同类问题。"""
    return rule_meta(rule_id)[1]


def root_stage_of(rule_id: str):
    """规则指向的根因环节；不参与根因判定时返回 None。"""
    return rule_meta(rule_id)[2]


def rules_in_stage(stage: str) -> tuple:
    """某阶段涉及的全部规则 ID。"""
    return tuple(rid for rid, meta in _RULE_META.items() if meta[0] == stage)


def rules_for_root(root_stage: str) -> tuple:
    """指向某个根因环节的全部规则 ID。"""
    return tuple(rid for rid, meta in _RULE_META.items() if meta[2] == root_stage)
