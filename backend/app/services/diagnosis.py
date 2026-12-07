#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
诊断规则引擎（M09）

严格遵循 PRD：
- 每条诊断必须能追溯到报文或计算数据
- 必须区分 confirmed / suspected / insufficient
- 不能把"没抓到"说成"没发生"
- 规则 ID 稳定可引用
"""
from __future__ import annotations

import ast
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from ipaddress import ip_address
from pathlib import Path
from statistics import median

from . import rule_meta

# 严重级别
CRITICAL = 'critical'
WARNING = 'warning'
INFO = 'info'
UNKNOWN = 'unknown'

# 证据等级
CONFIRMED = 'confirmed'
SUSPECTED = 'suspected'
INSUFFICIENT = 'insufficient'


@dataclass
class Diagnostic:
    rule_id: str
    severity: str
    evidence_level: str
    title: str
    description: str = ''

    session_id: int | None = None
    stream_id: int | None = None
    device_id: str = ''
    timestamp: float | None = None

    evidence: dict = field(default_factory=dict)
    possible_causes: list = field(default_factory=list)
    recommendations: list = field(default_factory=list)
    related_packet_ids: list = field(default_factory=list)


# ---------------------------------------------------------------
# 规则定义（便于后续配置化）
# ---------------------------------------------------------------
# 规则清单与元数据统一由 rule_meta 提供（单一事实来源）
# ---------------------------------------------------------------
RULES = dict(rule_meta.RULE_NAMES)

# 「已实现」只能包含检测代码真的能产出的规则。
#
# 之前的写法是 frozenset(RULES)：把「规则名清单」直接当成「实现清单」。
# 于是新增一条规则名、还没写检测逻辑时，/api/rules 依然报 implemented=true，
# 用户会把「没报错」误读成「没问题」—— 这个字段存在的唯一意义就没了。
#
# 现在的推导方式：扫描本模块源码，取出所有 Diagnostic(rule_id='XXX')
# 构造调用里的规则 ID —— 那正是检测代码能产出的全部规则。
# 规则 ID 出现在别处（例如 _VERDICT_FOCUS 的展示映射）不算数。
#
# 源码读不到时（PyInstaller 打包后 __file__ 指向的路径不存在）
# 退回下面的显式清单；它与扫描结果的一致性由 tests/test_rule_catalog.py
# 断言，两边不会各说各话。
_RULE_IMPLEMENTED_FALLBACK = frozenset({
    'SIP-001', 'SIP-002', 'SIP-003', 'SIP-004', 'SIP-005', 'SIP-006',
    'SIP-007', 'SIP-008', 'SIP-009', 'SIP-010',
    'SDP-001', 'SDP-002', 'SDP-003', 'SDP-004', 'SDP-005',
    'MED-001', 'MED-002', 'MED-003', 'MED-004', 'MED-005', 'MED-006',
    'MED-007', 'MED-008', 'MED-009', 'MED-010', 'MED-011', 'MED-012',
    'MED-013',
    'CAP-001',
})


def _emitted_rule_ids() -> frozenset:
    """扫描本模块源码，找出检测代码真正能产出的规则 ID。

    只认 Diagnostic(rule_id='XXX') 这类构造调用：规则 ID 出现在别的
    位置（展示映射、注释里的举例）并不代表存在检测逻辑。
    """
    try:
        source = Path(__file__).read_text(encoding='utf-8')
    except OSError:
        return frozenset()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return frozenset()
    ids = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Name) and func.id == 'Diagnostic'):
            continue
        for kw in node.keywords:
            if kw.arg != 'rule_id':
                continue
            value = kw.value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                ids.add(value.value)
    return frozenset(ids)


# 检测代码能产出的规则 = 源码里 Diagnostic(rule_id=...) 的集合
RULE_IMPLEMENTED = _emitted_rule_ids() or _RULE_IMPLEMENTED_FALLBACK

# 明确登记「有名字、暂时没有检测逻辑」的占位规则。
# 目前为空：rule_meta.RULE_NAMES 里的每条规则都有对应的检测代码。
# 以后只加规则名不写检测逻辑的规则会自动落到 implemented=false，
# 并需要在这里登记一笔，避免「静默未实现」。
RULE_PLACEHOLDERS = frozenset()


def rule_catalog() -> list[dict]:
    """规则清单（带实现状态），供 /api/rules 与前端展示"""
    return [{'id': k, 'name': v, 'implemented': k in RULE_IMPLEMENTED}
            for k, v in RULES.items()]


# ---------------------------------------------------------------
# 各规则的检测逻辑
# ---------------------------------------------------------------
def severity_order_clause(column):
    """SQL 层的严重级别排序：critical > warning > info > unknown

    SQLite/PostgreSQL 都会按枚举名称（CRITICAL/INFO/WARNING）的字母序排序，
    直接 order_by(severity) 会把 WARNING 排到 INFO 后面；诊断列表必须在
    SQL 里排好序再分页，否则第一页可能看不到 critical。
    """
    from sqlalchemy import case

    from ..models.entities import DiagnosticSeverity

    return case(
        (column == DiagnosticSeverity.CRITICAL, 0),
        (column == DiagnosticSeverity.WARNING, 1),
        (column == DiagnosticSeverity.INFO, 2),
        else_=9,
    )


def diagnose(task_data: dict) -> list[Diagnostic]:
    """对一次分析任务做全量诊断

    task_data 结构：
      sessions : [SessionInfo-like dict]
      streams  : [StreamStat-like dict]
      messages : [SipInfo-like dict]
      packets  : [packet dict]
      limits   : [capture limitation dict]
    """
    out: list[Diagnostic] = []
    sessions = task_data.get('sessions') or []
    streams = task_data.get('streams') or []
    messages = task_data.get('messages') or []

    # 建索引：会话 ID -> 其媒体流
    stream_by_session = {}
    for s in streams:
        sid = s.get('session_id')
        if sid is not None:
            stream_by_session.setdefault(sid, []).append(s)

    # ---- 信令层规则 ----
    out += _check_signal(sessions, messages, task_data.get('capture_end'))
    out += _check_business_flows(messages)

    # ---- SDP 层规则 ----
    out += _check_sdp(sessions)
    out += _check_ssrc_on_wire(sessions, streams)

    # ---- 媒体层规则 ----
    out += _check_media(sessions, streams, stream_by_session)
    out += _check_bye_media(sessions, streams)

    # ---- 抓包局限 ----
    out += _check_capture_limits(task_data)

    out.extend(_observations(sessions, streams, messages, task_data.get('capture_end')))

    out.sort(key=lambda d: (_severity_rank(d.severity),
                            d.timestamp if d.timestamp is not None else 0))
    return out


def _severity_rank(s: str) -> int:
    return {CRITICAL: 0, WARNING: 1, INFO: 2, UNKNOWN: 3}.get(s, 4)


# ---------------------------------------------------------------
# 一句话结论（纯本地规则，不调用 AI）
# ---------------------------------------------------------------
_EVIDENCE_RANK = {CONFIRMED: 0, SUSPECTED: 1, INSUFFICIENT: 2}

#  headlines 中用于"优先核对/复核"的短焦点，避免把整条 description 塞进来。
_VERDICT_FOCUS = {
    'SIP-001': 'INVITE 是否收到最终响应',
    'SIP-002': 'REGISTER 是否收到响应',
    'SIP-003': 'SIP 失败响应与业务结果',
    'SIP-005': '请求与响应是否同属一个事务',
    'SDP-001': 'SDP 媒体地址配置',
    'SDP-002': 'SDP 与实际媒体地址',
    'MED-001': '媒体链路是否真正建立',
    'MED-002': 'RTP 序号缺口与丢包位置',
    'MED-009': '下游链路与接收端丢包',
    'CAP-001': '抓包范围与过滤条件',
}

_VERDICT_GENERIC_ACTION = {
    'healthy': '保留本次抓包作为基线，无需额外处置',
    'observation': '补充覆盖信令与媒体路径的抓包后再复核',
    'attention': '按诊断证据逐项核对关联报文与端点',
    'blocked': '优先处理已确认阻断项并复测业务',
}

# 分阶段结论：规则 ID -> 分析阶段（顺序固定，便于展示与引用）
# 阶段的唯一来源是 rule_meta：这里只保留展示用的顺序与文案。
_MEDIA_STAGE_RULES = frozenset(rule_meta.rules_in_stage('media'))
_CODEC_STAGE_RULES = frozenset(rule_meta.rules_in_stage('codec'))
# 未映射到已知阶段的规则 ID 统一归入"其他"，避免 verdict blocked 但阶段全 ok。
_STAGE_KNOWN_RULES = (
    lambda rid: rid.startswith('SIP-'),
    lambda rid: rid.startswith('SDP-'),
    lambda rid: rid in _MEDIA_STAGE_RULES,
    lambda rid: rid in _CODEC_STAGE_RULES,
    lambda rid: rid == 'CAP-001',
)
_STAGE_DEFS = (
    ('signal', '信令事务', lambda rid: rid.startswith('SIP-')),
    ('negotiation', 'SDP 协商', lambda rid: rid.startswith('SDP-')),
    ('media', '媒体链路', lambda rid: rid in _MEDIA_STAGE_RULES),
    ('codec', '编码与画面', lambda rid: rid in _CODEC_STAGE_RULES),
    ('capture', '抓包范围', lambda rid: rid == 'CAP-001'),
    ('other', '其他', lambda rid: bool(rid) and not any(
        matches(rid) for matches in _STAGE_KNOWN_RULES)),
)
_STAGE_DEFAULT_HINT = {
    'signal': '信令事务报文',
    'negotiation': 'SDP 协商字段',
    'media': 'RTP/RTCP 媒体统计',
    'codec': '编码与关键帧统计',
    'capture': '抓包范围与过滤条件',
    'other': '其他诊断证据',
}


def _verdict_field(obj, key: str, default=None):
    """同时兼容 Diagnostic dataclass、ORM 行与 dict。

    ORM 行的 severity/evidence_level 是 Enum，str(DiagnosticSeverity.CRITICAL)
    会得到 'DiagnosticSeverity.CRITICAL' 而不是 'critical'，导致所有字符串比较
    失效；这里统一取 Enum.value 再返回。
    """
    if isinstance(obj, dict):
        value = obj.get(key, default)
    else:
        value = getattr(obj, key, default)
    if isinstance(value, Enum):
        return value.value
    return value


def _verdict_rank(d):
    """严重级别优先，同级按证据强度；rule_id/title 只做稳定排序用。"""
    return (
        _severity_rank(str(_verdict_field(d, 'severity') or '')),
        _EVIDENCE_RANK.get(str(_verdict_field(d, 'evidence_level') or ''), 3),
        str(_verdict_field(d, 'rule_id') or ''),
        str(_verdict_field(d, 'title') or ''),
    )


def _is_observation(d) -> bool:
    """纯观测项（如同一 SIP 事务的正常重传）。

    这类诊断出现在明细里是对的，但它不是问题：
    不能主导"一眼结论"，也不能把某个阶段说成需要关注。
    """
    evidence = _verdict_field(d, 'evidence')
    return isinstance(evidence, dict) and bool(evidence.get('observation_only'))


def build_stage_conclusions(diagnostics, sessions, streams, stats, limits) -> list[dict]:
    """把诊断按分析阶段折叠成一眼可读的阶段结论。

    顺序固定为 信令事务 / SDP 协商 / 媒体链路 / 编码与画面 / 抓包范围，
    若有未映射规则则追加"其他"阶段。每条结论只引用本阶段规则，证据不足时
    绝不写成已确认；纯规则计算，与 build_verdict 一样确定性、不修改传入数据。
    """
    items = [d for d in (diagnostics or []) if d is not None]
    capture_limited = bool(limits) or any(
        _verdict_field(d, 'rule_id') == 'CAP-001' for d in items)
    empty_capture = isinstance(stats, dict) and stats.get('count') == 0
    # "其他"阶段只在确有未映射规则时出现，保持常规结论仍为 5 个阶段。
    has_unmapped = any(
        _STAGE_DEFS[-1][2](str(_verdict_field(d, 'rule_id') or '')) for d in items)

    # 抓包局限（limits）即便没有对应诊断，也要在抓包阶段体现。
    limit_titles = [str(lim.get('message') or '').strip() for lim in (limits or [])
                    if isinstance(lim, dict) and str(lim.get('message') or '').strip()]
    limit_hint = limit_titles[0][:80] if limit_titles else _STAGE_DEFAULT_HINT['capture']
    has_sessions = bool(sessions)
    has_streams = bool(streams)
    data_available = {
        'signal': has_sessions,
        'negotiation': has_sessions,
        'media': has_streams,
        'codec': has_streams,
        'capture': not empty_capture,
        'other': True,
    }

    stages = []
    for key, label, matches in _STAGE_DEFS:
        if key == 'other' and not has_unmapped:
            continue
        group = [d for d in items
                 if matches(str(_verdict_field(d, 'rule_id') or ''))
                 and not _is_observation(d)]
        if key == 'capture' and capture_limited and not group:
            group = [{'severity': WARNING if not empty_capture else UNKNOWN,
                      'evidence_level': INSUFFICIENT,
                      'rule_id': 'CAP-001',
                      'title': limit_hint}]
        group.sort(key=_verdict_rank)

        if not group:
            status = 'ok'
            summary_text = ('未观察到相关数据' if not data_available[key]
                            else '未发现可确认异常')
            hint = _STAGE_DEFAULT_HINT[key]
            rule_ids = []
        else:
            leading = group[0]
            # blocked 只认 confirmed critical；attention 需要 warning/critical
            # 且至少是 suspected；info 或 insufficient 一律只作观察。
            problems = [d for d in group
                        if _severity_rank(str(_verdict_field(d, 'severity') or ''))
                        <= _severity_rank(WARNING)
                        and _verdict_field(d, 'evidence_level') != INSUFFICIENT]
            if any(_verdict_field(d, 'severity') == CRITICAL
                   and _verdict_field(d, 'evidence_level') == CONFIRMED
                   for d in problems):
                status = 'blocked'
            elif problems:
                status = 'attention'
            else:
                status = 'observation'

            title = str(_verdict_field(leading, 'title') or '').strip()
            evidence = str(_verdict_field(leading, 'evidence_level') or '')
            # 证据不足/疑似时只写"疑似"，绝不声称已确认。
            subject = ('疑似' + title if title and evidence != CONFIRMED
                       else title)
            if status == 'observation' and evidence != CONFIRMED:
                summary_text = '证据不足，%s，需复核' % (subject or _STAGE_DEFAULT_HINT[key])
            elif subject:
                summary_text = subject
            else:
                summary_text = ('仅观察到相关信息，需复核'
                                if status == 'observation' else '未发现可确认异常')
            hint = subject or _STAGE_DEFAULT_HINT[key]
            rule_ids = list(dict.fromkeys(
                str(_verdict_field(d, 'rule_id'))
                for d in group if _verdict_field(d, 'rule_id')))[:3]

        stages.append({
            'key': key,
            'label': label,
            'status': status,
            'summary': summary_text,
            'rule_ids': rule_ids,
            'evidence_hint': hint,
        })
    return stages


def build_verdict(diagnostics, sessions, streams, stats, limits) -> dict:
    """从已有诊断生成一个一眼可读的结论。

    严格保守：
    - 只有 critical + confirmed 才判为 blocked；
    - 只有 suspected/insufficient 时 headline 一定带"疑似/需复核"；
    - 有 warning/critical 时绝不输出"无问题"；
    - 存在抓包局限（CAP-001 或 limits）时明确声明结论仅反映抓包点。
    纯规则计算，不使用 AI，也不修改传入数据。
    """
    items = [d for d in (diagnostics or []) if d is not None]
    capture_limited = bool(limits) or any(
        _verdict_field(d, 'rule_id') == 'CAP-001' for d in items)
    empty_capture = isinstance(stats, dict) and stats.get('count') == 0

    problems = [d for d in items
                if _severity_rank(str(_verdict_field(d, 'severity') or ''))
                <= _severity_rank(WARNING)]
    confirmed_problems = [d for d in problems
                          if _verdict_field(d, 'evidence_level') == CONFIRMED]
    hard_blocker = any(
        _verdict_field(d, 'severity') == CRITICAL
        and _verdict_field(d, 'evidence_level') == CONFIRMED
        for d in items)

    if hard_blocker:
        status = 'blocked'
    elif problems:
        status = 'attention'
    elif [d for d in items if not _is_observation(d)] or capture_limited or empty_capture:
        status = 'observation'
    else:
        status = 'healthy'

    # 排序：严重级别 -> 证据强度 -> rule_id/title（确定性）。
    # 纯观测项不参与主规则排序：正常重传之类的现象不是问题，
    # 不能因为"只有它一条"就把它顶到一眼结论的主规则位置。
    leads = sorted((d for d in items if not _is_observation(d)),
                   key=_verdict_rank)[:3]
    best = min((_EVIDENCE_RANK.get(
        str(_verdict_field(d, 'evidence_level') or ''), 3) for d in leads),
        default=3)
    confidence = {0: CONFIRMED, 1: SUSPECTED, 2: INSUFFICIENT}.get(
        best, INSUFFICIENT)
    lead_rule_ids = list(dict.fromkeys(
        str(_verdict_field(d, 'rule_id'))
        for d in leads if _verdict_field(d, 'rule_id')))

    top_evidence = str(_verdict_field(leads[0], 'evidence_level') or '') if leads else ''
    needs_caution = (confidence != CONFIRMED
                     or (status != 'healthy' and top_evidence != CONFIRMED))

    lead_rule = lead_rule_ids[0] if lead_rule_ids else ''
    if status == 'healthy':
        headline = '本次抓包未发现可确认的问题'
    elif empty_capture and not problems:
        headline = '抓包中没有可分析的报文，无法判断业务状态'
    elif status == 'observation':
        headline = '仅有观察项或证据不足，暂不能判定根因'
    elif lead_rule == 'MED-001':
        headline = '信令成功，本抓包点未观察到匹配 RTP'
        if needs_caution:
            headline += '，仍需复核媒体路径'
    else:
        title = str(_verdict_field(leads[0], 'title') or '') if leads else ''
        focus = _VERDICT_FOCUS.get(lead_rule) or RULES.get(lead_rule) or title or '诊断证据'
        if status == 'attention' and needs_caution:
            headline = '存在疑似问题，优先复核 %s' % focus
        elif status == 'blocked' and needs_caution:
            headline = '疑似 %s，需复核后再处置' % focus
        else:
            confirmed_rule_ids = {str(_verdict_field(d, 'rule_id'))
                                  for d in confirmed_problems
                                  if _verdict_field(d, 'rule_id')}
            count = max(len(confirmed_rule_ids) or len(confirmed_problems), 1)
            headline = '发现 %d 项已确认问题，优先核对 %s' % (count, focus)

    if capture_limited:
        headline += '，结论仅反映抓包点'

    actions: list[str] = []
    for d in leads:
        for rec in (_verdict_field(d, 'recommendations') or []):
            if not isinstance(rec, str):
                continue
            text = rec.strip()
            if text and text not in actions:
                actions.append(text)
                if len(actions) == 3:
                    break
        if len(actions) == 3:
            break
    if not actions:
        if status == 'observation' and capture_limited:
            actions = ['在信令与媒体都经过的节点补抓包后再复核']
        else:
            actions = [_VERDICT_GENERIC_ACTION[status]]

    # 业务结论：SIP-009 正面记录里解析出的业务结果（目录/录像/设备等），
    # 随一眼结论一起返回，供结果页首屏直接呈现。只取有 summary 的项。
    business_conclusions = []
    for d in items:
        if str(_verdict_field(d, 'rule_id') or '') != 'SIP-009':
            continue
        evidence = _verdict_field(d, 'evidence')
        if not isinstance(evidence, dict):
            continue
        biz = evidence.get('business')
        if not isinstance(biz, dict) or not biz.get('summary'):
            continue
        business_conclusions.append({
            'title': str(_verdict_field(d, 'title') or ''),
            'summary': str(biz.get('summary') or ''),
            'kind': str(biz.get('kind') or ''),
        })

    return {
        'status': status,
        'headline': headline,
        'confidence': confidence,
        'lead_rule_ids': lead_rule_ids,
        'actions': actions,
        'business_conclusions': business_conclusions,
        'stages': build_stage_conclusions(
            diagnostics, sessions, streams, stats, limits),
    }


def _packets_of(messages: list, call_ids: list, predicate, limit: int = 5
                ) -> list[int]:
    """取满足条件的报文号，用于 related_packet_ids"""
    wanted = set(c for c in call_ids if c)
    ids = []
    for m in messages:
        if m.get('call_id') not in wanted:
            continue
        if predicate(m) and m.get('packet_number'):
            ids.append(m['packet_number'])
            if len(ids) >= limit:
                break
    return ids


# ---------------------------------------------------------------
# 业务结论（SIP-009 的内容层）：把 MESSAGE 报文里解析出的业务结果
# 翻译成人话结论。纪律（第 7 轮校准报告 §1.1）：
# - 结论只能来自解析出的证据（xml_items / record_items / gb_fields），
#   绝不从 Subject 头或未解析字段推断；
# - 缺失数据时明说“未观察到”，不编造；
# - 只是正面记录（observation_only），不进 verdict 的问题判定。
# ---------------------------------------------------------------
_BUSINESS_NAME_LIMIT = 5    # 结论里具名列出的结果条数上限
_BUSINESS_DEVICE_LIMIT = 3  # 结论里具名列出的设备数上限


def _new_business_content() -> dict:
    return {
        'devices': [],      # 去重后的 DeviceID（首次出现顺序）
        'items': [],        # DeviceList 明细，按 DeviceID 去重
        'item_ids': set(),
        'records': [],      # RecordList 明细，按 (FilePath, StartTime) 去重
        'record_keys': set(),
        'ranges': [],       # (StartTime, EndTime) 查询时间范围，去重
        'info': {},         # device_id -> {Manufacturer, Model, Firmware, DeviceName}
        'status': {},       # device_id -> Status
        'online': {},       # device_id -> Online（ONLINE/OFFLINE）
        'result_by_device': {},  # device_id -> Result
        'results': [],      # 去重后的 Result 值
        'sum_nums': [],     # 去重后的 SumNum 值
    }


def _collect_business_content(c: dict, m: dict) -> None:
    """从一条 MESSAGE 请求报文里收集业务结论素材。"""
    did = (m.get('device_id') or '').strip()
    if did and did not in c['devices']:
        c['devices'].append(did)
    for it in (m.get('xml_items') or []):
        if not isinstance(it, dict):
            continue
        key = (it.get('DeviceID') or '').strip()
        if key:
            if key in c['item_ids']:
                continue
            c['item_ids'].add(key)
        c['items'].append(it)
    for rec in (m.get('record_items') or []):
        if not isinstance(rec, dict):
            continue
        key = ((rec.get('FilePath') or '').strip(),
               (rec.get('StartTime') or '').strip())
        if key in c['record_keys']:
            continue
        c['record_keys'].add(key)
        c['records'].append(rec)
    fields = m.get('gb_fields') or {}
    if not isinstance(fields, dict):
        return
    start = (fields.get('StartTime') or '').strip()
    end = (fields.get('EndTime') or '').strip()
    if start and end and (start, end) not in c['ranges']:
        c['ranges'].append((start, end))
    if did:
        info = c['info'].setdefault(did, {})
        for key in ('Manufacturer', 'Model', 'Firmware', 'DeviceName'):
            value = (fields.get(key) or '').strip()
            if value and key not in info:
                info[key] = value
        status = (fields.get('Status') or '').strip()
        if status and did not in c['status']:
            c['status'][did] = status
        online = (fields.get('Online') or '').strip()
        if online and did not in c['online']:
            c['online'][did] = online
    result = (fields.get('Result') or '').strip() or (m.get('result') or '').strip()
    if result and result not in c['results']:
        c['results'].append(result)
    if result and did and did not in c['result_by_device']:
        c['result_by_device'][did] = result
    total = (fields.get('SumNum') or '').strip()
    if total and total not in c['sum_nums']:
        c['sum_nums'].append(total)


def _business_item_name(it: dict) -> str:
    return ((it.get('Name') or it.get('DeviceID') or it.get('FilePath') or '')
            .strip() or '未命名')


def _business_query_phrase(devices: list) -> str:
    """查询对象短语：一个设备具名，多个只给个数，没有则为空。"""
    if len(devices) == 1:
        return '向设备 %s' % devices[0]
    if len(devices) > 1:
        return '向 %d 个设备' % len(devices)
    return ''


def _summarize_business(method: str, cmd_type: str, content: dict | None,
                        total: int, done: int):
    """为一组 MESSAGE 业务流生成一句话业务结论。

    返回 (summary, business)：没有内容可讲时 summary 为 None（只保留
    完成数记录）；business 是进 evidence 的结构化摘要。
    """
    kind = (cmd_type or '').strip() or method.lower()
    if content is None:
        return None, None
    if method == 'SUBSCRIBE':
        # 订阅本身不带业务结果，目录内容随 NOTIFY 推送，在 NOTIFY 组里结论。
        return None, None
    devices = content['devices']
    phrase = _business_query_phrase(devices)
    business: dict = {'kind': kind}
    if devices:
        business['targets'] = devices[:10]
    summary = None

    if kind == 'Catalog':
        items = content['items']
        if items:
            names = [_business_item_name(it)
                     for it in items[:_BUSINESS_NAME_LIMIT]]
            if method == 'NOTIFY':
                # 目录订阅：内容由设备推送，不是本组主动查询。
                if len(devices) == 1:
                    head = '设备 %s 推送目录' % devices[0]
                elif devices:
                    head = '%d 个设备推送目录' % len(devices)
                else:
                    head = '推送目录'
                summary = ('目录订阅：%s，返回 %d 个设备/通道：%s（共 %d 个）'
                           % (head, len(items), '、'.join(names), len(items)))
            else:
                head = (phrase + ' ' if phrase else '') + '查询目录'
                summary = ('目录查询：%s，返回 %d 个设备/通道：%s（共 %d 个）'
                           % (head, len(items), '、'.join(names), len(items)))
            business['total'] = len(items)
            business['names'] = names
        elif devices:
            if method == 'NOTIFY':
                if len(devices) == 1:
                    head = '设备 %s 推送' % devices[0]
                else:
                    head = '%d 个设备推送' % len(devices)
                summary = '目录订阅：%s，未观察到目录内容' % head
            else:
                summary = '目录查询：%s发起查询，未观察到目录响应内容' % (
                    phrase + ' ' if phrase else '')
    elif kind == 'RecordInfo':
        ranges = content['ranges']
        range_text = ''
        if ranges:
            start, end = ranges[0]
            range_text = ' 在 %s 至 %s' % (start, end)
            business['start_time'] = start
            business['end_time'] = end
        total_n = None
        if content['sum_nums']:
            try:
                total_n = int(content['sum_nums'][0])
            except (TypeError, ValueError):
                total_n = None
        if total_n is None:
            total_n = len(content['records'])
        if content['records'] or total_n:
            names = [_business_item_name(r)
                     for r in content['records'][:_BUSINESS_NAME_LIMIT]]
            head = (phrase + ' ' if phrase else '') + '查询'
            summary = ('录像查询：%s%s的录像，返回 %d 条'
                       % (head, range_text, total_n))
            if names:
                summary += '：%s' % '、'.join(names)
                if total_n > len(names):
                    summary += '……'
                summary += '（共 %d 条）' % total_n
            if (content['sum_nums'] and content['records']
                    and len(content['records']) < total_n):
                summary += '（本次抓包内含 %d 条明细）' % len(content['records'])
            business['total'] = total_n
            if names:
                business['names'] = names
        elif devices:
            summary = '录像查询：%s发起查询%s，未观察到录像响应内容' % (
                phrase + ' ' if phrase else '', range_text)
    elif kind == 'DeviceInfo':
        parts = []
        for did in devices[:_BUSINESS_DEVICE_LIMIT]:
            info = content['info'].get(did, {})
            bits = []
            if info.get('DeviceName'):
                bits.append('名称 %s' % info['DeviceName'])
            if info.get('Manufacturer'):
                bits.append('厂商 %s' % info['Manufacturer'])
            if info.get('Model'):
                bits.append('型号 %s' % info['Model'])
            if info.get('Firmware'):
                bits.append('固件 %s' % info['Firmware'])
            if bits:
                parts.append('设备 %s（%s）' % (did, '、'.join(bits)))
            else:
                parts.append('设备 %s 未观察到设备信息响应内容' % did)
        if parts:
            summary = '设备信息：' + '；'.join(parts)
            if len(devices) > _BUSINESS_DEVICE_LIMIT:
                summary += '（共 %d 个设备）' % len(devices)
    elif kind == 'DeviceStatus':
        # 在线状态看 <Online>，<Status> 是设备自报状态（OK/ERROR），
        # <Result> 是本次查询本身成没成：ERROR 时优先报出。
        parts = []
        for did in devices[:_BUSINESS_DEVICE_LIMIT]:
            result = content['result_by_device'].get(did, '')
            online = content['online'].get(did, '')
            status = content['status'].get(did, '')
            if result == 'ERROR':
                parts.append('设备 %s 状态查询返回 ERROR' % did)
            elif online == 'ONLINE':
                parts.append('设备 %s 在线' % did)
            elif online == 'OFFLINE':
                parts.append('设备 %s 离线' % did)
            elif status == 'OK':
                parts.append('设备 %s 状态正常' % did)
            elif status == 'ERROR':
                parts.append('设备 %s 状态异常' % did)
            elif status:
                parts.append('设备 %s 状态为 %s' % (did, status))
            elif result == 'OK':
                parts.append('设备 %s 状态查询返回 OK' % did)
            elif result:
                parts.append('设备 %s 状态查询结果为 %s' % (did, result))
            else:
                parts.append('设备 %s 未观察到状态值' % did)
        if parts:
            summary = '设备状态：' + '；'.join(parts)
            if len(devices) > _BUSINESS_DEVICE_LIMIT:
                summary += '（共 %d 个设备）' % len(devices)
    elif kind == 'DeviceControl':
        if content['results']:
            summary = '设备控制：%d 条控制指令，响应结果为 %s' % (
                total, '、'.join(content['results']))
    elif kind == 'Alarm':
        if devices:
            shown = devices[:_BUSINESS_DEVICE_LIMIT]
            summary = '报警：设备 %s 上报报警' % '、'.join(shown)
            if len(devices) > _BUSINESS_DEVICE_LIMIT:
                summary += '（共 %d 个设备）' % len(devices)

    if summary:
        business['summary'] = summary
        return summary, business
    return None, None


def _check_business_flows(messages: list) -> list[Diagnostic]:
    """SIP-009：MESSAGE / SUBSCRIBE / NOTIFY 业务流正面完成记录。

    按（方法，CmdType）聚合事务：同一事务键（Call-ID、CSeq、方法、
    Via 分支）内收到 200–299 响应即算完成；每组完成数 > 0 时产出一条
    聚合 INFO 诊断，只作正面记录（observation_only），不进结论层。
    """
    tx: dict = {}
    order: list = []
    for m in messages or []:
        method = (m.get('cseq_method') or m.get('method') or '').upper()
        if method not in ('MESSAGE', 'SUBSCRIBE', 'NOTIFY'):
            continue
        key = (m.get('call_id'), m.get('cseq_number'), method,
               m.get('via_branch'))
        if any(v is None or v == '' for v in key):
            continue
        slot = tx.get(key)
        if slot is None:
            slot = {'method': method, 'cmd_type': '', 'packets': [],
                    'completed': False}
            tx[key] = slot
            order.append(key)
        if m.get('is_request'):
            slot['cmd_type'] = m.get('gb_command') or slot['cmd_type']
        elif (m.get('status_code') is not None
              and 200 <= m['status_code'] < 300):
            slot['completed'] = True
        if m.get('packet_number'):
            slot['packets'].append(m['packet_number'])
    groups: dict = {}
    group_order: list = []
    for key in order:
        slot = tx[key]
        gkey = (slot['method'], slot['cmd_type'])
        g = groups.get(gkey)
        if g is None:
            g = {'method': slot['method'], 'cmd_type': slot['cmd_type'],
                 'completed': 0, 'total': 0, 'packets': []}
            groups[gkey] = g
            group_order.append(gkey)
        g['total'] += 1
        if slot['completed']:
            g['completed'] += 1
        g['packets'].extend(slot['packets'])
    # 业务结论素材：按（方法，CmdType）从请求报文里收集解析出的内容
    # （设备目录明细、录像明细、设备信息字段等），与事务计数分开算。
    content_by_group: dict = {}
    for m in messages or []:
        if not m.get('is_request'):
            continue
        method = (m.get('cseq_method') or m.get('method') or '').upper()
        if method not in ('MESSAGE', 'SUBSCRIBE', 'NOTIFY'):
            continue
        gkey = (method, m.get('gb_command') or '')
        slot = content_by_group.get(gkey)
        if slot is None:
            slot = _new_business_content()
            content_by_group[gkey] = slot
        _collect_business_content(slot, m)
    out = []
    for gkey in group_order:
        g = groups[gkey]
        if g['completed'] <= 0:
            continue
        method = g['method']
        if method == 'SUBSCRIBE':
            label = '订阅'
        elif method == 'NOTIFY':
            label = '通知'
        else:
            label = _CMD_LABELS.get(g['cmd_type']) or g['cmd_type'] or method
        total, done = g['total'], g['completed']
        if done == total:
            desc = '%d 条 %s 事务均收到 2xx 响应' % (total, method)
        else:
            desc = '%d 条 %s 事务中 %d 条收到 2xx 响应' % (total, method, done)
        description = desc + '，业务流正常完成。'
        evidence = {'method': method, 'cmd_type': g['cmd_type'],
                    'completed': done, 'total': total,
                    'observation_only': True}
        summary, business = _summarize_business(
            method, g['cmd_type'], content_by_group.get(gkey), total, done)
        if summary:
            description += ' ' + summary
            evidence['business'] = business
        out.append(Diagnostic(
            rule_id='SIP-009', severity=INFO, evidence_level=CONFIRMED,
            title='%s正常完成（%d/%d）' % (label, done, total),
            description=description,
            evidence=evidence,
            related_packet_ids=g['packets'][:5],
            possible_causes=[], recommendations=[],
        ))
    return out


_CMD_LABELS = {
    'Keepalive': '心跳保活',
    'DeviceControl': '设备控制',
    'Catalog': '目录查询',
    'RecordInfo': '录像检索',
    'Alarm': '报警',
    'MediaStatus': '媒体状态',
    'DeviceInfo': '设备信息',
    'DeviceStatus': '设备状态',
    'ConfigDownload': '配置下载',
    'PresetQuery': '预置位查询',
    'DeviceConfig': '设备配置',
}


def _check_signal(sessions: list, messages: list,
                  capture_end: float | None = None) -> list[Diagnostic]:
    out = []
    for s in sessions:
        sid = s.get('id')
        dev = s.get('device_id') or ''
        signal_status = s.get('signal_status')
        call_ids = s.get('call_ids') or []

        # SIP-001 INVITE 无最终响应。
        # 观察窗口太短时不能断言"没有响应"——抓包可能只是没覆盖到。
        # SIP-002（REGISTER）已有同类保护，这里补齐 INVITE。
        window = None
        if capture_end is not None and s.get('start_time') is not None:
            window = capture_end - s['start_time']
        too_short = window is not None and window < 32

        if signal_status == 'incomplete' and too_short:
            out.append(Diagnostic(
                rule_id='SIP-001',
                severity=INFO,
                evidence_level=INSUFFICIENT,
                title='观察窗口内未见 INVITE 最终响应',
                description=('设备 %s 的 INVITE 没有观察到最终响应，'
                             '但本次抓包在该请求之后只覆盖了 %.1f 秒，'
                             '不足以判断是设备未响应还是抓包未覆盖。'
                             % (dev or '未知', window)),
                session_id=sid, device_id=dev,
                timestamp=s.get('start_time'),
                evidence={'signal_status': signal_status,
                          'call_ids': call_ids[:3],
                          'window_seconds': round(window, 3)},
                related_packet_ids=_packets_of(
                    messages, call_ids,
                    lambda m: m.get('is_request') and m.get('method') == 'INVITE',
                    limit=3),
                possible_causes=['抓包时长不足以覆盖响应',
                                 '对端确实未响应'],
                recommendations=['延长抓包时长后重新分析',
                                 '在对端侧同时抓包确认'],
            ))
        elif signal_status == 'incomplete':
            out.append(Diagnostic(
                rule_id='SIP-001',
                severity=CRITICAL,
                evidence_level=SUSPECTED,
                title='INVITE 未收到最终响应',
                description=('设备 %s 的 INVITE 请求没有收到 2xx/3xx-6xx 最终响应，'
                             '只观察到临时响应或完全没有响应。'
                             '可能原因：下级未处理、信令路径不通、或抓包未覆盖响应方向。'
                             % (dev or '未知')),
                session_id=sid, device_id=dev,
                timestamp=s.get('start_time'),
                evidence={'signal_status': signal_status,
                          'call_ids': call_ids[:3],
                          'window_seconds': (round(window, 3)
                                             if window is not None else None)},
                related_packet_ids=_packets_of(
                    messages, call_ids,
                    lambda m: m.get('is_request') and m.get('method') == 'INVITE',
                    limit=3),
                possible_causes=['对端未响应 INVITE',
                                 '信令经过的节点不通',
                                 '抓包点只捕获了单向信令'],
                recommendations=['在对端侧同时抓包，确认 INVITE 是否到达',
                                 '检查 SIP 端口连通性',
                                 '确认对端平台是否在线'],
            ))

        # SIP-003 失败响应
        if signal_status == 'failed':
            code = s.get('final_code')
            # M-09：3xx/487 不是“被拒绝”——重定向与主叫取消各有文案，
            # signal_status 仍为 failed（见 _judge_signal），只修正结论措辞。
            if code and 300 <= code < 400:
                sip003_title = '点播被重定向（SIP %s）' % code
                sip003_desc = ('设备 %s 的 INVITE 返回 %s，对端要求重定向'
                               '到另一地址，本次点播未跟进。'
                               % (dev or '未知', code))
            elif code == 487:
                sip003_title = '点播被取消（SIP 487）'
                sip003_desc = ('设备 %s 的 INVITE 在建立前被主叫取消'
                               '（487），不是对端拒绝。' % (dev or '未知'))
            else:
                sip003_title = '点播被拒绝（SIP %s）' % (code or '错误响应')
                sip003_desc = ('设备 %s 的 INVITE 返回 %s，点播未建立。'
                               % (dev or '未知', code or '非 2xx 响应'))
            out.append(Diagnostic(
                rule_id='SIP-003',
                severity=CRITICAL,
                evidence_level=CONFIRMED,
                title=sip003_title,
                description=sip003_desc,
                session_id=sid, device_id=dev,
                timestamp=s.get('start_time'),
                evidence={'final_code': code},
                related_packet_ids=_packets_of(
                    messages, call_ids,
                    lambda m: (
                        not m.get('is_request') and m.get('status_code')
                        and (m['status_code'] == code if code
                             else m['status_code'] >= 300)),
                    limit=3),
                possible_causes=['设备不在目录中或通道不存在',
                                 '权限/鉴权拒绝',
                                 '设备离线',
                                 '资源不足'],
                recommendations=['核对该设备/通道是否在下级目录中',
                                 '检查上级点播的通道 ID 是否正确',
                                 '查看对端返回的错误原因短语'],
            ))

        if s.get('end_reason') == 'abnormal':
            def bye_key(m):
                return m.get('call_id'), m.get('cseq_number'), m.get('via_branch')

            requests = {
                bye_key(m) for m in messages
                if m.get('call_id') in call_ids and m.get('method') == 'BYE'
                and m.get('is_request') and m.get('cseq_number') is not None
                and m.get('via_branch')
            }
            failure = next((
                m for m in messages if m.get('method') == 'BYE'
                and not m.get('is_request') and 300 <= (m.get('status_code') or 0) <= 699
                and bye_key(m) in requests
            ), None)
            code = failure['status_code'] if failure else None
            packets = _packets_of(
                messages, call_ids,
                lambda m: m.get('is_request') and m.get('method') == 'BYE'
                and (failure is None or bye_key(m) == bye_key(failure)),
                limit=3)
            if failure and failure.get('packet_number'):
                packets.append(failure['packet_number'])
            # 同一个事实（会话结束异常）只报一条：
            # 看到了 BYE 失败响应码 -> SIP-008（证据具体，可作已确认）；
            # 只看到 BYE 请求、没看到任何最终响应 -> SIP-007
            # （可能是抓包没覆盖响应方向，只作疑似）。
            if failure is not None:
                out.append(Diagnostic(
                    rule_id='SIP-008',
                    severity=WARNING,
                    evidence_level=CONFIRMED,
                    title='BYE 返回 SIP %d' % code,
                    description='抓包中观察到匹配的 BYE 失败响应 SIP %d，会话结束事务未正常完成。' % code,
                    session_id=sid, device_id=dev,
                    timestamp=s.get('end_time'),
                    evidence={'bye_time': s.get('end_time'), 'bye_response_code': code},
                    related_packet_ids=packets,
                    possible_causes=['对端 SIP 栈事务处理不完整',
                                     'BYE 的响应方向未被抓包'],
                    recommendations=['要求对端修复 BYE 事务响应',
                                     '检查是否只是抓包未覆盖响应方向'],
                ))
            else:
                out.append(Diagnostic(
                    rule_id='SIP-007',
                    severity=WARNING,
                    evidence_level=SUSPECTED,
                    title='会话结束事务未正常完成',
                    description=('本次抓包观察到 BYE 请求，但未观察到与该 BYE 匹配的最终响应，'
                                 '会话结束事务未正常完成；也可能是抓包未覆盖响应方向。'),
                    session_id=sid, device_id=dev,
                    timestamp=s.get('end_time'),
                    evidence={'bye_time': s.get('end_time'), 'bye_response_code': None,
                              'end_reason': 'abnormal', 'call_ids': call_ids},
                    related_packet_ids=packets,
                    possible_causes=['对端未处理 BYE 事务',
                                     'BYE 的响应方向未被抓包'],
                    recommendations=['核对抓包时间范围与响应方向',
                                     '确认对端是否收到了 BYE 并回复'],
                ))
    return out


def _check_bye_media(sessions: list, streams: list) -> list[Diagnostic]:
    """MED-007：BYE 之后仍有媒体传输

    这是资源未释放的信号：会话已结束但设备仍在推流，
    会持续占用带宽与端口，长期可能导致端口耗尽。
    """
    out = []
    for s in sessions:
        sid = s.get('id')
        end = s.get('end_time')
        # 只要有明确的 BYE 时间点就检查，不限定 end_reason
        # （abnormal 只代表 BYE 没收到响应，BYE 本身仍已发出）
        if end is None:
            continue
        # 找该会话关联的流中，起始时间晚于 BYE 的
        for st in streams:
            if st.get('session_id') != sid:
                continue
            st_start = st.get('start_time')
            if st_start is None or st_start <= end + 0.5:
                continue
            out.append(Diagnostic(
                rule_id='MED-007',
                severity=WARNING,
                evidence_level=SUSPECTED,
                title='BYE 后仍有媒体传输',
                description=('会话 %s 在 %.3fs 已发出 BYE，'
                             '但流 SSRC=%08x 从 %.3fs 才开始传输（晚 %.3f 秒）。'
                             '两种可能：设备未按信令停止推流，'
                             '或该流实际属于另一次点播（关联需人工确认）。'
                             % (s.get('device_id') or '未知', end,
                                st.get('ssrc') or 0, st_start,
                                st_start - end)),
                session_id=sid, stream_id=st.get('id'),
                device_id=s.get('device_id') or '',
                timestamp=st_start,
                evidence={'bye_time': end, 'media_start': st_start,
                          'delay': round(st_start - end, 3),
                          'ssrc': '%08x' % (st.get('ssrc') or 0),
                          'packet_count': st.get('packet_count'),
                          'note': '仅凭时间关系无法区分"残留推流"与"另一轮会话"'},
                possible_causes=[
                    '设备未正确处理 BYE，停止推流有延迟',
                    '端口未及时释放，残留连接继续传输',
                    '该媒体流实际属于另一轮会话（关联可能误判）',
                    '抓包点存在缓冲，导致媒体包时间戳偏后',
                ],
                recommendations=[
                    '确认该 SSRC 是否在其他会话中出现',
                    '核对设备侧会话释放日志',
                    '在设备侧同时抓包对比时间关系',
                ],
            ))
    return out


def _parse_ssrc(raw: str) -> int | None:
    """把 SSRC 文本归一化成整数

    国标里 SSRC 的写法不统一：
      - 十进制：`0600001869`（前导 0 是定宽填充，不是八进制）→ 600001869
      - 十六进制：`0x23C34D4D` / `23C34D4D`
    比较前必须归一化，否则十进制与十六进制会被误判为"不一致"。
    """
    if not raw:
        return None
    t = raw.strip()
    if t.lower().startswith('0x'):
        try:
            return int(t, 16)
        except ValueError:
            return None
    if t.isdigit():
        try:
            return int(t, 10)
        except ValueError:
            return None
    try:
        return int(t, 16)
    except ValueError:
        return None


def _ssrc_pair_equal(a: str, b: str) -> bool:
    """两个 SSRC 文本是否表示同一个值（兼容十进制/十六进制混写）"""
    va, vb = _parse_ssrc(a), _parse_ssrc(b)
    if va is not None and vb is not None:
        return va == vb
    # 都解析不出来时退回字符串比较，避免漏报
    return a.strip().lower().lstrip('0') == b.strip().lower().lstrip('0')


def _check_sdp(sessions: list) -> list[Diagnostic]:
    out = []
    for s in sessions:
        sid = s.get('id')
        dev = s.get('device_id') or ''

        # SDP-003 SSRC 不一致：同一会话内 INVITE offer 的 y= 与 200 OK
        # answer 的 y= 应当一致（§6.1：SSRC 由本域产生并经 INVITE 发给
        # 设备，设备在 200 OK 中携带此值）。Subject 第二字段是媒体流
        # 序列号（附录 K/L），不是 SSRC，绝不参与比较。标准示例自身在
        # SSRC 写法上不严谨（J.4.5 的 9 位与 10 位），单凭值不等只给
        # suspected，不作已确认违规。
        offer_ssrc = (s.get('sdp_offer_ssrc') or '').strip()
        sdp_ssrc = (s.get('sdp_ssrc') or '').strip()
        if offer_ssrc and sdp_ssrc:
            # 两个字段可能是十进制也可能是十六进制，不能直接字符串比
            if not _ssrc_pair_equal(offer_ssrc, sdp_ssrc):
                out.append(Diagnostic(
                    rule_id='SDP-003',
                    severity=WARNING,
                    evidence_level=SUSPECTED,
                    title='SSRC 不一致',
                    description=('设备 %s 的 INVITE 携带的 SSRC 为 %s，'
                                 '而 200 OK 回的 SSRC 为 %s。'
                                 '两者不一致时，按协商 SSRC 定位码流的接收端可能无法定位码流。'
                                 % (dev or '未知', offer_ssrc, sdp_ssrc)),
                    session_id=sid, device_id=dev,
                    timestamp=s.get('start_time'),
                    evidence={'offer_ssrc': offer_ssrc, 'answer_ssrc': sdp_ssrc},
                    related_packet_ids=list(dict.fromkeys(
                        # offer 在前、answer 在后：点开诊断要能同时看到
                        # INVITE 的 y= 与 200 OK 的 y= 各是多少。
                        s[key] for key in ('sdp_offer_packet',
                                           'sdp_ssrc_packet') if s.get(key)
                    )),
                    possible_causes=['设备未按 INVITE 的 y= 回填 SSRC',
                                     'INVITE 与 200 OK 由不同模块填充'],
                    recommendations=['核对设备是否按 INVITE 的 y= 回填 200 OK 的 SSRC',
                                     '或确认接收端以哪个字段为准'],
                ))

        # SDP-002 协商端口与实际媒体不匹配
        if s.get('media_status') == 'no_media' and s.get('signal_status') == 'success':
            out.append(Diagnostic(
                rule_id='MED-001',
                severity=CRITICAL,
                evidence_level=SUSPECTED,
                title='信令成功但未发现 RTP 媒体',
                description=('设备 %s 的 INVITE 已收到成功最终响应，'
                             '但抓包中没有任何对应的 RTP 包。'
                             'SDP 协商的是 %s:%s（%s）。'
                             % (dev or '未知',
                                s.get('negotiated_ip') or '?',
                                s.get('negotiated_port') or '?',
                                s.get('negotiated_transport') or '?')),
                session_id=sid, device_id=dev,
                timestamp=s.get('start_time'),
                evidence={
                    'negotiated_ip': s.get('negotiated_ip'),
                    'negotiated_port': s.get('negotiated_port'),
                    'transport': s.get('negotiated_transport'),
                    'first_media_latency': s.get('first_media_latency'),
                },
                possible_causes=[
                    '媒体端口（如 TCP 8808）未被 NAT/防火墙放通',
                    '被点播的通道不存在，对端盲回 200 OK',
                    '媒体流不经过当前抓包点',
                    '设备主动连接受阻（setup=active 时由设备回连）',
                ],
                recommendations=[
                    '确认协商端口在抓包点两侧都可连通',
                    '核对被点播通道是否真实存在于下级目录',
                    '在媒体路径上补抓包',
                ],
            ))
    return out


def _comparable_streams(session: dict, streams: list) -> list:
    """只保留能与该会话比对的媒体流。

    比对必须建立在"这条流确实属于这次点播"之上：协商端口匹配，
    或时间窗重叠。否则会把邻近设备的流算到本会话头上。
    """
    port = session.get('negotiated_port')
    s_start = session.get('start_time')
    s_end = session.get('end_time')
    out = []
    for st in streams:
        if not st.get('ssrc'):
            continue
        if port:
            if port in (st.get('source_port'), st.get('destination_port')):
                out.append(st)
                continue
        if s_start is not None and s_end is not None:
            t0 = st.get('start_time')
            t1 = st.get('end_time')
            if t0 is not None and t1 is not None and t0 <= s_end and t1 >= s_start:
                out.append(st)
    return out


def _check_ssrc_on_wire(sessions: list, streams: list) -> list[Diagnostic]:
    """SDP-005：协商的 SSRC 与抓包中实际出现的 SSRC 不一致。

    SDP-003 只比对同一会话内 offer 与 answer 的 y=，从不与线上实际
    SSRC 比对。于是"抓包里其实有 RTP，只是 SSRC 不同"的情况会被误判成
    「信令成功但未发现 RTP」——那是一条与事实相反的结论。
    """
    out = []
    for s in sessions:
        sid = s.get('id')
        dev = s.get('device_id') or ''
        # 协商 SSRC 只认 SDP y=：Subject 第二字段是媒体流序列号
        # （附录 K/L），不是 SSRC，不能拿它当声明值去比对线上流。
        declared = [(v, label) for v, label in (
            ((s.get('sdp_ssrc') or '').strip(), 'SDP y='),) if v]
        if not declared:
            continue
        for st in _comparable_streams(s, streams):
            actual = str(st.get('ssrc'))
            if any(_ssrc_pair_equal(v, actual) for v, _label in declared):
                continue
            src, src_label = declared[0]
            out.append(Diagnostic(
                rule_id='SDP-005',
                severity=CRITICAL,
                evidence_level=CONFIRMED,
                title='协商 SSRC 与实际媒体 SSRC 不一致',
                description=('设备 %s 协商的 SSRC 为 %s（%s），但抓包中对应时段的'
                             'RTP 流 SSRC 为 %s。接收端按协商值定位码流时，'
                             '这条流不会被识别，表现为信令成功却没有画面。'
                             % (dev or '未知', src, src_label, actual)),
                session_id=sid, device_id=dev,
                timestamp=s.get('start_time'),
                evidence={'declared_ssrc': src, 'declared_from': src_label,
                          'actual_ssrc': actual, 'stream_id': st.get('id'),
                          'source_port': st.get('source_port'),
                          'destination_port': st.get('destination_port')},
                possible_causes=['设备实际发送的 SSRC 与协商值不一致',
                                '平台侧按协商 SSRC 过滤媒体，丢弃了实际流'],
                recommendations=['核对设备发送的 SSRC 与协商值是否同源',
                                 '确认平台侧媒体过滤是否按 SSRC 匹配'],
            ))
            break   # 一个会话只报一条，避免多流时刷屏
    return out


def _check_media(sessions: list, streams: list, by_session: dict) -> list[Diagnostic]:
    out = []
    for st in streams:
        sid = st.get('session_id')
        dev = ''
        for s in sessions:
            if s.get('id') == sid:
                dev = s.get('device_id') or ''
                break
        st_id = st.get('id') or id(st)

        # MED-002 序号缺口
        # RTCP 接收报告是接收端自己统计的丢包，证据强度高于本端按序号
        # 缺口推断。两者都存在时以 RTCP 为准，并明确写出差异。
        rtcp = st.get('rtcp') or {}
        peer_loss = rtcp.get('fraction_lost_latest')
        gap_pkts = st.get('seq_gap_packets') or 0
        total = st.get('packet_count') or 0
        if gap_pkts > 0 and total > 0:
            ratio = gap_pkts / (total + gap_pkts)
            # TCP 承载时降低等级
            is_tcp = st.get('transport') == 'TCP'
            if is_tcp:
                sev, ev = INFO, INSUFFICIENT
                desc = ('流 SSRC=%08x 存在 %d 个序号缺口（共 %d 包）。'
                        'TCP 承载时缺口通常来自抓包不完整，不能直接判定为网络丢包。'
                        % (st.get('ssrc') or 0, gap_pkts, total))
            else:
                sev = CRITICAL if ratio > 0.02 else WARNING
                ev = CONFIRMED if ratio > 0.01 else SUSPECTED
                desc = ('流 SSRC=%08x 观察到 %d 个序号缺口，涉及 %d 个缺失包'
                        '（占比 %.2f%%，总包 %d）。'
                        % (st.get('ssrc') or 0, st.get('seq_gap_count') or 0,
                           gap_pkts, ratio * 100, total))
            if peer_loss is not None:
                peer_avg = rtcp.get('fraction_lost_avg')
                desc += (' 对端 RTCP 接收报告最近一次区间丢包率为 %.2f%%'
                         '（累计丢失 %s 包），可作为交叉验证。'
                         % (peer_loss, rtcp.get('cumulative_lost_latest')))
                # 只有"最近一次"和"各区间平均"都接近零，才能说对端几乎不丢包。
                # 单看最近一次会被"最后一个区间恰好没丢"骗过去，从而把持续
                # 存在的对端丢包误判成抓包点问题。
                quiet = peer_loss <= 0.01 and (peer_avg is None or peer_avg <= 0.01)
                if quiet and ev != INSUFFICIENT:
                    # 对端报告几乎不丢包，本端缺口更可能来自抓包点。
                    # 只降不升：TCP 流本来就是 INSUFFICIENT，不能因为这条
                    # 交叉证据反而把等级抬上去。
                    ev = SUSPECTED
                    desc += ' 对端报告的丢包接近零，本端缺口更可能来自抓包点而非链路。'
            out.append(Diagnostic(
                rule_id='MED-002',
                severity=sev, evidence_level=ev,
                title='RTP 序号缺口',
                description=desc,
                session_id=sid, stream_id=st_id, device_id=dev,
                timestamp=st.get('start_time'),
                related_packet_ids=[
                    e['packet'] for e in (st.get('seq_gap_events') or [])
                    if e.get('packet')][:10],
                evidence={
                    'ssrc': '%08x' % (st.get('ssrc') or 0),
                    'gap_count': st.get('seq_gap_count'),
                    'gap_packets': gap_pkts,
                    'packet_count': total,
                    'transport': st.get('transport'),
                    'loss_confidence': st.get('loss_confidence'),
                    'first_gaps': (st.get('seq_gap_events') or [])[:5],
                    'rtcp_fraction_lost': peer_loss,
                    'rtcp_cumulative_lost': rtcp.get('cumulative_lost_latest'),
                    'rtcp_rtt_ms': rtcp.get('rtt_ms_latest'),
                },
                possible_causes=(['抓包点丢包或抓包缓冲区不足'] if is_tcp else
                                 ['网络丢包', '设备发送抖动', '抓包缓冲区不足']),
                recommendations=['对比发送端计数确认是否真丢',
                                 '检查中间网络质量',
                                 '在发送端与接收端同时抓包对比'],
            ))

        # MED-009 对端 RTCP 报告丢包偏高
        # 抓包点在本端时，序号缺口只能证明"本端没收到"；对端 RTCP 报告的
        # 丢包才能区分"链路丢"与"抓包点之后丢"。
        peer_avg = rtcp.get('fraction_lost_avg')
        if peer_avg is not None and peer_avg > 1.0 and not gap_pkts:
            out.append(Diagnostic(
                rule_id='MED-009',
                severity=WARNING if peer_avg < 5 else CRITICAL,
                evidence_level=CONFIRMED,
                title='对端 RTCP 报告丢包，但本端未见序号缺口',
                description=('流 SSRC=%08x 的接收端在 RTCP 中报告平均区间丢包率'
                             ' %.2f%%（共 %d 份报告，累计丢失 %s 包），'
                             '而本抓包点未观察到序号缺口。'
                             '丢包很可能发生在抓包点之后的链路或接收端。'
                             % (st.get('ssrc') or 0, peer_avg,
                                rtcp.get('report_count') or 0,
                                rtcp.get('cumulative_lost_latest'))),
                session_id=sid, stream_id=st_id, device_id=dev,
                timestamp=st.get('start_time'),
                evidence={'fraction_lost_avg': peer_avg,
                          'fraction_lost_latest': rtcp.get('fraction_lost_latest'),
                          'cumulative_lost': rtcp.get('cumulative_lost_latest'),
                          'report_count': rtcp.get('report_count'),
                          'rtt_ms': rtcp.get('rtt_ms_latest'),
                          'local_gap_packets': gap_pkts},
                possible_causes=['抓包点之后的下游链路拥塞',
                                 '接收端处理不过来导致丢包',
                                 '接收端统计口径包含非本流数据'],
                recommendations=['在接收端侧补抓包确认丢包位置',
                                 '核对 RTCP 报告对象 SSRC 是否与媒体流一致',
                                 '检查下游链路带宽与队列配置'],
            ))

        # MED-003 抖动异常
        j = st.get('jitter_avg')
        peer_jitter = rtcp.get('peer_jitter_ms')
        if j is not None and j > 50:      # 50ms
            desc = ('流 SSRC=%08x 平均抖动 %.1fms，峰值 %.1fms，'
                    '可能影响播放流畅度。'
                    % (st.get('ssrc') or 0, j, st.get('jitter_max') or 0))
            if peer_jitter is not None:
                desc += (' 对端 RTCP 报告的抖动为 %.1fms，%s。'
                         % (peer_jitter,
                            '与本端一致' if abs(peer_jitter - j) <= max(5, j * 0.5)
                            else '与本端差异较大，抖动可能发生在抓包点之后'))
            out.append(Diagnostic(
                rule_id='MED-003',
                severity=WARNING if j < 200 else CRITICAL,
                evidence_level=CONFIRMED,
                title='RTP 抖动偏高',
                description=desc,
                session_id=sid, stream_id=st_id, device_id=dev,
                timestamp=st.get('start_time'),
                evidence={'jitter_avg_ms': j, 'jitter_max_ms': st.get('jitter_max'),
                          'rtcp_jitter_ms': peer_jitter},
                possible_causes=['网络拥塞', '链路带宽不足', '设备输出不稳定'],
                recommendations=['检查链路带宽与 QoS 配置',
                                 '观察抖动是否与丢包同时出现'],
            ))

        # MED-004 长时间静默
        gap = st.get('max_gap')
        if gap is not None and gap > 3:
            out.append(Diagnostic(
                rule_id='MED-004',
                severity=WARNING,
                evidence_level=CONFIRMED,
                title='媒体长时间静默',
                description=('流 SSRC=%08x 出现最长 %.2f 秒无媒体包的间隔，'
                             '共 %d 次超过 0.5 秒的中断。'
                             % (st.get('ssrc') or 0, gap,
                                st.get('interruption_count') or 0)),
                session_id=sid, stream_id=st_id, device_id=dev,
                timestamp=st.get('start_time'),
                evidence={'max_gap_seconds': gap,
                          'interruption_count': st.get('interruption_count')},
                possible_causes=['网络中断', '设备停止推流', '抓包点切换'],
                recommendations=['确认静默期间链路是否中断',
                                 '核对设备侧是否在此时段重启'],
            ))

        # MED-005 时间戳异常
        ts_anom = st.get('ts_anomalies') or []
        if ts_anom:
            kinds = {}
            for a in ts_anom:
                kinds[a['type']] = kinds.get(a['type'], 0) + 1
            # 回绕本身正常，只有倒退/跳变才报
            real = {k: v for k, v in kinds.items() if k != 'wrap'}
            if real:
                out.append(Diagnostic(
                    rule_id='MED-005',
                    severity=WARNING,
                    evidence_level=CONFIRMED,
                    title='RTP 时间戳异常',
                    description=('流 SSRC=%08x 检测到时间戳异常：%s。'
                                 '时间戳不连续会导致播放器时间轴错乱。'
                                 % (st.get('ssrc') or 0,
                                    '，'.join('%s %d 次' % (k, v)
                                             for k, v in real.items()))),
                    session_id=sid, stream_id=st_id, device_id=dev,
                    timestamp=st.get('start_time'),
                    evidence={'anomalies': ts_anom[:10], 'kinds': real},
                    possible_causes=['设备时基错误',
                                     '音视频共用同一 SSRC 但时间戳基准不同',
                                     '封装模块实现缺陷'],
                    recommendations=['要求设备厂商检查 RTP 时间戳生成逻辑',
                                     '确认音视频是否共用 SSRC'],
                ))

        # MED-010 关键帧间隔异常
        # 关键帧间隔由 PS/ES 分析与 RTP 时间戳换算得到，只覆盖取样窗口。
        # 这里的"首帧"是首个可解码帧的近似位置，不是播放器显示时间。
        ps = st.get('ps') or {}
        video = ps.get('video') or {}
        gops = [g for g in (video.get('keyframe_gop_seconds') or [])
                if isinstance(g, (int, float))]
        if len(gops) >= 2 and st.get('has_video', True):
            avg = sum(gops) / len(gops)
            mx = max(gops)
            # 用中位数判断"波动"：平均值会被单个长间隔拉高，反而掩盖异常。
            typical = median(gops)
            unstable = mx > max(typical * 2, typical + 3)
            too_long = avg > 10
            if too_long or unstable:
                first = video.get('first_keyframe_offset')
                desc = ('流 SSRC=%08x 的关键帧间隔平均 %.2f 秒，最大 %.2f 秒'
                        '（共 %d 个间隔，取样窗口内）。'
                        % (st.get('ssrc') or 0, avg, mx, len(gops)))
                if too_long:
                    desc += ' GOP 偏长，点播起播和随机定位会更慢。'
                if unstable:
                    desc += ' 间隔波动明显，可能出现解码卡顿。'
                if first is not None:
                    desc += ' 首个关键帧约在流起点后 %.2f 秒。' % first
                out.append(Diagnostic(
                    rule_id='MED-010',
                    severity=WARNING,
                    evidence_level=CONFIRMED,
                    title='关键帧间隔异常',
                    description=desc,
                    session_id=sid, stream_id=st_id, device_id=dev,
                    timestamp=st.get('start_time'),
                    evidence={'gop_avg_seconds': round(avg, 3),
                              'gop_max_seconds': round(mx, 3),
                              'gop_samples': gops[:20],
                              'first_keyframe_offset': first,
                              'sampled': bool(st.get('ps_sampled'))},
                    possible_causes=['编码器 GOP 配置过长',
                                     '码率控制策略导致关键帧间隔波动',
                                     '设备侧动态调整 I 帧间隔'],
                    recommendations=['核对编码器 GOP / I 帧间隔配置',
                                     '若关注起播速度，可要求设备缩短 GOP',
                                     '关键帧时间只覆盖取样窗口，长流需结合完整抓包确认'],
                ))

        # MED-011 视频有帧却始终没有关键帧。
        # 取样窗口没覆盖整条流时只能算"疑似"：GOP 超过取样窗口或抓包
        # 从 GOP 中间开始，都会合法地出现零关键帧。
        video = (st.get('ps') or {}).get('video') or {}
        if (video.get('frame_count') or 0) >= 30 \
                and not video.get('keyframe_count') and not video.get('has_idr'):
            sampled = bool(st.get('ps_sampled'))
            out.append(Diagnostic(
                rule_id='MED-011',
                severity=CRITICAL,
                evidence_level=SUSPECTED if sampled else CONFIRMED,
                title='视频码流中始终没有关键帧',
                description=('流 SSRC=%08x 解出 %d 个视频帧，但没有出现任何 IDR 关键帧'
                             '，接收端无法从此流起播。%s'
                             % (st.get('ssrc') or 0, video.get('frame_count') or 0,
                                '取样窗口只覆盖了流的前段，长 GOP 或抓包起点在 GOP 中间'
                                '都可能如此，需完整抓包确认。' if sampled
                                else '取样窗口已覆盖整条流。')),
                session_id=sid, stream_id=st_id, device_id=dev,
                timestamp=st.get('start_time'),
                evidence={'frame_count': video.get('frame_count'),
                          'keyframe_count': video.get('keyframe_count'),
                          'has_sps': video.get('has_sps'),
                          'has_pps': video.get('has_pps'),
                          'sampled': sampled},
                possible_causes=['设备编码器未产生 IDR 帧',
                                 '抓包起点位于两个关键帧之间且流很短',
                                 'GOP 长于取样窗口'],
                recommendations=['用完整抓包确认是否存在关键帧',
                                 '核对设备编码器 I 帧间隔配置'],
            ))

        # 缺少参数集：与"没有关键帧"是两件事，前者指向设备未下发 SPS/PPS。
        if (video.get('frame_count') or 0) >= 30 \
                and not video.get('has_sps') and not video.get('has_pps'):
            out.append(Diagnostic(
                rule_id='MED-012',
                severity=CRITICAL,
                evidence_level=SUSPECTED if bool(st.get('ps_sampled')) else CONFIRMED,
                title='视频码流缺少参数集（SPS/PPS）',
                description=('流 SSRC=%08x 解出 %d 个视频帧，但取样范围内没有 SPS/PPS。'
                             '没有参数集的解码器无法解析图像，表现为收到 RTP 却没有画面。'
                             % (st.get('ssrc') or 0, video.get('frame_count') or 0)),
                session_id=sid, stream_id=st_id, device_id=dev,
                timestamp=st.get('start_time'),
                evidence={'frame_count': video.get('frame_count'),
                          'has_sps': video.get('has_sps'),
                          'has_pps': video.get('has_pps'),
                          'sampled': bool(st.get('ps_sampled'))},
                possible_causes=['设备未在流内下发 SPS/PPS',
                                 '抓包起点在参数集之后'],
                recommendations=['确认设备是否周期性下发参数集',
                                 '用包含参数集的抓包复核'],
            ))

        # 重建失败的分支：区分"只有音频"与"有视频但重建失败"。
        # 旧实现要求 has_video 为真，而 has_video 恰好在重建失败且 PS 也
        # 没解出帧时为假 —— 于是最重要的那类黑屏被整条规则吞掉。
        ps_info = st.get('ps') or {}
        audio = ps_info.get('audio') or {}
        video_frames = video.get('frame_count') or 0
        audio_pes = audio.get('pes_count') or 0
        if st.get('rebuild_error') and not video_frames and audio_pes > 0:
            out.append(Diagnostic(
                rule_id='MED-013',
                severity=CRITICAL,
                evidence_level=CONFIRMED,
                title='只收到音频码流，没有视频码流',
                description=('流 SSRC=%08x 解出 %d 个音频 PES，但没有解出任何视频帧'
                             '（重建报错：%s）。点播收到的是纯音频，画面为空。'
                             % (st.get('ssrc') or 0, audio_pes,
                                str(st.get('rebuild_error'))[:80])),
                session_id=sid, stream_id=st_id, device_id=dev,
                timestamp=st.get('start_time'),
                evidence={'audio_pes_count': audio_pes,
                          'video_frame_count': video_frames,
                          'rebuild_error': str(st.get('rebuild_error'))[:160],
                          'ps_warnings': ps_info.get('warnings') or []},
                possible_causes=['设备只启动了音频编码',
                                 '视频编码器未运行或未发送码流'],
                recommendations=['确认设备点播是否同时协商了视频编码',
                                 '核对设备侧视频编码器状态与码流输出'],
            ))
        elif st.get('rebuild_error') and st.get('has_video') is not False:
            # 有视频却重建失败：FFmpeg/工具环境也是可能原因，只作需关注。
            # 明确标记 has_video=False 的纯音频/RTCP 流不报这条 ——
            # 没有视频可重建时，失败不是"视频无法解码"。
            out.append(Diagnostic(
                rule_id='MED-008',
                severity=WARNING,
                evidence_level=SUSPECTED,
                title='视频重建失败',
                description=('流 SSRC=%08x 解出 %d 个视频帧，但离线重建失败：%s'
                             % (st.get('ssrc') or 0, video_frames,
                                str(st.get('rebuild_error'))[:100])),
                session_id=sid, stream_id=st_id, device_id=dev,
                timestamp=st.get('start_time'),
                evidence={'video_frame_count': video_frames,
                          'rebuild_error': str(st.get('rebuild_error'))[:160],
                          'ps_warnings': ps_info.get('warnings') or []},
                possible_causes=['抓包起点不在关键帧上，参数集不完整',
                                 'FFmpeg 或运行环境异常'],
                recommendations=['检查 FFmpeg 可用性与重建错误信息',
                                 '用包含 SPS/PPS 与 IDR 的抓包复核'],
            ))

    return out


def _check_capture_limits(task_data: dict) -> list[Diagnostic]:
    out = []
    for lim in (task_data.get('limits') or []):
        if not isinstance(lim, dict):
            continue
        message = lim.get('message') or '抓包不完整'
        message = str(message)
        out.append(Diagnostic(
            rule_id='CAP-001',
            severity=UNKNOWN if lim.get('level') == 'info' else WARNING,
            evidence_level=INSUFFICIENT,
            title=message[:80],
            description=str(lim.get('message') or ''),
            evidence={'code': lim.get('code')},
            possible_causes=['抓包点选择、抓包时长或过滤条件导致'],
            recommendations=['在信令与媒体都经过的节点补抓包'],
        ))
    return out


# ---------------------------------------------------------------
# SIP-006：解析错误的分类与聚合
# ---------------------------------------------------------------
# 解析器记录的错误有两种性质，结论强度完全不同：
#   解析器局限 —— 报文可能被截断，或采用了本解析器不认识的格式。
#                 不能据此断定对端发送了非法报文，只能作观察。
#   结构异常   —— 报文自身确实不符合 SIP 语法，但仍需人工核对原文，
#                 只能作疑似，不能作已确认。
# 未识别的错误一律按解析器局限处理：宁可漏报，不可把工具局限说成协议故障。
_PARSE_STRUCTURE_PREFIXES = ('状态行格式异常',)


def _parse_error_kind(error) -> str:
    """错误种类标识：去掉具体内容，只保留可聚合的部分。"""
    text = str(error or '').strip()
    return text.split('：', 1)[0].strip() if text else text


def _parse_error_bucket(kind: str) -> str:
    """'limitation'（解析器局限）或 'structure'（结构异常）。"""
    for prefix in _PARSE_STRUCTURE_PREFIXES:
        if kind.startswith(prefix):
            return 'structure'
    return 'limitation'


def _collect_parse_errors(groups: dict, msg: dict, errors, session_id) -> None:
    """把同一会话、同一错误组合的解析错误聚合成一条诊断。

    同一种解析错误命中几十条报文时，只报一条（带条数与前几个报文号），
    避免一条抓包问题刷出几十条一模一样的诊断。
    """
    buckets = {'limitation': [], 'structure': []}
    for error in errors:
        kind = _parse_error_kind(error)
        buckets[_parse_error_bucket(kind)].append((kind, error))
    for bucket, items in buckets.items():
        if not items:
            continue
        kinds = tuple(sorted({kind for kind, _ in items}))
        entry = groups.get((bucket, session_id, kinds))
        if entry is None:
            entry = {'count': 0, 'packets': [], 'samples': [],
                     'timestamp': msg.get('timestamp')}
            groups[(bucket, session_id, kinds)] = entry
        entry['count'] += 1
        packet = msg.get('packet_number')
        if packet is not None and len(entry['packets']) < 5:
            entry['packets'].append(packet)
        for _, error in items:
            text = str(error)
            if text not in entry['samples'] and len(entry['samples']) < 3:
                entry['samples'].append(text)
        if entry['timestamp'] is None:
            entry['timestamp'] = msg.get('timestamp')


def _parse_diagnostics(groups: dict) -> list:
    """把聚合后的解析错误转成诊断。"""
    out = []
    for key in sorted(groups, key=lambda k: (k[0], str(k[1]), k[2])):
        bucket, session_id, kinds = key
        entry = groups[key]
        count = entry['count']
        kind_text = '、'.join(kinds)
        if bucket == 'limitation':
            out.append(Diagnostic(
                rule_id='SIP-006', severity=INFO, evidence_level=INSUFFICIENT,
                title='SIP 报文未被解析器完整识别',
                description=('解析器未能识别 %d 条 SIP 报文的起始行或关键头域（%s），'
                             '可能为抓包截断或格式差异，'
                             '不能据此判定对端发送了非法报文。'
                             % (count, kind_text)),
                session_id=session_id, timestamp=entry['timestamp'],
                related_packet_ids=list(entry['packets']),
                evidence={'errors': list(entry['samples']),
                          'error_kinds': list(kinds), 'count': count,
                          'packets': list(entry['packets']),
                          'parse_limitation': True},
                possible_causes=['抓包截断或只抓到报文片段',
                                 '报文格式与本解析器支持的 SIP 变体不同'],
                recommendations=['打开关联报文核对原文是否为完整 SIP 报文',
                                 '补抓完整会话后重新分析'],
            ))
        else:
            out.append(Diagnostic(
                rule_id='SIP-006', severity=WARNING, evidence_level=SUSPECTED,
                title='SIP 报文结构异常',
                description=('解析器在 %d 条报文上记录了结构异常（%s），'
                             '需打开关联报文核对原文；'
                             '尚不能确认对端发送了非法报文。'
                             % (count, kind_text)),
                session_id=session_id, timestamp=entry['timestamp'],
                related_packet_ids=list(entry['packets']),
                evidence={'errors': list(entry['samples']),
                          'error_kinds': list(kinds), 'count': count,
                          'packets': list(entry['packets'])},
                possible_causes=['对端发送了不符合 SIP 语法的报文',
                                 '抓包内容不完整导致字段缺失'],
                recommendations=['打开关联报文核对原文',
                                 '核对对端 SIP 栈的报文生成逻辑'],
            ))
    return out


# SDP-002 的证据字段：精确关联与弱关联共用同一套字段，
# 这样根因推理（root_cause）读证据的方式保持不变。
_SDP002_EVIDENCE_KEYS = ('transport', 'ports', 'addresses',
                         'negotiated_address', 'negotiated_transport',
                         'negotiated_port')


def _negotiation_comparison(session: dict, stream: dict) -> dict:
    """比较 SDP 协商值与实际捕获到的媒体端点。

    comparable 表示两侧信息齐全、可以做比较：协商地址缺失或为 0.0.0.0
    （未指定）时不算 —— 那属于协商缺失，由其它规则负责。
    """
    expected = session.get('negotiated_transport')
    port = session.get('negotiated_port')
    ports = [stream.get('source_port'), stream.get('destination_port')]
    address = session.get('negotiated_ip')
    endpoints = [stream.get('source_ip'), stream.get('destination_ip')]
    try:
        ip = ip_address(address)
        address_differs = (not ip.is_unspecified and all(endpoints)
                           and ip not in [ip_address(v) for v in endpoints])
    except ValueError:
        ip = None
        address_differs = False
    return {
        'transport': stream.get('transport'),
        'ports': ports,
        'addresses': endpoints,
        'negotiated_address': address,
        'negotiated_transport': expected,
        'negotiated_port': port,
        'mismatch': bool(expected and stream.get('transport')
                         and expected != stream['transport']),
        'address_differs': address_differs,
        'port_mismatch': bool(port and not (port == 9 and expected == 'TCP')
                              and all(p is not None for p in ports)
                              and port not in ports),
        'comparable': bool(ip is not None and not ip.is_unspecified
                           and all(endpoints)),
    }


def _packet_ids(messages, limit: int = 5) -> list:
    """取前若干个报文号，去重并保序。"""
    out = []
    for msg in messages:
        packet = msg.get('packet_number')
        if packet is None or packet in out:
            continue
        out.append(packet)
        if len(out) >= limit:
            break
    return out


def _observations(sessions, streams, messages, capture_end):
    owners = defaultdict(set)
    for session in sessions:
        for call in session.get('call_ids') or []:
            owners[call].add(session.get('id'))
    requests, responses = defaultdict(list), defaultdict(list)
    dup_groups = defaultdict(list)
    parse_groups = {}
    for msg in messages:
        call = msg.get('call_id')
        matches = owners.get(call, set())
        common = dict(session_id=next(iter(matches)) if len(matches) == 1 else None,
                      timestamp=msg.get('timestamp'), related_packet_ids=[msg['packet_number']] if msg.get('packet_number') else [])
        if msg.get('parse_errors'):
            _collect_parse_errors(parse_groups, msg, msg['parse_errors'],
                                  common['session_id'])
        if msg.get('sdp_errors'):
            yield Diagnostic(rule_id='SDP-004', severity='warning', evidence_level='confirmed',
                             title='SDP 描述无法完整解析',
                             description='SDP 文本未通过字段检查，具体字段和解析结果见证据。', evidence={'errors':msg['sdp_errors']}, **common)
        address = (msg.get('sdp_address') or '').split('/')[0]
        if address and (':' in address or all(c in '.0123456789' for c in address)):
            try:
                ip_address(address)
            except ValueError:
                yield Diagnostic(rule_id='SDP-001', severity='warning', evidence_level='confirmed',
                                 title='SDP 连接地址格式无效',
                             description='连接行中的地址字面量无法解析为 IPv4 或 IPv6 地址。', evidence={'address':address}, **common)
        method = msg.get('cseq_method') or msg.get('method')
        key = (call, msg.get('cseq_number'), method, msg.get('via_branch'))
        if all(v is not None and v != '' for v in key):
            (requests if msg.get('is_request') else responses)[key].append(msg)
        # 重复请求分组：同一方向 + 同一方法 + 同一会话/Call-ID。
        # 事务标识（Via 分支 / Call-ID）相同的副本属于重传；
        # 标识不同且 CSeq 也相同时才是请求被重新发起过
        # （CSeq 递增的先后请求是正常事务序列，下游按 CSeq 分组排除）。
        if msg.get('is_request') and method and method.upper() != 'ACK':
            endpoints = (msg.get('source_ip'), msg.get('source_port'),
                         msg.get('destination_ip'), msg.get('destination_port'))
            if None not in endpoints and all((endpoints[0], endpoints[2])):
                dup_groups[(method.upper(), endpoints,
                            common['session_id'])].append(msg)

    for diagnostic in _parse_diagnostics(parse_groups):
        yield diagnostic

    for dkey in sorted(dup_groups, key=lambda k: (k[0], str(k[1]), str(k[2]))):
        method, endpoints, session_id = dkey
        copies = dup_groups[dkey]
        # 同一 CSeq 的请求被重新发起，才算"重复请求"。
        # CSeq 是同一 Dialog 内区分先后事务的序号：REGISTER 摘要鉴权
        # （401 后重发）、REGISTER 刷新、Keepalive、云台控制、目录分片
        # 推送、re-INVITE 等正常流程都会沿用同一 Call-ID、换新 Via 分支、
        # 递增 CSeq 重新发请求；只看分支/Call-ID 不同就报"重复请求"，
        # 会把这些正常序列全误报成 warning，连标准鉴权流程都中招。
        # 只有同一 CSeq 出现多份、且分支或 Call-ID 不同，才是同一事务
        # 被重新发起（CSeq 未递增却换了事务标识），值得怀疑。
        # CSeq 缺失时无法确认是否同一事务，按不报处理，宁可漏报。
        by_cseq: dict = defaultdict(list)
        for msg in copies:
            cseq = msg.get('cseq_number')
            if cseq is not None:
                by_cseq[cseq].append(msg)
        qualifying: list = []
        for cseq_copies in by_cseq.values():
            if len(cseq_copies) < 2:
                continue
            by_call = defaultdict(set)
            for msg in cseq_copies:
                by_call[msg.get('call_id')].add(msg.get('via_branch'))
            same_call_new_branch = any(len(branches) > 1
                                       for branches in by_call.values())
            same_session_new_call = (session_id is not None
                                     and len(by_call) > 1)
            if same_call_new_branch or same_session_new_call:
                qualifying.extend(cseq_copies)
        if len(qualifying) < 2:
            continue
        yield Diagnostic(
            rule_id='SIP-004', severity=WARNING, evidence_level=SUSPECTED,
            title='同一通道出现重复 SIP 请求（事务标识不同）',
            description=('同一方向、同一 %s 请求出现 %d 份副本，CSeq 相同'
                         '（%s），但 Via 分支或 Call-ID 不同：'
                         '这不是同一事务的重传，而是同一事务被重新发起，'
                         '可能造成对端重复建立会话。'
                         'CSeq 递增的先后请求属正常事务序列，不在此列。'
                         % (method, len(qualifying),
                            '、'.join(str(c) for c in sorted(
                                {m.get('cseq_number') for m in qualifying
                                 if m.get('cseq_number') is not None})))),
            session_id=session_id, timestamp=qualifying[0].get('timestamp'),
            related_packet_ids=_packet_ids(qualifying),
            evidence={'kind': 'duplicate', 'method': method,
                      'observations': len(qualifying), 'endpoints': list(endpoints),
                      'via_branches': sorted({m.get('via_branch') for m in qualifying
                                              if m.get('via_branch')}),
                      'call_ids': sorted({c for c in
                                          (m.get('call_id') for m in qualifying) if c}),
                      'cseq_numbers': sorted({m.get('cseq_number') for m in qualifying
                                              if m.get('cseq_number') is not None})},
        )

    for key in dict.fromkeys((*requests, *responses)):
        req, resp = requests.get(key, []), responses.get(key, [])
        source = req or resp
        first = source[0]
        sid = owners.get(key[0], set())
        common = dict(session_id=next(iter(sid)) if len(sid) == 1 else None,
                      timestamp=first.get('timestamp'), related_packet_ids=[m['packet_number'] for m in source[:5] if m.get('packet_number')])
        evidence = dict(call_id=key[0], cseq=key[1], method=key[2], via_branch=key[3], observations=len(source))
        if not req:
            # 孤响应只是 info/insufficient 的观察项：明细里保留，结论层
            # 不引用（不进 lead_rule_ids、不进阶段结论）。
            yield Diagnostic(rule_id='SIP-005', severity='info', evidence_level='insufficient',
                             title='抓包中未找到响应对应的请求',
                             description='在本次观察窗口内，未找到 Call-ID、CSeq、方法和 Via 分支均匹配的请求。', evidence={**evidence, 'observation_only': True}, **common)
        elif key[2] == 'REGISTER' and not resp and capture_end is not None and first.get('timestamp') is not None:
            window = capture_end - first['timestamp']
            if window >= 32:
                yield Diagnostic(rule_id='SIP-002', severity='warning', evidence_level='suspected',
                                 title='REGISTER 后至少 32 秒未观察到响应',
                             description='观察窗口覆盖了请求后的 32 秒，同一事务内未见响应。', evidence={**evidence, 'window_s':window}, **common)
        elif key[2] not in ('REGISTER', 'INVITE', 'ACK') and not resp and capture_end is not None and first.get('timestamp') is not None:
            # SIP-010 通用请求超时无响应：REGISTER 已有 SIP-002、INVITE
            # 已有 SIP-001 经会话判定、ACK 按设计无响应，三者排除在外。
            # 措辞红线：不得写“离线/下线”——§9.6.1 要求连续 3 次超时
            # 才判离线，单事务超时只是单事务超时。
            window = capture_end - first['timestamp']
            if window >= 32:
                yield Diagnostic(rule_id='SIP-010', severity='warning', evidence_level='suspected',
                                 title='请求超时无响应',
                                 description='%s 请求发出后 %.0f 秒内未观察到响应，事务未完成。' % (key[2], window),
                                 evidence={**evidence, 'window_s': window}, **common)
        if key[2] != 'ACK' and len(req) >= 4:
            directions = defaultdict(list)
            for msg in req:
                endpoints = (msg.get('source_ip'), msg.get('source_port'),
                             msg.get('destination_ip'), msg.get('destination_port'))
                if None not in endpoints and all((endpoints[0], endpoints[2])):
                    directions[endpoints].append(msg)
            for endpoints, copies in directions.items():
                if len(copies) >= 4:
                    # 同一事务键（Call-ID/CSeq/方法/Via 分支完全相同）出现多份副本
                    # = 同一事务的重传。Via 分支相同正是重传的特征
                    # （0.5s/1s/2s/4s 重传定时器），属正常协议行为，不是协议故障，
                    # 因此只作观察（INFO），不能进入结论层当问题报。
                    stamps = [m.get('timestamp') for m in copies
                              if m.get('timestamp') is not None]
                    intervals = [round(b - a, 3) for a, b in zip(stamps, stamps[1:])]
                    yield Diagnostic(
                        rule_id='SIP-004', severity=INFO, evidence_level=SUSPECTED,
                        title='同一 SIP 事务出现 %d 次重传（正常重传机制）' % len(copies),
                        description=('同一方向观察到 %d 份事务键完全相同的请求副本'
                                     '（Call-ID/CSeq/方法/Via 分支均一致）。'
                                     'Via 分支相同说明这是同一事务的重传'
                                     '（0.5s/1s/2s/4s 重传定时器），'
                                     '属正常协议行为，不作为异常；'
                                     '如怀疑重复发起请对照重传间隔与报文原文。'
                                     % len(copies)),
                        session_id=common['session_id'], timestamp=copies[0].get('timestamp'),
                        related_packet_ids=_packet_ids(copies),
                        evidence={**evidence, 'kind': 'retransmission',
                                  'observations': len(copies), 'endpoints': list(endpoints),
                                  'intervals_s': intervals,
                                  'observation_only': True},
                    )

    by_id = {s.get('id'): s for s in sessions}
    for st in streams:
        common = dict(session_id=st.get('session_id'), stream_id=st.get('id'))
        session = by_id.get(st.get('session_id')) or {}
        comparison = _negotiation_comparison(session, st)
        differs = (comparison['mismatch'] or comparison['address_differs']
                   or comparison['port_mismatch'])
        if st.get('link_mode') == 'exact':
            if differs:
                yield Diagnostic(rule_id='SDP-002', severity='warning', evidence_level='suspected',
                                 title='已关联媒体流的端点或传输方式与协商值不同',
                             description='SSRC 已精确关联。可对照协商值与捕获的源、目的端点核查差异。',
                             evidence={k: comparison[k] for k in _SDP002_EVIDENCE_KEYS}, **common)
        elif comparison['comparable'] and differs:
            # 协商值与实际端点对不上，往往正是"关联不上"的原因本身：
            # 只在精确关联分支里比较，就永远看不到这类场景。
            # 弱关联只是"附近恰好有这条流"，证据强度有限：只作疑似，
            # 且必须在描述里说明关联方式是弱的。
            # 协商地址未指定（0.0.0.0）或缺失、实际端点缺失时不报 ——
            # 那属于协商缺失/抓包范围，由其它规则负责。
            yield Diagnostic(rule_id='SDP-002', severity='warning', evidence_level='suspected',
                             title='弱关联媒体流的端点与协商值不一致',
                             description=('该媒体流仅与本会话弱关联（link_mode=%s），'
                                          '其端点与 SDP 协商值不同。'
                                          '关联关系本身不牢靠，差异可能来自关联错误，'
                                          '也可能就是真实的协商不一致，需人工核对。'
                                          % (st.get('link_mode') or 'weak')),
                             evidence={**{k: comparison[k] for k in _SDP002_EVIDENCE_KEYS},
                                       'link_mode': st.get('link_mode')}, **common)
        # Ignore partial edge buckets. Require a sustained change across complete adjacent buckets.
        samples = (st.get('bitrate_samples') or [])[1:-1]
        for index in range(3, len(samples)-2):
            base = median(v for _, v in samples[index-3:index])
            low = samples[index:index+3]
            if base > 0 and max(v for _, v in low) <= base * 0.3:
                yield Diagnostic(rule_id='MED-006', severity='warning', evidence_level='suspected',
                                 title='连续三个采样窗口码率不超过基线的 30%',
                             description='基线取前三个完整窗口的中位数，证据保留随后三个窗口的实际码率。',
                                 timestamp=low[0][0], evidence={'baseline_kbps':base,'samples_kbps':[v for _,v in low]}, **common)
                break
