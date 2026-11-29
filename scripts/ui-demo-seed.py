#!/usr/bin/env python3
"""Seed a deterministic, completed task for the UI regression screenshots.

This never touches the normal data directory: it requires --data-dir and
points DATA_DIR / DATABASE_URL at it before importing the backend, so the
real %LOCALAPPDATA% database is untouched.

Usage:
  python scripts/ui-demo-seed.py --data-dir build/ui-demo
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / 'backend'


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--packets', type=int, default=120)
    parser.add_argument('--sip', type=int, default=12)
    args = parser.parse_args()
    data_dir = Path(args.data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    os.environ['DATA_DIR'] = str(data_dir)
    os.environ['DATABASE_URL'] = 'sqlite:///' + (data_dir / 'ui-demo.db').as_posix()
    os.environ['KEEP_TASKS'] = '50'
    os.environ['KEEP_DAYS'] = '0'
    os.environ['DISK_BUDGET_MB'] = '100000'
    os.environ['ALLOWED_HOSTS'] = '127.0.0.1,localhost'
    os.environ.pop('DEEPSEEK_API_KEY', None)
    sys.path.insert(0, str(BACKEND))

    from app.core.db import SessionLocal, init_db
    from app.models.entities import (
        AnalysisTask,
        BusinessSession,
        CaptureFile,
        DiagnosticEvent,
        DiagnosticSeverity,
        EvidenceLevel,
        MediaMetric,
        MediaStatus,
        MediaStream,
        PacketIndex,
        SessionEndReason,
        SignalStatus,
        SipDialog,
        SipMessage,
        TaskStatus,
    )
    from sqlalchemy import delete

    init_db()
    db = SessionLocal()
    try:
        for model in (MediaMetric, MediaStream, SipMessage, SipDialog,
                      DiagnosticEvent, BusinessSession, PacketIndex, CaptureFile,
                      AnalysisTask):
            db.execute(delete(model))
        db.commit()

        started = datetime(2026, 11, 29, 14, 2, 0)
        task = AnalysisTask(
            name='园区东门-点播黑屏复现.pcapng',
            status=TaskStatus.COMPLETED,
            progress=100,
            stage='已完成',
            created_at=started,
            started_at=started,
            completed_at=datetime(2026, 11, 29, 14, 2, 7),
            configuration={},
            summary={
                'packet_count': 4826,
                'session_count': 3,
                'signal_success': 2,
                'signal_success_rate': 66.7,
                'sessions_with_media': 2,
                'total_streams': 3,
                'avg_first_media_latency': 0.183,
                'avg_jitter_ms': 4.2,
                'capture_warnings': 1,
                'diagnostics': {'critical': 1, 'warning': 3, 'info': 2, 'unknown': 0},
                'verdict': {
                    'status': 'attention',
                    'confidence': 'suspected',
                    'headline': '信令已建立，但抓包点未捕获与 SDP 匹配的媒体流',
                    'lead_rule_ids': ['SDP-002', 'MED-001'],
                    'actions': [
                        '核对 SDP 声明的媒体地址与抓包点所在网段是否一致',
                        '确认抓包过滤条件没有排除设备出口的 RTP 端口',
                        '在同一时间窗补抓设备侧流量后重新分析'
                    ],
                    'stages': [
                        {'key': 'signal', 'label': '信令会话', 'status': 'healthy',
                         'summary': 'INVITE → 200 OK → ACK 完整，2 / 3 个会话信令成功',
                         'evidence_hint': '2 个会话完整建立，1 个会话缺少 ACK。',
                         'rule_ids': ['SIP-001']},
                        {'key': 'negotiation', 'label': '媒体协商', 'status': 'attention',
                         'summary': 'SDP 声明 192.168.20.44:9000，与平台侧记录不一致',
                         'evidence_hint': 'SDP c= 行与 m= 端口同时出现偏移。',
                         'rule_ids': ['SDP-002']},
                        {'key': 'media', 'label': '媒体传输', 'status': 'warning',
                         'summary': '捕获 2 路 RTP，另 1 个会话未观察到匹配媒体',
                         'evidence_hint': '抓包点位于核心交换镜像口，未覆盖设备直连段。',
                         'rule_ids': ['MED-001', 'MED-004']},
                        {'key': 'codec', 'label': '编码解析', 'status': 'healthy',
                         'summary': 'H.264 High Profile · 1920×1080 · 25 fps',
                         'evidence_hint': '关键帧与 SPS/PPS 均可解析。',
                         'rule_ids': ['MED-010']},
                        {'key': 'capture', 'label': '抓包覆盖', 'status': 'warning',
                         'summary': '抓包时长 42.6 s，含 1 条截断提示',
                         'evidence_hint': '首个关键帧晚于抓包起点。',
                         'rule_ids': ['CAP-001']}
                    ]
                },
                'root_cause': {
                    'failure_stage': 'negotiation',
                    'label': 'SDP 与实际媒体地址不一致',
                    'confidence': 'suspected',
                    'chain': [
                        'INVITE 携带 SDP，声明媒体地址 192.168.20.44:9000',
                        '200 OK 返回同一地址，但平台侧记录为 10.12.0.18:9000',
                        '抓包点在该地址未观察到 RTP 包',
                        '同时间窗另一路流正常，排除整体网络中断'
                    ],
                    'next_check': '在设备直连段镜像抓包，核对 SSRC 与端口'
                }
            },
        )
        db.add(task)
        db.flush()

        file = CaptureFile(
            task_id=task.id,
            filename='园区东门-点播黑屏复现.pcapng',
            stored_path=str(data_dir / 'uploads' / 'demo.pcapng'),
            file_size=38_204_112,
            file_format='pcapng',
            packet_count=4826,
            capture_start=started,
            capture_end=datetime(2026, 11, 29, 14, 2, 42),
            duration=42.6,
            link_type='Ethernet',
            ip_count=6,
            tcp_count=11,
            udp_count=4815,
            warnings=['帧 #1220 之后的抓包长度被截断为 96 字节'],
        )
        db.add(file)
        db.flush()

        sessions = [
            BusinessSession(
                task_id=task.id, device_id='34020000001310000001',
                channel_id='34020000001320000001', session_type='live',
                initiator_ip='10.12.0.18', receiver_ip='192.168.20.44',
                start_time=0.42, end_time=41.9,
                signal_status=SignalStatus.SUCCESS, media_status=MediaStatus.RECEIVED,
                end_reason=SessionEndReason.NORMAL,
                invite_latency=0.06, sdp_negotiation_latency=0.11,
                first_media_latency=0.18, total_duration=41.48,
                negotiated_ip='192.168.20.44', negotiated_port=9000,
                negotiated_transport='UDP', sdp_ssrc='0A1B2C3D',
                media_stream_count=2, diagnostic_count=2, warning_count=1,
                call_ids=['a84f2c31-7dc9-4f6e-9f3a-1b7c2e4d5a01'],
            ),
            BusinessSession(
                task_id=task.id, device_id='34020000001310000002',
                channel_id='34020000001320000002', session_type='live',
                initiator_ip='10.12.0.18', receiver_ip='192.168.20.45',
                start_time=8.4, end_time=36.2,
                signal_status=SignalStatus.SUCCESS, media_status=MediaStatus.NO_MEDIA,
                end_reason=SessionEndReason.NORMAL,
                invite_latency=0.08, sdp_negotiation_latency=None,
                first_media_latency=None, total_duration=27.8,
                negotiated_ip='192.168.20.45', negotiated_port=9002,
                negotiated_transport='TCP', sdp_ssrc='0A1B2C3E',
                media_stream_count=0, diagnostic_count=2, warning_count=2,
                call_ids=['b91e3d42-8ed0-4a7f-a04b-2c8d3f5e6b02'],
            ),
            BusinessSession(
                task_id=task.id, device_id='34020000001310000003',
                channel_id='34020000001320000003', session_type='playback',
                initiator_ip='10.12.0.18', receiver_ip='192.168.20.46',
                start_time=20.1, end_time=21.7,
                signal_status=SignalStatus.FAILED, media_status=MediaStatus.NO_MEDIA,
                end_reason=SessionEndReason.ABNORMAL,
                invite_latency=0.07, sdp_negotiation_latency=0.09,
                first_media_latency=None, total_duration=1.6,
                negotiated_ip='192.168.20.46', negotiated_port=9004,
                negotiated_transport='UDP', sdp_ssrc='0A1B2C3F',
                media_stream_count=0, diagnostic_count=1, critical_count=1,
                call_ids=['c02f4e53-9fe1-4b80-b15c-3d9e4a6f7c03'],
            ),
        ]
        db.add_all(sessions)
        db.flush()
        s1, s2, s3 = sessions

        dialogs = [
            SipDialog(task_id=task.id, call_id=s1.call_ids[0], from_tag='pl-8812',
                      to_tag='dev-4410', method='INVITE', start_time=0.42,
                      end_time=41.9, final_code=200, invite_time=0.42,
                      answer_time=0.53, bye_time=41.9, request_count=4,
                      response_count=5, session_id=s1.id),
            SipDialog(task_id=task.id, call_id=s2.call_ids[0], from_tag='pl-8820',
                      to_tag='dev-4411', method='INVITE', start_time=8.4,
                      end_time=36.2, final_code=200, invite_time=8.4,
                      answer_time=8.51, bye_time=36.2, request_count=3,
                      response_count=4, session_id=s2.id),
            SipDialog(task_id=task.id, call_id=s3.call_ids[0], from_tag='pl-8831',
                      to_tag='dev-4412', method='INVITE', start_time=20.1,
                      end_time=21.7, final_code=486, invite_time=20.1,
                      request_count=1, response_count=2, session_id=s3.id),
        ]
        db.add_all(dialogs)
        db.flush()

        def sip(ts, *, request, method=None, code=None, session=None, pkt=None,
                src='10.12.0.18', dst='192.168.20.44', cseq=None, gb=None,
                sdp=None, body=None, dialog=None):
            return SipMessage(
                task_id=task.id, packet_id=pkt, timestamp=ts, is_request=request,
                method=method, status_code=code, call_id=session.call_ids[0],
                from_tag='pl-88xx', to_tag='dev-44xx', cseq_number=cseq,
                cseq_method='INVITE' if cseq else None,
                source_ip=src, source_port=5060, destination_ip=dst,
                destination_port=5060, gb_command=gb, sdp=sdp,
                body=body, dialog_id=dialog.id if dialog else None,
                session_id=session.id if session else None,
                headers={'User-Agent': 'GB28181-Analyzer demo'},
            )

        invite_sdp = {
            'connection_address': '192.168.20.44', 'setup': 'active',
            'y_ssrc': '0A1B2C3D', 'is_tcp': False, 'stream_mode': 'sendrecv',
            'media': [{'type': 'video', 'port': 9000, 'protocol': 'RTP/AVP'}],
        }
        messages = [
            sip(0.42, request=True, method='INVITE', session=s1, pkt=1, cseq=1,
                gb='Invite', sdp=invite_sdp, dialog=dialogs[0]),
            sip(0.45, request=False, code=100, session=s1, pkt=2, cseq=1, dialog=dialogs[0]),
            sip(0.48, request=False, code=180, session=s1, pkt=3, cseq=1, dialog=dialogs[0]),
            sip(0.53, request=False, code=200, session=s1, pkt=4, cseq=1,
                src='192.168.20.44', dst='10.12.0.18', sdp=invite_sdp, dialog=dialogs[0]),
            sip(0.55, request=True, method='ACK', session=s1, pkt=5, cseq=1, dialog=dialogs[0]),
            sip(8.40, request=True, method='INVITE', session=s2, pkt=31, cseq=1,
                dst='192.168.20.45', gb='Invite', sdp={**invite_sdp, 'connection_address': '192.168.20.45', 'is_tcp': True, 'y_ssrc': '0A1B2C3E'}, dialog=dialogs[1]),
            sip(8.51, request=False, code=200, session=s2, pkt=34, cseq=1,
                src='192.168.20.45', dst='10.12.0.18', dialog=dialogs[1]),
            sip(8.53, request=True, method='ACK', session=s2, pkt=35, cseq=1, dst='192.168.20.45', dialog=dialogs[1]),
            sip(20.10, request=True, method='INVITE', session=s3, pkt=71, cseq=1,
                dst='192.168.20.46', gb='Invite', dialog=dialogs[2]),
            sip(20.30, request=False, code=486, session=s3, pkt=73, cseq=1,
                src='192.168.20.46', dst='10.12.0.18', dialog=dialogs[2]),
            sip(41.90, request=True, method='BYE', session=s1, pkt=118, cseq=2, dialog=dialogs[0]),
            sip(41.93, request=False, code=200, session=s1, pkt=119, cseq=2,
                src='192.168.20.44', dst='10.12.0.18', dialog=dialogs[0]),
        ]
        db.add_all(messages)

        streams = [
            MediaStream(
                task_id=task.id, session_id=s1.id, ssrc=0x0A1B2C3D, payload_type=96,
                transport='UDP', source_ip='192.168.20.44', source_port=9000,
                destination_ip='10.12.0.18', destination_port=31000,
                start_time=0.60, end_time=41.88, packet_count=2410,
                byte_count=3_284_112, payload_bytes=3_104_512, duration=41.28,
                avg_bitrate=1860.0, peak_bitrate=2140.0, seq_start=1000, seq_end=3409,
                seq_gap_count=1, seq_gap_packets=2, jitter_avg=3.8, jitter_max=9.2,
                clock_rate=90000, codec='H.264', width=1920, height=1080, fps=25.0,
                frame_count=1032, keyframe_count=7, has_video=True,
                extra={'ps_sampled': False, 'ps': {'video': {'profile': 'High', 'keyframe_intervals': [8200, 9100, 8800]}}},
            ),
            MediaStream(
                task_id=task.id, session_id=s1.id, ssrc=0x0A1B2C3D, payload_type=97,
                transport='UDP', source_ip='192.168.20.44', source_port=9002,
                destination_ip='10.12.0.18', destination_port=31002,
                start_time=0.62, end_time=41.88, packet_count=804,
                byte_count=148_224, payload_bytes=140_000, duration=41.26,
                avg_bitrate=58.0, peak_bitrate=70.0, seq_start=1, seq_end=804,
                jitter_avg=5.1, jitter_max=11.4, clock_rate=8000,
                codec='G.711A', has_audio=True, extra={},
            ),
            MediaStream(
                task_id=task.id, session_id=s1.id, ssrc=0x0A1B2C3D, payload_type=96,
                transport='UDP', source_ip='192.168.20.44', source_port=9000,
                destination_ip='10.12.0.18', destination_port=31000,
                start_time=2.4, end_time=2.9, packet_count=48,
                byte_count=64_000, payload_bytes=60_000, duration=0.5,
                avg_bitrate=980.0, jitter_avg=14.2, jitter_max=22.0,
                clock_rate=90000, codec='H.264', width=1280, height=720, fps=25.0,
                frame_count=12, keyframe_count=1, has_video=True, extra={},
            ),
        ]
        db.add_all(streams)
        db.flush()
        # 合成帧索引：让媒体页的曲线 ↔ 视频联动有可验证的数据。
        for stream in streams:
            extra = dict(stream.extra or {})
            if not stream.has_video:
                continue
            frames = []
            for i in range(120):
                frames.append({
                    'frame': i,
                    'capture_ts': round(stream.start_time + i * 0.32, 3),
                    'first_pkt_ts': round(stream.start_time + i * 0.32, 3),
                    'last_pkt_ts': round(stream.start_time + i * 0.32 + 0.02, 3),
                    'rtp_seq': (stream.seq_start or 0) + i * 2,
                    'rtp_ts': i * 2880,
                    'video_ts': round(i * 0.04, 3),
                    'packets': 2,
                    'bytes': (stream.byte_count or 0) // 120,
                    'marker': True,
                    'keyframe': i % 30 == 0,
                    'payload_type': stream.payload_type,
                })
            extra['frame_index'] = {
                'source': 'rtp', 'clock_rate': 90000,
                'stream_start': round(stream.start_time, 6),
                'frames': frames, 'truncated': False, 'total_frames': len(frames),
            }
            stream.extra = extra

        metrics = []
        for stream in streams:
            for i in range(24):
                metrics.append(MediaMetric(
                    stream_id=stream.id, timestamp=i * 1.7,
                    bitrate=(stream.avg_bitrate or 100) + (i % 5 - 2) * 18,
                    packet_count=stream.packet_count // 24,
                    sequence_gap_count=1 if i == 17 and stream.seq_gap_count else 0,
                    jitter=(stream.jitter_avg or 3) + (i % 4) * 0.4,
                    interarrival_gap=0.04,
                ))
        db.add_all(metrics)

        for n in range(1, 121):
            proto = 'SIP' if n in {1, 2, 3, 4, 5, 31, 34, 35, 71, 73, 118, 119} else 'RTP'
            db.add(PacketIndex(
                task_id=task.id, file_id=file.id, packet_number=n,
                timestamp=n * 0.35, source_ip='10.12.0.18' if proto == 'SIP' else '192.168.20.44',
                destination_ip='192.168.20.44' if proto == 'SIP' else '10.12.0.18',
                source_port=5060 if proto == 'SIP' else 9000,
                destination_port=5060 if proto == 'SIP' else 31000,
                transport='UDP', protocol=proto, length=420 if proto == 'SIP' else 1316,
                call_id=s1.call_ids[0] if proto == 'SIP' else None,
                ssrc=None if proto == 'SIP' else 0x0A1B2C3D,
                session_id=s1.id, file_offset=n * 1024, raw_length=420,
                summary='INVITE sip:34020000001320000001@192.168.20.44 SIP/2.0'
                if n == 1 else f'RTP PT=96 seq={1000 + n}',
            ))

        diagnostics = [
            DiagnosticEvent(
                task_id=task.id, session_id=s1.id, stream_id=streams[0].id,
                rule_id='SDP-002', severity=DiagnosticSeverity.WARNING,
                evidence_level=EvidenceLevel.SUSPECTED, timestamp=0.53,
                title='SDP 媒体地址与平台记录不一致',
                description='INVITE/200 OK 声明的媒体地址为 192.168.20.44:9000，平台侧登记为 10.12.0.18:9000。',
                evidence={'sdp_connection': '192.168.20.44', 'sdp_port': 9000,
                          'platform_record': '10.12.0.18:9000'},
                possible_causes=['设备位于 NAT 后方，SDP 未做 ALG 改写', '平台与设备不在同一媒体网段'],
                recommendations=['核对设备 NAT 映射与 SIP ALG 配置', '在设备直连段镜像抓包复核'],
                related_packet_ids=[1, 4], device_id='34020000001310000001'),
            DiagnosticEvent(
                task_id=task.id, session_id=s2.id,
                rule_id='MED-001', severity=DiagnosticSeverity.WARNING,
                evidence_level=EvidenceLevel.CONFIRMED, timestamp=9.0,
                title='信令成功但未捕获匹配 RTP',
                description='会话 #2 已完成 200 OK/ACK，但抓包窗口内没有来自 192.168.20.45:9002 的 RTP。',
                evidence={'session_id': s2.id, 'expected': '192.168.20.45:9002'},
                possible_causes=['抓包点未覆盖该网段', '设备未实际推流'],
                recommendations=['检查镜像口覆盖范围', '在设备出口重复抓包'],
                related_packet_ids=[34, 35], device_id='34020000001310000002'),
            DiagnosticEvent(
                task_id=task.id, session_id=s3.id,
                rule_id='SIP-004', severity=DiagnosticSeverity.CRITICAL,
                evidence_level=EvidenceLevel.CONFIRMED, timestamp=20.3,
                title='INVITE 收到 486 Busy Here',
                description='回放会话在 1.6 秒内收到 486，未建立媒体。',
                evidence={'status_code': 486, 'call_id': s3.call_ids[0]},
                possible_causes=['设备通道已被其他平台占用'],
                recommendations=['确认设备并发路数上限', '释放占用会话后重试'],
                related_packet_ids=[71, 73], device_id='34020000001310000003'),
            DiagnosticEvent(
                task_id=task.id, session_id=s1.id, stream_id=streams[0].id,
                rule_id='MED-004', severity=DiagnosticSeverity.WARNING,
                evidence_level=EvidenceLevel.CONFIRMED, timestamp=17.4,
                title='RTP 序号出现 2 个包缺口',
                description='序号 1288→1290 之间缺 2 个包；UDP 承载，可能是网络丢包。',
                evidence={'expected': 1288, 'received': 1290, 'gap_packets': 2},
                possible_causes=['链路瞬时拥塞'], recommendations=['检查交换机端口错包计数'],
                related_packet_ids=[62], device_id='34020000001310000001'),
            DiagnosticEvent(
                task_id=task.id, session_id=s1.id, stream_id=streams[0].id,
                rule_id='MED-010', severity=DiagnosticSeverity.INFO,
                evidence_level=EvidenceLevel.CONFIRMED, timestamp=0.9,
                title='关键帧间隔 3.2 秒',
                description='检测到 7 个关键帧，平均 GOP 3.2 秒，符合 25 fps 配置。',
                evidence={'keyframes': 7, 'avg_gop_s': 3.2},
                recommendations=[], related_packet_ids=[], device_id='34020000001310000001'),
            DiagnosticEvent(
                task_id=task.id, rule_id='CAP-001', severity=DiagnosticSeverity.INFO,
                evidence_level=EvidenceLevel.SUSPECTED, timestamp=42.0,
                title='抓包长度被截断',
                description='后续报文 snaplen 为 96 字节，协议树可能不完整。',
                evidence={'snaplen': 96}, recommendations=['使用 -s 0 重新抓包'],
                related_packet_ids=[], device_id=''),
        ]
        db.add_all(diagnostics)
        db.commit()

        # 可选的大规模基准数据：报文索引与 SIP 消息。默认保持演示的小样本。
        extra_packets = max(0, args.packets - 120)
        if extra_packets:
            db.bulk_insert_mappings(PacketIndex, [{
                'task_id': task.id, 'file_id': file.id, 'packet_number': 200 + i,
                'timestamp': 42.6 + i * 0.02,
                'source_ip': '192.168.20.44' if i % 3 else '10.12.0.18',
                'destination_ip': '10.12.0.18' if i % 3 else '192.168.20.44',
                'source_port': 9000, 'destination_port': 31000,
                'transport': 'UDP', 'protocol': 'RTP', 'length': 1316,
                'call_id': None, 'ssrc': 0x0A1B2C3D, 'session_id': s1.id,
                'file_offset': (200 + i) * 1024, 'raw_length': 420,
                'summary': f'RTP PT=96 seq={1000 + i}',
            } for i in range(extra_packets)])
        extra_sip = max(0, args.sip - 12)
        if extra_sip:
            db.bulk_insert_mappings(SipMessage, [{
                'task_id': task.id, 'packet_id': 200 + i,
                'timestamp': 1.0 + i * 0.01,
                'is_request': i % 2 == 0,
                'method': 'INVITE' if i % 2 == 0 else None,
                'status_code': None if i % 2 == 0 else 180,
                'call_id': s1.call_ids[0], 'cseq_number': 1 + i // 100,
                'cseq_method': 'INVITE',
                'source_ip': '10.12.0.18' if i % 2 == 0 else '192.168.20.44',
                'destination_ip': '192.168.20.44' if i % 2 == 0 else '10.12.0.18',
                'source_port': 5060, 'destination_port': 5060,
                'session_id': s1.id,
            } for i in range(extra_sip)])
        db.commit()

        # 第二个任务：Call-ID 被 SBC 改写、SSRC/PT 相同的“平台侧”抓包，
        # 用于验证候选配对与人工确认流程。
        task_b = AnalysisTask(
            name='平台侧-同一点播.pcapng', status=TaskStatus.COMPLETED,
            progress=100, stage='已完成', created_at=started,
            started_at=started, completed_at=datetime(2026, 11, 29, 14, 2, 8),
            configuration={},
            summary={
                'packet_count': 1800, 'session_count': 1,
                'signal_success': 1, 'signal_success_rate': 100.0,
                'sessions_with_media': 1, 'total_streams': 1,
                'avg_first_media_latency': 0.21, 'avg_jitter_ms': 4.6,
                'diagnostics': {'critical': 0, 'warning': 1, 'info': 0, 'unknown': 0},
            })
        db.add(task_b)
        db.flush()
        file_b = CaptureFile(
            task_id=task_b.id, filename='平台侧-同一点播.pcapng',
            stored_path=str(data_dir / 'uploads' / 'demo-b.pcapng'),
            file_size=12_900_000, file_format='pcapng', packet_count=1800,
            capture_start=started, capture_end=datetime(2026, 11, 29, 14, 3, 0),
            duration=52.0, link_type='Ethernet', ip_count=4,
            tcp_count=0, udp_count=1800, warnings=[])
        db.add(file_b)
        db.flush()
        session_b = BusinessSession(
            task_id=task_b.id, device_id='34020000001310000002',
            channel_id='34020000001320000002', session_type='live',
            initiator_ip='10.12.0.18', receiver_ip='192.168.20.45',
            start_time=1.0, end_time=11.0,
            signal_status=SignalStatus.SUCCESS, media_status=MediaStatus.RECEIVED,
            end_reason=SessionEndReason.NORMAL, invite_latency=0.07,
            sdp_negotiation_latency=0.12, first_media_latency=0.21,
            total_duration=10.0, negotiated_ip='192.168.20.45',
            negotiated_port=9002, negotiated_transport='UDP',
            subject_ssrc='0A1B2C3D', sdp_ssrc='0A1B2C3D',
            media_stream_count=1, diagnostic_count=1, warning_count=1,
            call_ids=['sbc-rewritten-call-0002'])
        db.add(session_b)
        db.flush()
        db.add(MediaStream(
            task_id=task_b.id, session_id=session_b.id, ssrc=0x0A1B2C3D,
            payload_type=96, transport='UDP', source_ip='10.12.0.18',
            source_port=32000, destination_ip='192.168.20.45',
            destination_port=9002, start_time=1.0, end_time=11.0,
            packet_count=900, byte_count=1_100_000, payload_bytes=1_000_000,
            duration=10.0, avg_bitrate=880.0, jitter_avg=4.6,
            clock_rate=90000, codec='H.264', width=1920, height=1080,
            fps=25.0, frame_count=250, keyframe_count=2, has_video=True,
            extra={}))
        db.add(SipMessage(
            task_id=task_b.id, session_id=session_b.id, packet_id=1,
            timestamp=1.0, is_request=True, method='INVITE',
            call_id=session_b.call_ids[0], source_ip='10.12.0.18',
            destination_ip='192.168.20.45',
            sdp={'connection_address': '192.168.20.45',
                 'media': [{'type': 'video', 'port': 9002,
                            'protocol': 'RTP/AVP'}]}))
        db.commit()
        print(json.dumps({'task_id': task.id, 'task_b_id': task_b.id,
                          'data_dir': str(data_dir)}))
    finally:
        db.close()


if __name__ == '__main__':
    main()