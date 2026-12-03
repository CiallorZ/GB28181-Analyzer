"""第四轮后端复查 R3-P2-23：task_report 全量加载记耗时/行数/RSS 日志。

分批取数或流式重建仍延后；先把每次导出的耗时、行数与峰值 RSS 增量
记下来作基线，再决定是否值得做。
"""
import logging

from app.models.entities import (
    BusinessSession, DiagnosticEvent, DiagnosticSeverity, MediaStream,
    TaskStatus,
)


def _seed(db, task):
    task.status = TaskStatus.COMPLETED
    task.summary = {
        'packet_count': 126, 'session_count': 1, 'signal_success': 1,
        'signal_success_rate': 100.0, 'sessions_with_media': 1,
        'total_streams': 1, 'avg_first_media_latency': 0.24,
        'avg_jitter_ms': None,
        'diagnostics': {'critical': 0, 'warning': 1, 'info': 0},
    }
    s = BusinessSession(
        task_id=task.id, device_id='34020000001310000001',
        channel_id='34020000001320000001', session_type='live',
        start_time=0.0, end_time=5.0, signal_status='success',
        media_status='received', end_reason='NORMAL', diagnostic_count=1)
    db.add(s)
    db.flush()
    db.add(MediaStream(
        task_id=task.id, session_id=s.id, ssrc=0x1234, transport='UDP',
        start_time=0.24, end_time=4.9, packet_count=120, byte_count=96000,
        avg_bitrate=61.0, codec='H.264', width=1280, height=720))
    db.add(DiagnosticEvent(
        task_id=task.id, session_id=s.id, rule_id='SDP-003',
        severity=DiagnosticSeverity.WARNING, evidence_level='confirmed',
        title='SSRC 不一致', description='Subject 与 SDP 中的 SSRC 不同。',
        evidence={'subject': '00001234', 'sdp': '00005678'}))
    db.commit()


def test_report_export_logs_elapsed_counts_and_rss(client, db, make_task,
                                                   caplog):
    task = make_task()
    _seed(db, task)
    with caplog.at_level(logging.INFO, logger='gb28181.tasks'):
        r = client.get('/api/v1/tasks/%d/report?format=json' % task.id)
    assert r.status_code == 200
    lines = [rec.message for rec in caplog.records
             if rec.message.startswith('报告导出：')]
    assert len(lines) == 1, [rec.message for rec in caplog.records]
    line = lines[0]
    assert 'format=json' in line
    assert '会话 1 条/流 1 条/诊断 1 条' in line
    assert '耗时' in line and '秒' in line
    assert '峰值 RSS 增量' in line and 'MiB' in line


def test_report_export_logs_html_message_count(client, db, make_task, caplog):
    """html 格式额外记 SIP 消息条数。"""
    task = make_task()
    _seed(db, task)
    with caplog.at_level(logging.INFO, logger='gb28181.tasks'):
        r = client.get('/api/v1/tasks/%d/report?format=html' % task.id)
    assert r.status_code == 200
    lines = [rec.message for rec in caplog.records
             if rec.message.startswith('报告导出：')]
    assert len(lines) == 1
    assert 'format=html' in lines[0]
    assert 'SIP 消息 0 条' in lines[0]
