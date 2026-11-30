# -*- coding: utf-8 -*-
"""PS 访问单元帧索引：AU → RTP 包 / 抓包时间 / 关键帧标记。"""
from __future__ import annotations

from app.parsers import ps_parser


def test_ps_frame_index_maps_access_units_to_packets():
    video = ps_parser.VideoInfo()
    video.au_spans = [
        {'start': 0, 'size': 120, 'kind': 'I'},
        {'start': 120, 'size': 90, 'kind': 'P'},
        {'start': 210, 'size': 70, 'kind': 'B'},
    ]
    # es_marks: (ES 结束字节, 到达时间, RTP 时间戳, sampled 包下标)
    es_marks = [
        (120, 1.00, 9000, 0),
        (210, 1.04, 9000, 1),
        (280, 1.08, 18000, 2),
    ]
    index = ps_parser._build_frame_index(
        video, es_marks, 90000,
        first_pkt_ts=[10.0, 10.04, 10.08],
        packet_numbers=[101, 102, 103],
        rtp_seqs=[11, 12, 13],
        stream_start=9.0)

    assert index['source'] == 'ps'
    frames = index['frames']
    assert len(frames) == 3
    assert frames[0]['first_pkt_ts'] == 10.0
    assert frames[0]['capture_ts'] == 1.0
    assert frames[0]['keyframe'] is True
    assert frames[0]['rtp_seq'] == 11
    assert frames[0]['packet_number'] == 101
    assert frames[1]['video_ts'] == 0.0
    assert frames[2]['keyframe'] is False
    assert frames[2]['picture'] == 'B'


def test_ps_frame_index_reports_unmapped_tail():
    video = ps_parser.VideoInfo()
    video.au_spans = [{'start': 0, 'size': 50, 'kind': 'I'},
                      {'start': 500, 'size': 50, 'kind': 'P'}]
    index = ps_parser._build_frame_index(
        video, [(50, 1.0, 9000, 0)], 90000,
        first_pkt_ts=[1.0], packet_numbers=[1], rtp_seqs=[1],
        stream_start=1.0)
    assert index['truncated'] is True
    assert len(index['frames']) == 1


def test_ps_analysis_without_media_line_stays_empty():
    analysis = ps_parser.analyze_ps([], timestamps=[], rtp_timestamps=[])
    assert analysis.frame_index.get('frames') == []
    assert analysis.warnings