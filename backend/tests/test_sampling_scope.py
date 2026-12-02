# -*- coding: utf-8 -*-
"""B-04：B2 采样边界写进结论与报告。

超 60 秒流：summary.analysis_scope.sampling.truncated 为真，
media_limits 含 udp_payload_budget，md / 会话 md / json / 离线 HTML
都有具体取样说明；短流：不出现取样声明。
"""
from __future__ import annotations

from types import SimpleNamespace

from app.models.entities import BusinessSession
from app.parsers import capture
from app.services import analyzer, report


def _rtp(seq, ts=0, ssrc=0x1234, payload=b'x' * 20):
    return (bytes([0x80, 96]) + seq.to_bytes(2, 'big')
            + ts.to_bytes(4, 'big') + ssrc.to_bytes(4, 'big') + payload)


def _row(frame, ts, payload):
    return [str(frame), str(ts), '10.0.0.1', '50000', '10.0.0.2', '50000',
            payload.hex()]


def test_udp_budget_flag_reports_hit_stream_and_packets(monkeypatch):
    rows = [_row(1, 0.0, _rtp(1)), _row(2, 0.1, _rtp(2)),
            _row(3, 70.0, _rtp(3))]
    monkeypatch.setattr(capture, 'TSHARK', '/bin/true')
    monkeypatch.setattr(capture, 'iter_fields', lambda *a, **k: iter(rows))

    rtp, _rtcp, budget = capture.extract_udp_rtp_and_rtcp('ignored.pcap')

    assert [p['payload_truncated'] for p in rtp] == [False, False, True]
    assert budget['hit'] is True
    assert budget['truncated_streams'] == 1
    assert budget['truncated_packets'] == 1
    assert budget['truncated_stream_keys'] == [
        (0x1234, '10.0.0.1', 50000, '10.0.0.2', 50000)]


def test_udp_budget_flag_stays_quiet_for_short_stream(monkeypatch):
    rows = [_row(1, 0.0, _rtp(1)), _row(2, 0.1, _rtp(2))]
    monkeypatch.setattr(capture, 'TSHARK', '/bin/true')
    monkeypatch.setattr(capture, 'iter_fields', lambda *a, **k: iter(rows))

    _rtp_rows, _rtcp, budget = capture.extract_udp_rtp_and_rtcp('ignored.pcap')

    assert budget['hit'] is False
    assert budget['truncated_streams'] == 0
    assert budget['truncated_packets'] == 0


def _udp_packet(frame, ts, seq, truncated=False):
    payload = _rtp(seq)
    return {
        'frame': frame, 'ts': ts, 'epoch': None,
        'src_ip': '10.0.0.1', 'src_port': 50000,
        'dst_ip': '10.0.0.2', 'dst_port': 50000,
        'payload': payload[:12] if truncated else payload,
        'payload_size': len(payload),
        'payload_truncated': truncated,
    }


def _analyze_with_udp(db, make_task, monkeypatch, packets, budget):
    task = make_task()
    monkeypatch.setattr(
        capture, 'extract_udp_rtp_and_rtcp',
        lambda _path: (packets, [], budget))
    monkeypatch.setattr(capture, 'dump_tcp_segments', lambda _path: {})
    streams, limits, sampling = analyzer._analyze_rtp(db, task, 'ignored.pcap')
    return streams, limits, sampling


def test_analyze_rtp_reports_udp_budget_as_media_limit(
        db, make_task, monkeypatch):
    packets = [_udp_packet(1, 0.0, 1), _udp_packet(2, 0.1, 2),
               _udp_packet(3, 70.0, 3, truncated=True)]
    budget = {'hit': True, 'truncated_streams': 1, 'truncated_packets': 1,
              'truncated_stream_keys': [
                  (0x1234, '10.0.0.1', 50000, '10.0.0.2', 50000)]}
    streams, limits, sampling = _analyze_with_udp(
        db, make_task, monkeypatch, packets, budget)

    assert len(streams) == 1
    assert streams[0].packet_count == 3
    assert [lim['code'] for lim in limits] == ['udp_payload_budget']
    assert sampling['truncated'] is True
    assert sampling['truncated_streams'] == 1
    assert sampling['ps_window_seconds'] == 60


def test_analyze_rtp_short_stream_has_no_sampling_limit(
        db, make_task, monkeypatch):
    packets = [_udp_packet(1, 0.0, 1), _udp_packet(2, 0.1, 2)]
    budget = {'hit': False, 'truncated_streams': 0, 'truncated_packets': 0,
              'truncated_stream_keys': []}
    streams, limits, sampling = _analyze_with_udp(
        db, make_task, monkeypatch, packets, budget)

    assert len(streams) == 1
    assert limits == []
    assert sampling['truncated'] is False
    assert sampling['truncated_streams'] == 0


def _summary_row():
    row = SimpleNamespace(
        signal_status='success', media_status='received', final_code=200,
        first_media_latency=None, first_keyframe_latency=None,
        device_id='dev', channel_id=None, negotiated_ip='10.0.0.1',
        negotiated_port=9000, link_mode=None, end_reason=None,
        start_time=None, end_time=None, negotiated_transport='UDP',
        subject_ssrc=None, sdp_ssrc=None, subject_packet=None,
        sdp_ssrc_packet=None, call_ids=[])
    return row


def test_build_summary_carries_structured_sampling():
    sampling = {'rtp_payload': '每流前 60 秒 / 全局 256 MiB',
                'ps_window_seconds': 60, 'truncated': True,
                'truncated_streams': 2}
    summary = analyzer._build_summary(
        None, [(_summary_row(), 1)], [], [], {'count': 0}, [], sampling)
    assert summary['analysis_scope']['sampling'] == sampling

    summary = analyzer._build_summary(
        None, [(_summary_row(), 1)], [], [], {'count': 0}, [])
    assert summary['analysis_scope']['sampling']['truncated'] is False


def _fake_task(summary):
    return SimpleNamespace(id=7, name='采样任务', status='completed',
                           completed_at=None, summary=summary)


def _sampled_summary():
    return {'packet_count': 10, 'session_count': 1,
            'analysis_scope': {
                'note': 'x', 'packet_count': 10,
                'sampling': {'rtp_payload': '每流前 60 秒 / 全局 256 MiB',
                             'ps_window_seconds': 60, 'truncated': True,
                             'truncated_streams': 2}}}


def _unsampled_summary():
    return {'packet_count': 10, 'session_count': 1,
            'analysis_scope': {
                'note': 'x', 'packet_count': 10,
                'sampling': {'rtp_payload': '每流前 60 秒 / 全局 256 MiB',
                             'ps_window_seconds': 60, 'truncated': False,
                             'truncated_streams': 0}}}


def test_markdown_report_states_sampling_when_truncated():
    md = report.build_markdown(_fake_task(_sampled_summary()), None, [], [], [])
    assert '取样说明' in md
    assert '60 秒' in md and '共 2 条流' in md
    assert '编码结构、首关键帧耗时、GOP' in md

    md = report.build_markdown(_fake_task(_unsampled_summary()), None, [], [], [])
    assert '取样说明' not in md


def test_session_markdown_and_payload_carry_sampling():
    session = BusinessSession(
        id=3, device_id='34020000001310000001', session_type='live',
        start_time=0.0, end_time=5.0, signal_status='success',
        media_status='received', end_reason='normal',
        diagnostic_count=0, critical_count=0, warning_count=0,
        media_stream_count=0)
    md = report.build_session_markdown(
        _fake_task(_sampled_summary()), None, session, [], [], [], [])
    assert '取样说明' in md
    payload = report.build_session_payload(
        _fake_task(_sampled_summary()), None, session, [], [], [], [])
    assert payload['capture_scope']['sampling']['truncated'] is True
    assert payload['capture_scope']['sampling']['truncated_streams'] == 2

    md = report.build_session_markdown(
        _fake_task(_unsampled_summary()), None, session, [], [], [], [])
    assert '取样说明' not in md
    payload = report.build_session_payload(
        _fake_task(_unsampled_summary()), None, session, [], [], [], [])
    assert payload['capture_scope']['sampling']['truncated'] is False


def test_task_payload_capture_scope_carries_sampling():
    payload = report.build_payload(
        _fake_task(_sampled_summary()), None, [], [], [])
    assert payload['capture_scope']['sampling']['truncated'] is True
    payload = report.build_payload(
        _fake_task(_unsampled_summary()), None, [], [], [])
    assert payload['capture_scope']['sampling']['truncated'] is False


def test_standalone_html_states_sampling_when_truncated():
    task = _fake_task(_sampled_summary())
    html = report._standalone_html(task, None, [], [], [], [], {}, {
        'text': 500, 'sessions': 10, 'messages': 10, 'streams': 10,
        'diagnostics': 10, 'chain': 10, 'actions': 10, 'stages': 10})
    assert '取样说明' in html
    assert '共 2 条流' in html

    task = _fake_task(_unsampled_summary())
    html = report._standalone_html(task, None, [], [], [], [], {}, {
        'text': 500, 'sessions': 10, 'messages': 10, 'streams': 10,
        'diagnostics': 10, 'chain': 10, 'actions': 10, 'stages': 10})
    assert '取样说明' not in html


def test_standalone_html_zero_streams_names_direction_not_count():
    """S-07：离线 HTML 与 md 共用 _sampling_lines，0 条流时同样不写“共 0 条流”。"""
    summary = _sampled_summary()
    summary['analysis_scope']['sampling'] = {
        'rtp_payload': '每流前 60 秒 / 全局 256 MiB',
        'ps_window_seconds': 60, 'truncated': True,
        'truncated_streams': 0, 'tcp_budget_hit': True}
    html = report._standalone_html(_fake_task(summary), None, [], [], [], [], {}, {
        'text': 500, 'sessions': 10, 'messages': 10, 'streams': 10,
        'diagnostics': 10, 'chain': 10, 'actions': 10, 'stages': 10})
    assert '取样说明' in html
    assert '共 0 条流' not in html
    assert '部分 TCP 方向' in html
    assert '未形成完整媒体流' in html


def test_sampling_lines_with_zero_streams_names_direction_not_count():
    """S-02：TCP 预算命中且无成流时不写“共 0 条流”，改写方向口径。"""
    lines = report._sampling_lines(
        {'truncated': True, 'truncated_streams': 0, 'tcp_budget_hit': True})
    assert len(lines) == 1
    assert '共 0 条流' not in lines[0]
    assert '部分 TCP 方向' in lines[0]
    assert '未形成完整媒体流' in lines[0]


def test_sampling_lines_zero_streams_without_tcp_evidence_is_neutral():
    """M-14：n == 0 但无 TCP 证据（旧任务/外部直调）时不断言是 TCP，改写中性文案。"""
    lines = report._sampling_lines(
        {'truncated': True, 'truncated_streams': 0})
    assert len(lines) == 1
    assert '共 0 条流' not in lines[0]
    assert '部分 TCP 方向' not in lines[0]
    assert '未形成完整媒体流' in lines[0]
