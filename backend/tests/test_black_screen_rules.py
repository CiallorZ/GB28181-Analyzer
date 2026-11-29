#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""黑屏场景的新诊断能力。

这些用例对应"之前会给出错误结论或干脆没有结论"的场景：
  - 抓包里其实有 RTP，只是 SSRC 与协商值不同 → 之前被说成"未捕获 RTP"
  - 有视频帧但始终没有关键帧 → 之前零诊断、结论说"未发现问题"
  - 只收到音频码流 → 之前被 has_video 门禁吞掉
"""
from __future__ import annotations

from app.services import diagnosis, root_cause
from app.services.diagnosis import Diagnostic


def _diag(rule_id, severity='critical', level='confirmed', **kw):
    return Diagnostic(
        rule_id=rule_id, severity=severity, evidence_level=level,
        title=kw.pop('title', rule_id), description='',
        recommendations=kw.pop('recommendations', []), **kw)


def _session(**kw):
    base = dict(id=1, device_id='dev-1', signal_status='success',
                final_code=200, media_status='received', link_mode='exact',
                end_reason='normal', start_time=0.0, end_time=10.0,
                negotiated_ip='192.168.1.20', negotiated_port=8808,
                negotiated_transport='UDP', subject_ssrc='100', sdp_ssrc='100',
                subject_packet=1, sdp_ssrc_packet=2,
                first_media_latency=None, first_keyframe_latency=None,
                call_ids=['c1'])
    base.update(kw)
    return base


def _stream(**kw):
    base = dict(id=11, session_id=1, ssrc=200, transport='UDP',
                start_time=0.5, end_time=9.0, packet_count=1000,
                seq_gap_count=0, seq_gap_packets=0, seq_gap_events=None,
                jitter_avg=3, jitter_max=8, max_gap=0.1,
                interruption_count=0, has_video=True, loss_confidence=None,
                ts_anomalies=None, rebuild_error=None,
                source_port=8808, destination_port=50000,
                source_ip='192.168.1.20', destination_ip='192.168.1.10',
                link_mode='exact', rtcp=None, ps=None, ps_sampled=False)
    base.update(kw)
    return base


# ---------------- SDP-005 协商 SSRC vs 线上 SSRC ----------------

def test_sdp005_fires_when_onwire_ssrc_differs():
    """抓包里有 RTP 但 SSRC 与协商值不同 —— 之前会被说成"未捕获 RTP"。"""
    events = diagnosis._check_ssrc_on_wire(
        [_session(subject_ssrc='100', sdp_ssrc='100')],
        [_stream(ssrc=999)])
    hits = [e for e in events if e.rule_id == 'SDP-005']
    assert len(hits) == 1
    assert hits[0].severity == 'critical'
    assert hits[0].evidence_level == 'confirmed'
    assert hits[0].session_id == 1
    assert hits[0].evidence['actual_ssrc'] == '999'


def test_sdp005_accepts_decimal_hex_mismatch():
    """十进制与十六进制写法不同但数值相同，不应报不一致。"""
    events = diagnosis._check_ssrc_on_wire(
        [_session(subject_ssrc='600001869', sdp_ssrc='600001869')],
        [_stream(ssrc=600001869)])
    assert not [e for e in events if e.rule_id == 'SDP-005']


def test_sdp005_not_fired_without_comparable_stream():
    """没有任何可关联的流时保持沉默（那种情况由 MED-001 负责）。"""
    events = diagnosis._check_ssrc_on_wire(
        [_session(subject_ssrc='100')],
        [_stream(ssrc=999, source_port=4000, destination_port=4001,
                 start_time=100.0, end_time=110.0)])
    assert not [e for e in events if e.rule_id == 'SDP-005']


def test_sdp005_ignores_stream_without_ssrc():
    events = diagnosis._check_ssrc_on_wire(
        [_session(subject_ssrc='100')], [_stream(ssrc=None)])
    assert not [e for e in events if e.rule_id == 'SDP-005']


# ---------------- MED-011 没有关键帧 ----------------

def _video(**kw):
    base = dict(frame_count=120, keyframe_count=0, i_frame_count=0,
                p_frame_count=120, b_frame_count=0, has_vps=False,
                has_sps=True, has_pps=True, has_idr=False)
    base.update(kw)
    return base


def test_med011_fires_when_no_keyframe_at_all():
    events = diagnosis._check_media(
        [], [_stream(ps={'video': _video()})], {})
    hits = [e for e in events if e.rule_id == 'MED-011']
    assert len(hits) == 1
    assert hits[0].severity == 'critical'
    # 整条流都被取样覆盖时可以给到 confirmed
    assert hits[0].evidence_level == 'confirmed'


def test_med011_is_suspected_when_stream_was_truncated():
    """取样窗口没覆盖整条流时只能是疑似（GOP 可能比窗口长）。"""
    events = diagnosis._check_media(
        [], [_stream(ps={'video': _video()}, ps_sampled=True)], {})
    hits = [e for e in events if e.rule_id == 'MED-011']
    assert hits and hits[0].evidence_level == 'suspected'


def test_med011_not_fired_with_too_few_frames():
    events = diagnosis._check_media(
        [], [_stream(ps={'video': _video(frame_count=10)})], {})
    assert not [e for e in events if e.rule_id == 'MED-011']


def test_med011_not_fired_when_keyframe_present():
    events = diagnosis._check_media(
        [], [_stream(ps={'video': _video(keyframe_count=1, has_idr=True)})], {})
    assert not [e for e in events if e.rule_id == 'MED-011']


def test_med012_fires_when_parameter_sets_missing():
    events = diagnosis._check_media(
        [], [_stream(ps={'video': _video(has_sps=False, has_pps=False)})], {})
    hits = [e for e in events if e.rule_id == 'MED-012']
    assert len(hits) == 1
    assert hits[0].severity == 'critical'


# ---------------- MED-013 只有音频 ----------------

def test_med013_fires_for_audio_only_stream():
    events = diagnosis._check_media(
        [], [_stream(has_video=False, rebuild_error='PS 数据不足（100 字节），无法解码',
                     ps={'video': _video(frame_count=0),
                         'audio': {'pes_count': 240}})], {})
    hits = [e for e in events if e.rule_id == 'MED-013']
    assert len(hits) == 1
    assert hits[0].severity == 'critical'
    assert hits[0].evidence_level == 'confirmed'
    assert hits[0].evidence['audio_pes_count'] == 240
    # 音频流不应同时报"视频重建失败"
    assert not [e for e in events if e.rule_id == 'MED-008']


def test_med013_not_fired_when_video_frames_exist():
    events = diagnosis._check_media(
        [], [_stream(rebuild_error='转码超时',
                     ps={'video': _video(), 'audio': {'pes_count': 10}})], {})
    assert not [e for e in events if e.rule_id == 'MED-013']


# ---------------- 根因链覆盖 ----------------

def test_quality_findings_reach_root_cause():
    """已确认的静默/时间戳/码率问题必须能进入根因链。

    这些规则以前不在 root_cause 的族集合里，一条"确认的 30 秒静默"
    只能得到"未发现明确失败环节"。
    """
    from app.services import rule_meta
    cases = {'MED-004': 'silence', 'MED-005': 'timestamp',
             'MED-006': 'bitrate', 'MED-007': 'after_bye'}
    for rule_id, family in cases.items():
        assert rule_meta.root_stage_of(rule_id) == 'media_quality'
        assert family in root_cause._QUALITY_FAMILIES
        rc = root_cause.build_root_cause(
            [_diag(rule_id, severity='warning', level='confirmed',
                   session_id=1)],
            [_session()], [_stream()], {'count': 100}, [])
        assert rc['failure_stage'] == 'media_quality', rule_id
        assert rc['evidence_rule_ids'] == [rule_id]


def test_root_cause_families_cover_every_quality_rule():
    """根因环节的族集合必须从 rule_meta 派生，不能漏掉新规则。"""
    from app.services import rule_meta
    for rule_id in ('MED-004', 'MED-005', 'MED-006', 'MED-007'):
        assert rule_meta.family_of(rule_id) in root_cause._QUALITY_FAMILIES


def test_sdp005_points_root_cause_at_negotiation():
    """协商 SSRC 不一致时，根因应指向协商环节而不是媒体路径。"""
    rc = root_cause.build_root_cause(
        [_diag('SDP-005', severity='critical', level='confirmed', session_id=1)],
        [_session()], [_stream()], {'count': 100}, [])
    assert rc['failure_stage'] == 'negotiation'


# ---------------- SIP-001 观察窗口保护 ----------------

def test_sip001_is_info_when_capture_window_too_short():
    """抓包只有 2 秒时不能断言"INVITE 没收到响应"。"""
    events = diagnosis._check_signal(
        [_session(signal_status='incomplete', start_time=0.0)], [], capture_end=2.0)
    hits = [e for e in events if e.rule_id == 'SIP-001']
    assert len(hits) == 1
    assert hits[0].severity == 'info'
    assert hits[0].evidence_level == 'insufficient'
    assert hits[0].evidence['window_seconds'] == 2.0


def test_sip001_stays_critical_when_window_is_long_enough():
    events = diagnosis._check_signal(
        [_session(signal_status='incomplete', start_time=0.0)], [], capture_end=60.0)
    hits = [e for e in events if e.rule_id == 'SIP-001']
    assert len(hits) == 1
    assert hits[0].severity == 'critical'
    assert hits[0].evidence_level == 'suspected'


def test_sip001_without_capture_end_keeps_original_behaviour():
    """拿不到抓包窗口时保持原判定，不因缺少信息而降级。"""
    events = diagnosis._check_signal(
        [_session(signal_status='incomplete', start_time=0.0)], [], capture_end=None)
    hits = [e for e in events if e.rule_id == 'SIP-001']
    assert hits and hits[0].severity == 'critical'
