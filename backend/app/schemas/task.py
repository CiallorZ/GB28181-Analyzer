#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""API 数据契约（Pydantic v2）"""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

from ..core.timeutil import utc_iso_z


class ORMBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# 架构-①：对外输出的 datetime 统一用 UTC 带 Z 后缀。DB 存 naive UTC，
# 直接 isoformat() 会被浏览器按本地时区解析（Asia/Shanghai 下差 8
# 小时）。一处公共口径：各 schema 的 datetime 字段改用本类型，
# 不要逐个 isoformat() + 'Z'。
UtcDateTime = Annotated[
    datetime,
    PlainSerializer(utc_iso_z, return_type=str, when_used='json'),
]


# ---------------- 文件 ----------------
class FileInfo(ORMBase):
    id: int
    filename: str
    file_size: int
    file_format: str
    checksum: str
    packet_count: int | None = None
    capture_start: UtcDateTime | None = None
    capture_end: UtcDateTime | None = None
    duration: float | None = None
    link_type: str | None = None
    ip_count: int | None = None
    tcp_count: int | None = None
    udp_count: int | None = None
    warnings: list[Any] = Field(default_factory=list)


class UploadResult(BaseModel):
    task_id: int
    file_id: int
    filename: str
    size: int


# ---------------- 任务 ----------------
class TaskBrief(ORMBase):
    id: int
    name: str
    status: str
    progress: int
    stage: str | None = None
    created_at: UtcDateTime
    file_size: int | None = None
    packet_count: int | None = None
    duration: float | None = None
    session_count: int | None = None
    diagnostic_count: int | None = None
    error_message: str | None = None
    # 机器可读的错误分类，前端据此给出针对性处置建议（装工具 / 换抓包 / 反馈）
    error_code: str | None = None
    error_hint: str | None = None
    error_retryable: bool | None = None


class TaskDetail(TaskBrief):
    started_at: UtcDateTime | None = None
    completed_at: UtcDateTime | None = None
    # 分析结果单调版本号：每次成功完成分析 +1（旧库无此列时为 0）。
    revision: int = 0
    configuration: dict = Field(default_factory=dict)
    summary: dict = Field(default_factory=dict)
    file: FileInfo | None = None


class TaskList(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[TaskBrief]


# ---------------- 概览 ----------------
class Overview(BaseModel):
    task_id: int
    summary: dict = Field(default_factory=dict)
    method_distribution: dict[str, int] = Field(default_factory=dict)
    code_distribution: dict[str, int] = Field(default_factory=dict)
    severity_distribution: dict[str, int] = Field(default_factory=dict)
    signal_distribution: dict[str, int] = Field(default_factory=dict)
    media_distribution: dict[str, int] = Field(default_factory=dict)
    session_types: dict[str, int] = Field(default_factory=dict)


# ---------------- 会话 ----------------
class SessionBrief(ORMBase):
    id: int
    device_id: str | None = None
    channel_id: str | None = None
    session_type: str
    start_time: float | None = None
    end_time: float | None = None
    total_duration: float | None = None
    signal_status: str
    media_status: str
    end_reason: str
    diagnostic_count: int = 0
    critical_count: int = 0
    warning_count: int = 0
    media_stream_count: int = 0


class SessionList(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[SessionBrief]


class SessionDetail(SessionBrief):
    initiator_ip: str | None = None
    receiver_ip: str | None = None
    initiator_id: str | None = None
    receiver_id: str | None = None
    invite_latency: float | None = None
    sdp_negotiation_latency: float | None = None
    first_media_latency: float | None = None
    signal_to_first_media: float | None = None
    media_duration: float | None = None
    first_keyframe_latency: float | None = None
    negotiated_ip: str | None = None
    negotiated_port: int | None = None
    negotiated_transport: str | None = None
    subject_ssrc: str | None = None
    sdp_ssrc: str | None = None
    call_ids: list[Any] = Field(default_factory=list)
    extra: dict = Field(default_factory=dict)


# ---------------- 诊断 ----------------
class DiagnosticOut(ORMBase):
    id: int
    session_id: int | None = None
    stream_id: int | None = None
    rule_id: str
    severity: str
    evidence_level: str
    timestamp: float | None = None
    title: str
    description: str
    evidence: dict = Field(default_factory=dict)
    possible_causes: list[Any] = Field(default_factory=list)
    recommendations: list[Any] = Field(default_factory=list)
    related_packet_ids: list[Any] = Field(default_factory=list)
    device_id: str | None = None


class DiagnosticList(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[DiagnosticOut]


# ---------------- 媒体 ----------------
class StreamOut(ORMBase):
    id: int
    session_id: int | None = None
    ssrc: int | None = None
    payload_type: int | None = None
    transport: str
    source_ip: str | None = None
    source_port: int | None = None
    destination_ip: str | None = None
    destination_port: int | None = None
    start_time: float
    end_time: float
    packet_count: int
    byte_count: int
    duration: float | None = None
    avg_bitrate: float | None = None
    peak_bitrate: float | None = None
    seq_gap_count: int = 0
    seq_gap_packets: int = 0
    out_of_order_count: int = 0
    duplicate_count: int = 0
    jitter_avg: float | None = None
    jitter_max: float | None = None
    max_gap: float | None = None
    interruption_count: int = 0
    has_video: bool = False
    has_audio: bool = False
    codec: str | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    frame_count: int | None = None
    keyframe_count: int | None = None
    rebuilt_path: str | None = None
    rebuild_error: str | None = None
    extra: dict = Field(default_factory=dict)


class StreamList(BaseModel):
    total: int
    page: int = 1
    page_size: int = 50
    items: list[StreamOut]


# ---------------- 报文 ----------------
class PacketOut(ORMBase):
    id: int
    packet_number: int
    timestamp: float | None = None
    source_ip: str | None = None
    destination_ip: str | None = None
    source_port: int | None = None
    destination_port: int | None = None
    transport: str | None = None
    protocol: str
    length: int
    summary: str
    call_id: str | None = None
    ssrc: int | None = None
    session_id: int | None = None


class PacketList(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[PacketOut]


class PacketDetail(PacketOut):
    raw_hex: str | None = None
    layers: list[dict] = Field(default_factory=list)
    # R3-P1-10：原始字节走了全量扫描回退（无偏移）时标注原因，
    # 引导用户重分析一次拿到偏移；直接定位读取时为 None。
    raw_note: str | None = None
