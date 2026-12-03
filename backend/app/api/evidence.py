"""On-demand topology, RTCP receiver reports and media capture export."""
import ipaddress
import logging
import os
import tempfile
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from ..core.db import get_db
from ..models.entities import AnalysisTask, BusinessSession, Device, MediaStream, SipMessage
from ..parsers import capture
from ..services import topology as topology_service

log = logging.getLogger(__name__)

router = APIRouter()


def source(db, task_id):
    task = db.get(AnalysisTask, task_id)
    if not task or not task.files or not Path(task.files[0].stored_path).is_file():
        raise HTTPException(404, '原始抓包不可用')
    return task.files[0].stored_path


def tshark(args):
    if not capture.TSHARK:
        raise HTTPException(503, '需要 TShark')
    try:
        result = capture._run([capture.TSHARK, *args], 120, '抓包证据读取')
    except capture.CaptureError as e:
        raise HTTPException(503, str(e)) from e
    if result.returncode:
        # P1-8：业务错误用 400，422 只留给参数校验。
        raise HTTPException(400, 'TShark 未能读取抓包')
    return result.stdout


@router.get('/tasks/{task_id}/topology')
def topology(task_id: int, db: Session = Depends(get_db)):
    if not db.get(AnalysisTask, task_id):
        raise HTTPException(404, '任务不存在')
    edges = []
    for entity, protocol in [(SipMessage, 'SIP'), (MediaStream, 'RTP')]:
        src, dst = entity.source_ip, entity.destination_ip
        count = func.count() if protocol == 'SIP' else func.sum(entity.packet_count)
        rows = db.execute(select(src, dst, count).where(entity.task_id == task_id)
                          .group_by(src, dst).order_by(count.desc()))
        edges.extend(dict(source=a, target=b, label=protocol, count=n) for a, b, n in rows)
    devices = db.scalars(select(Device).where(Device.task_id == task_id))
    edges.extend(dict(source=d.parent_id, target=d.device_id, label='目录', count=None)
                 for d in devices if d.parent_id)
    return edges


@router.get('/tasks/{task_id}/nat-topology')
def nat_topology(task_id: int, db: Session = Depends(get_db)):
    """SDP 声明地址 vs RTP 实际流向的任务级拓扑摘要（只读）。

    R4（R3-P2-26）：之前全量拉三张表（SIP 消息含大正文、全部媒体流、
    全部会话 ORM）。summarize 只读少量字段，改瘦身查询，输出与之前
    完全一致：
    - 会话：只取 summarize 读到的 7 列；
    - 媒体流：每会话只取 packet_count 最大的一条（summarize 只用
      primary 流；并列时取 id 最小，与 Python max 取首个最大一致），
      无会话归属的流本来就匹配不到任何会话，直接排除；
    - SIP 消息：只取带 SDP 连接地址的消息（_first_sdp 只认这类，
      其余消息对输出没有任何影响），且只取用到的列。注意 packet 列
      保持与之前一致：SipMessage 的列名是 packet_id，summarize 读
      的 packet_number 在 ORM 上本就是 None，这里同样不取，别名也不加。
    """
    if not db.get(AnalysisTask, task_id):
        raise HTTPException(404, '任务不存在')
    sessions = db.execute(
        select(BusinessSession.id, BusinessSession.call_ids,
               BusinessSession.device_id, BusinessSession.channel_id,
               BusinessSession.session_type, BusinessSession.initiator_ip,
               BusinessSession.receiver_ip)
        .where(BusinessSession.task_id == task_id)
        .order_by(BusinessSession.start_time, BusinessSession.id)
    ).mappings().all()
    # mappings() 给的是 RowMapping，不是 dict；summarize 的 _value 只认
    # dict 或属性访问，转成真 dict 再传。
    sessions = [dict(row) for row in sessions]
    ranked = (
        select(
            MediaStream.id, MediaStream.session_id, MediaStream.source_ip,
            MediaStream.source_port, MediaStream.destination_ip,
            MediaStream.destination_port, MediaStream.ssrc,
            MediaStream.payload_type, MediaStream.transport,
            MediaStream.packet_count,
            func.row_number().over(
                partition_by=MediaStream.session_id,
                order_by=(MediaStream.packet_count.desc(),
                          MediaStream.id)).label('rn'))
        .where(MediaStream.task_id == task_id,
               MediaStream.session_id.is_not(None))
    ).subquery()
    streams = db.execute(
        select(ranked.c.id, ranked.c.session_id, ranked.c.source_ip,
               ranked.c.source_port, ranked.c.destination_ip,
               ranked.c.destination_port, ranked.c.ssrc,
               ranked.c.payload_type, ranked.c.transport,
               ranked.c.packet_count)
        .where(ranked.c.rn == 1)
    ).mappings().all()
    streams = [dict(row) for row in streams]
    messages = db.execute(
        select(SipMessage.id, SipMessage.session_id, SipMessage.call_id,
               SipMessage.timestamp, SipMessage.sdp, SipMessage.packet_id,
               SipMessage.source_ip)
        .where(
            SipMessage.task_id == task_id,
            func.json_extract(SipMessage.sdp, '$.connection_address')
            .is_not(None))
        .order_by(SipMessage.timestamp, SipMessage.id)
    ).mappings().all()
    messages = [dict(row) for row in messages]
    return topology_service.summarize(sessions, streams, messages)


@router.get('/tasks/{task_id}/rtcp')
def rtcp(task_id: int, db: Session = Depends(get_db)):
    """RTCP 接收报告（按需 tshark 扫描原始抓包）。

    可观测性（P2 产品走查 v1.4.6）：响应带 elapsed_ms（从收到请求到
    解析完成，含 tshark 扫描），并记一条日志；URL 与错误体不变。
    大抓包基准实测见走查文档：先以该耗时为准，再决定是否按分析版本
    缓存 RTCP 结果或拆独立本地 worker。
    """
    started = time.monotonic()
    fields = ['frame.number', 'rtcp.ssrc.identifier', 'rtcp.ssrc.fraction',
              'rtcp.ssrc.cum_nr', 'rtcp.ssrc.jitter', 'rtcp.roundtrip-delay']
    output = tshark(['-n', '-2', '-r', source(db, task_id), '-Y', 'rtcp.ssrc.fraction',
                     '-T', 'fields', *(x for f in fields for x in ('-e', f))])
    reports = []
    skipped = 0
    for line in output.splitlines():
        # P1-5：tshark 异常行（如字段缺失）逐行兜底，跳过并计数，
        # 不让个别脏数据把整个 RTCP 面板打成 500。
        try:
            frame, identifiers, fractions, losses, jitters, delay = line.split('\t')
        except ValueError:
            skipped += 1
            continue
        try:
            for identifier, fraction, lost, jitter in zip(identifiers.split(','),
                                                          fractions.split(','),
                                                          losses.split(','), jitters.split(',')):
                reports.append(dict(frame=int(frame), ssrc=identifier, loss=round(int(fraction)*100/256, 2),
                                    lost=lost, jitter=jitter, delay=delay or None))
        except (ValueError, ZeroDivisionError):
            skipped += 1
    elapsed_ms = round((time.monotonic() - started) * 1000, 1)
    log.info('RTCP 证据：任务 #%s 打开耗时 %.1f ms，报告 %d 条，跳过 %d 行',
             task_id, elapsed_ms, len(reports), skipped)
    return {'reports': reports, 'skipped': skipped, 'elapsed_ms': elapsed_ms}


@router.get('/streams/{stream_id}/capture')
def stream_capture(stream_id: int, db: Session = Depends(get_db)):
    stream = db.get(MediaStream, stream_id)
    if not stream or not all((stream.source_ip, stream.destination_ip, stream.destination_port, stream.source_port)):
        raise HTTPException(404, '缺少媒体端点')
    path = source(db, stream.task_id)
    proto = stream.transport.lower()
    if proto not in ('tcp', 'udp'):
        raise HTTPException(422, '不支持的传输协议')
    # R3-P2-07：脏 IP（如旧库迁移残留）直接 422，不让 ValueError
    # 穿出变成 500 纯文本；R3-P1-01 的通用 handler 是第二道兜底。
    try:
        src, dst = (ipaddress.ip_address(stream.source_ip),
                    ipaddress.ip_address(stream.destination_ip))
    except ValueError as exc:
        raise HTTPException(422, '媒体端点地址无效') from exc
    ip = 'ip' if src.version == 4 else 'ipv6'
    expr = (f'{ip}.src == {src} && {ip}.dst == {dst} && '
            f'{proto}.srcport == {stream.source_port} && {proto}.dstport == {stream.destination_port}')
    decode = []
    if proto == 'udp':
        if stream.ssrc is None:
            raise HTTPException(422, '缺少 SSRC')
        decode = ['-d', f'udp.port=={stream.destination_port},rtp']
        expr += f' && rtp.ssrc == {stream.ssrc}'
    fd, dest = tempfile.mkstemp(suffix='.pcapng')
    os.close(fd)
    try:
        tshark(['-n', '-r', path, *decode, '-Y', expr, '-w', dest])
        return FileResponse(dest, filename=f'{proto}-{stream_id}.pcapng',
                            background=BackgroundTask(os.unlink, dest))
    except BaseException:
        os.unlink(dest)
        raise
