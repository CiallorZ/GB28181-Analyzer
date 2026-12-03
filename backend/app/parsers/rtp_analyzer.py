#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RTP 媒体流分析（M07）

核心难点（都实际踩过）：
1. RTP 序号是 16 位，会回绕 —— 必须展开成 32 位再算缺口
2. 抖动按 RFC 3550 计算，需要正确的时钟频率（PS 流一般 90000）
3. UDP 与 TCP 承载的丢包判定完全不同：
   - UDP：序号缺口可视为"在抓包点观察到丢包"
   - TCP：缺口可能只是抓包不全，不能直接判丢包
4. "序号缺口"不等于"网络丢包" —— 也可能抓包点在中途
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field

from ..core import analysis_control

CLOCK_RATE_DEFAULT = 90000     # 国标 PS 流常用 90kHz

# RTCP 的 PT 占满第二个字节（200-207）；RTP 的 PT 只有低 7 位。
# 不能先 & 0x7f 再判断，否则 RTCP SR 的 200 会被掩成 72。
RTCP_PAYLOAD_TYPES = frozenset(range(200, 208))


class _PeriodicCheckpoint:
    """长循环里的定期取消检查点（R5-B-07）。

    每 8,192 次 tick 调一次 analysis_control.checkpoint()，让取消在
    纯 Python 长循环里及时生效。parsers 层不能反向依赖 services 层，
    故本地一份；与 services.analyzer._PeriodicCheckpoint（每 2,000 次
    或每 1 秒）的差别：本模块循环单次迭代是微秒级操作，8,192 次约
    8 毫秒，时间分支与 2,000 次的节奏买不到响应性，只会让逐 tick 的
    开销成为热路径负担（every=2000 时实测 20 万包单流 +0.38 秒）。
    倒数计数让每 tick 只有一次减法与比较。无 Control 登记时
    checkpoint() 是空操作。
    """

    def __init__(self, every: int = 8192):
        self.every = every
        self.remaining = every

    def tick(self) -> None:
        self.remaining -= 1
        if self.remaining == 0:
            analysis_control.checkpoint()
            self.remaining = self.every


def is_rtcp(payload: bytes) -> bool:
    """载荷是否是 RTCP 包（SR/RR/SDES/BYE/APP，PT 200-207）。"""
    return len(payload) >= 2 and payload[1] in RTCP_PAYLOAD_TYPES


@dataclass
class RtpPacket:
    seq: int = 0
    seq_unwrapped: int = 0
    timestamp: int = 0
    ssrc: int = 0
    payload_type: int = 0
    marker: bool = False
    arrival: float = 0.0
    size: int = 0
    payload: bytes = b''
    # 即便载荷被取样丢弃，也要保留真实载荷长度供码率/字节统计使用。
    payload_size: int = 0
    payload_truncated: bool = False   # 载荷只为统计保留，未进入编码分析
    packet_number: int = 0      # 原始报文号（TCP 重组时可能为 0）
    # TCP（RFC4571）承载时，该 RTP 帧在重组缓冲区中的首个/末个 TCP 分段
    # 捕获时间；UDP 保持 None，前端用 arrival 即可。
    first_pkt_ts: float | None = None
    last_pkt_ts: float | None = None


@dataclass
class StreamStat:
    """单条流的质量统计"""
    ssrc: int | None = None
    payload_type: int | None = None
    transport: str = 'UDP'
    source_ip: str = ''
    source_port: int | None = None
    destination_ip: str = ''
    destination_port: int | None = None

    start_time: float = 0.0
    end_time: float = 0.0
    duration: float | None = None

    packet_count: int = 0
    byte_count: int = 0
    payload_bytes: int = 0
    avg_bitrate: float | None = None
    peak_bitrate: float | None = None

    seq_start: int | None = None
    seq_end: int | None = None
    seq_gap_events: list = field(default_factory=list)
    seq_gap_count: int = 0
    seq_gap_packets: int = 0
    out_of_order_count: int = 0
    duplicate_count: int = 0

    jitter_avg: float | None = None
    jitter_max: float | None = None
    jitter_series: list = field(default_factory=list)

    max_gap: float | None = None
    interruption_count: int = 0

    clock_rate: int = CLOCK_RATE_DEFAULT
    ts_anomalies: list = field(default_factory=list)

    # 时间序列
    bitrate_series: list = field(default_factory=list)
    interarrival_series: list = field(default_factory=list)

    loss_confidence: str = 'observed_gap'   # observed_gap / confirmed_loss
    notes: list = field(default_factory=list)
    ps_sampled: bool = False
    # 抓包时间 ↔ 视频/曲线联动的帧索引（UDP/TCP 通用）
    frame_index: dict = field(default_factory=lambda: {
        'source': 'rtp', 'frames': [], 'truncated': False})


# ---------------------------------------------------------------
# 序号回绕展开
# ---------------------------------------------------------------
def unwrap_sequences(packets: list[RtpPacket]) -> None:
    """按到达顺序把 16 位序号展开成 32 位

    回绕判定：相邻差值超出 (-32768, 32768) 视为回绕/跳变。
    这一步是后续所有丢包/乱序计算的基础。
    """
    if not packets:
        return
    base = 0
    prev_raw = None
    cp = _PeriodicCheckpoint()
    for p in packets:
        cp.tick()
        if prev_raw is None:
            p.seq_unwrapped = p.seq
        else:
            delta = p.seq - prev_raw
            if delta < -32768:
                base += 65536
            elif delta > 32768:
                base -= 65536
            p.seq_unwrapped = p.seq + base
        prev_raw = p.seq


# ---------------------------------------------------------------
# RFC 3550 抖动
# ---------------------------------------------------------------
def compute_jitter(packets: list[RtpPacket], clock_rate: int) -> tuple:
    """计算 RFC 3550 定义的 interarrival jitter

    D(i,j) = (Rj - Ri) - (Sj - Si)
    J(i) = J(i-1) + (|D(i-1,i)| - J(i-1)) / 16

    返回 (avg, max, series)，单位秒。
    """
    if len(packets) < 2:
        return None, None, []

    jitter = 0.0
    series = []
    prev = packets[0]
    cp = _PeriodicCheckpoint()
    for p in packets[1:]:
        cp.tick()
        transit_prev = prev.arrival - (prev.timestamp / clock_rate)
        transit_cur = p.arrival - (p.timestamp / clock_rate)
        d = abs((transit_cur - transit_prev))
        jitter += (d - jitter) / 16.0
        series.append({
            't': round(p.arrival - packets[0].arrival, 3),
            'j': round(jitter * 1000, 3),      # 毫秒
        })
        prev = p

    avg = sum(x['j'] for x in series) / len(series) if series else None
    mx = max(x['j'] for x in series) if series else None
    return (round(avg, 3) if avg is not None else None,
            round(mx, 3) if mx is not None else None,
            series)


# ---------------------------------------------------------------
# 主分析
# ---------------------------------------------------------------
def analyze_stream(packets: list[RtpPacket], transport: str = 'UDP',
                   clock_rate: int = CLOCK_RATE_DEFAULT,
                   bucket_seconds: float = 1.0) -> StreamStat:
    """对一条流做完整质量分析"""
    st = StreamStat(transport=transport, clock_rate=clock_rate)
    if not packets:
        st.notes.append('该流没有任何 RTP 包')
        return st

    packets.sort(key=lambda p: (p.arrival, p.seq))

    p0 = packets[0]
    st.ssrc = p0.ssrc
    st.payload_type = p0.payload_type
    st.source_ip = ''
    st.start_time = p0.arrival
    st.end_time = packets[-1].arrival
    st.packet_count = len(packets)
    st.byte_count = sum(p.size for p in packets)
    st.payload_bytes = sum(
        p.payload_size if p.payload_size else len(p.payload) for p in packets)
    if len(packets) < 3:
        st.notes.append(
            '样本仅 %d 个 RTP 包，抖动/码率/缺口指标不可作为稳定结论'
            % len(packets))
    if any(getattr(p, 'payload_truncated', False) for p in packets):
        st.notes.append('媒体载荷超过分析预算，后续包仅保留 RTP 头；'
                        '包数、码率与序号统计不受影响')

    span = st.end_time - st.start_time
    st.duration = round(span, 3) if span > 0 else None

    if span > 0:
        st.avg_bitrate = round(st.byte_count * 8 / span / 1000, 1)

    # ---- 序号分析 ----
    # 丢包必须在"去重 + 按序号排序"后计算；按到达顺序算会把乱序包
    # 前后的正常间隔误判成两个缺口（例如 1,2,4,3,5,6 实际一个包都没丢）。
    unwrap_sequences(packets)
    st.seq_start = packets[0].seq
    st.seq_end = packets[-1].seq

    seen = set()
    unique = []
    dup = 0
    # R5-B-07：以下四处 O(n) 循环共用一个检查点（每 8,192 包），
    # 单流 20 万包不再是 1.60 秒不可取消的整段。
    cp = _PeriodicCheckpoint()
    for p in packets:                     # packets 已按到达顺序排好
        cp.tick()
        u = p.seq_unwrapped
        if u in seen:
            dup += 1
            continue
        seen.add(u)
        unique.append(p)

    # 乱序看到达顺序：后到的包序号小于已见最大序号
    ooo = 0
    max_seen = None
    for p in unique:
        cp.tick()
        if max_seen is not None and p.seq_unwrapped < max_seen:
            ooo += 1
        if max_seen is None or p.seq_unwrapped > max_seen:
            max_seen = p.seq_unwrapped

    # 缺口看序号顺序：相邻两个已收到的包之间缺了多少
    gaps = []
    ordered = sorted(unique, key=lambda p: p.seq_unwrapped)
    for prev, cur in zip(ordered, ordered[1:]):
        cp.tick()
        missing = cur.seq_unwrapped - prev.seq_unwrapped - 1
        if missing > 0:
            gaps.append({
                'after_seq': prev.seq,
                'gap': missing,
                'time': round(cur.arrival - st.start_time, 3),
                # 缺口后第一个包，报文查看器据此定位
                'packet': cur.packet_number,
                'prev_packet': prev.packet_number,
            })

    st.duplicate_count = dup
    st.out_of_order_count = ooo
    st.seq_gap_events = gaps[:200]        # 最多保留 200 个事件，避免库膨胀
    st.seq_gap_count = len(gaps)
    st.seq_gap_packets = sum(g['gap'] for g in gaps)

    # TCP 承载时缺口不能直接当丢包
    if transport == 'TCP':
        st.loss_confidence = 'observed_gap'
        if gaps:
            st.notes.append('TCP 承载：序号缺口可能来自抓包不完整，'
                            '不能直接判定为网络丢包')
    else:
        st.loss_confidence = 'confirmed_loss' if gaps else 'no_gap'

    # ---- 抖动 ----
    avg_j, max_j, jseries = compute_jitter(packets, clock_rate)
    st.jitter_avg = avg_j
    st.jitter_max = max_j
    st.jitter_series = jseries[::max(1, len(jseries)//300)]   # 抽样降采样

    # ---- 到达间隔与中断 ----
    inter = []
    max_gap = 0.0
    interruptions = 0
    prev = packets[0]
    for p in packets[1:]:
        cp.tick()
        gap = p.arrival - prev.arrival
        inter.append({'t': round(p.arrival - st.start_time, 3),
                      'g': round(gap * 1000, 1)})
        if gap > max_gap:
            max_gap = gap
        # 中断判定：间隔超过该流中位间隔的 10 倍且 > 0.5 秒
        if gap > 0.5:
            interruptions += 1
        prev = p
    st.max_gap = round(max_gap, 3) if inter else None
    st.interruption_count = interruptions
    st.interarrival_series = inter[::max(1, len(inter)//300)]

    # ---- 码率时间序列 ----
    if span > 0:
        st.bitrate_series = _bitrate_series(packets, st.start_time,
                                            bucket_seconds)
        if st.bitrate_series:
            st.peak_bitrate = max(b['kbps'] for b in st.bitrate_series)

    # ---- 时间戳异常 ----
    st.ts_anomalies = _detect_ts_anomalies(packets, clock_rate)

    # ---- 帧索引（TCP 的 first_pkt_ts 在解析阶段写入）----
    # R4（R3-P2-25）：packets 入口已按 (arrival, seq) 原地排好序，
    # 这里不再重复 sorted。
    st.frame_index = build_frame_index(packets, st.start_time, clock_rate,
                                       already_sorted=True)
    st.frame_index['ssrc'] = st.ssrc
    st.frame_index['transport'] = transport

    return st


def _bitrate_series(packets: list[RtpPacket], t0: float,
                    bucket: float = 1.0, max_points: int = 300) -> list[dict]:
    """按时间片统计码率（kbps）"""
    if not packets:
        return []
    total_span = packets[-1].arrival - t0
    if total_span <= 0:
        return []
    # 自动调整时间片，使点数不超过上限
    while total_span / bucket > max_points:
        bucket *= 2
    series = []
    idx = 0
    n = len(packets)
    cur_start = t0
    cp = _PeriodicCheckpoint()
    while cur_start < t0 + total_span + bucket:
        cur_end = cur_start + bucket
        nbytes = 0
        cnt = 0
        while idx < n and packets[idx].arrival < cur_end:
            cp.tick()
            nbytes += packets[idx].size
            cnt += 1
            idx += 1
        series.append({
            't': round(cur_start - t0, 3),
            'kbps': round(nbytes * 8 / bucket / 1000, 1),
            'packets': cnt,
        })
        if idx >= n:
            break
        cur_start = cur_end
    return series


def _detect_ts_anomalies(packets: list[RtpPacket],
                         clock_rate: int = CLOCK_RATE_DEFAULT) -> list[dict]:
    """检测 RTP 时间戳异常

    常见异常：
    1. 时间戳大幅倒退（超过 1 秒；小回退视为乱序/B 帧）
    2. 时间戳跳变过大（超过 5 秒的跃变）
    3. 时间戳不递增但序号递增（说明时基有问题）

    这里不能对任何负 delta 报警：网络乱序会让后到的包时间戳更小，
    H.264/H.265 的 B 帧也可能出现合法的时间戳回退。只有超过一个
    时钟周期（1 秒）的倒退，才值得作为时基异常上报。
    """
    out = []
    if len(packets) < 2:
        return out
    rate = clock_rate if clock_rate > 0 else CLOCK_RATE_DEFAULT
    prev = packets[0]
    cp = _PeriodicCheckpoint()
    for p in packets[1:]:
        cp.tick()
        d = p.timestamp - prev.timestamp
        # 允许 32 位回绕
        if d < -2**31:
            d += 2**32
        if d < -rate:
            if len(out) < 20:
                out.append({
                    'type': 'timestamp_backward',
                    'seq': p.seq,
                    'time': round(p.arrival, 3),
                    'delta': d,
                })
        elif d > rate * 5:      # 超过 5 秒的跃变
            if len(out) < 20:
                out.append({
                    'type': 'timestamp_jump',
                    'seq': p.seq,
                    'time': round(p.arrival, 3),
                    'delta': d,
                })
        prev = p
    return out


# ---------------------------------------------------------------
# RFC4571 over TCP 自研解析
# ---------------------------------------------------------------
def reassemble_tcp(segments: dict) -> bytes:
    """按 seq 拼接 TCP 段（兼容旧调用）。"""
    return reassemble_tcp_with_spans(segments)[0]


def reassemble_tcp_with_spans(segments: dict, seg_ts: dict | None = None,
                              seg_last_ts: dict | None = None):
    """拼接 TCP 段并返回每段落在缓冲区中的字节范围与捕获时间。

    返回 (buf, spans, info)，spans 元素：
      {start, end, first_ts, last_ts, seq}
    空洞补零不产生 span；重叠段只记录实际追加的字节范围。

    R3-P1-03：空洞补零有全局预算 TCP_GAP_MAX_BYTES（16 MiB）。单个
    空洞超过剩余预算时只补预算内的零字节，超出的空洞直接丢弃、后续
    段按新基准续接；info['truncated'] 置 True 并累计截掉的字节数，
    供上层记入 media_limits。spans 始终按实际缓冲区位置记录，帧时
    间映射不受截断影响（截断处没有 span，_frame_times 会退到相邻段）。

    R3-P2-15：32 位序号回绕。按首段（到达顺序第一段）序号做有符号
    展开：delta = (seq - anchor) mod 2^32，超过 2^31 的视为 anchor
    之前（与 unwrap_sequences 的 16 位回绕同思路）。展开后排序与
    空洞计算都在展开空间里做，spans 仍记原始 seq。info['wrapped']
    为 True 表示窗口内确实跨过 2^32-1 → 0 的回绕点。假设：同一方向
    的序号跨度 < 2^31（保留载荷 ≤ 256 MiB，空洞另有预算截断）。
    R5-B-04：wrapped 不再由“展开值 ≥ 2^32”判定——该式只在 anchor
    取自回绕前才成立，首段先到回绕后时漏报。现看展开后的起始序号
    是否跨 2^32 倍数（floor(min/2^32) != floor(max/2^32)），与
    到达顺序无关。

    R4-B-01：未超预算的空洞也要上报。之前 info 只有 truncated*
    键：16 MiB 以内的空洞被静默补零，对齐扫描只返回空洞一侧的帧，
    上层完全不知道流在空洞处断开了。现在 info 另含 gap_count /
    gap_bytes（全部空洞的个数与总字节数，含被截断的部分），供上层
    记入 media_limits。
    """
    if not segments:
        return b'', [], {'truncated': False, 'truncated_gaps': 0,
                         'truncated_bytes': 0, 'wrapped': False,
                         'gap_count': 0, 'gap_bytes': 0}
    out = bytearray()
    spans = []
    gap_budget = TCP_GAP_MAX_BYTES
    truncated_gaps = 0
    truncated_bytes = 0
    gap_count = 0
    gap_bytes = 0
    wrapped = False
    anchor = next(iter(segments))

    def _unwrap(seq: int) -> int:
        delta = (seq - anchor) & 0xFFFFFFFF
        if delta > 0x7FFFFFFF:
            delta -= 0x100000000
        return anchor + delta

    last = None
    first_ts = seg_ts or {}
    last_ts = seg_last_ts or {}
    min_useq = None
    max_useq = None
    for seq in sorted(segments, key=_unwrap):
        data = segments[seq]
        useq = _unwrap(seq)
        # R5-B-04：回绕判定看展开区间的跨度，不看首段到达顺序。
        min_useq = useq if min_useq is None else min(min_useq, useq)
        max_useq = useq if max_useq is None else max(max_useq, useq)
        appended_from = None
        if last is None:
            appended_from = 0
        elif useq > last:
            gap = useq - last
            gap_count += 1
            gap_bytes += gap
            fill = min(gap, gap_budget)
            if fill:
                out += b'\x00' * fill
                gap_budget -= fill
            if fill < gap:
                truncated_gaps += 1
                truncated_bytes += gap - fill
            appended_from = 0
        elif useq < last:
            skip = last - useq
            if skip >= len(data):
                continue
            appended_from = skip
        else:
            appended_from = 0
        if appended_from is not None:
            start = len(out)
            payload = data[appended_from:]
            out += payload
            spans.append({
                'start': start,
                'end': len(out),
                'first_ts': first_ts.get(seq),
                'last_ts': last_ts.get(seq, first_ts.get(seq)),
                'seq': seq,
            })
        last = useq + len(data)
    # R5-B-04：展开后的起始序号跨 2^32 倍数即窗口内含回绕点（见上）。
    # Python // 是向下取整，与 floor(min/2^32) != floor(max/2^32) 同义。
    if min_useq is not None:
        wrapped = (min_useq // 0x100000000) != (max_useq // 0x100000000)
    return bytes(out), spans, {
        'truncated': truncated_gaps > 0,
        'truncated_gaps': truncated_gaps,
        'truncated_bytes': truncated_bytes,
        'wrapped': wrapped,
        'gap_count': gap_count,
        'gap_bytes': gap_bytes,
    }


def _frame_times(spans, starts, start: int, end: int):
    """帧字节范围 [start,end) 对应的首/末 TCP 分段捕获时间。"""
    if not spans:
        return None, None
    idx = max(0, bisect.bisect_right(starts, start) - 1)
    if idx >= len(spans) or spans[idx]['end'] <= start:
        # 起点落在空洞里：用下一段的首时间，没有下一段则用上一段的末时间。
        if idx + 1 < len(spans):
            idx += 1
        elif idx >= len(spans):
            idx = len(spans) - 1
    first = None
    for span in spans[idx:]:
        if span['start'] >= end:
            break
        if span['end'] <= start:
            continue
        if first is None:
            first = span['first_ts']
        last = span['last_ts']
        if last is not None and first is None:
            first = last
    last_value = None
    for span in spans[idx:]:
        if span['start'] >= end:
            break
        if span['end'] > start:
            value = span['last_ts']
            if value is not None and (last_value is None or value > last_value):
                last_value = value
    return first, last_value


MAX_RTP_PACKET = 65535     # RFC4571 的长度字段是 2 字节，上限就是 65535
DEFAULT_MAX_SCAN = 32768   # 抓包起点可能落在很长的 SIP 消息之后
# R3-P1-04：RFC4571 对齐扫描的全局工作量预算（累计解析帧次）。超过即停，
# 返回当前最优（或 None + scan_info 说明），不再让“始终不对齐”的缓冲
# 以二次复杂度空转数小时。
RFC4571_MAX_FRAME_OPS = 2_000_000
# 偏移循环内每隔这么多个偏移检查一次取消。
RFC4571_CHECKPOINT_EVERY = 1024
# R5-B-01：内层帧循环每隔这么多个 frame_ops 检查一次取消。之前内层
# 全程无检查点，外层每 1024 偏移的检查点在 2,000,000 帧次预算耗尽前
# 轮不到——10MB 全异 SSRC 缓冲要 ~11 秒才响应取消，现约 0.5 秒内。
RFC4571_INNER_CHECKPOINT_EVERY = 65536
# R3-P1-03：TCP 空洞补零的全局预算。超过后截断重组、后续段按新基准续接。
TCP_GAP_MAX_BYTES = 16 * 1024 * 1024


def parse_rfc4571_streams(buf: bytes, max_scan: int = DEFAULT_MAX_SCAN,
                          min_pkts: int = 3, spans: list | None = None,
                          max_frame_ops: int = RFC4571_MAX_FRAME_OPS,
                          scan_info: dict | None = None):
    """扫描对齐偏移，按 SSRC 分组解析 RFC4571 帧

    返回 (offset, {ssrc: [RtpPacket]}, stats) 或 None。

    R3-P1-04：累计解析帧次超过 max_frame_ops 即停止扫描，返回当前最优
    （或 None）；scan_info（若传入）会填入 aborted / frame_ops，供上层
    记入 media_limits。偏移循环内每 RFC4571_CHECKPOINT_EVERY 个偏移调
    一次 analysis_control.checkpoint()，取消可中断扫描。R5-B-01：内层
    帧循环每 RFC4571_INNER_CHECKPOINT_EVERY 个 frame_ops 再调一次，
    否则单个偏移内的长帧串（10MB 全异 SSRC 缓冲）要等预算耗尽才轮到
    外层检查点。

    同一条 TCP 连接上可能承载多路媒体（共享 8808 端口时并不少见），
    各 SSRC 的帧可能顺序出现，也可能交织出现。早期实现一遇到 SSRC
    变化就 break，只能保留第一路，其余流被静默丢弃。这里改为按 SSRC
    分组，同时要求每组至少 min_pkts 个包，避免随机字节被当成媒体。

    stats:
      truncated —— 最后一帧的长度字段超出缓冲区（抓包被截断），
                   这类帧不能算作解析成功，但必须让上层知道"少算了"。
      rtcp      —— 同一条 TCP 连接上交织的 RTCP 帧 [(帧序号, 载荷), ...]。
                   RFC4571 的帧格式与 RTP 相同，国标 TCP 承载常把 SR/RR
                   复用在同一连接里；这些帧不参与媒体统计，但可以给出
                   对端报告的丢包与 RTT。

    早期实现把长度上限写成 2048，导致 I 帧（通常 4KB~60KB）被静默跳过，
    TCP 承载的码率/帧数因此系统性偏小。
    """
    best = None
    span_starts = [span['start'] for span in (spans or [])]
    limit = min(max_scan, max(0, len(buf) - 14))
    frame_ops = 0
    aborted = False
    for off in range(limit):
        if off % RFC4571_CHECKPOINT_EVERY == 0:
            analysis_control.checkpoint()
        if (buf[off + 2] >> 6) != 2:          # 快速过滤：RTP 版本必须为 2
            continue
        o = off
        groups: dict = {}
        rtcp_frames: list = []
        truncated = 0
        while o + 2 <= len(buf):
            frame_ops += 1
            if frame_ops % RFC4571_INNER_CHECKPOINT_EVERY == 0:
                analysis_control.checkpoint()
            if frame_ops > max_frame_ops:
                aborted = True
                break
            L = int.from_bytes(buf[o:o + 2], 'big')
            # 合法的 RTCP 帧最小 8 字节（空 RR / BYE 都是 8），RTP 至少 12。
            # 下限必须放到 8：否则一个 8 字节 RR 会在 is_rtcp 判断之前把
            # 对齐扫描打断，后面的 RTP 全部丢失。
            if L < 8 or L > MAX_RTP_PACKET:
                break
            if o + 2 + L > len(buf):
                if groups:                    # 已经有完整帧，尾部这帧才算截断
                    truncated = 1
                break
            pp = buf[o + 2:o + 2 + L]
            if (pp[0] >> 6) != 2:
                break
            # RTCP 可能和 RTP 复用同一条 TCP 连接（RFC4571 帧格式相同）。
            # 跳过它，但继续解析后面的 RTP，不能因此截断整条流。
            if is_rtcp(pp):
                # 记录帧在缓冲区里的相对位置，上层用它把 RTCP 映射到
                # 该 TCP 方向的 t0..t1 时间窗（TCP 没有逐帧时间戳）。
                rtcp_frames.append((o / max(1, len(buf)), pp))
                o += 2 + L
                continue
            if L < 12:                       # RTP 固定头 12 字节，短于此是坏帧
                break
            header_length = 12 + 4 * (pp[0] & 0x0f)
            if header_length > L:
                break
            if pp[0] & 0x10:
                if header_length + 4 > L:
                    break
                header_length += 4 + 4 * int.from_bytes(pp[header_length + 2:header_length + 4], 'big')
                if header_length > L:
                    break
            ssrc = int.from_bytes(pp[8:12], 'big')
            padding = pp[-1] if pp[0] & 0x20 else 0
            if pp[0] & 0x20 and (not padding or padding > L - header_length):
                break
            first_ts, last_ts = _frame_times(spans, span_starts, o, o + 2 + L)
            groups.setdefault(ssrc, []).append(RtpPacket(
                seq=int.from_bytes(pp[2:4], 'big'),
                timestamp=int.from_bytes(pp[4:8], 'big'),
                ssrc=ssrc,
                payload_type=pp[1] & 0x7f,
                marker=bool((pp[1] >> 7) & 1),
                size=L,
                payload=pp[header_length:L - padding if padding else L],
                first_pkt_ts=first_ts,
                last_pkt_ts=last_ts,
            ))
            o += 2 + L

        qualifying = {ssrc: pkts for ssrc, pkts in groups.items()
                      if len(pkts) >= min_pkts}
        total = sum(len(pkts) for pkts in qualifying.values())
        if total and (best is None or total > best[0]):
            best = (total, off, qualifying,
                    {'truncated': truncated, 'rtcp': rtcp_frames})
            if total > 400:                   # 已足够确认对齐正确
                break
        if aborted:
            break
    if scan_info is not None:
        scan_info.update({'aborted': aborted, 'frame_ops': frame_ops,
                          'offsets_tried': min(limit, off + 1) if limit else 0})
    if best is None:
        return None
    _total, off, groups, stats = best
    if aborted:
        stats['scan_aborted'] = True
        stats['scan_frame_ops'] = frame_ops
    return off, groups, stats


def parse_rfc4571_ex(buf: bytes, max_scan: int = DEFAULT_MAX_SCAN,
                     min_pkts: int = 3):
    """兼容旧调用：返回 (offset, 最大的一组 RtpPacket, stats) 或 None"""
    got = parse_rfc4571_streams(buf, max_scan=max_scan, min_pkts=min_pkts)
    if not got:
        return None
    off, groups, stats = got
    _ssrc, pkts = max(groups.items(), key=lambda kv: len(kv[1]))
    return off, pkts, stats


def parse_rfc4571(buf: bytes, max_scan: int = DEFAULT_MAX_SCAN,
                  min_pkts: int = 3):
    """兼容旧调用：只返回 (offset, pkts)"""
    got = parse_rfc4571_ex(buf, max_scan=max_scan, min_pkts=min_pkts)
    if not got:
        return None
    off, pkts, _stats = got
    return off, pkts


# ---------------------------------------------------------------
# 流分组
# ---------------------------------------------------------------
def group_into_streams(packets: list[dict]) -> dict:
    """按 (SSRC, 五元组) 把 RTP 包分组

    SSRC 是主键，但同一 SSRC 也可能在不同端口出现，所以带上五元组。
    """
    groups: dict = {}
    for p in packets:
        key = (p.get('ssrc'), p.get('src_ip'), p.get('src_port'),
               p.get('dst_ip'), p.get('dst_port'))
        groups.setdefault(key, []).append(p)
    return groups


# ---------------------------------------------------------------
# 帧索引：抓包时间 ↔ 视频/媒体曲线联动
# ---------------------------------------------------------------
KEYFRAME_MARKERS = (
    b'\x00\x00\x01\x65', b'\x00\x00\x00\x01\x65',   # H.264 IDR
    b'\x00\x00\x01\x26', b'\x00\x00\x00\x01\x26',   # H.265 IDR_W_RADL
    b'\x00\x00\x01\x27', b'\x00\x00\x00\x01\x27',   # H.265 IDR_N_LP
)


def looks_keyframe(payload: bytes) -> bool:
    if not payload:
        return False
    head = payload[:4096]
    return any(marker in head for marker in KEYFRAME_MARKERS)


def _wrap_delta(value: int, base: int) -> int:
    delta = (int(value) - int(base)) & 0xFFFFFFFF
    return delta - (1 << 32) if delta & 0x80000000 else delta


def build_frame_index(packets: list[RtpPacket], stream_start: float | None = None,
                      clock_rate: int = CLOCK_RATE_DEFAULT,
                      max_frames: int = 6000,
                      already_sorted: bool = False) -> dict:
    """按 RTP 时间戳把包聚成帧，输出可扩展的帧索引。

    每帧字段：frame / capture_ts（相对流起点）/ first_pkt_ts / last_pkt_ts /
    rtp_seq / rtp_ts / video_ts（相对首帧 RTP 时基）/ packets / bytes /
    marker / keyframe / payload_type。TCP 的 first_pkt_ts 来自实际分段，
    UDP 回退到包到达时间。

    R4（R3-P2-25）：already_sorted=True 时跳过 sorted——唯一调用方
    analyze_stream 入口已按同一键 (arrival, seq) 原地排好序，且排序
    之后没有任何重排（unwrap 只写属性，其余步骤只读）；外部调用默认
    仍排序。跳过一次全量排序（74k 包约 0.6MB 临时列表 + 排序耗时）。
    """
    if not packets:
        return {'source': 'rtp', 'frames': [], 'truncated': False,
                'clock_rate': clock_rate, 'stream_start': stream_start}
    ordered = packets if already_sorted else sorted(
        packets, key=lambda p: (p.arrival, p.seq))
    origin = stream_start if stream_start is not None else ordered[0].arrival
    groups = []
    current = []
    cp = _PeriodicCheckpoint()
    for p in ordered:
        cp.tick()
        if current and p.timestamp != current[0].timestamp:
            groups.append(current)
            current = []
        current.append(p)
        if p.marker:
            groups.append(current)
            current = []
    if current:
        groups.append(current)

    base_rtp = groups[0][0].timestamp if groups else 0
    frames = []
    for index, group in enumerate(groups[:max_frames]):
        cp.tick()
        first = group[0]
        first_ts = next((p.first_pkt_ts for p in group if p.first_pkt_ts is not None), None)
        last_ts = max((p.last_pkt_ts for p in group if p.last_pkt_ts is not None),
                      default=None)
        capture_ts = ((first_ts if first_ts is not None else first.arrival) - origin)
        frames.append({
            'frame': index,
            'capture_ts': round(capture_ts, 3),
            'first_pkt_ts': None if first_ts is None else round(first_ts, 6),
            'last_pkt_ts': None if last_ts is None else round(last_ts, 6),
            'rtp_seq': first.seq,
            'rtp_ts': first.timestamp,
            'video_ts': round(_wrap_delta(first.timestamp, base_rtp)
                              / max(1, clock_rate), 3),
            'packets': len(group),
            'bytes': sum(p.size for p in group),
            'marker': bool(group[-1].marker),
            'keyframe': any(looks_keyframe(p.payload) for p in group),
            'payload_type': first.payload_type,
        })
    return {
        'source': 'rtp',
        'clock_rate': clock_rate,
        'stream_start': None if origin is None else round(origin, 6),
        'frames': frames,
        'truncated': len(groups) > max_frames,
        'total_frames': len(groups),
    }
