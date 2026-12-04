#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
会话重建（M05 核心）

从 SIP 消息流还原业务会话、Dialog、事务。

设计原则（PRD 反复强调的）：
1. Dialog 由 Call-ID + From-Tag + To-Tag 确定，不是只看 Call-ID
   —— 同一 Call-ID 下的 INVITE 和 BYE 属于同一 Dialog，
      但同一 Call-ID 可能有多个事务
2. 信令状态与媒体状态**分开判定**
   —— SIP 200 OK 不代表媒体通了，更不代表用户看到了画面
3. 指标算不出来就留 None，绝不填 0
4. 区分"观察到的序列号缺口"与"确认丢包"
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .sip_parser import SipInfo, make_dialog_key


@dataclass
class DialogInfo:
    """一个 SIP Dialog"""
    key: str
    call_id: str
    from_tag: str = ''
    to_tag: str = ''
    method: str = ''

    invite_time: float | None = None
    provisional_time: float | None = None
    answer_time: float | None = None
    ack_time: float | None = None
    bye_time: float | None = None
    end_time: float | None = None

    final_code: int | None = None
    final_cseq: int | None = None
    # S-08：401/407 摘要认证挑战不是终态，只记挑战码/时间，不定终态；
    # 同 Dialog 只有挑战、无后续终态时，循环结束后回落为该挑战码。
    challenged_code: int | None = None
    challenged_time: float | None = None
    request_count: int = 0
    response_count: int = 0
    retransmissions: int = 0

    messages: list = field(default_factory=list)
    sdp_offer: dict | None = None
    sdp_answer: dict | None = None
    sdp_offer_packet: int | None = None
    sdp_answer_packet: int | None = None
    source_ip: str = ''
    destination_ip: str = ''
    device_id: str = ''
    # R3-P2-01 / R3-P2-03：归属口径的提示（如无 To-Tag 终态被并入首腿、
    # 共享重传只记首腿）。build_sessions 会抄进会话 notes，随报告落地。
    notes: list = field(default_factory=list)


@dataclass
class SessionInfo:
    """一次业务会话（一次点播）"""
    device_id: str = ''
    channel_id: str = ''
    session_type: str = 'live'

    initiator_ip: str = ''
    receiver_ip: str = ''
    initiator_id: str = ''
    receiver_id: str = ''

    start_time: float | None = None
    end_time: float | None = None

    dialogs: list = field(default_factory=list)
    media_stream_keys: list = field(default_factory=list)

    # 分层状态（初始都是 unknown，由后续判定）
    signal_status: str = 'unknown'
    final_code: int | None = None       # INVITE 的最终响应码
    media_status: str = 'unknown'
    end_reason: str = 'unknown'

    # 耗时指标（None 表示无法计算）
    invite_latency: float | None = None
    sdp_negotiation_latency: float | None = None
    first_media_latency: float | None = None
    signal_to_first_media: float | None = None
    media_duration: float | None = None
    total_duration: float | None = None
    first_keyframe_latency: float | None = None

    negotiated_ip: str = ''
    negotiated_port: int | None = None
    negotiated_transport: str = ''
    subject_ssrc: str = ''
    sdp_ssrc: str = ''
    sdp_offer_ssrc: str = ''   # INVITE offer 的 SDP y=（与 answer 的 y= 比较用）
    subject_packet: int | None = None
    sdp_ssrc_packet: int | None = None
    # SDP-003 要同时关联 offer（INVITE）与 answer（200 OK）两条报文：
    # offer 包号单独留一份（分叉腿从共享 INVITE 借）。
    sdp_offer_packet: int | None = None

    # 媒体关联方式：exact（SSRC 对上）/ mixed / weak（仅端口时间）/
    # none（没关联到流）。决定前端如何展示证据强度。
    link_mode: str = 'none'

    call_ids: list = field(default_factory=list)
    notes: list = field(default_factory=list)


# ---------------------------------------------------------------
# 1. 按消息归并 Dialog
# ---------------------------------------------------------------
def build_dialogs(messages: list[SipInfo]) -> list[DialogInfo]:
    """按 (Call-ID, 排序 tag 对) 归并 Dialog

    分叉（forking）下一个 Call-ID 会对应多个 Dialog：平台向多个设备
    发 INVITE，各自回不同 To-Tag 的终态。旧实现按 Call-ID 分组、每组
    只取首个非空 To-Tag，会把两腿合并成一个 Dialog，另一腿的终态
    （如 486）就此丢失。

    归并规则：
      * 带双 tag 的报文按 dialog_key（Call-ID + 排序后的 From/To-Tag
        对）认领，各成一个 Dialog；同一对话内双向 tag 对相同
        （RFC 3261 §12），主叫 INVITE 与被叫 BYE / MESSAGE / INFO
        落在同一桶，不再被拆成两个 Dialog；
      * 任一 tag 为空的报文（初始 INVITE、重传、无 To-Tag 的 1xx）
        先挂在“待认领”组，再并入该 Call-ID 下首个出现的 Dialog——
        它们是分叉前的共享报文，不专属于任一腿；
      * 同一 Dialog 内 tag 对不变，所以 INVITE 重传（无 To-Tag）与
        re-INVITE（带同一 tag 对）都不会误拆出新 Dialog；
      * 全程无任何响应（只有 INVITE）时，“待认领”组自成一个
        tag 对为空的 Dialog，保持“只有 INVITE 也算一场未完成会话”。
    """
    by_callid: dict[str, list[SipInfo]] = defaultdict(list)
    for m in messages:
        if m.call_id:
            by_callid[m.call_id].append(m)

    dialogs: list[DialogInfo] = []

    for call_id, msgs in by_callid.items():
        msgs.sort(key=lambda x: (x.timestamp, x.packet_number))

        # 按排序 tag 对分桶；任一 tag 为空的进“待认领”组。
        # M-04：tag 对分桶同时修掉了旧注释担心的 Call-ID 被不同主叫
        # 复用串腿的问题（不同 From-Tag → 不同 tag 对 → 不同桶）。
        buckets: dict[str, list[SipInfo]] = defaultdict(list)
        pending: list[SipInfo] = []
        key_order: list[str] = []
        for m in msgs:
            if not m.from_tag or not m.to_tag:
                pending.append(m)
                continue
            k = m.dialog_key()
            if k not in key_order:
                key_order.append(k)
            buckets[k].append(m)

        if not key_order:
            # 没有任何带双 tag 的报文：整组就是一个未建立的 Dialog。
            key_order = [make_dialog_key(call_id, '', '')]

        # R3-P2-01：待认领组里若有无 To-Tag 的非 1xx 终态响应（401/407
        # 摘要挑战不算终态，见 S-08），它会被并入首腿；首腿若已有终态，
        # 该响应按“首个终态定死”被忽略，分叉里某一腿的拒绝会静默消失。
        # 报文本身无法区分归属，无完美解法，至少在首腿记一条 note。
        pending_finals = [m for m in pending
                          if not m.is_request and m.status_code is not None
                          and 200 <= m.status_code <= 699
                          and m.status_code not in (401, 407)]
        # R3-P2-03：待认领组里若有共享请求重传（同 branch 同 CSeq 再次
        # 出现），重传计数只记在首腿；后腿的 0 不是“无重传”，要注明。
        _seen_tx: dict = {}
        pending_retrans = False
        for m in pending:
            if m.is_request:
                tk = m.transaction_key()
                _seen_tx[tk] = _seen_tx.get(tk, 0) + 1
                if _seen_tx[tk] > 1:
                    pending_retrans = True

        for i, key in enumerate(key_order):
            own_bucket = buckets.get(key, [])
            bucket = own_bucket
            if i == 0:
                # 分叉前的共享报文挂在首个 Dialog 上：邀请、重传与
                # 无 To-Tag 的临时响应都属于这次呼叫的起点。
                bucket = sorted(pending + bucket,
                                key=lambda x: (x.timestamp, x.packet_number))
            if not bucket:
                continue
            from_tag, to_tag = _dialog_tags(bucket)
            d = _build_one_dialog(call_id, from_tag, to_tag, bucket)
            if i == 0:
                if pending_finals:
                    own_final = any(not m.is_request and m.status_code is not None
                                    and 200 <= m.status_code <= 699
                                    and m.status_code not in (401, 407)
                                    for m in own_bucket)
                    if own_final:
                        codes = '、'.join(str(m.status_code) for m in pending_finals)
                        d.notes.append(
                            '无 To-Tag 的终态响应（%s）无法归属到分叉腿，已并入'
                            '本腿且未改变本腿终态；被拒绝的点播可能因此未被'
                            '单独记为失败' % codes)
            elif pending_retrans:
                d.notes.append('共享报文的重传只记首腿，本腿重传数为 0 '
                               '不代表无重传')
            dialogs.append(d)

    dialogs.sort(key=lambda d: (d.invite_time or d.messages[0].timestamp
                                if d.messages else 0))
    return dialogs


def _dialog_tags(msgs: list[SipInfo]) -> tuple[str, str]:
    """从一组同 tag 对的报文推导 (from_tag, to_tag)。

    from_tag 取桶内首条 INVITE 请求的 From-Tag（主叫侧）；to_tag 取
    tag 对中另一侧。无 INVITE 时退回组内首个非空 From-Tag；全程无
    响应时 to_tag 为空，与旧行为一致。
    """
    from_tag = ''
    for m in msgs:
        if m.method == 'INVITE' and m.is_request and m.from_tag:
            from_tag = m.from_tag
            break
    if not from_tag:
        for m in msgs:
            if m.from_tag:
                from_tag = m.from_tag
                break
    tags = sorted({t for m in msgs for t in (m.from_tag, m.to_tag) if t})
    to_tag = next((t for t in tags if t != from_tag), '')
    return from_tag, to_tag


def _build_one_dialog(call_id: str, from_tag: str, to_tag: str,
                      msgs: list[SipInfo]) -> DialogInfo:
    """把已分好桶的一组报文归纳成一个 Dialog（统计 + 关键时间点）。"""
    # 与 SipInfo.dialog_key() 保持同一构造：tag 排序后再拼。
    # 否则请求（To-Tag 为空）与响应算出的键不同，SIP 消息永远回填不上 dialog_id。
    d = DialogInfo(key=make_dialog_key(call_id, from_tag, to_tag),
                   call_id=call_id, from_tag=from_tag, to_tag=to_tag)
    d.messages = msgs

    # 统计
    seen_branches: dict[str, int] = {}
    for m in msgs:
        if m.is_request:
            d.request_count += 1
            if not d.method:
                d.method = m.method
            # 重传：同 branch 同 CSeq 再次出现
            tk = m.transaction_key()
            seen_branches[tk] = seen_branches.get(tk, 0) + 1
            if seen_branches[tk] > 1:
                d.retransmissions += 1
        else:
            d.response_count += 1
            # 只有响应、没有请求报文的 Dialog（如分叉后到的腿、抓包从
            # 对话中间开始）：方法从 CSeq 取，否则 build_sessions 会
            # 把它当成非 INVITE Dialog 跳过，整条腿直接消失。
            # 注：解析器已按 CSeq 给响应填过 method（sip_parser.py），
            # 此处是双保险；M-02：首条响应的 CSeq 方法未必是 INVITE
            # （如首条是 BYE 的 200 OK），循环结束后再扫一遍补正。
            if not d.method and m.cseq_method:
                d.method = m.cseq_method

        # 关键时间点
        if m.method == 'INVITE' and m.is_request:
            if d.invite_time is None:
                d.invite_time = m.timestamp
                d.source_ip = m.source_ip
                d.destination_ip = m.destination_ip
                if m.sdp:
                    d.sdp_offer = m.sdp.to_dict()
                    d.sdp_offer_packet = m.packet_number
                # 从 To 头取设备 ID
                d.device_id = _uri_id(m.headers.get('to', ''))
        elif m.method == 'INVITE' and not m.is_request:
            if m.status_code is not None and 100 <= m.status_code < 200:
                if d.provisional_time is None:
                    d.provisional_time = m.timestamp
            elif m.status_code is not None and 200 <= m.status_code <= 699:
                if m.status_code in (401, 407):
                    # S-08：摘要认证挑战不是终态——只记挑战，不写
                    # answer_time/final_code；同 Dialog 后续的 2xx 或
                    # 其他终态再定终态。只剩挑战时循环结束后回落。
                    if d.challenged_code is None:
                        d.challenged_code = m.status_code
                        d.challenged_time = m.timestamp
                elif d.answer_time is None:
                    d.answer_time = m.timestamp
                    d.final_code = m.status_code
                    d.final_cseq = m.cseq_number
                    if m.sdp:
                        d.sdp_answer = m.sdp.to_dict()
                        d.sdp_answer_packet = m.packet_number
                elif (200 <= m.status_code < 300
                        and d.final_code is not None
                        and 200 <= d.final_code < 300 and m.sdp
                        and m.cseq_number is not None
                        and d.final_cseq is not None
                        and m.cseq_number > d.final_cseq):
                    # M-13：re-INVITE 的 2xx 带新 SDP 时刷新协商参数；
                    # 终态码与接通时间不动（首个 2xx 已定）。
                    d.sdp_answer = m.sdp.to_dict()
                    d.sdp_answer_packet = m.packet_number
        elif m.method == 'ACK' and m.is_request:
            if d.ack_time is None:
                d.ack_time = m.timestamp
        elif m.method == 'BYE' and m.is_request:
            if d.bye_time is None:
                d.bye_time = m.timestamp

    # M-02 补正：任一响应的 CSeq 方法为 INVITE 即定为 INVITE，避免
    # 首条响应是 BYE 的 200 OK 时整条腿被误判为非 INVITE 而跳过。
    if d.method != 'INVITE':
        for m in msgs:
            if not m.is_request and m.cseq_method == 'INVITE':
                d.method = 'INVITE'
                break

    # S-08 回落：Dialog 内只有 401/407 挑战、无后续终态时，挑战码
    # 就是终态（仍判失败）；有后续终态时上面已定，此处不覆盖。
    if d.final_code is None and d.challenged_code is not None:
        d.final_code = d.challenged_code
        d.answer_time = d.challenged_time

    d.end_time = msgs[-1].timestamp if msgs else None
    return d


def _uri_id(header: str) -> str:
    import re
    m = re.search(r'sip:([^@;>\s]+)@', header or '')
    if m:
        return m.group(1)
    m = re.search(r'sip:([^@;>\s]+)', header or '')
    return m.group(1) if m else ''


# ---------------------------------------------------------------
# 2. 从 Dialog 归纳业务会话
# ---------------------------------------------------------------
def _origin_invite(siblings: list[DialogInfo],
                    d: DialogInfo) -> SipInfo | None:
    """找一条 INVITE 请求：先看本 Dialog，再看同 Call-ID 的兄弟 Dialog。

    分叉时共享 INVITE 只挂在首个 Dialog 的报文里，其余腿没有自己的
    INVITE；没有它就借兄弟的那条。同一 Call-ID 下只会有一条初始
    INVITE（重传算同一条事务），所以取首条即可。
    """
    for cand in [d, *[s for s in siblings if s is not d]]:
        for m in cand.messages:
            if m.method == 'INVITE' and m.is_request:
                return m
    return None


def build_sessions(dialogs: list[DialogInfo],
                   messages: list[SipInfo]) -> list[SessionInfo]:
    """一个 INVITE Dialog = 一次点播业务会话

    分叉出的每个 INVITE Dialog 各成一场会话（共享 INVITE，各有终态）。
    非 INVITE 的 Dialog（REGISTER/MESSAGE/SUBSCRIBE 等）不构成点播会话，
    除非能明确关联到某个 INVITE 会话。
    """
    sessions: list[SessionInfo] = []

    # 同一 Call-ID 下的分叉腿共享同一条 INVITE：它只挂在首个 Dialog
    # 的报文里，其余腿要从兄弟 Dialog 借这条 INVITE 的发起信息
    # （时间、SDP offer、设备 ID、Subject SSRC），否则后到的腿
    # 连开始时间与协商参数都没有。
    by_callid: dict[str, list[DialogInfo]] = defaultdict(list)
    for d in dialogs:
        by_callid[d.call_id].append(d)

    for d in dialogs:
        if d.method != 'INVITE':
            continue

        origin = _origin_invite(by_callid.get(d.call_id, []), d)
        invite_time = (d.invite_time if d.invite_time is not None
                       else (origin.timestamp if origin else None))
        # M-01：后腿 Dialog 行也补上借来的 INVITE 时间（会话层之前
        # 已借补 start_time，Dialog 层入库时 invite_time 仍是空）。
        if d.invite_time is None and invite_time is not None:
            d.invite_time = invite_time

        s = SessionInfo()
        s.dialogs.append(d)
        # R3-P2-01 / R3-P2-03：Dialog 归属口径的提示抄进会话，随
        # BusinessSession.extra.notes 落库、在报告里可见。
        s.notes.extend(d.notes)
        s.call_ids.append(d.call_id)
        s.final_code = d.final_code
        s.device_id = d.device_id or (
            _uri_id(origin.headers.get('to', '')) if origin else '')
        s.channel_id = s.device_id          # 国标点播通常是通道 ID
        s.initiator_ip = d.source_ip or (origin.source_ip if origin else '')
        s.receiver_ip = d.destination_ip or (
            origin.destination_ip if origin else '')
        s.start_time = invite_time

        # 从 INVITE 的 From/To 判断发起方 ID
        if origin is not None:
            s.initiator_id = _uri_id(origin.headers.get('from', ''))
            s.receiver_id = _uri_id(origin.headers.get('to', ''))

        # 协商参数
        # 关键：国标 TCP 模式下，offer 给的是"我方监听端口"（如 8808），
        # answer 常回 m=video 9 + setup:active，表示"由我主动连你的 8808"。
        # 所以端口要优先用 offer，不能只看 answer，否则永远匹配不到实际连接。
        offer = d.sdp_offer or {}
        if not offer and origin is not None and origin.sdp:
            offer = origin.sdp.to_dict()
        answer = d.sdp_answer or {}
        sdp = answer or offer
        if sdp:
            s.negotiated_ip = (answer.get('connection_address')
                               or offer.get('connection_address') or '')
            offer_media = (offer.get('media') or [{}])[0]
            answer_media = (answer.get('media') or [{}])[0]
            offer_port = offer_media.get('port')
            answer_port = answer_media.get('port')

            # answer 端口为 0 或 9 是"被动/主动连接"的占位值，不是真实监听端口
            if answer_port and answer_port > 9:
                s.negotiated_port = answer_port
            elif offer_port and offer_port > 9:
                s.negotiated_port = offer_port
            else:
                s.negotiated_port = answer_port or offer_port

            is_tcp = bool(answer.get('is_tcp') or offer.get('is_tcp'))
            s.negotiated_transport = 'TCP' if is_tcp else 'UDP'
            s.sdp_ssrc = (answer.get('y_ssrc') or offer.get('y_ssrc') or '')
            # offer 的 y= 单独留一份，供 SDP-003 比较“同一会话内 offer
            # 与 answer 的 y= 是否一致”（§6.1：SSRC 由本域产生并经
            # INVITE 发给设备，设备在 200 OK 中携带此值）。
            s.sdp_offer_ssrc = offer.get('y_ssrc') or ''
            if s.sdp_ssrc:
                # SSRC 来自 answer 时指向 answer 包，否则指向 offer 包；
                # 分叉腿借共享 INVITE 的 offer 时，offer 包号也从那条借。
                s.sdp_ssrc_packet = (
                    d.sdp_answer_packet if answer.get('y_ssrc')
                    else (d.sdp_offer_packet
                          or (origin.packet_number if origin else None)))
                # SDP-003 的 related_packet_ids 要同时含 offer 与
                # answer：offer 包号单独留一份，借法与上面一致。
                s.sdp_offer_packet = (
                    d.sdp_offer_packet
                    or (origin.packet_number if origin else None))

        # Subject 里的媒体流序列号（附录 K/L），不是 SSRC，任何规则
        # 不得拿它与 SDP y= 比较。字段名 subject_ssrc 保留（DB 列与
        # 前端在用，改名不在本轮），存的是序列号。
        # 分叉腿自己的报文里没有 INVITE，用共享的那条。
        if origin is not None and origin.subject:
            parts = origin.subject.split(',')
            if parts:
                seg = parts[0].split(':')
                if len(seg) >= 2:
                    s.subject_ssrc = seg[1].strip()
                    s.subject_packet = origin.packet_number

        # ---- 耗时计算（None 安全） ----
        if invite_time is not None and d.answer_time is not None:
            s.invite_latency = round(d.answer_time - invite_time, 3)
        if d.provisional_time is not None and d.answer_time is not None:
            s.sdp_negotiation_latency = round(d.answer_time - d.provisional_time, 3)

        # ---- 信令状态 ----
        s.signal_status = _judge_signal(d)

        # ---- 结束原因 ----
        if d.bye_time is not None:
            s.end_time = d.bye_time
            # BYE 是否有最终响应
            has_final = any(x.method == 'BYE' and not x.is_request
                            and x.status_code is not None and 200 <= x.status_code < 300
                            for x in d.messages)
            s.end_reason = 'normal' if has_final else 'abnormal'
            if not has_final:
                s.notes.append('抓包中未观察到 BYE 成功响应')
        elif d.answer_time is not None:
            if d.final_code is not None and 300 <= d.final_code < 400:
                # M-09：3xx 是重定向不是拒绝，终态未跟进。
                s.end_reason = 'redirected'
            elif d.final_code == 487:
                # M-09：487 是主叫取消，不是被拒绝。
                s.end_reason = 'cancelled'
            elif d.final_code is not None and 300 <= d.final_code <= 699:
                # 终态拒绝（4xx–6xx，487 除外）：会话已经终结，不是“仍在进行”；
                # 不写“仍在进行”note，也不触发 session_cut_end 警告。
                s.end_reason = 'rejected'
            else:
                s.end_reason = 'capture_ended'
                s.notes.append('抓包结束时会话仍在进行（未见 BYE），需确认抓包范围')
            s.end_time = d.end_time
        else:
            s.end_reason = 'unknown'

        if s.start_time is not None and s.end_time is not None:
            s.total_duration = round(s.end_time - s.start_time, 3)

        sessions.append(s)

    sessions.sort(key=lambda x: x.start_time or 0)
    return sessions


def _judge_signal(d: DialogInfo) -> str:
    """判定信令层状态

    成功：观察到 2xx 最终响应（ACK 可能未被抓到）
    失败：有 3xx-6xx 最终响应
    不完整：只有 INVITE 没响应，或只有临时响应
    """
    if d.final_code is None:
        if d.provisional_time is not None:
            return 'incomplete'
        return 'incomplete' if d.invite_time is not None else 'unknown'
    if 200 <= d.final_code < 300:
        return 'success'
    return 'failed'


# ---------------------------------------------------------------
# 3. 关联媒体流到会话
# ---------------------------------------------------------------
def link_media(sessions: list[SessionInfo], streams: list[dict]) -> None:
    """把 RTP 流关联到业务会话

    匹配优先级（从严到宽，避免误关联）：
    1. SSRC 完全一致（SDP y=）
    2. 传输五元组匹配协商的 IP:端口
    3. 时间窗重叠 + 同方向
    """
    # 一条流只能归属一个会话：先全局算分，再按分数贪心分配
    claims: list = []      # (score, session_idx, stream_idx)

    for si, s in enumerate(sessions):
        for ti, st in enumerate(streams):
            score = _match_score(s, st)
            if score >= 40:
                claims.append((score, si, ti))

    claims.sort(key=lambda x: -x[0])
    assigned_streams = set()
    per_session: dict = {}
    per_session_exact: dict = {}   # 其中哪些是 SSRC 精确匹配
    for score, si, ti in claims:
        if ti in assigned_streams:
            continue
        # SSRC 精确匹配不限数量；弱关联最多补 1 条，
        # 否则同一端口上的无关流会被硬塞给同一个会话（实测会把 8 条
        # 互不相关的流全归到一路点播，导致结论失真）
        exact = score >= SSRC_EXACT_SCORE
        if si in per_session:
            if not exact and len(per_session[si]) >= 1:
                continue
            if exact and len(per_session[si]) >= 8:
                continue
        assigned_streams.add(ti)
        per_session.setdefault(si, []).append(ti)
        if exact:
            per_session_exact.setdefault(si, set()).add(ti)

    for si, s in enumerate(sessions):
        idxs = per_session.get(si, [])
        matched = [(1, streams[ti]) for ti in idxs]

        # ---- 关联方式标记（供前端/报告区分证据强度）----
        exact_ids = per_session_exact.get(si, set())
        s.link_mode = 'exact' if idxs and len(exact_ids) == len(idxs) else (
            'mixed' if exact_ids else ('weak' if idxs else 'none'))

        # ---- 媒体状态 ----
        # 判据只到"抓到并解析出 RTP"这一层。
        # P0 未实现视频解码，不能因为没解出画面就判 undecodable，
        # 那是 P1 的能力边界，需在报告中如实说明。
        if not matched:
            s.media_status = 'no_media'
        else:
            s.media_status = 'received'

        s.media_stream_keys = [id(st) for _sc, st in matched]
        for ti in idxs:
            streams[ti]['link_mode'] = 'exact' if ti in exact_ids else 'weak'

        # ---- 首媒体包耗时 ----
        # 关键约束：媒体首包必须落在会话生命周期内。
        # 若首包晚于 BYE，说明是"BYE 后残留媒体"或"另一轮会话的媒体"，
        # 不能算作本会话的首媒体耗时，否则会得出"首媒体耗时 > 会话时长"的荒谬结果。
        #
        # 只有 SSRC 精确匹配的流才参与耗时指标。端口/时间弱关联只能
        # 说明"附近恰好有媒体"，不能证明它属于本会话；用弱关联流算出的
        # 首包耗时、媒体时长会污染会话结论。
        confirmed = [(1, streams[ti]) for ti in idxs if ti in exact_ids]
        if idxs and not confirmed:
            s.notes.append('仅按端口/时间弱关联到媒体流，未确认 SSRC 归属，'
                           '不计算首媒体耗时与媒体时长')
        if confirmed and s.start_time is not None:
            d = s.dialogs[0] if s.dialogs else None
            session_end = s.end_time
            if session_end is None and d is not None:
                session_end = d.end_time

            starts = [st.get('start_time') for _sc, st in confirmed
                      if st.get('start_time') is not None]
            if not starts:
                continue
            first_ts = min(starts)

            in_window = True
            if session_end is not None and first_ts > session_end:
                in_window = False
                s.notes.append(
                    '媒体首包（%.3fs）晚于会话结束（%.3fs），'
                    '可能是 BYE 后的残留媒体或另一轮会话的流，'
                    '不计入首媒体耗时' % (first_ts, session_end))

            if in_window and first_ts >= s.start_time:
                s.first_media_latency = round(first_ts - s.start_time, 3)
                anchor = (d.ack_time if d.ack_time is not None else d.answer_time) if d else None
                if anchor is not None and first_ts >= anchor:
                    s.signal_to_first_media = round(first_ts - anchor, 3)
                ends = [st.get('end_time') for _sc, st in confirmed
                        if st.get('end_time') is not None and st.get('end_time') >= first_ts]
                s.media_duration = round(max(ends) - first_ts, 3) if ends else None

                # 首个可解码帧：关键帧偏移来自 PS/ES 分析，按 RTP 时间戳
                # 换算成相对流起点的秒数。这是"从 INVITE 到第一个可解码帧"
                # 的近似值；播放器实际显示时间仍无法从单点抓包得知。
                #
                # 必须用产生 first_ts 的那条流：首媒体耗时是按最早那条流算的，
                # 若拿另一条流（例如另一路视频或音频旁路）的关键帧偏移相加，
                # 两根时间轴对不上，结果没有意义。
                for _sc, st in confirmed:
                    if st.get('start_time') != first_ts:
                        continue
                    offset = st.get('keyframe_offset')
                    if offset is not None:
                        s.first_keyframe_latency = round(
                            s.first_media_latency + offset, 3)
                    break
            else:
                # 媒体在会话窗口外，仍记录流但不给耗时指标
                s.media_duration = None

    # ---- 分叉媒体归属口径（B-01）----
    # link_media 是全局贪心独占分配：一条流只能归属一个会话。分叉的两场
    # 会话共享同一条 INVITE、同一份 SDP SSRC，SSRC 精确匹配
    # 的分数相同，先排到的会话会独占这条流，后到的那场分不到精确流。
    # 这不是“后到的腿没有媒体”，而是“同一条流无法同时确证属于两场
    # 会话”——后到的那场如实标注待人工确认，不把弱关联流算成已确认。
    exact_owner: dict = {}   # SSRC -> 先独占到该流的会话下标
    for si, s in enumerate(sessions):
        for ti in per_session_exact.get(si, ()):
            raw = streams[ti].get('ssrc')
            if raw:
                exact_owner.setdefault(raw, si)
    for si, s in enumerate(sessions):
        if per_session_exact.get(si):
            continue
        for want in (s.sdp_ssrc, s.sdp_offer_ssrc):
            if not want:
                continue
            for st in streams:
                if st.get('ssrc') and ssrc_matches(want, st['ssrc']) \
                        and exact_owner.get(st['ssrc']) not in (None, si):
                    # M-01：note 补独占方定位信息（设备 ID / Call-ID），
                    # 否则“另一分叉会话”在多腿场景下无法定位是哪一场。
                    owner = sessions[exact_owner[st['ssrc']]]
                    owner_label = owner.device_id or (
                        owner.call_ids[0] if owner.call_ids else '未知')
                    s.notes.append(
                        '与同一 Call-ID 的另一分叉会话共享 SSRC，媒体流已被'
                        '设备 %s 的会话独占认领，本场未确认媒体归属（按 SSRC + '
                        '时间窗人工复核）' % owner_label)
                    break
            else:
                continue
            break

    return


# SSRC 精确匹配的得分门槛（_match_score 命中 SSRC 时给 10000）
SSRC_EXACT_SCORE = 10000


def ssrc_matches(declared: str, actual: int) -> bool:
    """判断 SDP 声明的 SSRC 是否等于实际 RTP 流的 SSRC

    国标里 SSRC 的写法极不统一，必须做归一化：

      1. 十进制文本 —— 最常见。`y=0600001869` 是十进制 600001869，
         其十六进制为 0x23C34D4D。**前导 0 只是定宽填充，不是八进制。**
      2. 十六进制文本 —— `y=0x23C34D4D` 或 `y=23C34D4D`
      3. Subject 头里的 `SSRC=` 也用同样规则

    实测 20261118141959.pcap：8 个 y= 全按十进制解析后与实际流
    100% 匹配（0x0600xxxx 段看着像十六进制，其实是十进制数
    转成 8 位十六进制的样子，两者相差约 6 倍）。
    """
    if not declared:
        return False
    actual &= 0xFFFFFFFF
    raw = declared.strip()

    # 显式十六进制写法
    if raw.lower().startswith('0x'):
        try:
            return int(raw, 16) == actual
        except ValueError:
            return False

    # 纯数字：先按十进制（国标主流），再按十六进制兜底
    if raw.isdigit():
        try:
            if int(raw, 10) == actual:
                return True
        except ValueError:
            pass
        # 十进制对不上时，试十六进制解释（部分厂商直接填 hex 串）
        try:
            if int(raw, 16) == actual:
                return True
        except ValueError:
            pass
        return False

    # 含 A-F 的十六进制串
    try:
        return int(raw, 16) == actual
    except ValueError:
        return False


def _match_score(s: SessionInfo, st: dict) -> int:
    """给"会话-媒体流"配对打分

    从严到宽：
      1. SSRC 完全一致（最强）
      2. 端口匹配（TCP 被动模式下 dst_port = 协商端口）
      3. 传输方式一致
      4. 时间窗重叠
    """
    score = 0
    raw_ssrc = st.get('ssrc')

    # 1) SSRC 匹配 —— 唯一强判据，权重必须远超其他项
    #    否则多会话共享同一端口（国标 TCP 常见）时所有候选同分，
    #    贪心分配会把所有流都塞给第一个会话。
    #
    #    注意：SSRC 缺失（0 / None）时**不能参与匹配**，
    #    否则「没有 SSRC 的流」会拿到满分，比真实匹配还高。
    #    只认 SDP y=：Subject 第二字段是媒体流序列号（附录 K/L），
    #    不是 SSRC，绝不能拿它当 SSRC 匹配。
    #    offer 与 answer 的 y= 都认：SSRC 由本域产生并经 INVITE 发给
    #    设备（§6.1），媒体流跟的是 offer 的值；answer 与 offer 不一致
    #    是 SDP-003 的事，媒体归属仍按 offer 判。
    for want in (s.sdp_ssrc, s.sdp_offer_ssrc):
        if not want or not raw_ssrc:
            continue
        if ssrc_matches(want, raw_ssrc):
            score += 10000
            break

    # 2) 端口匹配 —— 弱判据（多会话常共享 8808）
    if s.negotiated_port:
        if st.get('dst_port') == s.negotiated_port:
            score += 60
        elif st.get('src_port') == s.negotiated_port:
            score += 40

    # 3) 传输方式
    if st.get('transport') and s.negotiated_transport and \
            st['transport'].upper() == s.negotiated_transport.upper():
        score += 15

    # 4) 时间窗
    st_start = st.get('start_time')
    st_end = st.get('end_time')
    if s.start_time is not None and st_start is not None and st_end is not None:
        s_end = s.end_time if s.end_time is not None else s.start_time + 3600
        if st_start <= s_end + 5 and st_end >= s.start_time - 5:
            score += 30

    return score


# ---------------------------------------------------------------
# 4. 抓包局限性检测（PRD 6.3）
# ---------------------------------------------------------------
def detect_capture_limits(sessions: list[SessionInfo],
                          messages: list[SipInfo],
                          stats: dict) -> list[dict]:
    """识别抓包本身的局限，避免把"没抓到"当成"没发生"

    ``stats`` 是报文索引阶段的聚合结果（count / first_ts / has_rtp），
    不再需要把每条报文都留在内存里 —— 百万级抓包下那份列表就是 OOM 源头。
    """
    warns = []

    if not stats.get('count'):
        warns.append({
            'code': 'no_packets',
            'level': 'critical',
            'message': '抓包中没有可分析的报文',
        })
        return warns

    cap_start = stats.get('first_ts') or 0

    for s in sessions:
        # 抓包起点落在会话中间
        if s.start_time is not None and s.start_time <= cap_start + 0.001:
            d = s.dialogs[0] if s.dialogs else None
            if d and d.invite_time is None:
                warns.append({
                    'code': 'session_cut_start',
                    'level': 'warning',
                    'message': '会话 %s 在抓包开始前已建立，未捕获 INVITE'
                               % (s.device_id or s.call_ids[0][:16]),
                })
        # 抓包结束时会话未结束
        if s.end_reason == 'capture_ended':
            warns.append({
                'code': 'session_cut_end',
                'level': 'warning',
                'message': '会话 %s 在抓包结束时仍未结束，媒体统计可能不完整'
                           % (s.device_id or ''),
            })
        # 只抓到信令没抓到媒体
        if s.signal_status == 'success' and s.media_status == 'no_media':
            warns.append({
                'code': 'no_media_captured',
                'level': 'warning',
                'message': '会话 %s 信令成功但未捕获到媒体流：'
                           '可能是媒体未经过抓包点，或媒体端口未建立连接'
                           % (s.device_id or ''),
            })

    # 只抓到媒体没抓到信令
    if not any(s.dialogs for s in sessions) and stats.get('count'):
        if stats.get('has_rtp'):
            warns.append({
                'code': 'no_signal',
                'level': 'info',
                'message': '抓到媒体流量但没有 SIP 信令：'
                           '抓包点可能位于信令路径之外',
            })

    return warns
