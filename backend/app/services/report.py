# -*- coding: utf-8 -*-
"""分析报告导出（Markdown / JSON / CSV / HTML）

只读现有分析结果，不重新计算：报告里出现的每个数字都必须能在页面上找到，
否则用户会拿两份不一致的结论去对账。

分层约定：本模块属于服务层，不得反向依赖 HTTP 契约层（app.schemas），
也不直接拼 HTTP 响应。报告内容的组装（build_*）全部在这里完成，
接口层只负责把结果包成 Response。
"""
from __future__ import annotations

import csv
import io
import ipaddress
import json
import re
from html import escape
from ..core.timeutil import utc_iso_z

SEV_LABEL = {'critical': '严重', 'warning': '警告', 'info': '提示',
             'unknown': '未知'}
LEVEL_LABEL = {'confirmed': '已确认', 'suspected': '疑似',
               'insufficient': '证据不足', 'unknown': '未知'}
# 枚举直接 f-string 会输出 SignalStatus.SUCCESS 这种名字，报告里必须转中文
SIGNAL_LABEL = {'success': '成功', 'failed': '失败',
                'incomplete': '不完整', 'unknown': '未知'}
MEDIA_LABEL = {'received': '已收到', 'no_media': '无媒体',
               'undecodable': '无法解码', 'unknown': '未知'}


def _sec(v):
    return '—' if v is None else '%.3fs' % v


def _num(v, digits=2):
    return '—' if v is None else ('%.' + str(digits) + 'f') % v


def _label(table, v):
    return table.get(getattr(v, 'value', v), str(v))


def _time(v):
    # R5-B-06：MD/HTML 正文时间补 ' UTC' 后缀。库里存 naive UTC（见
    # core.timeutil.utcnow），JSON 分支已走 utc_iso_z 带 Z；正文此前
    # 裸 strftime，无时区标注，读者会按本地时间误读。
    return v.strftime('%Y-%m-%d %H:%M:%S UTC') if v else '—'


def _bytes(n):
    if not n:
        return '0 B'
    units = ['B', 'KB', 'MB', 'GB']
    i = 0
    v = float(n)
    while v >= 1024 and i < len(units) - 1:
        v /= 1024
        i += 1
    return '%.1f %s' % (v, units[i])


def _clean(v) -> str:
    """把动态文本压成单行，避免换行伪造 Markdown 标题或打断列表。"""
    if v is None or v == '':
        return '—'
    # 折叠所有空白/控制字符，防止 \n、\r、\t 注入结构化 Markdown。
    return ' '.join(str(v).split()).replace('`', "'")


def _cell(v):
    """表格单元格：竖线会把 Markdown 表格拆坏"""
    return _clean(v).replace('|', '\\|')


def _evidence_lines(ev: dict) -> list[str]:
    out = []
    for k, v in (ev or {}).items():
        if isinstance(v, (dict, list)):
            v = json.dumps(v, ensure_ascii=False)
        out.append('- %s：%s' % (_clean(k), _clean(v)))
    return out


def _sampling_of(task) -> dict | None:
    """任务级取样说明（summary.analysis_scope.sampling），旧任务无此字段。"""
    summary = (getattr(task, 'summary', None) or {})
    scope = summary.get('analysis_scope') or {}
    sampling = scope.get('sampling') or {}
    return sampling or None


def _sampling_lines(sampling: dict | None) -> list[str]:
    """采样命中时才出现的具体说明；未命中时不写多余文案。"""
    if not sampling or not sampling.get('truncated'):
        return []
    n = sampling.get('truncated_streams') or 0
    window = sampling.get('rtp_payload') or '每流前 60 秒 / 全局 256 MiB'
    if n == 0:
        # 只有 TCP 预算命中且无成流时才会走到这里（UDP 命中至少 1 条流）：
        # 别写“共 0 条流”，改写方向口径。M-14：该断言只对 analyzer
        # 产出的 summary 成立（带 tcp_budget_hit）；旧任务或外部直调
        # 缺该证据时改写中性文案，不断言是 TCP。
        if sampling.get('tcp_budget_hit'):
            return [
                '取样说明：本次分析中部分 TCP 方向的载荷被取样截断（未形成完整'
                '媒体流）；编码结构、首关键帧耗时、GOP 等结论只反映取样窗口内'
                '的内容，包数、码率、序号缺口等媒体质量指标仍覆盖完整流。'
            ]
        return [
            '取样说明：本次分析中部分方向的载荷被取样截断（未形成完整'
            '媒体流）；编码结构、首关键帧耗时、GOP 等结论只反映取样窗口内'
            '的内容，包数、码率、序号缺口等媒体质量指标仍覆盖完整流。'
        ]
    return [
        '取样说明：本次分析中 RTP 载荷与编码分析只覆盖%s（共 %d 条流的'
        '载荷被取样截断）；编码结构、首关键帧耗时、GOP 等结论只反映取样'
        '窗口内的内容，包数、码率、序号缺口等媒体质量指标仍覆盖完整流。'
        % (window, n),
    ]


def build_markdown(task, file, sessions, streams, diagnostics) -> str:
    summary = task.summary or {}
    diag = summary.get('diagnostics') or {}
    lines = []
    add = lines.append

    add('# GB28181 抓包分析报告')
    add('')
    add('- 文件：%s' % _clean(file.filename if file else '—'))
    add('- 文件大小：%s' % _bytes(file.file_size if file else 0))
    add('- 报文数：%s（抓包时长 %s）'
        % (summary.get('packet_count', 0), _sec(file.duration if file else None)))
    add('- 任务：#%s，分析完成于 %s' % (task.id, _time(task.completed_at)))
    add('')

    # 一眼结论：新版任务带 verdict / root_cause / stages，放在统计表之前，
    # 让报告读者先看到"问题是什么、最可能卡在哪、下一步查什么"，再看数字。
    verdict = summary.get('verdict') or {}
    root_cause = summary.get('root_cause') or {}
    STATUS_LABEL = {'blocked': '存在阻断问题', 'attention': '需关注',
                    'observation': '待观察', 'healthy': '已确认正常'}
    if verdict.get('headline'):
        add('## 一、一眼结论')
        add('')
        add('> **%s**（%s · %s）'
            % (_cell(verdict.get('headline')),
               STATUS_LABEL.get(verdict.get('status'), verdict.get('status') or '—'),
               LEVEL_LABEL.get(verdict.get('confidence'), '—')))
        add('')
        if root_cause.get('label'):
            add('最可能的失败环节：**%s**（%s）'
                % (_cell(root_cause.get('label')),
                   LEVEL_LABEL.get(root_cause.get('confidence'), '—')))
            chain = root_cause.get('chain') or []
            if chain:
                add('')
                for i, step in enumerate(chain, 1):
                    add('%d. %s' % (i, _cell(step)))
            if root_cause.get('next_check'):
                add('')
                add('下一步：**%s**' % _cell(root_cause.get('next_check')))
            add('')
        business = verdict.get('business_conclusions') or []
        if business:
            add('业务结论：')
            add('')
            for item in business:
                if isinstance(item, dict) and item.get('summary'):
                    add('- **%s**：%s' % (_cell(item.get('title') or '业务流'),
                                          _cell(item.get('summary'))))
            add('')
        stages = verdict.get('stages') or []
        if stages:
            add('| 阶段 | 状态 | 结论 |')
            add('|---|---|---|')
            STAGE_STATUS = {'ok': '正常', 'blocked': '阻断', 'attention': '关注',
                            'observation': '待观察'}
            for st in stages:
                add('| %s | %s | %s |' % (
                    _cell(st.get('label')),
                    STAGE_STATUS.get(st.get('status'), '—'),
                    _cell(st.get('summary'))))
            add('')
        actions = verdict.get('actions') or []
        if actions:
            add('建议动作：')
            add('')
            for i, action in enumerate(actions, 1):
                add('%d. %s' % (i, _cell(action)))
            add('')

    add('## 二、结论摘要')
    add('')
    add('| 指标 | 数值 |')
    add('|---|---|')
    add('| 点播会话 | %s |' % summary.get('session_count', 0))
    rate = summary.get('signal_success_rate')
    add('| 信令建立成功率 | %s |'
        % ('—' if rate is None else '%.1f%%' % rate))
    add('| 发现媒体的会话 | %s / %s |'
        % (summary.get('sessions_with_media', 0), summary.get('session_count', 0)))
    add('| RTP 流 | %s |' % summary.get('total_streams', 0))
    add('| 异常事件 | %s 严重 · %s 警告 · %s 提示 |'
        % (diag.get('critical', 0), diag.get('warning', 0), diag.get('info', 0)))
    add('| 首媒体包耗时 | %s |' % _sec(summary.get('avg_first_media_latency')))
    add('| 首关键帧耗时（估算） | %s |'
        % _sec(summary.get('avg_first_keyframe_latency')))
    add('| RTP 平均抖动 | %s ms |' % _num(summary.get('avg_jitter_ms'), 2))
    add('')

    add('## 三、信令会话')
    add('')
    if sessions:
        add('| # | 设备 | 通道 | 开始 | 时长 | 信令 | 媒体 | 诊断 |')
        add('|---|---|---|---|---|---|---|---|')
        for i, s in enumerate(sessions, 1):
            add('| %d | %s | %s | %s | %s | %s | %s | %s |' % (
                i, _cell(s.device_id), _cell(s.channel_id),
                _sec(s.start_time), _sec(s.total_duration),
                _label(SIGNAL_LABEL, s.signal_status),
                _label(MEDIA_LABEL, s.media_status), s.diagnostic_count))
    else:
        add('未解析到 SIP 会话（抓包中可能不含信令）。')
    add('')

    add('## 四、媒体流')
    add('')
    if streams:
        add('| SSRC | 传输 | 包数 | 码率 | 抖动 | 丢包段 | 对端丢包 | RTT | 编码 | 分辨率 |')
        add('|---|---|---|---|---|---|---|---|---|---|')
        for st in streams:
            ssrc = '%08x' % st.ssrc if st.ssrc else '—'
            res = ('%d×%d' % (st.width, st.height)
                   if st.width and st.height else '—')
            rtcp = (st.extra or {}).get('rtcp') or {}
            peer_loss = rtcp.get('fraction_lost_latest')
            add('| %s | %s | %d | %s kbps | %s ms | %d | %s | %s | %s | %s |' % (
                ssrc, st.transport, st.packet_count,
                _num(st.avg_bitrate, 1), _num(st.jitter_avg, 2),
                st.seq_gap_count,
                '—' if peer_loss is None else '%.2f%%' % peer_loss,
                '—' if rtcp.get('rtt_ms_latest') is None
                else '%.1f ms%s' % (rtcp['rtt_ms_latest'],
                                    '（估算）' if rtcp.get('rtt_estimated') else ''),
                _cell(st.codec), res))
        if any((st.extra or {}).get('rtcp') for st in streams):
            add('')
            add('「对端丢包 / RTT」来自 RTCP 接收报告，是本端之外的第二视角；'
                '抓包中未观察到 RTCP 的流显示为 —，不代表对端没有统计。')
            if any(((st.extra or {}).get('rtcp') or {}).get('rtt_estimated')
                   for st in streams):
                add('')
                add('标「估算」的 RTT 来自 TCP 承载：TCP 没有逐帧时间戳，'
                    'SR/RR 的到达时间由时间窗插值得到，只能作为估算值参考。')
            offsets = [(st, (st.extra or {}).get('rtcp') or {})
                       for st in streams
                       if ((st.extra or {}).get('rtcp') or {}
                           ).get('sr_clock_offset_seconds') is not None]
            if offsets:
                add('')
                add('**两端时钟差**（抓包机墙钟 − SR 中的 NTP，含单向传输时延，'
                    '不是 RTT）：')
                add('')
                for st, rtcp in offsets:
                    add('- SSRC %s：%.3f s' % (
                        '%08x' % st.ssrc if st.ssrc else '—',
                        rtcp['sr_clock_offset_seconds']))
    else:
        add('未识别到 RTP 媒体流。')
    add('')

    add('## 五、诊断明细')
    add('')
    if diagnostics:
        order = {'critical': 0, 'warning': 1, 'info': 2, 'unknown': 3}
        for d in sorted(diagnostics, key=lambda x: order.get(x.severity, 9)):
            add('### [%s] %s %s' % (_clean(SEV_LABEL.get(d.severity, d.severity)),
                                    _clean(d.rule_id), _clean(d.title)))
            add('')
            add(_clean(d.description or ''))
            add('')
            add('- 证据等级：%s' % _clean(LEVEL_LABEL.get(d.evidence_level,
                                                       d.evidence_level)))
            if d.device_id:
                add('- 设备：%s' % _clean(d.device_id))
            if d.timestamp is not None:
                add('- 时间：%s' % _sec(d.timestamp))
            ev = _evidence_lines(d.evidence)
            if ev:
                add('')
                add('**证据**')
                add('')
                lines.extend(ev)
            if d.possible_causes:
                add('')
                add('**可能原因**')
                add('')
                lines.extend('- %s' % _clean(c) for c in d.possible_causes)
            if d.recommendations:
                add('')
                add('**建议**')
                add('')
                lines.extend('- %s' % _clean(c) for c in d.recommendations)
            add('')
    else:
        add('规则引擎未在该任务中检测到异常。')
        add('')

    add('## 六、分析范围')
    add('')
    add('本报告只反映抓包点观察到的流量，不代表端到端网络状况，'
        '也不代表客户端实际播放结果。')
    add('')
    add('信令显示成功不等于画面正常：码流能否解码、丢包发生在哪一段，'
        '需要结合媒体指标与诊断结论判断。')
    add('')
    add('报告中「—」表示该指标无法从抓包中计算，不是 0。')
    add('')
    for line in _sampling_lines(_sampling_of(task)):
        add(line)
        add('')
    return '\n'.join(lines)


def _enum_text(value):
    """ORM 里的枚举列导出成纯字符串。

    ORM 用的是 (str, Enum)，直接 f-string 会得到 SignalStatus.SUCCESS；
    JSON 导出必须拿到 'success' 这样的真实值。
    """
    return getattr(value, 'value', value)


def session_brief(session) -> dict:
    """会话摘要字段。

    字段与 /api/v1/sessions 的 SessionBrief 保持一致，但这里直接拼字典：
    服务层不依赖 HTTP 契约层（app.schemas），否则 schemas 一改报告就跟着坏。
    """
    return {
        'id': session.id,
        'device_id': session.device_id,
        'channel_id': session.channel_id,
        'session_type': session.session_type,
        'start_time': session.start_time,
        'end_time': session.end_time,
        'total_duration': session.total_duration,
        'signal_status': _enum_text(session.signal_status),
        'media_status': _enum_text(session.media_status),
        'end_reason': _enum_text(session.end_reason),
        'diagnostic_count': session.diagnostic_count,
        'critical_count': session.critical_count,
        'warning_count': session.warning_count,
        'media_stream_count': session.media_stream_count,
    }


def stream_out(stream) -> dict:
    """媒体流字段（与 StreamOut 契约一致）。"""
    return {
        'id': stream.id,
        'session_id': stream.session_id,
        'ssrc': stream.ssrc,
        'payload_type': stream.payload_type,
        'transport': stream.transport,
        'source_ip': stream.source_ip,
        'source_port': stream.source_port,
        'destination_ip': stream.destination_ip,
        'destination_port': stream.destination_port,
        'start_time': stream.start_time,
        'end_time': stream.end_time,
        'packet_count': stream.packet_count,
        'byte_count': stream.byte_count,
        'duration': stream.duration,
        'avg_bitrate': stream.avg_bitrate,
        'peak_bitrate': stream.peak_bitrate,
        'seq_gap_count': stream.seq_gap_count,
        'seq_gap_packets': stream.seq_gap_packets,
        'out_of_order_count': stream.out_of_order_count,
        'duplicate_count': stream.duplicate_count,
        'jitter_avg': stream.jitter_avg,
        'jitter_max': stream.jitter_max,
        'max_gap': stream.max_gap,
        'interruption_count': stream.interruption_count,
        'has_video': stream.has_video,
        'has_audio': stream.has_audio,
        'codec': stream.codec,
        'width': stream.width,
        'height': stream.height,
        'fps': stream.fps,
        'frame_count': stream.frame_count,
        'keyframe_count': stream.keyframe_count,
        'rebuilt_path': stream.rebuilt_path,
        'rebuild_error': stream.rebuild_error,
        'extra': stream.extra or {},
    }


def diagnostic_out(diagnostic) -> dict:
    """诊断字段（与 DiagnosticOut 契约一致）。"""
    return {
        'id': diagnostic.id,
        'session_id': diagnostic.session_id,
        'stream_id': diagnostic.stream_id,
        'rule_id': diagnostic.rule_id,
        'severity': _enum_text(diagnostic.severity),
        'evidence_level': _enum_text(diagnostic.evidence_level),
        'timestamp': diagnostic.timestamp,
        'title': diagnostic.title,
        'description': diagnostic.description,
        'evidence': diagnostic.evidence or {},
        'possible_causes': diagnostic.possible_causes or [],
        'recommendations': diagnostic.recommendations or [],
        'related_packet_ids': diagnostic.related_packet_ids or [],
        'device_id': diagnostic.device_id,
    }


def build_payload(task, file, sessions, streams, diagnostics) -> dict:
    """机器可读版本：字段与接口返回保持一致，方便二次处理"""
    return {
        'task': {
            'id': task.id,
            'name': task.name,
            'status': task.status,
            'completed_at': utc_iso_z(task.completed_at),
        },
        'file': {
            'filename': file.filename if file else None,
            'size': file.file_size if file else None,
            'duration': file.duration if file else None,
            'packet_count': file.packet_count if file else None,
        },
        'summary': task.summary or {},
        'sessions': [session_brief(s) for s in sessions],
        'streams': [stream_out(st) for st in streams],
        'diagnostics': [diagnostic_out(d) for d in diagnostics],
        # 抓包观察范围（含取样说明）：与会话级导出的 capture_scope 同口径。
        'capture_scope': {
            'filename': file.filename if file else None,
            'packet_count': file.packet_count if file else None,
            'duration': file.duration if file else None,
            'sampling': _sampling_of(task),
        },
    }


def session_identity(session, dialogs) -> dict:
    """会话身份：设备 / 通道 / Call-ID / Dialog，供 md 与 json 共用。"""
    return {
        'id': session.id,
        'device_id': session.device_id,
        'channel_id': session.channel_id,
        'session_type': session.session_type,
        'start_time': session.start_time,
        'end_time': session.end_time,
        'total_duration': session.total_duration,
        'initiator_id': session.initiator_id,
        'receiver_id': session.receiver_id,
        'initiator_ip': session.initiator_ip,
        'receiver_ip': session.receiver_ip,
        'call_ids': list(session.call_ids or []),
        'dialogs': [
            {'id': d.id, 'call_id': d.call_id,
             'from_tag': d.from_tag, 'to_tag': d.to_tag,
             'method': d.method, 'final_code': d.final_code}
            for d in (dialogs or [])],
    }


def session_conclusion(session, diagnostics) -> dict:
    """会话结论：信令 / 媒体 / 结束原因 + 诊断计数与证据级别分布。"""
    levels = {}
    for d in (diagnostics or []):
        key = _enum_text(d.evidence_level)
        levels[key] = levels.get(key, 0) + 1
    return {
        'signal_status': _enum_text(session.signal_status),
        'media_status': _enum_text(session.media_status),
        'end_reason': _enum_text(session.end_reason),
        'diagnostic_count': session.diagnostic_count,
        'critical_count': session.critical_count,
        'warning_count': session.warning_count,
        'media_stream_count': session.media_stream_count,
        'evidence_levels': levels,
    }


def session_frame(message) -> dict:
    """单条 SIP 证据帧：只含结构化字段，不带原始报文头 / 正文。"""
    return {
        'frame': message.packet_id,
        'timestamp': message.timestamp,
        'is_request': message.is_request,
        'method': message.method,
        'status_code': message.status_code,
        'call_id': message.call_id,
        'from_tag': message.from_tag,
        'to_tag': message.to_tag,
        'dialog_id': message.dialog_id,
        'cseq': ('%s %s' % (message.cseq_number, message.cseq_method)
                 if message.cseq_number is not None else None),
        'source_ip': message.source_ip,
        'destination_ip': message.destination_ip,
        'gb_command': message.gb_command,
        'device_id': message.device_id,
    }


def _capture_scope(file, session, sampling=None) -> dict:
    """抓包观察范围：文件名 / 报文数 / 抓包起止 / 时长 / 会话窗口 / 取样。"""
    return {
        'filename': file.filename if file else None,
        'packet_count': file.packet_count if file else None,
        'capture_start': utc_iso_z(file.capture_start if file else None),
        'capture_end': utc_iso_z(file.capture_end if file else None),
        'duration': file.duration if file else None,
        'session_start': session.start_time,
        'session_end': session.end_time,
        'sampling': sampling,
    }


def build_session_payload(task, file, session, dialogs, messages, streams,
                          diagnostics) -> dict:
    """会话级导出（机器可读）：身份 / 结论 / 帧证据 / 抓包观察范围。

    与任务级 build_payload 同一风格：只读已入库结果，不重新计算；
    帧证据与 /sessions/{id}/sip、/timeline 是同一 Dialog 隔离范围。
    """
    return {
        'scope': 'session',
        'task': {
            'id': task.id,
            'name': task.name,
            'status': _enum_text(task.status),
            'completed_at': utc_iso_z(task.completed_at),
        },
        'file': {
            'filename': file.filename if file else None,
            'size': file.file_size if file else None,
            'duration': file.duration if file else None,
            'packet_count': file.packet_count if file else None,
        },
        'session': {**session_identity(session, dialogs),
                    **session_conclusion(session, diagnostics)},
        'frames': [session_frame(m) for m in messages],
        'streams': [stream_out(st) for st in streams],
        'diagnostics': [diagnostic_out(d) for d in diagnostics],
        'capture_scope': _capture_scope(file, session, _sampling_of(task)),
    }


def build_session_markdown(task, file, session, dialogs, messages, streams,
                           diagnostics) -> str:
    """会话级导出（Markdown）：身份、结论、证据级别、原始帧号、抓包观察范围。

    只含结构化字段：帧表里是帧号 / 时间 / 方向 / 方法或状态码 / CSeq /
    Tag，不带原始报文头与正文，Authorization 之类敏感头从不进入导出。
    """
    identity = session_identity(session, dialogs)
    conclusion = session_conclusion(session, diagnostics)
    lines = []
    add = lines.append

    add('# GB28181 会话摘要导出')
    add('')
    add('本导出只含单场会话（范围：session），不是整任务导出。')
    add('')
    add('- 任务：#%s %s，分析完成于 %s'
        % (task.id, _clean(task.name), _time(task.completed_at)))
    add('- 文件：%s' % _clean(file.filename if file else '—'))
    add('')

    add('## 一、会话身份')
    add('')
    add('| 项目 | 内容 |')
    add('|---|---|')
    add('| 会话 | #%s |' % session.id)
    add('| 设备 | %s |' % _cell(session.device_id))
    add('| 通道 | %s |' % _cell(session.channel_id))
    add('| 类型 | %s |' % _cell(session.session_type))
    add('| 发起方 | %s（%s） |' % (_cell(session.initiator_id),
                                _cell(session.initiator_ip)))
    add('| 接收方 | %s（%s） |' % (_cell(session.receiver_id),
                                _cell(session.receiver_ip)))
    add('| 开始 | %s |' % _sec(session.start_time))
    add('| 结束 | %s |' % _sec(session.end_time))
    add('| 时长 | %s |' % _sec(session.total_duration))
    add('| Call-ID | %s |' % (_cell('、'.join(identity['call_ids']))
                             if identity['call_ids'] else '—'))
    if dialogs:
        add('| Dialog | %s |' % _cell('；'.join(
            '#%s %s（From-Tag %s / To-Tag %s）' % (
                d.id, d.call_id, d.from_tag or '—', d.to_tag or '—')
            for d in dialogs)))
    add('')

    add('## 二、结论')
    add('')
    add('| 指标 | 数值 |')
    add('|---|---|')
    add('| 信令 | %s |' % _label(SIGNAL_LABEL, session.signal_status))
    add('| 媒体 | %s |' % _label(MEDIA_LABEL, session.media_status))
    add('| 结束原因 | %s |' % _cell(conclusion['end_reason']))
    add('| 诊断 | %s 严重 · %s 警告 · %s 提示 |'
        % (session.critical_count, session.warning_count,
           max(0, session.diagnostic_count
               - session.critical_count - session.warning_count)))
    add('| 媒体流 | %s |' % session.media_stream_count)
    add('| INVITE 到应答 | %s |' % _sec(session.invite_latency))
    add('| SDP 协商 | %s |' % _sec(session.sdp_negotiation_latency))
    add('| 首媒体包 | %s |' % _sec(session.first_media_latency))
    add('| 信令到首媒体 | %s |' % _sec(session.signal_to_first_media))
    add('| 首关键帧（估算） | %s |' % _sec(session.first_keyframe_latency))
    levels = conclusion['evidence_levels']
    if levels:
        add('| 证据级别 | %s |' % _cell('、'.join(
            '%s %s 条' % (LEVEL_LABEL.get(k, k), v)
            for k, v in sorted(levels.items()))))
    add('')

    add('## 三、诊断明细')
    add('')
    if diagnostics:
        order = {'critical': 0, 'warning': 1, 'info': 2, 'unknown': 3}
        for d in sorted(diagnostics, key=lambda x: order.get(x.severity, 9)):
            add('### [%s] %s %s' % (_clean(SEV_LABEL.get(d.severity, d.severity)),
                                    _clean(d.rule_id), _clean(d.title)))
            add('')
            add(_clean(d.description or ''))
            add('')
            add('- 证据等级：%s' % _clean(LEVEL_LABEL.get(d.evidence_level,
                                                       d.evidence_level)))
            if d.device_id:
                add('- 设备：%s' % _clean(d.device_id))
            if d.timestamp is not None:
                add('- 时间：%s' % _sec(d.timestamp))
            if d.related_packet_ids:
                add('- 相关帧：%s' % ', '.join(
                    '#%s' % p for p in d.related_packet_ids))
            ev = _evidence_lines(d.evidence)
            if ev:
                add('')
                add('**证据**')
                add('')
                lines.extend(ev)
            if d.possible_causes:
                add('')
                add('**可能原因**')
                add('')
                lines.extend('- %s' % _clean(c) for c in d.possible_causes)
            if d.recommendations:
                add('')
                add('**建议**')
                add('')
                lines.extend('- %s' % _clean(c) for c in d.recommendations)
            add('')
    else:
        add('规则引擎未在该会话中检测到异常。')
        add('')

    add('## 四、SIP 帧证据')
    add('')
    if messages:
        add('以下帧号即原始抓包帧号，与报文查看器一致；'
            '只含本会话 Dialog 隔离后的证据范围，共 %d 条。' % len(messages))
        add('')
        add('| 帧号 | 时间 | 方向 | 方法 / 状态 | CSeq | From-Tag | To-Tag | 源 → 目的 |')
        add('|---|---|---|---|---|---|---|---|')
        for m in messages:
            direction = '请求' if m.is_request else '响应'
            label = m.method if m.is_request else str(m.status_code or '')
            cseq = ('%s %s' % (m.cseq_number, m.cseq_method)
                    if m.cseq_number is not None else '—')
            add('| %s | %s | %s | %s | %s | %s | %s | %s → %s |' % (
                m.packet_id if m.packet_id is not None else '—',
                _sec(m.timestamp), direction, _cell(label), _cell(cseq),
                _cell(m.from_tag), _cell(m.to_tag),
                _cell(m.source_ip), _cell(m.destination_ip)))
        add('')
    else:
        add('本会话未关联到 SIP 消息。')
        add('')

    add('## 五、媒体流')
    add('')
    if streams:
        add('| SSRC | 传输 | 包数 | 码率 | 抖动 | 编码 | 分辨率 |')
        add('|---|---|---|---|---|---|---|')
        for st in streams:
            ssrc = '%08x' % st.ssrc if st.ssrc else '—'
            res = ('%d×%d' % (st.width, st.height)
                   if st.width and st.height else '—')
            add('| %s | %s | %d | %s kbps | %s ms | %s | %s |' % (
                ssrc, st.transport, st.packet_count,
                _num(st.avg_bitrate, 1), _num(st.jitter_avg, 2),
                _cell(st.codec), res))
        add('')
    else:
        add('本会话未关联到媒体流。')
        add('')

    add('## 六、抓包观察范围')
    add('')
    add('- 文件：%s（%s，%s 条报文，抓包时长 %s）'
        % (_clean(file.filename if file else '—'),
           _bytes(file.file_size if file else 0),
           file.packet_count if file and file.packet_count is not None else '—',
           _sec(file.duration if file else None)))
    if file and (file.capture_start or file.capture_end):
        add('- 抓包窗口：%s 至 %s'
            % (_time(file.capture_start), _time(file.capture_end)))
    add('- 会话窗口：%s 至 %s'
        % (_sec(session.start_time), _sec(session.end_time)))
    add('')
    add('本导出只反映抓包点观察到的流量，不代表端到端网络状况，'
        '也不代表客户端实际播放结果。')
    add('')
    for line in _sampling_lines(_sampling_of(task)):
        add(line)
        add('')
    add('报告中「—」表示该指标无法从抓包中计算，不是 0。')
    add('')
    return '\n'.join(lines)


def build_csv(diagnostics) -> bytes:
    """诊断明细 CSV（UTF-8 BOM，Excel 直接打开不乱码）。

    列与接口里的 csv 分支保持一致：规则 / 严重度 / 诊断 / 建议。
    以 = + - @ 开头的单元格加前缀，避免 Excel 当成公式执行。
    """
    out = io.StringIO(newline='')
    writer = csv.writer(out)
    writer.writerow(['规则', '严重度', '诊断', '建议'])
    for item in diagnostics:
        cells = [item.rule_id, _enum_text(item.severity), item.title,
                 '；'.join(map(str, item.recommendations or []))]
        writer.writerow([("'" + str(v)) if str(v).lstrip().startswith(('=', '+', '-', '@')) else v for v in cells])
    return out.getvalue().encode('utf-8-sig')


def _html_table(headers, rows) -> str:
    head = ''.join('<th>' + escape(h) + '</th>' for h in headers)
    body = ''.join('<tr>' + ''.join('<td>' + escape(str(v if v is not None else '—')) +
                   '</td>' for v in row) + '</tr>' for row in rows)
    return ('<table><thead><tr>' + head + '</tr></thead><tbody>'
            + body + '</tbody></table>')


def build_html(task, file, sessions, streams, diagnostics) -> str:
    """单页 HTML 报告（会话 / 媒体流 / 诊断与处置）。"""
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>抓包分析报告</title>'
            '<style>body{max-width:1000px;margin:3em auto;padding:1em;font:16px system-ui;color:#203044}'
            'h1{border-bottom:3px solid #d70c1a}table{border-collapse:collapse;width:100%}'
            'td,th{padding:8px;text-align:left;border-bottom:1px solid #ddd}</style>'
            '<h1>GB28181 抓包分析报告</h1><p>' + escape(file.filename if file else task.name) +
            '</p><h2>会话</h2>' + _html_table(['会话', '设备', '类型', '信令', '媒体'],
                ((v.id, v.device_id, v.session_type,
                  _enum_text(v.signal_status), _enum_text(v.media_status))
                 for v in sessions)) +
            '<h2>媒体流</h2>' + _html_table(['SSRC', '传输', '源端', '接收端', 'RTP 包数', '编码'],
                ((v.ssrc, v.transport, v.source_ip, v.destination_ip, v.packet_count, v.codec) for v in streams)) +
            '<h2>诊断与处置</h2>' + _html_table(['规则', '严重度', '结论', '依据', '建议'],
                ((v.rule_id, _enum_text(v.severity), v.title, v.description,
                  '；'.join(map(str, v.recommendations or [])))
                 for v in diagnostics)) + '</html>')


# ============================================================
# v1.7 单文件离线 HTML 报告
# ============================================================
MAX_STANDALONE_BYTES = 1_000_000
# 末尾允许紧跟文件扩展名（capture-192.168.1.10.pcap），但不允许后面
# 再跟数字或“数字.数字”，避免把 1.2.3.4.5 拆成假地址。
_IPV4 = re.compile(
    r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d)(?!\.\d)')
_IPV4_CIDR = re.compile(
    r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}/\d{1,2}(?![\d.])')
# 裸 IPv6 候选先按“含冒号的十六进制串”抓取，再用 ipaddress 严格校验；
# 这样不会把 10:00:00 这类时间误判成 IPv6。
_IPV6_TOKEN = re.compile(r'(?<![0-9A-Fa-f:])[0-9A-Fa-f]*:[0-9A-Fa-f:]+(?![0-9A-Fa-f:])')
_IPV6_BRACKET = re.compile(r'\[([0-9A-Fa-f:.]+)\](?::(\d+))?')
_IPV6_CIDR = re.compile(
    r'(?<![0-9A-Fa-f:./])([0-9A-Fa-f]*:[0-9A-Fa-f:]+)/(\d{1,3})(?![0-9A-Fa-f:])')
_DEVICE = re.compile(r'(?<!\d)\d{20}(?!\d)')
# 所有认证类头：Authorization / Proxy-Authorization / WWW-Authenticate /
# Proxy-Authenticate / Authentication-Info / Proxy-Authentication-Info 及同类。
_AUTH_NAME = (r'[a-z0-9-]*(?:authenticate|authorization|authentication-info)')
_CRED_LINE = re.compile(
    r'(?im)^[ \t]*(' + _AUTH_NAME + r')\s*:\s*.*$')
# 非行首或使用 `=` 的认证键，值可能含空格（Bearer xxx），整行剩余部分移除。
_CRED_AUTH_KV = re.compile(
    r'(?im)\b(' + _AUTH_NAME + r')\b["\']?\s*[=:]\s*.*$')
_CRED_KV = re.compile(
    r'(?i)\b(' + _AUTH_NAME
    + r'|password|passwd|pwd|token|secret|api[_-]?key)\b'
    r'["\']?\s*[=:]\s*(?:"[^"]*"|\'[^\']*\'|[^\s,;]+)')


def _endpoint_label(options, host: str) -> str:
    """为同一份报告中的端点分配稳定匿名标签（EP-A/EP-B...）。"""
    endpoints = options.setdefault('_endpoints', {})
    try:
        normalized = ipaddress.ip_address(host).compressed
    except ValueError:
        normalized = host
    if normalized not in endpoints:
        index = len(endpoints)
        label = 'EP-' + (chr(ord('A') + index) if index < 26 else str(index + 1))
        endpoints[normalized] = label
    return endpoints[normalized]


def _replace_ipv4(match, options):
    token = match.group(0)
    try:
        ipaddress.ip_address(token)
    except ValueError:
        return token
    return _endpoint_label(options, token)


def _replace_ipv4_cidr(match, options):
    token = match.group(0)
    try:
        network = ipaddress.ip_network(token, strict=False)
    except ValueError:
        return token
    return f'{_endpoint_label(options, str(network.network_address))}/{network.prefixlen}'


def _replace_ipv6(match, options):
    token = match.group(0)
    # 无方括号的“地址:端口”拼接（如 2001:db8::1:50000）：整体不是合法
    # IPv6，去掉末段端口后再校验；这样媒体表的 `ip:port` 不会漏网。
    candidates = [(token, None)]
    head, sep, tail = token.rpartition(':')
    if sep and tail.isdigit() and 1 <= len(tail) <= 5:
        candidates.append((head, tail))
    for host, port in candidates:
        try:
            ipaddress.ip_address(host)
        except ValueError:
            continue
        label = _endpoint_label(options, host)
        return f'{label}:{port}' if port else label
    return token


def _replace_ipv6_cidr(match, options):
    host, prefix = match.group(1), match.group(2)
    try:
        network = ipaddress.ip_network(f'{host}/{prefix}', strict=False)
    except ValueError:
        return match.group(0)
    return f'{_endpoint_label(options, str(network.network_address))}/{network.prefixlen}'


def _replace_bracket(match, options):
    host, port = match.group(1), match.group(2)
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return match.group(0)
    label = _endpoint_label(options, host)
    return f'[{label}]:{port}' if port else f'[{label}]'


def _redact_text(value, options) -> str:
    """按脱敏选项处理动态文本；认证字段始终移除。

    IP 不归并成同一个占位符，而是按首次出现分配 EP-A/EP-B，保证 SIP
    双向箭头、会话两端与媒体源/目的仍可区分。
    """
    text = '' if value is None else str(value)
    options = options or {}
    if options.get('ip', True):
        text = _IPV4_CIDR.sub(lambda m: _replace_ipv4_cidr(m, options), text)
        text = _IPV6_BRACKET.sub(lambda m: _replace_bracket(m, options), text)
        text = _IPV6_CIDR.sub(lambda m: _replace_ipv6_cidr(m, options), text)
        text = _IPV4.sub(lambda m: _replace_ipv4(m, options), text)
        text = _IPV6_TOKEN.sub(lambda m: _replace_ipv6(m, options), text)
    if options.get('device', True):
        text = _DEVICE.sub('[设备ID]', text)
    # 无论开关如何，凭证值都不进离线报告；关闭开关只保留一行警告。
    text = _CRED_LINE.sub(lambda m: m.group(1) + ': [认证信息已移除]', text)
    text = _CRED_AUTH_KV.sub(lambda m: m.group(1) + '=[已移除]', text)
    text = _CRED_KV.sub(lambda m: m.group(1) + '=[已移除]', text)
    return text


def _h(value, options) -> str:
    return escape(_redact_text(value, options), quote=True)


def _trunc(value, limit, options) -> str:
    text = _redact_text(value, options)
    return text if len(text) <= limit else text[:limit] + '…（已截断）'


def _redact_note(options) -> str:
    parts = []
    if options.get('ip', True):
        parts.append('IPv4/IPv6 已替换为稳定端点标签（EP-A/EP-B…）')
    if options.get('device', True):
        parts.append('20 位国标设备编码已替换为 [设备ID]')
    parts.append('Authorization / Proxy-Authorization / WWW-Authenticate / '
                 'Proxy-Authenticate / Authentication-Info 等认证字段始终移除')
    return '；'.join(parts) + '。'


def _status_label(value):
    return {'blocked': '存在阻断问题', 'attention': '需关注',
            'observation': '待观察', 'healthy': '已确认正常'}.get(value, value or '—')


def _stage_label(value):
    return {'ok': '正常', 'healthy': '正常', 'success': '正常', 'pass': '正常',
            'attention': '需关注', 'warning': '需关注', 'suspected': '疑似',
            'blocked': '阻断', 'critical': '阻断', 'failed': '阻断',
            'observation': '待观察', 'info': '待观察',
            'insufficient': '证据不足'}.get(value, value or '—')


def _standalone_table(headers, rows, options) -> str:
    head = ''.join('<th>' + _h(h, options) + '</th>' for h in headers)
    body = ''.join(
        '<tr>' + ''.join('<td>' + _h(_trunc(v if v is not None else '—', 500, options),
                                    options)
                         + '</td>' for v in row) + '</tr>'
        for row in rows)
    return ('<table><thead><tr>' + head + '</tr></thead><tbody>'
            + body + '</tbody></table>')


def _sip_ladder_svg(messages, options, limit=240) -> str:
    """内联 SIP 梯形图：不依赖前端 JS 或外部图片。"""
    if not messages:
        return '<p class="muted">该任务没有可绘制的 SIP 消息。</p>'
    rows = list(messages)[:limit]
    endpoints = []
    for m in rows:
        for ip in (m.source_ip, m.destination_ip):
            label = _trunc(ip or '未知端点', 80, options)
            if label not in endpoints:
                endpoints.append(label)
    endpoints = endpoints[:6] or ['未知端点']
    width, row_h, top = 900, 26, 70
    height = top + row_h * len(rows) + 30
    lane_x = [80 + i * ((width - 160) / max(1, len(endpoints) - 1))
              for i in range(len(endpoints))]
    if len(endpoints) == 1:
        lane_x = [width / 2]

    def lane(ip):
        label = _trunc(ip or '未知端点', 80, options)
        return lane_x[endpoints.index(label)] if label in endpoints else width / 2

    out = [f'<svg class="ladder" viewBox="0 0 {width} {height}" role="img" '
           f'aria-label="SIP 信令时序，共 {len(rows)} 条（最多显示 {limit} 条）" '
           'xmlns="http://www.w3.org/2000/svg">']
    for i, ip in enumerate(endpoints):
        x = lane_x[i]
        out.append(f'<line x1="{x:.1f}" y1="{top - 18}" x2="{x:.1f}" y2="{height - 16}" '
                   'stroke="var(--line,#cbd5e1)" stroke-dasharray="4 4"/>')
        out.append(f'<text x="{x:.1f}" y="24" text-anchor="middle" '
                   f'class="ep">{escape(ip)}</text>')
    for idx, m in enumerate(rows):
        y = top + idx * row_h
        x1, x2 = lane(m.source_ip), lane(m.destination_ip)
        if m.is_request:
            label = m.method or 'REQ'
            color = '#2563eb'
        else:
            label = str(m.status_code or '')
            color = '#2563eb' if label.startswith('2') else (
                '#64748b' if label.startswith('1') else '#dc2626')
        label = _trunc(label, 80, options)
        ts = f'{m.timestamp:.3f}s' if m.timestamp is not None else '—'
        if x1 == x2:
            out.append(f'<path d="M{x1:.1f} {y} h28 v10 h-28" fill="none" '
                       f'stroke="{color}" stroke-width="1.5" marker-end="url(#arrow)"/>')
        else:
            out.append(f'<line x1="{x1:.1f}" y1="{y}" x2="{x2:.1f}" y2="{y}" '
                       f'stroke="{color}" stroke-width="1.6" marker-end="url(#arrow)"/>')
        out.append(f'<rect x="{min(x1, x2) + 6:.1f}" y="{y - 15}" width="112" height="14" '
                   'rx="3" fill="var(--badge,#e8effd)"/>')
        out.append(f'<text x="{min(x1, x2) + 12:.1f}" y="{y - 4}" class="sig">'
                   f'{escape(label)}</text>')
        out.append(f'<text x="{width - 8}" y="{y + 4}" text-anchor="end" class="ts">'
                   f'{escape(ts)}</text>')
    out.append('<defs><marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" '
               'markerWidth="5" markerHeight="5" orient="auto-start-reverse">'
               '<path d="M0,0 L10,5 L0,10 z" fill="#64748b"/></marker></defs>')
    out.append('</svg>')
    if len(messages) > len(rows):
        out.append(f'<p class="muted">梯形图仅显示前 {len(rows)} 条，共 {len(messages)} 条。</p>')
    return ''.join(out)


def _standalone_html(task, file, sessions, streams, diagnostics, messages,
                     options, caps, truncated_note='') -> str:
    summary = task.summary or {}
    verdict = summary.get('verdict') or {}
    root = summary.get('root_cause') or {}
    diag = summary.get('diagnostics') or {}
    text_limit = caps['text']
    opts = options or {}

    parts = ['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             '<title>GB28181 抓包分析报告</title><style>',
             ':root{--bg:#fff;--surface:#f8fafc;--text:#0f172a;--muted:#64748b;'
             '--line:#d8dee9;--accent:#2563eb;--error:#dc2626}',
             '@media (prefers-color-scheme:dark){:root{--bg:#161719;--surface:#1f2023;'
             '--text:#f2eeee;--muted:#a69fa3;--line:#38383c;--accent:#60a5fa;--error:#f87171}}',
             'html.dark{--bg:#161719;--surface:#1f2023;--text:#f2eeee;--muted:#a69fa3;'
             '--line:#38383c;--accent:#60a5fa;--error:#f87171}',
             'html.light{--bg:#fff;--surface:#f8fafc;--text:#0f172a;--muted:#64748b;'
             '--line:#d8dee9;--accent:#2563eb;--error:#dc2626}',
             'body{max-width:1060px;margin:0 auto;padding:32px 24px 64px;background:var(--bg);'
             'color:var(--text);font:15px/1.7 "Microsoft YaHei",system-ui,sans-serif}',
             'h1{font-size:26px;margin:0 0 8px}h2{font-size:18px;margin:32px 0 10px;'
             'border-bottom:1px solid var(--line);padding-bottom:6px}',
             '.meta{color:var(--muted);font-size:12px;margin-bottom:18px}',
             '.verdict{border-left:4px solid var(--accent);background:var(--surface);'
             'padding:16px 18px;border-radius:8px;margin:18px 0}',
             '.verdict h2{border:0;margin:0 0 6px;font-size:20px;padding:0}',
             '.tag{display:inline-block;padding:1px 8px;border-radius:999px;'
             'background:var(--surface);border:1px solid var(--line);font-size:12px;margin-right:6px}',
             'table{border-collapse:collapse;width:100%;font-size:13px;margin:10px 0}',
             'th,td{padding:7px 9px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}',
             'th{background:var(--surface);font-weight:600}',
             '.muted{color:var(--muted);font-size:12px}',
             '.warn{border-left:3px solid var(--error);background:var(--surface);padding:10px 12px}',
             '.ladder{width:100%;height:auto;background:var(--surface);border:1px solid var(--line);border-radius:8px}',
             '.ladder .ep{fill:var(--text);font-size:12px;font-weight:600}',
             '.ladder .sig{fill:var(--accent);font-size:10px;font-family:monospace}',
             '.ladder .ts{fill:var(--muted);font-size:10px;font-family:monospace}',
             'details{margin:8px 0}summary{cursor:pointer;font-weight:600}',
             'pre{white-space:pre-wrap;word-break:break-all;background:var(--surface);'
             'border:1px solid var(--line);padding:8px;border-radius:6px;font-size:12px}',
             '.toolbar{display:flex;gap:8px;justify-content:flex-end}',
             'button{font:inherit;padding:4px 10px;border:1px solid var(--line);'
             'border-radius:6px;background:var(--surface);color:var(--text);cursor:pointer}',
             '@media print{body{padding:0;max-width:none}.toolbar{display:none}}',
             '</style></head><body>',
             '<div class="toolbar"><button onclick="toggleTheme()">切换明暗</button>'
             '<button onclick="window.print()">打印 / 另存 PDF</button></div>',
             '<h1>GB28181 抓包分析报告</h1>',
             '<p class="meta">文件：' + _h(_trunc(file.filename if file else task.name, 300, opts), opts) +
             ' · ' + _h(_bytes(file.file_size if file else 0), opts) +
             ' · 报文数 ' + _h(summary.get('packet_count', 0), opts) +
             ' · 任务 #' + _h(task.id, opts) + ' · 完成于 ' +
             _h(_time(task.completed_at), opts) + '</p>',
             '<p class="warn">脱敏策略：' + escape(_redact_note(opts)) +
             ('（本次关闭了部分脱敏）' if not opts.get('ip', True)
              or not opts.get('device', True) else '') + '</p>']
    if truncated_note:
        parts.append('<p class="warn">' + escape(truncated_note) + '</p>')

    if verdict.get('headline'):
        parts.append('<section class="verdict"><h2>' +
                     _h(_trunc(verdict['headline'], 500, opts), opts) + '</h2>')
        parts.append('<p><span class="tag">' +
                     escape(_status_label(verdict.get('status'))) + '</span>'
                     '<span class="tag">置信度 ' +
                     escape(LEVEL_LABEL.get(verdict.get('confidence'), '—')) +
                     '</span></p>')
        if root.get('label'):
            parts.append('<p><strong>最可能失败环节：</strong>' +
                         _h(_trunc(root['label'], 300, opts), opts) +
                         '（' + escape(LEVEL_LABEL.get(root.get('confidence'), '—')) + '）</p>')
            chain = (root.get('chain') or [])[:caps.get('chain', 50)]
            if chain:
                parts.append('<ol>' + ''.join('<li>' + _h(_trunc(x, 500, opts), opts) + '</li>' for x in chain)
                             + '</ol>')
            if root.get('next_check'):
                parts.append('<p><strong>下一步：</strong>' + _h(_trunc(root['next_check'], 500, opts), opts) + '</p>')
        actions = [a for a in verdict.get('actions') or [] if str(a).strip()][:caps.get('actions', 20)]
        if actions:
            parts.append('<p><strong>建议动作</strong></p><ol>' +
                         ''.join('<li>' + _h(_trunc(a, 500, opts), opts) + '</li>' for a in actions) + '</ol>')
        parts.append('</section>')

    stages = verdict.get('stages') or []
    if stages:
        parts.append('<h2>分阶段结论</h2>')
        parts.append(_standalone_table(
            ['阶段', '状态', '结论'],
            ((_trunc(st.get('label'), 200, opts), _stage_label(st.get('status')),
               _trunc(st.get('summary'), 1000, opts))
             for st in stages[:caps.get('stages', 20)]), opts))

    parts.append('<h2>结论摘要</h2>')
    parts.append(_standalone_table(
        ['指标', '数值'],
        (('点播会话', summary.get('session_count', 0)),
         ('信令成功率', '—' if summary.get('signal_success_rate') is None
          else f"{summary['signal_success_rate']:.1f}%"),
         ('发现媒体的会话', '%s / %s' % (summary.get('sessions_with_media', 0),
                                    summary.get('session_count', 0))),
         ('RTP 流', summary.get('total_streams', 0)),
         ('异常事件', '%s 严重 · %s 警告 · %s 提示' % (
             diag.get('critical', 0), diag.get('warning', 0), diag.get('info', 0))),
         ('RTP 平均抖动', _num(summary.get('avg_jitter_ms'), 2) + ' ms'),
         ('首媒体包耗时', _sec(summary.get('avg_first_media_latency')))),
        opts))

    parts.append('<h2>信令会话</h2>')
    parts.append(_standalone_table(
        ['#', '设备', '通道', '开始', '时长', '信令', '媒体', '诊断'],
        ((i, s.device_id, s.channel_id, _sec(s.start_time), _sec(s.total_duration),
          _label(SIGNAL_LABEL, s.signal_status), _label(MEDIA_LABEL, s.media_status),
          s.diagnostic_count)
         for i, s in enumerate(sessions[:caps['sessions']], 1)), opts)
        if sessions else '<p class="muted">未解析到 SIP 会话。</p>')

    parts.append('<h2>SIP 信令时序</h2>')
    parts.append(_sip_ladder_svg(messages, opts, limit=caps['messages']))

    parts.append('<h2>媒体流</h2>')
    parts.append(_standalone_table(
        ['SSRC', '传输', '源端', '接收端', 'RTP 包数', '码率', '抖动', '丢包段', '编码', '分辨率'],
        (('%08x' % st.ssrc if st.ssrc else '—', st.transport,
          f'{st.source_ip}:{st.source_port}', f'{st.destination_ip}:{st.destination_port}',
          st.packet_count, _num(st.avg_bitrate, 1) + ' kbps',
          _num(st.jitter_avg, 2) + ' ms', st.seq_gap_count, st.codec,
          f'{st.width}×{st.height}' if st.width and st.height else '—')
         for st in streams[:caps['streams']]), opts)
        if streams else '<p class="muted">未识别到 RTP 媒体流。</p>')

    parts.append('<h2>诊断与处置</h2>')
    if diagnostics:
        order = {'critical': 0, 'warning': 1, 'info': 2, 'unknown': 3}
        shown = sorted(diagnostics, key=lambda x: order.get(x.severity, 9))[:caps['diagnostics']]
        for d in shown:
            parts.append('<details><summary>[' +
                         escape(SEV_LABEL.get(d.severity, d.severity)) + '] ' +
                         _h(d.rule_id, opts) + ' ' + _h(d.title, opts) + '</summary>')
            parts.append('<p>' + _h(_trunc(d.description, text_limit, opts), opts) + '</p>')
            parts.append('<p class="muted">证据等级：' +
                         escape(LEVEL_LABEL.get(d.evidence_level, d.evidence_level)) +
                         ' · 设备：' + _h(d.device_id or '—', opts) +
                         (' · 时间：%.3fs' % d.timestamp if d.timestamp is not None else '') + '</p>')
            if d.evidence:
                parts.append('<pre>' + escape(_trunc(
                    json.dumps(d.evidence, ensure_ascii=False), text_limit, opts)) + '</pre>')
            if d.possible_causes:
                parts.append('<p><strong>可能原因</strong></p><ul>' +
                             ''.join('<li>' + _h(_trunc(c, text_limit, opts), opts) + '</li>'
                                     for c in d.possible_causes[:10]) + '</ul>')
            if d.recommendations:
                parts.append('<p><strong>建议</strong></p><ul>' +
                             ''.join('<li>' + _h(_trunc(c, text_limit, opts), opts) + '</li>'
                                     for c in d.recommendations[:10]) + '</ul>')
            parts.append('</details>')
        if len(shown) < len(diagnostics):
            parts.append('<p class="muted">诊断仅显示前 %d / %d 条。</p>'
                         % (len(shown), len(diagnostics)))
    else:
        parts.append('<p class="muted">规则引擎未在该任务中检测到异常。</p>')

    parts.append('<h2>分析范围</h2><p class="muted">本报告只反映抓包点观察到的流量，'
                 '不代表端到端网络状况，也不代表客户端实际播放结果。'
                 '“—”表示无法从抓包计算，不是 0。</p>')
    _sampling = ((summary.get('analysis_scope') or {}).get('sampling') or {})
    # S-07：离线 HTML 与任务/会话 md 共用 _sampling_lines，不再手写
    # “共 N 条流”——TCP 预算命中且无成流时同样写方向口径。
    for _line in _sampling_lines(_sampling):
        parts.append('<p class="warn">' + escape(_line) + '</p>')
    # 内联 JS 只做主题/折叠，不注入任何任务文本。
    parts.append('<script>(function(){var k="gb28181-report-theme";'
                 'var v=null;try{v=localStorage.getItem(k)}catch(e){}'
                 'if(v==="dark"||v==="light")document.documentElement.className=v;'
                 'window.toggleTheme=function(){var d=document.documentElement;'
                 'var n=d.className==="dark"?"light":"dark";d.className=n;'
                 'try{localStorage.setItem(k,n)}catch(e){}}})();</script>')
    parts.append('</body></html>')
    return ''.join(parts)


def build_standalone_html(task, file, sessions, streams, diagnostics,
                          messages=None, options=None) -> str:
    """生成单文件、自包含、脱敏的离线 HTML 报告。

    先按常规上限生成；若 UTF-8 字节数超过 1 MB，逐步裁剪 SIP/诊断明细
    并在报告内注明，保证文件本身仍然完整可打开。
    """
    options = {
        'ip': True if options is None else bool(options.get('ip', True)),
        'device': True if options is None else bool(options.get('device', True)),
    }
    messages = list(messages or [])
    attempts = [
        ({'messages': 240, 'diagnostics': 200, 'sessions': 200,
          'streams': 200, 'text': 1000, 'chain': 50, 'actions': 20, 'stages': 20}, ''),
        ({'messages': 100, 'diagnostics': 100, 'sessions': 120,
          'streams': 120, 'text': 600, 'chain': 20, 'actions': 10, 'stages': 20},
         '报告超过 1 MB 上限，已自动截断 SIP/诊断明细；完整数据请使用 JSON 导出。'),
        ({'messages': 40, 'diagnostics': 40, 'sessions': 80,
          'streams': 80, 'text': 320, 'chain': 10, 'actions': 5, 'stages': 10},
         '报告超过 1 MB 上限，已进一步截断 SIP/诊断明细；完整数据请使用 JSON 导出。'),
        ({'messages': 0, 'diagnostics': 20, 'sessions': 40,
          'streams': 40, 'text': 160, 'chain': 5, 'actions': 1, 'stages': 5},
         '报告超过 1 MB 上限，仅保留结论与少量明细；完整数据请使用 JSON 导出。'),
        ({'messages': 0, 'diagnostics': 0, 'sessions': 0,
          'streams': 0, 'text': 80, 'chain': 0, 'actions': 0, 'stages': 0},
         '报告超过 1 MB 上限，仅保留结论与摘要；完整数据请使用 JSON 导出。'),
    ]
    html = ''
    for caps, note in attempts:
        html = _standalone_html(task, file, sessions, streams, diagnostics,
                                messages, options, caps, note)
        if len(html.encode('utf-8')) <= MAX_STANDALONE_BYTES:
            return html
    # 最后兜底：保留最小可读结论；若仍超限（例如超长 utf-8 摘要），
    # 返回固定骨架 + 截断结论，保证任何返回路径都不超过 1,000,000 字节。
    html = _standalone_html(task, file, [], [], [], [], options,
                            {'messages': 0, 'diagnostics': 0, 'sessions': 0,
                             'streams': 0, 'text': 80, 'chain': 0, 'actions': 0,
                             'stages': 0},
                            '报告超过 1 MB 上限，已移除全部明细；完整数据请使用 JSON 导出。')
    if len(html.encode('utf-8')) <= MAX_STANDALONE_BYTES:
        return html
    summary = task.summary or {}
    verdict = summary.get('verdict') or {}
    root = summary.get('root_cause') or {}
    minimal = _standalone_html(
        task, file, [], [], [], [],
        {**options, 'ip': True, 'device': True},
        {'messages': 0, 'diagnostics': 0, 'sessions': 0, 'streams': 0,
         'text': 1, 'chain': 0, 'actions': 0, 'stages': 0},
        '报告超过 1 MB 上限，已裁剪全部明细与长文本；完整数据请使用 JSON 导出。')
    if len(minimal.encode('utf-8')) <= MAX_STANDALONE_BYTES:
        return minimal
    # 极端兜底：不拼接任何动态长文本，仅保留文件与结论的短摘要。
    headline = _h(_trunc(verdict.get('headline') or '分析已完成', 200, options), options)
    label = _h(_trunc(root.get('label') or '—', 200, options), options)
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<title>GB28181 抓包分析报告</title></head><body>'
            '<h1>GB28181 抓包分析报告</h1>'
            '<p>报告超过 1 MB 上限，已裁剪全部明细与长文本；完整数据请使用 JSON 导出。</p>'
            '<p>结论：' + headline + '</p><p>最可能失败环节：' + label + '</p>'
            '</body></html>')
