#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
分析编排（P0 主链路）

流水线：
  抓包文件
    -> 文件信息（M01-02）
    -> 报文索引（M02）
    -> SIP 消息解析（M03）
    -> SDP 解析（M04）
    -> Dialog / 业务会话重建（M05）
    -> RTP 流抽取与质量分析（M07）
    -> 媒体关联
    -> 诊断（M09）
    -> 入库

所有阶段都会写进度，失败时写明确错误，不吞异常。
"""
from __future__ import annotations

import logging
import os
from collections import Counter, defaultdict

from sqlalchemy import delete, insert, select, update
from sqlalchemy.orm import Session

from ..core import analysis_control
from ..core.config import settings
from ..core.timeutil import utcnow
from ..models.entities import (
    AnalysisTask, DiagnosticEvent, Endpoint, MediaMetric,
    MediaStream, PacketIndex, SipDialog, SipMessage, TaskStatus,
    BusinessSession, Device,
)
from ..parsers import (capture, rtcp_analyzer, rtp_analyzer, session_builder,
                       sip_parser)
from . import diagnosis as diag_engine
from . import errors
from . import root_cause

log = logging.getLogger('gb28181.analyzer')

# 少于这个包数的流仍然入库（媒体存在性是事实），但不尝试重建预览：
# 1-4 个包通常构不成可解码画面，失败只会制造 MED-008 噪声。
MIN_REBUILD_PACKETS = 5


# P1-6（已核实）：SipMessage.headers / body[:20000] 确实入库
# （见 _load_sip），且 GET /sessions/{id}/sip 会原样返回 headers，
# 报告导出（report.py）则不含头域/正文。入库前把鉴权头的值打码为 ***，
# 只保留头名；已入库的旧数据由 sessions.session_sip 输出时再打码一次。
SENSITIVE_SIP_HEADERS = frozenset({'authorization', 'proxy-authorization'})


def mask_sensitive_headers(headers: dict | None) -> dict:
    """把 SIP 鉴权头的值打码为 ***（保留头名），其余头原样返回。"""
    if not headers:
        return {}
    return {k: ('***' if str(k).lower() in SENSITIVE_SIP_HEADERS else v)
            for k, v in headers.items()}


def should_rebuild(pkts) -> bool:
    """短流仍记录媒体存在性，但不值得启动 FFmpeg 重建。"""
    return len(pkts) >= MIN_REBUILD_PACKETS


def _update_active(db, task_id, **values):
    changed = db.execute(update(AnalysisTask).where(
        AnalysisTask.id == task_id, AnalysisTask.status != TaskStatus.CANCELLED,
    ).values(**values)).rowcount
    db.commit()
    if not changed:
        # P2-30：取消后完成分支不再静默 return，记一条日志说明跳过原因。
        log.info('任务 #%s 已取消，跳过状态更新 %s', task_id, sorted(values))
    return bool(changed)


def _set_progress(db: Session, task: AnalysisTask, stage: str, pct: int):
    analysis_control.checkpoint()
    if not _update_active(db, task.id, stage=stage, progress=pct):
        raise analysis_control.Cancelled()


def _bulk_update_ids(db: Session, table, id_column, groups: dict, field: str,
                     chunk: int = 500):
    """按目标值分组批量 UPDATE，避免逐行执行语句。

    groups: {目标值: [主键 id, ...]}；None/空分组会被跳过。
    """
    for value, ids in groups.items():
        if value is None or not ids:
            continue
        for i in range(0, len(ids), chunk):
            db.execute(
                update(table)
                .where(id_column.in_(ids[i:i + chunk]))
                .values(**{field: value})
            )


# ===============================================================
# 主入口
# ===============================================================
def run_analysis(db: Session, task_id: int):
    """执行完整分析。调用方负责捕获异常并更新任务状态。"""
    task = db.get(AnalysisTask, task_id)
    if not task:
        raise RuntimeError('任务不存在')

    # 清理旧结果（支持重新分析）之前必须先确认源文件还在。
    # 否则源文件被保留策略清掉后重新分析，会先把上一次的完整结果删掉，
    # 再因为文件不存在而失败 —— 用户手上就什么都不剩了。
    files = task.files
    if not files:
        _mark_failed(db, task_id, '任务没有关联抓包文件', '解析失败',
                     errors.SOURCE_MISSING)
        raise capture.CaptureError('任务没有关联抓包文件')
    missing = [cf.filename for cf in files
               if not cf.stored_path or not os.path.isfile(cf.stored_path)]
    if missing:
        msg = ('源文件已不存在（可能被保留策略清理）：%s'
               % '、'.join(missing))
        _mark_failed(db, task_id, msg, '源文件缺失',
                     errors.SOURCE_MISSING)
        raise capture.CaptureError(msg)

    analysis_control.checkpoint()
    if not _update_active(db, task_id, status=TaskStatus.ANALYZING,
                          started_at=utcnow(), error_message=None):
        return

    # 注意删除顺序：先删子表再删父表，避免外键约束报错
    stream_ids = [r[0] for r in db.execute(
        select(MediaStream.id).where(MediaStream.task_id == task_id)).all()]
    if stream_ids:
        db.execute(delete(MediaMetric).where(
            MediaMetric.stream_id.in_(stream_ids)))

    for model in (MediaStream, BusinessSession, SipDialog, SipMessage,
                  DiagnosticEvent, Device, Endpoint, PacketIndex):
        db.execute(delete(model).where(model.task_id == task_id))
    db.commit()

    try:
        _run(db, task)
    except analysis_control.Cancelled:
        db.rollback()
        return
    except capture.CaptureError as e:
        db.rollback()
        _mark_failed(db, task_id, str(e), '解析失败',
                     errors.classify_message(str(e)))
        raise
    except Exception as e:
        db.rollback()
        log.exception('任务 #%s 分析异常', task_id)
        _mark_failed(db, task_id, '%s: %s' % (type(e).__name__, e), '分析异常',
                     errors.INTERNAL_ERROR)
        raise

    if not _update_active(db, task_id, status=TaskStatus.COMPLETED,
                          completed_at=utcnow(), progress=100, stage='完成'):
        return

    # 按保留策略清理（不阻塞主流程，失败不影响结果）
    try:
        from . import retention
        retention.auto_purge(db)
    except Exception:
        log.exception('保留策略清理失败（不影响分析结果）')


def _mark_failed(db: Session, task_id: int, message: str, stage: str,
                 error_code: str | None = None):
    """保留并发取消的终态。"""
    try:
        db.rollback()
        _update_active(db, task_id, status=TaskStatus.FAILED,
                       error_message=message, stage=stage,
                       error_code=error_code or errors.INTERNAL_ERROR)
    except Exception:
        log.exception('写入任务 #%s 失败状态时出错', task_id)


def _match_dialog_id(info, dialog_map: dict, callid_only: dict) -> int | None:
    """给 SIP 消息找所属 Dialog

    1. 精确键（Call-ID + 排序后的 From/To-Tag）
    2. 请求方向的 To-Tag 为空，用 (Call-ID, From-Tag, '') 回退
    3. 仍找不到且该 Call-ID 只对应一个 Dialog 时，按 Call-ID 兜底

    第 2/3 步是必需的：INVITE 请求本身没有 To-Tag，只靠精确键会让
    "谁发起了这次点播"永远丢关联。
    """
    did = dialog_map.get(info.dialog_key())
    if did is not None:
        return did
    if info.from_tag:
        did = dialog_map.get(sip_parser.make_dialog_key(
            info.call_id, info.from_tag, ''))
        if did is not None:
            return did
    return callid_only.get(info.call_id)


def _run(db: Session, task: AnalysisTask):
    files = task.files
    if not files:
        raise capture.CaptureError('任务没有关联抓包文件')

    # ---------------- 1. 文件信息 ----------------
    _set_progress(db, task, '读取文件信息', 5)
    cf = files[0]
    task_id, file_id, path = task.id, cf.id, cf.stored_path
    info = capture.inspect_file(path)
    cf.file_format = info.file_format
    cf.checksum = info.checksum or cf.checksum
    cf.packet_count = info.packet_count
    cf.capture_start = info.capture_start
    cf.capture_end = info.capture_end
    cf.duration = info.duration
    cf.link_type = info.link_type
    cf.ip_count = info.ip_count
    cf.tcp_count = info.tcp_count
    cf.udp_count = info.udp_count
    cf.warnings = info.warnings
    db.commit()

    # ---------------- 2. 报文索引 ----------------
    _set_progress(db, task, '建立报文索引', 15)
    # 只保留聚合量。之前把所有报文 dict 攒在列表里，百万级抓包时
    # 仅这一份列表就要几百 MB —— 这是大包 OOM 的主要来源。
    stats = {'count': 0, 'first_ts': None, 'last_ts': None, 'has_rtp': False}
    endpoints: dict = {}
    ip_addresses = set()
    transport_counts = {'TCP': 0, 'UDP': 0}
    sip_rows: list = []      # 同一次扫描顺带取到的 SIP 字段，交给第 3 步解析
    batch = []
    for p in capture.iter_packets(path, include_sip=True):
        stats['count'] += 1
        sip = p.pop('sip', None)
        if sip:
            sip_rows.append(sip)
        src_ip, dst_ip, transport = p['src_ip'], p['dst_ip'], p['transport']
        for address in (src_ip, dst_ip):
            if address:
                ip_addresses.add(address)
        if transport in transport_counts:
            transport_counts[transport] += 1
        ts = p.get('ts')
        if ts is not None:
            stats['first_ts'] = ts if stats['first_ts'] is None else min(stats['first_ts'], ts)
            stats['last_ts'] = ts if stats['last_ts'] is None else max(stats['last_ts'], ts)
        if not stats['has_rtp'] and 'rtp' in (p.get('protocols') or '').lower():
            stats['has_rtp'] = True
        key = (src_ip, p['src_port'])
        ep = endpoints.get(key)
        if ep is None:
            ep = endpoints[key] = {'ip': src_ip, 'port': p['src_port'], 'count': 0, 'bytes': 0}
        ep['count'] += 1
        ep['bytes'] += p['length']

        proto = _top_protocol(p['protocols'])
        batch.append({
            'task_id': task_id, 'file_id': file_id,
            'packet_number': p['number'], 'timestamp': p['ts'],
            'source_ip': src_ip, 'destination_ip': dst_ip,
            'source_port': p['src_port'], 'destination_port': p['dst_port'],
            'transport': transport, 'protocol': proto,
            'length': p['length'], 'summary': _packet_summary(p, proto),
            # 帧偏移与长度：报文查看据此直接定位，不必重扫整个抓包。
            'file_offset': p.get('file_offset') or 0,
            'raw_length': p.get('raw_length') or 0,
        })
        if len(batch) >= 2000:
            analysis_control.checkpoint()
            db.execute(insert(PacketIndex), batch)
            db.commit()
            batch.clear()
    if batch:
        analysis_control.checkpoint()
        db.execute(insert(PacketIndex), batch)
        db.commit()

    # 端点入库
    for key, ep in endpoints.items():
        if not ep['ip']:
            continue
        db.add(Endpoint(task_id=task.id, ip=ep['ip'], port=ep['port'],
                        role='unknown', packet_count=ep['count'],
                        byte_count=ep['bytes']))

    # 这些计数原来由额外的 3 次 tshark 扫描得到。现在从已经流式读过的
    # 报文索引直接汇总，既保持字段含义，也减少大包上的重复 I/O。
    cf.ip_count = len(ip_addresses)
    cf.tcp_count = transport_counts['TCP']
    cf.udp_count = transport_counts['UDP']
    if cf.packet_count is None:
        cf.packet_count = stats['count']
    if stats['count'] and not ip_addresses:
        warnings = list(cf.warnings or [])
        if '未发现 IP 层流量' not in warnings:
            warnings.append('未发现 IP 层流量')
        cf.warnings = warnings
    db.commit()

    # ---------------- 3. SIP 消息 ----------------
    _set_progress(db, task, '解析 SIP 信令', 30)
    sip_msgs = _load_sip(db, task, path, rows_raw=sip_rows)
    # P2-14 最小安全一步：原始 SIP 字段行已消费，立即释放，
    # 别让它活到内存最重的 RTP 阶段。
    sip_rows.clear()

    # ---------------- 4. 会话重建 ----------------
    _set_progress(db, task, '重建点播会话', 45)
    dialogs = session_builder.build_dialogs([m['info'] for m in sip_msgs])
    sessions = session_builder.build_sessions(dialogs, [m['info'] for m in sip_msgs])

    # 入库 Dialog
    dialog_map = {}
    for d in dialogs:
        row = SipDialog(
            task_id=task.id, call_id=d.call_id,
            from_tag=d.from_tag, to_tag=d.to_tag, method=d.method,
            start_time=d.messages[0].timestamp if d.messages else 0,
            end_time=d.end_time,
            final_code=d.final_code,
            invite_time=d.invite_time, answer_time=d.answer_time,
            bye_time=d.bye_time,
            request_count=d.request_count,
            response_count=d.response_count,
            retransmission_count=d.retransmissions,
        )
        db.add(row)
        db.flush()
        dialog_map[d.key] = row.id
    db.commit()

    # 回填 SIP 消息的 dialog_id
    callid_counts: dict = {}
    for d in dialogs:
        callid_counts[d.call_id] = callid_counts.get(d.call_id, 0) + 1
    callid_only = {d.call_id: dialog_map[d.key] for d in dialogs
                   if callid_counts[d.call_id] == 1}

    dialog_groups: dict = {}
    for m in sip_msgs:
        did = _match_dialog_id(m['info'], dialog_map, callid_only)
        if did:
            dialog_groups.setdefault(did, []).append(m['row'].id)
    _bulk_update_ids(db, SipMessage.__table__, SipMessage.id,
                     dialog_groups, 'dialog_id')
    db.commit()

    # 入库业务会话
    session_rows = []
    for s in sessions:
        row = BusinessSession(
            task_id=task.id,
            device_id=s.device_id, channel_id=s.channel_id,
            session_type=s.session_type,
            initiator_ip=s.initiator_ip, receiver_ip=s.receiver_ip,
            initiator_id=s.initiator_id, receiver_id=s.receiver_id,
            start_time=s.start_time, end_time=s.end_time,
            signal_status=s.signal_status,
            media_status=s.media_status,
            end_reason=s.end_reason,
            invite_latency=s.invite_latency,
            sdp_negotiation_latency=s.sdp_negotiation_latency,
            first_media_latency=s.first_media_latency,
            signal_to_first_media=s.signal_to_first_media,
            total_duration=s.total_duration,
            negotiated_ip=s.negotiated_ip,
            negotiated_port=s.negotiated_port,
            negotiated_transport=s.negotiated_transport,
            subject_ssrc=s.subject_ssrc, sdp_ssrc=s.sdp_ssrc,
            call_ids=s.call_ids,
            extra={'notes': s.notes},
        )
        db.add(row)
        db.flush()
        session_rows.append((s, row.id))
    db.commit()

    # 回填 session_id（SIP 消息、Dialog、报文索引共用一张 Call-ID 映射）
    cid_to_sid: dict[str, int] = {}
    for s, sid in session_rows:
        for cid in s.call_ids:
            cid_to_sid.setdefault(cid, sid)

    session_groups: dict = {}
    for m in sip_msgs:
        sid = cid_to_sid.get(m['info'].call_id)
        if sid is not None:
            session_groups.setdefault(sid, []).append(m['row'].id)
    _bulk_update_ids(db, SipMessage.__table__, SipMessage.id,
                     session_groups, 'session_id')

    for d in dialogs:
        sid = cid_to_sid.get(d.call_id)
        if sid is None:
            continue
        db.execute(
            update(SipDialog.__table__)
            .where(SipDialog.id == dialog_map[d.key])
            .values(session_id=sid)
        )

    for cid, sid in cid_to_sid.items():
        db.execute(
            update(PacketIndex.__table__)
            .where(PacketIndex.task_id == task.id)
            .where(PacketIndex.call_id == cid)
            .values(session_id=sid)
        )
    db.commit()

    # ---------------- 5. RTP 分析 ----------------
    _set_progress(db, task, '分析 RTP 媒体流', 60)
    streams_raw, media_limits = _analyze_rtp(db, task, path)

    # 关联媒体到会话
    stream_dicts = [{'id': r.id, 'ssrc': r.ssrc, 'src_port': r.source_port,
                     'dst_port': r.destination_port,
                     'start_time': r.start_time, 'end_time': r.end_time,
                     'has_video': r.has_video, 'frame_count': r.frame_count,
                     'transport': r.transport, 'src_ip': r.source_ip,
                     'keyframe_offset': _keyframe_offset(r),
                     'link_mode': None}
                    for r in streams_raw]
    session_builder.link_media(sessions, stream_dicts)

    # 回写关联结果
    # 注意：link_media 里用 id(stream_dict) 记录归属，
    # 但 stream_dicts 是临时构造的 dict，与 streams_raw 的 ORM 对象 id 不同，
    # 所以这里必须按 stream_dicts 的下标反查 ORM 对象。
    idx_of_dict = {id(d): i for i, d in enumerate(stream_dicts)}

    for s, sid in session_rows:
        row = db.get(BusinessSession, sid)
        row.media_status = s.media_status
        row.first_media_latency = s.first_media_latency
        row.signal_to_first_media = s.signal_to_first_media
        row.first_keyframe_latency = s.first_keyframe_latency
        row.media_duration = s.media_duration
        row.media_stream_count = len(s.media_stream_keys)

        for skey in s.media_stream_keys:
            i = idx_of_dict.get(skey)
            if i is None or i >= len(streams_raw):
                continue
            streams_raw[i].session_id = sid
            # 记录该流是怎么关联上的：SSRC 精确匹配 vs 仅端口/时间弱关联。
            # 弱关联的流不能当作"确证属于本会话"呈现给用户。
            mode = stream_dicts[i].get('link_mode') or 'weak'
            extra = dict(streams_raw[i].extra or {})
            extra['link_mode'] = mode
            streams_raw[i].extra = extra
    db.commit()

    _link_packet_streams(db, task.id, streams_raw)

    # ---------------- 6. 设备目录 ----------------
    _set_progress(db, task, '整理设备目录', 75)
    _load_devices(db, task, sip_msgs)

    # ---------------- 7. 诊断 ----------------
    _set_progress(db, task, '执行诊断', 85)
    limits = session_builder.detect_capture_limits(
        sessions, [m['info'] for m in sip_msgs], stats)
    limits.extend(media_limits)
    bitrate_samples = {}
    samples = select(MediaMetric.stream_id, MediaMetric.timestamp, MediaMetric.bitrate).join(
        MediaStream, MediaStream.id == MediaMetric.stream_id).where(
        MediaStream.task_id == task.id, MediaMetric.bitrate.is_not(None)).order_by(
        MediaMetric.stream_id, MediaMetric.timestamp)
    for stream_id, ts, rate in db.execute(samples):
        bitrate_samples.setdefault(stream_id, []).append((ts, rate))
    task_payload = {
        'sessions': [_session_dict(s, sid) for s, sid in session_rows],
        'capture_end': stats.get('last_ts'),
        'streams': [{**_stream_dict(r), 'bitrate_samples': bitrate_samples.get(r.id, [])} for r in streams_raw],
        'messages': [_message_dict(m['info']) for m in sip_msgs],
        'limits': limits,
    }
    diagnostics = diag_engine.diagnose(task_payload)

    counts_by_session = defaultdict(Counter)
    for d in diagnostics:
        if d.session_id is not None:
            counts_by_session[d.session_id][d.severity] += 1
        db.add(DiagnosticEvent(
            task_id=task.id, session_id=d.session_id, stream_id=d.stream_id,
            rule_id=d.rule_id, severity=d.severity,
            evidence_level=d.evidence_level,
            timestamp=d.timestamp, title=d.title, description=d.description,
            evidence=d.evidence, possible_causes=d.possible_causes,
            recommendations=d.recommendations,
            related_packet_ids=d.related_packet_ids,
            device_id=d.device_id,
        ))
    # Write events and session totals atomically. Only sessions with findings
    # need updates because the session rows were created with zero totals.
    counts = [
        {'id': sid, 'diagnostic_count': sum(levels.values()),
         'critical_count': levels['critical'], 'warning_count': levels['warning']}
        for _, sid in session_rows
        if (levels := counts_by_session.get(sid))
    ]
    if counts:
        db.execute(update(BusinessSession), counts)
    db.commit()

    # ---------------- 8. 汇总 ----------------
    _set_progress(db, task, '生成汇总', 95)
    task.summary = _build_summary(task, session_rows, streams_raw, diagnostics,
                                 stats, limits)
    db.commit()


# ===============================================================
# 子步骤
# ===============================================================
def _load_sip(db: Session, task: AnalysisTask, path: str,
              rows_raw: list | None = None) -> list[dict]:
    """抽取并解析所有 SIP 消息，返回 [{info, row}]

    rows_raw 由报文索引扫描顺带提供（capture.iter_packets(include_sip=True)），
    传入时不再单独跑一次 tshark；为 None 时回退到独立扫描，便于单独调用。
    """
    if rows_raw is None:
        rows_raw = capture.extract_fields(path, [
            'frame.number', 'frame.time_relative',
            # SIP 既可能走 UDP 5060，也可能走 TCP 5060（国标 2022 很常见），
            # 只取 udp.* 会让 TCP 信令的端口全为空，端点与会话方向随之残缺。
            'ip.src', 'udp.srcport', 'tcp.srcport',
            'ip.dst', 'udp.dstport', 'tcp.dstport',
            'sip.CSeq', 'sip.Status-Code',
            'sip.Request-Line', 'sip.Status-Line',
            'sip.msg_hdr', 'sip.msg_body',
        ], 'sip || tcp.port==5060')

    out = []
    rows = []          # 待批量插入的 ORM 对象
    for r in rows_raw:
        try:
            meta = {
                'packet_number': int(r[0]) if r[0] else 0,
                'timestamp': float(r[1]) if r[1] else 0.0,
                'src_ip': r[2],
                'src_port': int(r[3] or r[4]) if (r[3] or r[4]) else None,
                'dst_ip': r[5],
                'dst_port': int(r[6] or r[7]) if (r[6] or r[7]) else None,
                'request_line': r[10], 'status_line': r[11],
            }
        except (ValueError, IndexError):
            continue

        info = sip_parser.build_message(
            r[12], sip_parser.body_from_hex(r[13]), meta)
        if not info:
            continue
        # tcp.port==5060 会把三次握手等非 SIP 报文也带进来：它们没有
        # 起始行、头域和 Call-ID，入库只会污染消息总数与方法分布。
        if not (info.headers or info.call_id or info.method
                or info.status_code):
            continue

        row = SipMessage(
            task_id=task.id,
            packet_id=info.packet_number,
            timestamp=info.timestamp,
            is_request=info.is_request,
            method=info.method or None,
            status_code=info.status_code,
            call_id=info.call_id or None,
            from_tag=info.from_tag or None,
            to_tag=info.to_tag or None,
            cseq_number=info.cseq_number,
            cseq_method=info.cseq_method or None,
            via_branch=info.via_branch or None,
            source_ip=info.source_ip, source_port=info.source_port,
            destination_ip=info.destination_ip,
            destination_port=info.destination_port,
            request_uri=info.request_uri or None,
            user_agent=info.user_agent or None,
            contact=info.contact or None,
            content_type=info.content_type or None,
            headers=mask_sensitive_headers(info.headers),
            body=info.body[:20000] if info.body else None,
            sdp=info.sdp.to_dict() if info.sdp else None,
            gb_command=info.gb_command or None,
            device_id=info.device_id or None,
        )
        db.add(row)
        rows.append(row)
        out.append({'info': info, 'row': row})
        # P2-14 最小安全一步：每 2000 条 flush 一次，避免整库 SIP 消息
        # 全攒在 session 待提交区。注意只 flush 不 expunge/commit——
        # 下游会话重建还要用 out 里各 row 的 id，expunge 会断开对象。
        if len(rows) % 2000 == 0:
            db.flush()

    # 批量提交一次，避免逐条 flush 的往返开销
    db.flush()
    db.commit()

    # 回填 packet 的 call_id —— 用批量 UPDATE 而不是逐条
    # 做法：按 call_id 分组，每组一次 UPDATE ... WHERE packet_number IN (...)
    by_cid: dict = {}
    for m in out:
        cid = m['info'].call_id
        if cid:
            by_cid.setdefault(cid, []).append(m['info'].packet_number)

    if by_cid:
        for cid, nums in by_cid.items():
            # 分批，避免 SQL 参数过多
            for i in range(0, len(nums), 500):
                chunk = nums[i:i + 500]
                db.execute(
                    update(PacketIndex.__table__)
                    .where(PacketIndex.task_id == task.id)
                    .where(PacketIndex.packet_number.in_(chunk))
                    .values(call_id=cid)
                )
        db.commit()

    return out


def _analyze_rtp(db: Session, task: AnalysisTask,
                 path: str) -> tuple[list[MediaStream], list[dict]]:
    """抽取 RTP 并做质量分析

    UDP：一个数据报 = 一个 RTP 包，直接用
    TCP：RFC4571 封装（2字节长度 + RTP），需要自研重组与对齐扫描

    **不依赖 tshark 的 rtp 解码器** —— 实测它对国标常见的
    TCP 承载 RTP 需要手工 -d 参数，且只能识别部分包。
    """
    streams: list[MediaStream] = []
    pending = []          # 待重建的流：先收集，最后并行重建

    # ---- UDP 承载 ----
    udp_pkts, udp_rtcp = capture.extract_udp_rtp_and_rtcp(path)

    rtcp_events = [{'arrival': r['ts'], 'payload': r['payload'],
                    'source_ip': r.get('src_ip'), 'epoch': r.get('epoch')}
                   for r in udp_rtcp]

    if udp_pkts:
        # 逐包构造 RtpPacket
        parsed = []
        for p in udp_pkts:
            payload = p['payload']
            # payload_size 指 RTP 载荷（不含 12 字节 RTP 头），与 TCP 路径
            # 保持一致；size 才是整包长度。载荷被预算截断时只保留了 RTP 头，
            # 但 payload_size 仍是真实整包长度，减掉头长即为真实载荷长度。
            total = p.get('payload_size') or len(payload)
            parsed.append(({
                'src_ip': p['src_ip'], 'src_port': p['src_port'],
                'dst_ip': p['dst_ip'], 'dst_port': p['dst_port'],
            }, rtp_analyzer.RtpPacket(
                seq=int.from_bytes(payload[2:4], 'big'),
                timestamp=int.from_bytes(payload[4:8], 'big'),
                ssrc=int.from_bytes(payload[8:12], 'big'),
                payload_type=payload[1] & 0x7f,
                marker=bool((payload[1] >> 7) & 1),
                arrival=p['ts'],
                size=total,
                payload=payload[12:],
                payload_size=max(0, total - 12),
                payload_truncated=bool(p.get('payload_truncated')),
                packet_number=p['frame'],
            )))

        groups: dict = {}
        for meta, pkt in parsed:
            key = (pkt.ssrc, meta['src_ip'], meta['src_port'],
                   meta['dst_ip'], meta['dst_port'])
            groups.setdefault(key, []).append((meta, pkt))

        for key, items in groups.items():
            pkts = [p for _m, p in items]
            if not pkts:
                continue
            meta = items[0][0]
            st = rtp_analyzer.analyze_stream(pkts, transport='UDP')
            ps = _run_ps_analysis(pkts, st)
            tag = 'udp%d' % len(pending)
            pending.append((tag, pkts, st, key, 'UDP', meta, ps))

    # ---- TCP 承载（RFC4571 自研）----
    tcp_streams = capture.dump_tcp_segments(path)

    tcp_limits = []
    # 预算耗尽后，之后每个 TCP 方向都会被标记 truncated。逐个方向各报一条
    # 会让诊断列表塞满几乎相同的 CAP-001，把真正有信息量的一条淹没。
    # 这里合并成一条汇总告警。
    budget_hit = []
    for sid, entry in tcp_streams.items():
        segs = entry.get('segs') or {}
        meta = entry.get('meta') or {}
        if entry.get('truncated'):
            budget_hit.append(meta.get('stream_id') or sid)
        if len(segs) < 3:
            continue
        buf, seg_spans = rtp_analyzer.reassemble_tcp_with_spans(
            segs, entry.get('seg_ts'), entry.get('seg_last_ts'))
        if len(buf) < 100:
            continue
        got = rtp_analyzer.parse_rfc4571_streams(buf, spans=seg_spans)
        if not got:
            continue
        _offset, ssrc_groups, tcp_stats = got
        if tcp_stats.get('truncated'):
            tcp_limits.append({
                'code': 'tcp_frame_truncated',
                'level': 'warning',
                'message': 'TCP 流 %s 末尾有一帧长度超出抓包范围，'
                           '该帧未计入媒体统计' % (meta.get('stream_id') or sid),
            })

        # TCP 连接里交织的 RTCP：按它在缓冲区中的相对位置映射到该方向的
        # t0..t1 时间窗。只有时间近似，没有逐帧时间戳——用它算出的 RTT
        # 只能标注为估算值。
        tcp_first, tcp_last = entry.get('t0'), entry.get('t1')
        for pos, payload in tcp_stats.get('rtcp') or []:
            arrival = (tcp_first + (tcp_last - tcp_first) * pos
                       if tcp_first is not None and tcp_last is not None
                       else (meta.get('ts') or 0.0))
            rtcp_events.append({'arrival': arrival, 'payload': payload,
                                'source_ip': meta.get('src_ip'),
                                'arrival_estimated': True})

        # 同一 TCP 连接可能承载多路媒体（共享端口），逐 SSRC 建流。
        for _ssrc, pkts in ssrc_groups.items():
            # RFC4571 里没有逐包时间，用该方向负载段的到达时间近似：
            # 按包序号等比分配到 t0..t1 窗口内
            t0 = meta.get('ts') or 0.0
            first, last = entry.get('t0'), entry.get('t1')
            for p in pkts:
                if p.first_pkt_ts is not None:
                    # RFC4571 帧边界已经映射到真实 TCP 分段，直接用分段
                    # 捕获时间；只有缺段时间戳的帧才退回窗口插值。
                    p.arrival = p.first_pkt_ts
            missing = [i for i, p in enumerate(pkts) if p.first_pkt_ts is None]
            if missing:
                if first is not None and last is not None and len(pkts) > 1 and last > first:
                    for i in missing:
                        pkts[i].arrival = first + (last - first) * i / (len(pkts) - 1)
                else:
                    for i in missing:
                        pkts[i].arrival = t0 + i * 0.001

            key = (pkts[0].ssrc, meta.get('src_ip'), meta.get('src_port'),
                   meta.get('dst_ip'), meta.get('dst_port'))
            st = rtp_analyzer.analyze_stream(pkts, transport='TCP')
            ps = _run_ps_analysis(pkts, st)
            tag = 'tcp%d' % len(pending)
            pending.append((tag, pkts, st, key, 'TCP', meta, ps))

    # ---- 并行重建所有流（利用多核，显著缩短总耗时）----
    # RTCP 是独立于 RTP 的接收端证据；解析失败不能影响主链路。
    try:
        rtcp_summary = rtcp_analyzer.summarize(rtcp_events)
    except Exception:
        log.exception('RTCP 解析失败（不影响 RTP 统计）')
        rtcp_summary = {}

    if pending:
        try:
            from ..services import rebuild as rb_mod
            out_dir = os.path.join(settings.DATA_DIR, 'rebuilt', str(task.id))
            rb_tasks = [(tag, pkts, st.duration)
                        for tag, pkts, st, _k, _tr, _m, _ps in pending
                        if should_rebuild(pkts)]
            workers = settings.REBUILD_WORKERS or max(
                1, min(settings.REBUILD_DEFAULT_WORKERS, (os.cpu_count() or 2) // 2))
            rb_map = rb_mod.rebuild_streams_parallel(rb_tasks, out_dir,
                                                     max_workers=workers)
        except analysis_control.Cancelled:
            raise
        except Exception:
            log.exception('并行重建媒体流失败（不影响统计结果）')
            rb_map = {}

        for tag, pkts, st, key, transport, meta, ps in pending:
            analysis_control.checkpoint()
            row = _save_stream(db, task, st, key, transport, meta, ps,
                               rb_map.get(tag),
                               rtcp=_rtcp_for_stream(rtcp_summary, st, key))
            streams.append(row)

    db.commit()
    if budget_hit:
        if len(budget_hit) == 1:
            message = ('TCP 流 %s 的负载超过分析内存预算，仅分析了前一部分数据'
                       % budget_hit[0])
        else:
            message = ('%d 个 TCP 方向的负载超过分析内存预算，仅分析了前一部分'
                       '数据（%s）' % (len(budget_hit), '、'.join(
                           str(x) for x in budget_hit[:5])
                           + (' 等' if len(budget_hit) > 5 else '')))
        tcp_limits.append({'code': 'tcp_payload_budget', 'level': 'warning',
                           'message': message})

    return streams, tcp_limits


def _merge_ps_frames(rtp_index, ps_index):
    """用 PS 访问单元校正 RTP 帧索引的关键帧与编码时基。

    RTP 索引覆盖整条流，PS 取样只覆盖开头窗口；因此保留 RTP 的帧集合，
    只把能按 video_ts（±80 ms）对上的帧标为关键帧并补上 PS 帧号。
    """
    frames = list(rtp_index.get('frames') or [])
    ps_frames = ps_index.get('frames') or []
    if not frames:
        merged = dict(ps_index)
        merged['merged_rtp'] = True
        return merged
    by_video = sorted((f for f in ps_frames if f.get('video_ts') is not None),
                      key=lambda f: f['video_ts'])
    times = [f['video_ts'] for f in by_video]
    import bisect as _bisect
    matched = 0
    for frame in frames:
        value = frame.get('video_ts')
        if value is None or not times:
            continue
        pos = _bisect.bisect_left(times, value)
        near = [by_video[i] for i in (pos - 1, pos)
                if 0 <= i < len(by_video)]
        best = min(near, key=lambda f: abs(f['video_ts'] - value), default=None)
        if best is not None and abs(best['video_ts'] - value) <= 0.08:
            frame['keyframe'] = bool(frame.get('keyframe') or best.get('keyframe'))
            frame['ps_frame'] = best.get('frame')
            frame['ps_capture_ts'] = best.get('capture_ts')
            matched += 1
    merged = dict(rtp_index)
    merged['ps_frames'] = len(ps_frames)
    merged['ps_matched'] = matched
    return merged


def _run_ps_analysis(pkts, st):
    """对一条流做 PS/ES 解封装与编码分析（M08）

    只在载荷看起来像 PS 时才做，避免对纯音频流浪费时间。
    """
    try:
        from ..parsers import ps_parser
        from .rebuild import sample_timed_packets
        sampled, st.ps_sampled = sample_timed_packets(pkts)
        payloads = [p.payload for p in sampled]
        if not payloads:
            return None
        # 快速判断：任一包里出现 PS pack 起始码就认为需要解析
        looks_ps = any(ps_parser.PS_PACK_START in p[:64] or
                       ps_parser.PES_VIDEO in p[:64]
                       for p in payloads[:20])
        if not looks_ps:
            return None
        start = sampled[0].arrival
        times = [p.arrival - start for p in sampled]
        rtp_ts = [p.timestamp for p in sampled]
        # TCP 用真实分段捕获时间；UDP 回退到包到达时间。两者都以绝对
        # 抓包时间为准，帧索引再减去流起点得到相对时间。
        absolute = [p.first_pkt_ts if p.first_pkt_ts is not None else p.arrival
                    for p in sampled]
        if st.ps_sampled:
            st.notes.append('编码分析取样自流开头有界窗口（60 秒或 256 MiB）')
        result = ps_parser.analyze_ps(
            payloads, times, rtp_ts, clock_rate=st.clock_rate,
            first_pkt_ts=absolute,
            packet_numbers=[p.packet_number for p in sampled],
            rtp_seqs=[p.seq for p in sampled],
            stream_start=st.start_time)
        if result and result.frame_index.get('frames'):
            st.frame_index = _merge_ps_frames(st.frame_index, result.frame_index)
        return result
    except Exception:
        # PS 分析失败不能影响主流程
        log.exception('PS/ES 分析失败（不影响主流程）')
        return None


def _run_rebuild(pkts, task, tag, st):
    """把流重建为可播放 MP4（M08-04）

    只对看起来有视频载荷的流做，避免浪费时间。
    重建失败不阻塞主流程，错误信息记录到流上。
    """
    try:
        from ..services import rebuild
        if not pkts or len(pkts) < 5:
            return None
        out_dir = os.path.join(settings.DATA_DIR, 'rebuilt', str(task.id))
        return rebuild.rebuild_stream(pkts, out_dir, tag,
                                      duration_hint=st.duration)
    except Exception:
        log.exception('媒体流 %s 重建失败（不影响主流程）', tag)
        return None



_CODEC_ALIASES = {'h264': 'H.264', 'avc': 'H.264',
                  'h265': 'H.265', 'hevc': 'H.265'}


def _normalize_codec(raw: str | None) -> str | None:
    if not raw:
        return None
    return _CODEC_ALIASES.get(raw.lower(), raw.upper())


def _source_media(ps, rb) -> dict:
    """源编码与源分辨率：源流探测优先，可信的 PS/SPS 信息作兜底

    转码产物统一是 H.264，且预览会缩到 1280 宽。若直接把 ffprobe
    结果写进 codec/width/height，H.265 的 2688×1520 源会显示成
    "H.264 1280×724"，源信息就永久丢了。
    """
    v = ps.video if ps and getattr(ps, 'video', None) else None
    source_codec = _normalize_codec(getattr(rb, 'source_codec', None))
    ps_codec = _normalize_codec(v.codec if v else None)
    # 当源探测已识别不同编码时，不能使用误识别的 SPS 分辨率。
    ps_matches = not source_codec or source_codec == ps_codec
    return {
        'codec': source_codec or ps_codec,
        'width': (getattr(rb, 'source_width', None)
                  or (v.width if v and ps_matches else None)),
        'height': (getattr(rb, 'source_height', None)
                   or (v.height if v and ps_matches else None)),
    }


def _save_stream(db: Session, task: AnalysisTask, st, key, transport,
                 meta: dict | None = None, ps=None, rb=None,
                 rtcp: dict | None = None) -> MediaStream:
    ssrc, sip_, sport, dip, dport = key
    meta = meta or {}
    source = _source_media(ps, rb)

    if rtcp and rtcp.get('peer_jitter_raw') is not None and st.clock_rate:
        # RTCP 抖动以 RTP 时间戳单位上报，换算成毫秒便于与本地 RFC3550
        # 抖动对照。时钟率缺失时保留原始值，不猜。
        rtcp = {**rtcp,
                'peer_jitter_ms': round(
                    rtcp['peer_jitter_raw'] * 1000 / st.clock_rate, 3)}

    def _int(v):
        try:
            return int(v) if v else None
        except (TypeError, ValueError):
            return None

    row = MediaStream(
        task_id=task.id,
        ssrc=st.ssrc, payload_type=st.payload_type, transport=transport,
        source_ip=sip_ or meta.get('src_ip'),
        source_port=_int(sport if sport else meta.get('src_port')),
        destination_ip=dip or meta.get('dst_ip'),
        destination_port=_int(dport if dport else meta.get('dst_port')),
        start_time=st.start_time, end_time=st.end_time,
        packet_count=st.packet_count, byte_count=st.byte_count,
        payload_bytes=st.payload_bytes, duration=st.duration,
        avg_bitrate=st.avg_bitrate, peak_bitrate=st.peak_bitrate,
        seq_start=st.seq_start, seq_end=st.seq_end,
        seq_gap_count=st.seq_gap_count, seq_gap_packets=st.seq_gap_packets,
        out_of_order_count=st.out_of_order_count,
        duplicate_count=st.duplicate_count,
        clock_rate=st.clock_rate,
        jitter_avg=st.jitter_avg, jitter_max=st.jitter_max,
        max_gap=st.max_gap, interruption_count=st.interruption_count,
        # 重建成功后以 ffprobe 结果为准（比 SPS 解析可靠）
        has_video=bool(rb and rb.ok) or bool(ps and ps.video and ps.video.frame_count),
        has_audio=bool(ps and ps.audio and ps.audio.pes_count),
        # 源编码/分辨率（不是转码产物）
        codec=source['codec'],
        width=source['width'],
        height=source['height'],
        fps=(rb.fps if rb else None),
        frame_count=((rb.frames if rb and rb.frames else None)
                     or (ps.video.frame_count if ps and ps.video else None)),
        keyframe_count=(ps.video.keyframe_count if ps and ps.video else None),
        rebuilt_path=(rb.mp4_path if rb and rb.ok else None),
        rebuild_error=(rb.error if rb and not rb.ok else None),
        extra={'notes': st.notes,
               'loss_confidence': st.loss_confidence,
               'frame_index': st.frame_index,
               'ps_sampled': st.ps_sampled,
               'ts_anomalies': st.ts_anomalies[:10],
               'seq_gap_events': st.seq_gap_events[:50],
               'rtcp': rtcp,
               'ps': ps.to_dict() if ps else None,
               'rebuild': {
                   'ok': bool(rb and rb.ok),
                   'aligned': bool(rb and rb.aligned),
                   'poster': bool(rb and rb.poster_path),
                   'duration': rb.duration if rb else None,
                   'ps_bytes': rb.ps_bytes if rb else 0,
                   'sampled': rb.sampled if rb else False,
                   'error': rb.error if rb else None,
                   # 预览产物的编码与尺寸，和上面的源信息分开记录
                   'output_codec': (rb.codec.upper() if rb and rb.codec else None),
                   'output_width': rb.width if rb else None,
                   'output_height': rb.height if rb else None,
               } if rb else None},
    )
    db.add(row)
    db.flush()

    # 指标时间序列（抽样入库，避免库膨胀）
    # 用一次批量 INSERT 代替逐条 ORM add：长流有数百个样本，逐条 add
    # 会产生同样多的对象与 flush 开销。
    metric_rows = [
        {'stream_id': row.id, 'timestamp': st.start_time + b['t'],
         'bitrate': b['kbps'], 'packet_count': b['packets']}
        for b in st.bitrate_series
    ]
    step = max(1, len(st.jitter_series) // 120)
    metric_rows.extend(
        {'stream_id': row.id, 'timestamp': st.start_time + j['t'],
         'jitter': j['j']}
        for j in st.jitter_series[::step]
    )
    if metric_rows:
        db.execute(insert(MediaMetric), metric_rows)
    db.commit()
    return row


def _load_devices(db: Session, task: AnalysisTask, sip_msgs: list[dict]):
    """从 Catalog 推送与 DeviceInfo 响应中提取设备"""
    devices: dict = {}
    for m in sip_msgs:
        info = m['info']
        for it in (info.xml_items or []):
            did = it.get('DeviceID')
            if not did:
                continue
            d = devices.setdefault(did, {'id': did})
            for key, field in (('Name', 'name'), ('Event', 'event'),
                               ('Status', 'status'),
                               ('ParentID', 'parent_id'),
                               ('Manufacturer', 'manufacturer'),
                               ('Model', 'model'),
                               ('IPAddress', 'ip_address')):
                if it.get(key) and not d.get(field):
                    d[field] = it[key]
            for key, field in (('Longitude', 'longitude'),
                               ('Latitude', 'latitude')):
                if it.get(key) and field not in d:
                    try:
                        d[field] = float(it[key])
                    except (TypeError, ValueError):
                        pass

    for did, d in devices.items():
        db.add(Device(
            task_id=task.id, device_id=did,
            name=d.get('name') or '',
            parent_id=d.get('parent_id'),
            status=d.get('status'),
            manufacturer=d.get('manufacturer'),
            model=d.get('model'),
            ip_address=d.get('ip_address'),
            longitude=d.get('longitude'),
            latitude=d.get('latitude'),
            is_channel=('Channel' in (d.get('name') or '')) or
                       ('通道' in (d.get('name') or '')),
            raw={'event': d.get('event')},
        ))
    db.commit()


def _rtcp_for_stream(rtcp_summary: dict, st, key) -> dict | None:
    """把 RTCP 汇总挂到对应的媒体流上

    RTCP 只按 SSRC 索引，而 SSRC 由设备自行生成，不同设备完全可能重复。
    同一 SSRC 出现多个发送方地址时，只有本流的源地址在其中才认领；
    认不出归属就不挂，避免把别的设备的接收报告算到这条流上。
    """
    if st.ssrc is None:
        return None
    item = rtcp_summary.get(st.ssrc)
    if not item:
        return None
    sources = item.get('source_ips') or []
    src_ip = key[1] if key else None
    if sources and src_ip and src_ip not in sources:
        return None
    return item


def _keyframe_offset(stream: MediaStream) -> float | None:
    """首个关键帧相对流起点的秒数（来自 PS/ES 分析，可能为 None）"""
    ps = (stream.extra or {}).get('ps') or {}
    video = ps.get('video') or {}
    value = video.get('first_keyframe_offset')
    return value if isinstance(value, (int, float)) else None


def _session_dict(s, sid) -> dict:
    return {
        'id': sid,
        'device_id': s.device_id,
        'channel_id': s.channel_id,
        'signal_status': s.signal_status,
        'final_code': s.final_code,
        'media_status': s.media_status,
        'link_mode': s.link_mode,
        'end_reason': s.end_reason,
        'start_time': s.start_time,
        'end_time': s.end_time,
        'negotiated_ip': s.negotiated_ip,
        'negotiated_port': s.negotiated_port,
        'negotiated_transport': s.negotiated_transport,
        'subject_ssrc': s.subject_ssrc,
        'sdp_ssrc': s.sdp_ssrc,
        'subject_packet': s.subject_packet,
        'sdp_ssrc_packet': s.sdp_ssrc_packet,
        'first_media_latency': s.first_media_latency,
        'first_keyframe_latency': s.first_keyframe_latency,
        'call_ids': s.call_ids,
    }


def _stream_dict(r: MediaStream) -> dict:
    return {
        'id': r.id,
        'session_id': r.session_id,
        'ssrc': r.ssrc,
        'transport': r.transport,
        'start_time': r.start_time,
        'end_time': r.end_time,
        'packet_count': r.packet_count,
        'seq_gap_count': r.seq_gap_count,
        'seq_gap_packets': r.seq_gap_packets,
        'seq_gap_events': (r.extra or {}).get('seq_gap_events'),
        'jitter_avg': r.jitter_avg,
        'jitter_max': r.jitter_max,
        'max_gap': r.max_gap,
        'interruption_count': r.interruption_count,
        'has_video': r.has_video,
        'loss_confidence': (r.extra or {}).get('loss_confidence'),
        'ts_anomalies': (r.extra or {}).get('ts_anomalies'),
        'rebuilt_ok': True if r.rebuilt_path else None,
        'rebuild_error': r.rebuild_error,
        'source_port': r.source_port, 'destination_port': r.destination_port,
        'source_ip': r.source_ip, 'destination_ip': r.destination_ip,
        'link_mode': (r.extra or {}).get('link_mode'),
        'rtcp': (r.extra or {}).get('rtcp'),
        'ps': (r.extra or {}).get('ps'),
        'ps_sampled': (r.extra or {}).get('ps_sampled'),
    }


def _message_dict(info) -> dict:
    """诊断规则只需要定位报文的最小字段集"""
    return {
        'packet_number': info.packet_number,
        'timestamp': info.timestamp,
        'call_id': info.call_id,
        'method': info.method,
        'is_request': info.is_request,
        'status_code': info.status_code,
        'cseq_number': info.cseq_number,
        'via_branch': info.via_branch,
        'cseq_method': info.cseq_method,
        'source_ip': info.source_ip, 'destination_ip': info.destination_ip,
        'source_port': info.source_port, 'destination_port': info.destination_port,
        'parse_errors': info.parse_errors,
        'sdp_address': info.sdp.connection_address if info.sdp else None,
        'sdp_errors': (info.sdp.errors if info.sdp else
                       ['SDP 缺少版本行'] if info.body and 'application/sdp' in info.content_type.lower() else []),
    }


def _link_packet_streams(db: Session, task_id: int, streams) -> None:
    """把媒体流线索回填到报文索引

    报文查看器要支持"按 SSRC / 会话过滤"，但建索引时还不知道 SSRC。
    这里用五元组 + 时间窗把 RTP 报文归到流上；TCP 承载时同一连接
    可能承载多段媒体，时间窗能避免整条连接被多次覆盖。
    """
    for r in streams:
        if not (r.source_ip and r.destination_ip
                and r.source_port is not None and r.destination_port is not None):
            continue
        values = {}
        if r.ssrc:
            values['ssrc'] = r.ssrc
        if r.session_id is not None:
            values['session_id'] = r.session_id
        if not values:
            continue

        stmt = (update(PacketIndex.__table__)
                .where(PacketIndex.task_id == task_id)
                .where(PacketIndex.source_ip == r.source_ip)
                .where(PacketIndex.source_port == r.source_port)
                .where(PacketIndex.destination_ip == r.destination_ip)
                .where(PacketIndex.destination_port == r.destination_port)
                .where(PacketIndex.timestamp >= r.start_time)
                .where(PacketIndex.timestamp <= r.end_time)
                .values(**values))
        db.execute(stmt)
    db.commit()


def _top_protocol(protocols: str) -> str:
    if not protocols:
        return 'unknown'
    parts = protocols.split(':')
    for key in ('sip', 'rtp', 'rtcp', 'http', 'tcp', 'udp'):
        if key in parts:
            return key.upper() if key in ('sip', 'rtp', 'rtcp', 'tcp', 'udp') else key
    return parts[-1]


def _packet_summary(p: dict, proto: str | None = None) -> str:
    src = '%s:%s' % (p.get('src_ip') or '-', p.get('src_port') or '-')
    dst = '%s:%s' % (p.get('dst_ip') or '-', p.get('dst_port') or '-')
    if proto is None:
        proto = _top_protocol(p.get('protocols') or '')
    return '%s -> %s  %s' % (src, dst, proto)


def _build_summary(task, session_rows, streams, diagnostics, stats,
                   limits) -> dict:
    sessions = [s for s, _sid in session_rows]
    total_sessions = len(sessions)
    signal_ok = sum(1 for s in sessions if s.signal_status == 'success')
    with_media = sum(1 for s in sessions if s.media_status == 'received')

    latencies = [s.first_media_latency for s in sessions
                 if s.first_media_latency is not None]
    keyframe_latencies = [s.first_keyframe_latency for s in sessions
                          if s.first_keyframe_latency is not None]
    jitters = [r.jitter_avg for r in streams if r.jitter_avg is not None]

    sev_count = {'critical': 0, 'warning': 0, 'info': 0, 'unknown': 0}
    for d in diagnostics:
        sev_count[d.severity or 'unknown'] = sev_count.get(d.severity or 'unknown', 0) + 1

    verdict = diag_engine.build_verdict(
        diagnostics, sessions, streams, stats, limits)

    summary = {
        'packet_count': stats.get('count', 0),
        'session_count': total_sessions,
        'signal_success': signal_ok,
        'signal_success_rate': (round(signal_ok / total_sessions * 100, 1)
                                if total_sessions else None),
        'sessions_with_media': with_media,
        'media_rate': (round(with_media / total_sessions * 100, 1)
                       if total_sessions else None),
        'total_streams': len(streams),
        'avg_first_media_latency': (round(sum(latencies) / len(latencies), 3)
                                    if latencies else None),
        'avg_first_keyframe_latency': (
            round(sum(keyframe_latencies) / len(keyframe_latencies), 3)
            if keyframe_latencies else None),
        'avg_jitter_ms': (round(sum(jitters) / len(jitters), 2)
                          if jitters else None),
        'diagnostics': sev_count,
        'verdict': verdict,
        'capture_warnings': len(limits),
        'analysis_scope': {
            'note': '本结果仅反映抓包点观察到的流量，'
                    '不代表端到端网络状况或客户端实际播放结果',
            'packet_count': stats.get('count', 0),
        },
    }
    summary['root_cause'] = root_cause.build_root_cause(
        diagnostics,
        [_session_dict(s, sid) for s, sid in session_rows],
        [{**_stream_dict(r), 'codec': r.codec} for r in streams],
        stats, limits)
    return summary
