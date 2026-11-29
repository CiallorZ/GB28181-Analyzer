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
import json
from html import escape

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
    return v.strftime('%Y-%m-%d %H:%M:%S') if v else '—'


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
            'completed_at': (task.completed_at.isoformat()
                             if task.completed_at else None),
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


def _capture_scope(file, session) -> dict:
    """抓包观察范围：文件名 / 报文数 / 抓包起止 / 时长 / 会话窗口。"""
    return {
        'filename': file.filename if file else None,
        'packet_count': file.packet_count if file else None,
        'capture_start': (file.capture_start.isoformat()
                          if file and file.capture_start else None),
        'capture_end': (file.capture_end.isoformat()
                        if file and file.capture_end else None),
        'duration': file.duration if file else None,
        'session_start': session.start_time,
        'session_end': session.end_time,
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
            'completed_at': (task.completed_at.isoformat()
                             if task.completed_at else None),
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
        'capture_scope': _capture_scope(file, session),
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
