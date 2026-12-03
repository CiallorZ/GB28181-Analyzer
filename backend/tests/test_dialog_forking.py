# -*- coding: utf-8 -*-
"""B-01：同一 Call-ID 分叉成多个 Dialog / 多场会话的端到端回归。

构造分叉种子：共享 INVITE（+ 一次重传）与两腿独有终态（A 腿 200、
B 腿 486），断言两场会话、终态各异；re-INVITE 与重传不得误拆；
回填（SipMessage / SipDialog / PacketIndex）按 Dialog 映射，
共享 INVITE 不串扰，/sip 与会话导出互不串扰（后者沿用
test_session_dialog_scope 的查询层用例，这里只覆盖上游拆分与回填）。
"""
from __future__ import annotations

from sqlalchemy import select

from app.models.entities import (
    BusinessSession, PacketIndex, SipDialog, SipMessage, TaskStatus,
)
from app.parsers import session_builder, sip_parser
from app.services import analyzer

CALL_ID = 'fork-call-1'


def _fork_messages():
    """共享 INVITE + 重传 + A 腿 200/ACK/BYE + B 腿 486 + A 腿 re-INVITE。"""
    base = {'src_ip': '10.0.0.1', 'src_port': 5060,
            'dst_ip': '10.0.0.2', 'dst_port': 5060}
    hdr_common = (
        'Via: SIP/2.0/UDP 10.0.0.1:5060;branch=z9hG4bK1\r\n'
        'From: <sip:34020000002000000001@10.0.0.1>;tag=from-1\r\n'
        'To: <sip:34020000001320000001@10.0.0.2>\r\n'
        'Call-ID: fork-call-1\r\n'
    )
    sdp_offer = (b'v=0\r\nc=IN IP4 10.0.0.1\r\nm=video 8808 TCP/RTP/AVP 96\r\n'
                 b'y=00001234\r\n')
    invite = sip_parser.build_message(
        hdr_common + 'CSeq: 1 INVITE\r\nContent-Type: application/sdp\r\n'
        'Subject: 34020000001320000001:00001234,34020000002000000001:00001234\r\n',
        sdp_offer,
        {**base, 'packet_number': 1, 'timestamp': 10.0,
         'request_line': 'INVITE sip:x@10.0.0.2 SIP/2.0'})
    # INVITE 重传：同 branch 同 CSeq，无 To-Tag，不得另起 Dialog。
    invite_retrans = sip_parser.build_message(
        hdr_common + 'CSeq: 1 INVITE\r\nContent-Type: application/sdp\r\n'
        'Subject: 34020000001320000001:00001234,34020000002000000001:00001234\r\n',
        sdp_offer,
        {**base, 'packet_number': 2, 'timestamp': 10.05,
         'request_line': 'INVITE sip:x@10.0.0.2 SIP/2.0'})

    hdr_a = hdr_common.replace(
        'To: <sip:34020000001320000001@10.0.0.2>',
        'To: <sip:34020000001320000001@10.0.0.2>;tag=to-a')
    ok_a = sip_parser.build_message(
        hdr_a + 'CSeq: 1 INVITE\r\nContent-Type: application/sdp\r\n', b'',
        {**base, 'src_ip': '10.0.0.2', 'dst_ip': '10.0.0.1',
         'packet_number': 3, 'timestamp': 10.2,
         'status_line': 'SIP/2.0 200 OK'})
    ack_a = sip_parser.build_message(
        hdr_a + 'CSeq: 1 ACK\r\n', b'',
        {**base, 'packet_number': 4, 'timestamp': 10.25,
         'request_line': 'ACK sip:x@10.0.0.2 SIP/2.0'})
    # A 腿 re-INVITE：带同一 To-Tag，不得误拆。
    reinvite_a = sip_parser.build_message(
        hdr_a + 'CSeq: 2 INVITE\r\nContent-Type: application/sdp\r\n', b'',
        {**base, 'packet_number': 5, 'timestamp': 20.0,
         'request_line': 'INVITE sip:x@10.0.0.2 SIP/2.0'})
    bye_a = sip_parser.build_message(
        hdr_a + 'CSeq: 3 BYE\r\n', b'',
        {**base, 'packet_number': 6, 'timestamp': 50.0,
         'request_line': 'BYE sip:x@10.0.0.2 SIP/2.0'})
    bye_ok_a = sip_parser.build_message(
        hdr_a + 'CSeq: 3 BYE\r\n', b'',
        {**base, 'src_ip': '10.0.0.2', 'dst_ip': '10.0.0.1',
         'packet_number': 8, 'timestamp': 50.1,
         'status_line': 'SIP/2.0 200 OK'})

    hdr_b = hdr_common.replace(
        'To: <sip:34020000001320000001@10.0.0.2>',
        'To: <sip:34020000001320000001@10.0.0.2>;tag=to-b')
    busy_b = sip_parser.build_message(
        hdr_b + 'CSeq: 1 INVITE\r\n', b'',
        {**base, 'src_ip': '10.0.0.3', 'dst_ip': '10.0.0.1',
         'packet_number': 7, 'timestamp': 10.3,
         'status_line': 'SIP/2.0 486 Busy Here'})
    return [invite, invite_retrans, ok_a, ack_a, reinvite_a, bye_a, busy_b,
            bye_ok_a]


def test_forked_call_id_splits_into_two_dialogs():
    msgs = _fork_messages()
    dialogs = session_builder.build_dialogs(msgs)
    assert len(dialogs) == 2
    by_tag = {d.to_tag: d for d in dialogs}
    assert set(by_tag) == {'to-a', 'to-b'}

    a, b = by_tag['to-a'], by_tag['to-b']
    assert a.final_code == 200
    assert b.final_code == 486
    # 重传记在 A 腿上，不另起 Dialog；re-INVITE 同样留在 A 腿。
    assert a.retransmissions == 1
    assert {m.packet_number for m in a.messages} == {1, 2, 3, 4, 5, 6, 8}
    assert {m.packet_number for m in b.messages} == {7}
    assert a.invite_time == 10.0
    assert a.bye_time == 50.0


def test_forked_legs_become_two_sessions_with_distinct_outcomes():
    msgs = _fork_messages()
    dialogs = session_builder.build_dialogs(msgs)
    sessions = session_builder.build_sessions(dialogs, msgs)
    assert len(sessions) == 2
    by_code = {s.final_code: s for s in sessions}
    assert set(by_code) == {200, 486}
    assert by_code[200].signal_status == 'success'
    assert by_code[486].signal_status == 'failed'
    # 两腿共享同一条 INVITE：开始时间、设备、协商 SSRC 都有值。
    for s in sessions:
        assert s.start_time == 10.0
        assert s.device_id == '34020000001320000001'
        assert s.subject_ssrc == '00001234'
        assert s.sdp_ssrc == '00001234'
        assert s.negotiated_port == 8808
    # A 腿正常 BYE 结束，B 腿被 486 拒绝、会话已终结（不是“仍在进行”）。
    assert by_code[200].end_reason == 'normal'
    assert by_code[486].end_reason == 'rejected'


def test_single_dialog_pure_486_is_rejected_not_capture_ended():
    """单 Dialog 纯 486 呼叫：终态已拒绝，不写“仍在进行”，也不出抓包截断警告。"""
    msgs = [m for m in _fork_messages() if m.packet_number in (1, 7)]
    dialogs = session_builder.build_dialogs(msgs)
    assert len(dialogs) == 1
    sessions = session_builder.build_sessions(dialogs, msgs)
    assert len(sessions) == 1
    s = sessions[0]
    assert s.final_code == 486
    assert s.signal_status == 'failed'
    assert s.end_reason == 'rejected'
    assert not any('仍在进行' in n for n in s.notes)
    warns = session_builder.detect_capture_limits(
        sessions, msgs, {'count': len(msgs), 'first_ts': 10.0})
    assert not any(w.get('code') == 'session_cut_end' for w in warns)


def test_fork_media_ownership_note_goes_to_losing_leg():
    """分叉共享 SSRC：全局贪心独占下后到的腿分不到精确流，要如实标注。"""
    msgs = _fork_messages()
    dialogs = session_builder.build_dialogs(msgs)
    sessions = session_builder.build_sessions(dialogs, msgs)
    streams = [{'ssrc': 1234, 'dst_port': 8808, 'transport': 'TCP',
                'start_time': 11.0, 'end_time': 15.0, 'packet_count': 100}]
    session_builder.link_media(sessions, streams)
    claimed = [s for s in sessions if s.media_stream_keys]
    assert len(claimed) == 1
    loser = next(s for s in sessions if not s.media_stream_keys)
    assert any('分叉' in n and '独占认领' in n for n in loser.notes)
    assert not any('独占认领' in n for n in claimed[0].notes)


def _seed_backfill_inputs(db, task):
    """把分叉 SipInfo 落库（模拟 analyzer._load_sip 之后的状态）。"""
    from app.services.analyzer import _match_dialog_id

    msgs = _fork_messages()
    dialogs = session_builder.build_dialogs(msgs)
    sessions = session_builder.build_sessions(dialogs, msgs)
    dialog_map = {}
    for d in dialogs:
        row = SipDialog(task_id=task.id, call_id=d.call_id,
                        from_tag=d.from_tag, to_tag=d.to_tag,
                        method=d.method, start_time=0.0,
                        final_code=d.final_code)
        db.add(row)
        db.flush()
        dialog_map[d.key] = row.id
    db.commit()
    callid_only = {}
    sip_msgs = []
    for info in msgs:
        row = SipMessage(task_id=task.id, packet_id=info.packet_number,
                         timestamp=info.timestamp,
                         is_request=info.is_request, method=info.method,
                         status_code=info.status_code,
                         call_id=info.call_id, from_tag=info.from_tag,
                         to_tag=info.to_tag or None)
        db.add(row)
        db.flush()
        sip_msgs.append({'info': info, 'row': row})
    db.commit()
    msg_dialog_ids = {}
    for m in sip_msgs:
        did = _match_dialog_id(m['info'], dialog_map, callid_only)
        if did:
            m['row'].dialog_id = did
            msg_dialog_ids[m['row'].id] = did
    db.commit()
    session_rows = []
    for s in sessions:
        row = BusinessSession(task_id=task.id, device_id=s.device_id,
                              channel_id=s.channel_id,
                              signal_status=s.signal_status,
                              media_status=s.media_status,
                              end_reason=s.end_reason,
                              call_ids=s.call_ids)
        db.add(row)
        db.flush()
        session_rows.append((s, row.id))
    db.commit()
    return sip_msgs, session_rows, msg_dialog_ids, dialog_map


def test_backfill_maps_messages_and_dialogs_by_dialog(db, make_task):
    task = make_task()
    sip_msgs, session_rows, msg_dialog_ids, dialog_map = _seed_backfill_inputs(db, task)
    s_by_code = {s.final_code: sid for s, sid in session_rows}

    analyzer._backfill_session_links(db, task.id, sip_msgs, session_rows,
                                     msg_dialog_ids, dialog_map)
    db.expire_all()

    by_frame = {m.packet_id: m for m in db.scalars(
        select(SipMessage).where(SipMessage.task_id == task.id)).all()}
    # A 腿报文（200/ACK/re-INVITE/BYE）归 A 会话，B 腿 486 归 B 会话。
    assert by_frame[3].session_id == s_by_code[200]
    assert by_frame[4].session_id == s_by_code[200]
    assert by_frame[5].session_id == s_by_code[200]
    assert by_frame[6].session_id == s_by_code[200]
    assert by_frame[8].session_id == s_by_code[200]
    assert by_frame[7].session_id == s_by_code[486]
    # 共享 INVITE 与重传：dialog_id 为空、session_id 留空，不串扰任一腿。
    assert by_frame[1].dialog_id is None
    assert by_frame[1].session_id is None
    assert by_frame[2].session_id is None
    # Dialog 各回各的会话。
    dialogs = db.scalars(select(SipDialog).where(
        SipDialog.task_id == task.id)).all()
    assert {d.to_tag: d.session_id for d in dialogs} == {
        'to-a': s_by_code[200], 'to-b': s_by_code[486]}


def test_backfill_leaves_forked_packet_index_unattributed(db, make_task):
    task = make_task()
    sip_msgs, session_rows, msg_dialog_ids, dialog_map = _seed_backfill_inputs(db, task)
    db.add(PacketIndex(task_id=task.id, file_id=task.files[0].id,
                       packet_number=1, timestamp=10.0, call_id=CALL_ID,
                       protocol='SIP', length=100))
    db.add(PacketIndex(task_id=task.id, file_id=task.files[0].id,
                       packet_number=99, timestamp=11.0, call_id='solo-call',
                       protocol='SIP', length=100))
    db.commit()
    # 单会话 Call-ID 应正常回填：补一场 solo 会话。
    solo = BusinessSession(task_id=task.id, session_type='live',
                           call_ids=['solo-call'])
    db.add(solo)
    db.flush()
    session_rows = session_rows + [(session_builder.SessionInfo(
        call_ids=['solo-call']), solo.id)]
    db.commit()

    analyzer._backfill_session_links(db, task.id, sip_msgs, session_rows,
                                     msg_dialog_ids, dialog_map)
    db.expire_all()

    rows = {r.packet_number: r for r in db.scalars(
        select(PacketIndex).where(PacketIndex.task_id == task.id)).all()}
    assert rows[1].session_id is None      # 分叉 Call-ID：归属不明，不写错
    assert rows[99].session_id == solo.id  # 单会话 Call-ID：正常回填


def test_forked_sessions_visible_separately_via_api(client, db, make_task):
    """上游拆分后，/sip 与会话导出互不串扰（查询层已覆盖，这里走全链路）。"""
    task = make_task()
    sip_msgs, session_rows, msg_dialog_ids, dialog_map = _seed_backfill_inputs(db, task)
    analyzer._backfill_session_links(db, task.id, sip_msgs, session_rows,
                                     msg_dialog_ids, dialog_map)
    task.status = TaskStatus.COMPLETED
    db.commit()
    s_by_code = {s.final_code: sid for s, sid in session_rows}

    r1 = client.get(f'/api/v1/sessions/{s_by_code[200]}/sip')
    assert r1.status_code == 200
    assert {i['packet_id'] for i in r1.json()['items']} == {1, 2, 3, 4, 5, 6, 8}
    r2 = client.get(f'/api/v1/sessions/{s_by_code[486]}/sip')
    assert r2.status_code == 200
    assert {i['packet_id'] for i in r2.json()['items']} == {1, 2, 7}

# ---------------------------------------------------------------------------
# S-08 / M-09 / M-13：摘要认证挑战、重定向/取消、re-INVITE 重协商
# ---------------------------------------------------------------------------

def _auth_messages(with_bye=True, final_200_sdp_port=9):
    """INVITE → 401 挑战 → 带认证的 INVITE（CSeq+1）→ 200 → ACK（→ BYE）。

    与 _fork_messages 不同的 Call-ID，避免与分叉种子混淆。
    """
    base = {'src_ip': '10.0.0.1', 'src_port': 5060,
            'dst_ip': '10.0.0.2', 'dst_port': 5060}
    hdr_common = (
        'Via: SIP/2.0/UDP 10.0.0.1:5060;branch=z9hG4bK9\r\n'
        'From: <sip:34020000002000000001@10.0.0.1>;tag=from-9\r\n'
        'To: <sip:34020000001320000001@10.0.0.2>\r\n'
        'Call-ID: auth-call-1\r\n'
    )
    sdp_offer = (b'v=0\r\nc=IN IP4 10.0.0.1\r\nm=video 8808 TCP/RTP/AVP 96\r\n'
                 b'y=00001234\r\n')
    invite = sip_parser.build_message(
        hdr_common + 'CSeq: 1 INVITE\r\nContent-Type: application/sdp\r\n',
        sdp_offer,
        {**base, 'packet_number': 1, 'timestamp': 10.0,
         'request_line': 'INVITE sip:x@10.0.0.2 SIP/2.0'})
    hdr_a = hdr_common.replace(
        'To: <sip:34020000001320000001@10.0.0.2>',
        'To: <sip:34020000001320000001@10.0.0.2>;tag=to-a')
    challenge = sip_parser.build_message(
        hdr_a + 'CSeq: 1 INVITE\r\n', b'',
        {**base, 'src_ip': '10.0.0.2', 'dst_ip': '10.0.0.1',
         'packet_number': 2, 'timestamp': 10.1,
         'status_line': 'SIP/2.0 401 Unauthorized'})
    invite_auth = sip_parser.build_message(
        hdr_common + 'CSeq: 2 INVITE\r\nContent-Type: application/sdp\r\n',
        sdp_offer,
        {**base, 'packet_number': 3, 'timestamp': 10.2,
         'request_line': 'INVITE sip:x@10.0.0.2 SIP/2.0'})
    sdp_answer = (
        b'v=0\r\nc=IN IP4 10.0.0.2\r\nm=video %d TCP/RTP/AVP 96\r\n'
        % final_200_sdp_port)
    ok = sip_parser.build_message(
        hdr_a + 'CSeq: 2 INVITE\r\nContent-Type: application/sdp\r\n',
        sdp_answer,
        {**base, 'src_ip': '10.0.0.2', 'dst_ip': '10.0.0.1',
         'packet_number': 4, 'timestamp': 10.3,
         'status_line': 'SIP/2.0 200 OK'})
    ack = sip_parser.build_message(
        hdr_a + 'CSeq: 2 ACK\r\n', b'',
        {**base, 'packet_number': 5, 'timestamp': 10.35,
         'request_line': 'ACK sip:x@10.0.0.2 SIP/2.0'})
    msgs = [invite, challenge, invite_auth, ok, ack]
    if with_bye:
        bye = sip_parser.build_message(
            hdr_a + 'CSeq: 3 BYE\r\n', b'',
            {**base, 'packet_number': 6, 'timestamp': 50.0,
             'request_line': 'BYE sip:x@10.0.0.2 SIP/2.0'})
        bye_ok = sip_parser.build_message(
            hdr_a + 'CSeq: 3 BYE\r\n', b'',
            {**base, 'src_ip': '10.0.0.2', 'dst_ip': '10.0.0.1',
             'packet_number': 7, 'timestamp': 50.1,
             'status_line': 'SIP/2.0 200 OK'})
        msgs += [bye, bye_ok]
    return msgs


def _single_final_messages(status_line, code_tag='to-a'):
    """INVITE + 一个终态响应（302/487/纯 401 用）。"""
    base = {'src_ip': '10.0.0.1', 'src_port': 5060,
            'dst_ip': '10.0.0.2', 'dst_port': 5060}
    hdr_common = (
        'Via: SIP/2.0/UDP 10.0.0.1:5060;branch=z9hG4bK8\r\n'
        'From: <sip:34020000002000000001@10.0.0.1>;tag=from-8\r\n'
        'To: <sip:34020000001320000001@10.0.0.2>\r\n'
        'Call-ID: single-final-1\r\n'
    )
    invite = sip_parser.build_message(
        hdr_common + 'CSeq: 1 INVITE\r\n', b'',
        {**base, 'packet_number': 1, 'timestamp': 10.0,
         'request_line': 'INVITE sip:x@10.0.0.2 SIP/2.0'})
    hdr_a = hdr_common.replace(
        'To: <sip:34020000001320000001@10.0.0.2>',
        'To: <sip:34020000001320000001@10.0.0.2>;tag=%s' % code_tag)
    final = sip_parser.build_message(
        hdr_a + 'CSeq: 1 INVITE\r\n', b'',
        {**base, 'src_ip': '10.0.0.2', 'dst_ip': '10.0.0.1',
         'packet_number': 2, 'timestamp': 10.1,
         'status_line': status_line})
    return [invite, final]


def test_auth_challenge_then_200_is_success_not_failed():
    """S-08：401 挑战后 200 OK 的成功呼叫不断言 failed/rejected。"""
    msgs = _auth_messages(with_bye=True)
    dialogs = session_builder.build_dialogs(msgs)
    assert len(dialogs) == 1
    assert dialogs[0].final_code == 200
    sessions = session_builder.build_sessions(dialogs, msgs)
    assert len(sessions) == 1
    s = sessions[0]
    assert s.final_code == 200
    assert s.signal_status == 'success'
    assert s.end_reason == 'normal'


def test_auth_challenge_then_200_without_bye_is_capture_ended():
    """S-08：同上但无 BYE——终态仍是 200，不判 rejected。"""
    msgs = _auth_messages(with_bye=False)
    sessions = session_builder.build_sessions(
        session_builder.build_dialogs(msgs), msgs)
    assert len(sessions) == 1
    s = sessions[0]
    assert s.final_code == 200
    assert s.signal_status == 'success'
    assert s.end_reason == 'capture_ended'


def test_pure_401_without_followup_still_fails():
    """S-08 回落：Dialog 内只有 401、无后续终态时仍判失败/被拒绝。"""
    msgs = _single_final_messages('SIP/2.0 401 Unauthorized')
    dialogs = session_builder.build_dialogs(msgs)
    assert dialogs[0].final_code == 401
    sessions = session_builder.build_sessions(dialogs, msgs)
    s = sessions[0]
    assert s.final_code == 401
    assert s.signal_status == 'failed'
    assert s.end_reason == 'rejected'


def test_302_redirect_is_not_rejected():
    """M-09：302 是重定向不是拒绝，终态记 redirected。"""
    msgs = _single_final_messages('SIP/2.0 302 Moved Temporarily')
    sessions = session_builder.build_sessions(
        session_builder.build_dialogs(msgs), msgs)
    assert sessions[0].final_code == 302
    assert sessions[0].end_reason == 'redirected'


def test_487_cancel_is_not_rejected():
    """M-09：487 是主叫取消不是被拒绝，终态记 cancelled。"""
    msgs = _single_final_messages('SIP/2.0 487 Request Terminated')
    sessions = session_builder.build_sessions(
        session_builder.build_dialogs(msgs), msgs)
    assert sessions[0].final_code == 487
    assert sessions[0].end_reason == 'cancelled'


def test_reinvite_200_updates_sdp_answer_but_not_final_code():
    """M-13：re-INVITE 的 2xx 带新 SDP 时刷新协商端口，终态仍是首个 2xx。"""
    msgs = _auth_messages(with_bye=False, final_200_sdp_port=9)
    # 在首个 200 之后追加 re-INVITE（CSeq 3）及其 200（SDP 端口 9000）。
    base = {'src_ip': '10.0.0.1', 'src_port': 5060,
            'dst_ip': '10.0.0.2', 'dst_port': 5060}
    hdr_a = (
        'Via: SIP/2.0/UDP 10.0.0.1:5060;branch=z9hG4bK9\r\n'
        'From: <sip:34020000002000000001@10.0.0.1>;tag=from-9\r\n'
        'To: <sip:34020000001320000001@10.0.0.2>;tag=to-a\r\n'
        'Call-ID: auth-call-1\r\n'
    )
    reinvite = sip_parser.build_message(
        hdr_a + 'CSeq: 3 INVITE\r\nContent-Type: application/sdp\r\n',
        b'v=0\r\nc=IN IP4 10.0.0.1\r\nm=video 8808 TCP/RTP/AVP 96\r\n',
        {**base, 'packet_number': 6, 'timestamp': 20.0,
         'request_line': 'INVITE sip:x@10.0.0.2 SIP/2.0'})
    ok2 = sip_parser.build_message(
        hdr_a + 'CSeq: 3 INVITE\r\nContent-Type: application/sdp\r\n',
        b'v=0\r\nc=IN IP4 10.0.0.2\r\nm=video 9000 TCP/RTP/AVP 96\r\n',
        {**base, 'src_ip': '10.0.0.2', 'dst_ip': '10.0.0.1',
         'packet_number': 7, 'timestamp': 20.1,
         'status_line': 'SIP/2.0 200 OK'})
    msgs = msgs + [reinvite, ok2]
    dialogs = session_builder.build_dialogs(msgs)
    assert len(dialogs) == 1
    assert dialogs[0].final_code == 200
    assert dialogs[0].sdp_answer['media'][0]['port'] == 9000
    sessions = session_builder.build_sessions(dialogs, msgs)
    assert sessions[0].negotiated_port == 9000
