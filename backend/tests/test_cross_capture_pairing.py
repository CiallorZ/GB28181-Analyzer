# -*- coding: utf-8 -*-
"""跨抓包 NAT 启发式候选与人工确认配对。"""
from __future__ import annotations

from types import SimpleNamespace

from app.services import pairing
from app.services.comparison import SESSION_FIELDS, STREAM_FIELDS, snapshot


def session(id, *, start=0.0, end=10.0, call_ids=None, device='dev-1',
            channel='ch-1', session_type='live', subject_ssrc='',
            sdp_ssrc=''):
    return dict(id=id, device_id=device, channel_id=channel,
                session_type=session_type, start_time=start, end_time=end,
                call_ids=call_ids or [f'call-{id}'],
                subject_ssrc=subject_ssrc, sdp_ssrc=sdp_ssrc)


def stream(session_id, *, ssrc=0x0A1B2C3D, payload_type=96,
           start=0.0, end=10.0):
    return dict(session_id=session_id, ssrc=ssrc, payload_type=payload_type,
                start_time=start, end_time=end)


def test_call_id_rewritten_same_ssrc_is_high_confidence_candidate():
    a = session(1, call_ids=['old-call'])
    b = session(2, start=1.0, end=11.0, call_ids=['new-call'])
    result = pairing.candidates([a], [stream(1, start=0, end=10)],
                                [b], [stream(2, start=1, end=11)],
                                origin_a=0.0, origin_b=0.0)
    item = result['items'][0]
    assert item['confidence'] == 'high'
    assert item['auto_bound'] is False
    assert any(e['key'] == 'ssrc' for e in item['evidence'])
    assert item['time_delta'] == 0


def test_payload_and_device_can_raise_medium_without_ssrc():
    a = session(1)
    b = session(2, start=1.0, end=11.0)
    result = pairing.candidates([a], [stream(1, ssrc=0x1111)],
                                [b], [stream(2, ssrc=0x2222)],
                                origin_a=0.0, origin_b=0.0)
    item = result['items'][0]
    keys = {e['key'] for e in item['evidence']}
    assert {'time', 'device', 'payload_type'} <= keys
    assert item['confidence'] in ('medium', 'low')
    assert item['source'] == 'time+feature'


def test_no_overlap_returns_explicit_reason():
    a = session(1, start=0, end=5)
    b = session(2, start=20, end=25)
    result = pairing.candidates([a], [stream(1)], [b], [stream(2)],
                                origin_a=0.0, origin_b=0.0)
    assert result['items'] == []
    assert '时间窗' in result['reason']
    assert result['auto_bound'] is False


def test_candidates_are_sorted_and_limited_per_a_session():
    a = session(1)
    b1 = session(2, start=1, end=10)
    b2 = session(3, start=2, end=10, device='dev-2', channel='ch-2')
    result = pairing.candidates(
        [a], [stream(1, ssrc=0x9999)],
        [b1, b2], [stream(2, ssrc=0x9999, payload_type=96),
                   stream(3, ssrc=0x1234, payload_type=97)],
        origin_a=0.0, origin_b=0.0)
    assert len(result['items']) >= 1
    assert result['items'][0]['confidence'] == 'high'
    assert len([i for i in result['items']
                if i['session_a']['id'] == 1]) <= 5


def test_origins_align_shifted_capture_start():
    a = session(1, start=5.0, end=15.0)
    b = session(2, start=0.0, end=10.0)
    result = pairing.candidates([a], [stream(1, start=5, end=15)],
                                [b], [stream(2, start=0, end=10)],
                                origin_a=100.0, origin_b=106.0)
    assert result['items'] and result['items'][0]['time_delta'] == 0


def test_similar_relative_times_from_different_captures_are_not_paired():
    a = session(1, start=0, end=10)
    b = session(2, start=0, end=10)
    result = pairing.candidates([a], [stream(1, ssrc=0x1234)],
                                [b], [stream(2, ssrc=0x1234)],
                                origin_a=100.0, origin_b=1000.0)
    assert result['items'] == []
    assert '时间窗' in result['reason']


def test_missing_origin_is_explicit_and_blocks_candidates():
    a = session(1)
    b = session(2)
    result = pairing.candidates([a], [stream(1)], [b], [stream(2)],
                                origin_a=None, origin_b=None)
    assert result['items'] == []
    assert '绝对起点' in result['reason']


def full_session(id, call_ids, **extra):
    row = {field: None for field in ['id', *SESSION_FIELDS]}
    row.update(id=id, call_ids=call_ids, device_id='dev', channel_id='ch',
               session_type='live', signal_status='success',
               media_status='received', end_reason='normal',
               invite_latency=0.1, sdp_negotiation_latency=0.2,
               first_media_latency=0.3, media_duration=9.0,
               total_duration=10.0, media_stream_count=1)
    row.update(extra)
    return row


def full_stream(id, session_id, **extra):
    row = {field: None for field in ['id', *STREAM_FIELDS]}
    row.update(id=id, session_id=session_id, present=True, ssrc=0xABC,
               transport='UDP', payload_type=96, packet_count=100,
               avg_bitrate=1000, peak_bitrate=1200, seq_gap_packets=0,
               out_of_order_count=0, duplicate_count=0, jitter_avg=1.0,
               jitter_max=2.0, max_gap=0.1, interruption_count=0,
               codec='H.264', width=1920, height=1080, fps=25.0,
               keyframe_count=3, has_audio=False, rebuild='success')
    row.update(extra)
    return row


def test_confirmed_pair_is_the_only_way_to_align_unmatched_sessions():
    a = full_session(1, ['old-call'], device_id='dev-a', channel_id='ch-a')
    b = full_session(2, ['new-call'], device_id='dev-b', channel_id='ch-b')
    streams_a = [full_stream(11, 1)]
    streams_b = [full_stream(21, 2)]
    result, summary = snapshot(([a], [b]), (streams_a, streams_b), ([], []))
    assert result['sessions'] == []
    assert summary['aligned_sessions'] == 0

    pair = SimpleNamespace(session_a_id=1, session_b_id=2, confidence='high')
    result, summary = snapshot(([a], [b]), (streams_a, streams_b), ([], []),
                               confirmed_pairs=[pair])
    assert summary['aligned_sessions'] == 1
    assert result['sessions'][0]['method'] == 'confirmed'
    assert result['sessions'][0]['a'] == 1
    assert result['sessions'][0]['b'] == 2
    assert result['sessions'][0]['evidence']['manual'] is True
    # 会话确认后，流仍按 SSRC 精确对齐，不能凭空绑定。
    assert result['streams'][0]['method'] == 'exact'


def test_unconfirmed_candidate_with_same_device_is_not_auto_aligned():
    a = full_session(1, ['old-call'], device_id='dev-a', channel_id='ch-a')
    b = full_session(2, ['new-call'], device_id='dev-a', channel_id='ch-a')
    result, summary = snapshot(([a], [b]), ([full_stream(11, 1)], [full_stream(21, 2)]),
                               ([], []))
    # 只有 Call-ID 精确匹配可自动；同设备/通道的候选必须人工确认。
    assert summary['aligned_sessions'] == 0
    assert result['sessions'] == []
    assert result['unmatched_totals']['sessions'] == 2

    pair = SimpleNamespace(session_a_id=1, session_b_id=2, confidence='medium')
    result, summary = snapshot(([a], [b]), ([full_stream(11, 1)], [full_stream(21, 2)]),
                               ([], []), confirmed_pairs=[pair])
    assert summary['aligned_sessions'] == 1
    assert result['sessions'][0]['method'] == 'confirmed'


def test_invalid_confirmed_pair_is_ignored():
    a = full_session(1, ['a'], device_id='dev-a', channel_id='ch-a')
    b = full_session(2, ['b'], device_id='dev-b', channel_id='ch-b')
    pair = SimpleNamespace(session_a_id=999, session_b_id=2, confidence='high')
    result, summary = snapshot(([a], [b]), ([], []), ([], []),
                               confirmed_pairs=[pair])
    assert summary['aligned_sessions'] == 0
    assert result['sessions'] == []

def _api_seed(db, task, *, device, ssrc, call_id, start=0.0):
    from datetime import datetime, timezone
    from app.models.entities import (BusinessSession, MediaStream, SipMessage,
                                     TaskStatus)
    task.status = TaskStatus.COMPLETED
    task.summary = {'session_count': 1, 'total_streams': 1}
    session = BusinessSession(
        task_id=task.id, device_id=device, channel_id='ch', session_type='live',
        start_time=start, end_time=start + 10, signal_status='success',
        media_status='received', call_ids=[call_id],
        negotiated_ip='10.12.0.18', negotiated_port=9000)
    db.add(session)
    db.flush()
    db.add(MediaStream(
        task_id=task.id, session_id=session.id, ssrc=ssrc, payload_type=96,
        transport='UDP', source_ip='192.168.1.10', source_port=5000,
        destination_ip='10.12.0.18', destination_port=9000,
        start_time=start, end_time=start + 10, packet_count=100))
    task.files[0].capture_start = datetime(2026, 11, 30, 10, 0, 0,
                                           tzinfo=timezone.utc)
    db.add(SipMessage(
        task_id=task.id, session_id=session.id, timestamp=start + 0.1,
        is_request=True, method='INVITE', call_id=call_id,
        sdp={'connection_address': '192.168.1.10', 'media': [
            {'type': 'video', 'port': 9000, 'protocol': 'RTP/AVP'}]}))
    db.commit()
    return session


def test_candidate_and_topology_api_are_read_only(client, db, make_task):
    a_task = make_task(name='A')
    b_task = make_task(name='B')
    _api_seed(db, a_task, device='dev-a', ssrc=0x1234, call_id='old')
    _api_seed(db, b_task, device='dev-b', ssrc=0x1234, call_id='new', start=1.0)

    topo = client.get(f'/api/v1/tasks/{a_task.id}/nat-topology')
    assert topo.status_code == 200
    body = topo.json()
    assert body['available'] is True
    assert body['sessions'][0]['declared']['ip'] == '192.168.1.10'
    assert body['sessions'][0]['actual']['dst_ip'] == '10.12.0.18'
    # 声明地址匹配实际源、端口匹配实际目的时，不应误报 IP/端口不一致。
    assert body['sessions'][0]['mismatches'] == []
    assert body['sessions'][0]['nat'] is None

    candidates = client.get('/api/v1/comparisons/candidates',
                            params={'task_a_id': a_task.id,
                                    'task_b_id': b_task.id})
    assert candidates.status_code == 200
    items = candidates.json()['items']
    assert items and items[0]['auto_bound'] is False
    assert items[0]['session_a']['id']
    assert items[0]['confidence'] in ('high', 'medium', 'low')

    # 未确认时不会绑定；确认后才进入快照。
    plain = client.post('/api/v1/comparisons', json={
        'task_a_id': a_task.id, 'task_b_id': b_task.id})
    assert plain.status_code == 201
    assert plain.json()['result']['sessions'] == []

    confirmed = client.post('/api/v1/comparisons', json={
        'task_a_id': a_task.id, 'task_b_id': b_task.id,
        'confirmed_pairs': [{
            'session_a_id': items[0]['session_a']['id'],
            'session_b_id': items[0]['session_b']['id'],
            'confidence': items[0]['confidence'],
        }]})
    assert confirmed.status_code == 201
    rows = confirmed.json()['result']['sessions']
    assert rows and rows[0]['method'] == 'confirmed'
