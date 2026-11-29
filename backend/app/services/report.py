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
