#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R3-P1-06：SIP 全量物化收口——正文截断到入库口径、SIP 结构提前释放。"""
from __future__ import annotations

from app.models.entities import Device, SipMessage
from app.parsers.sip_parser import SipInfo
from app.services import analyzer


def _big_body_row(number=1):
    """一条带 50KB 正文的 MESSAGE 行（正文附在 msg_hdr 空白行之后，
    与 build_message 从 tshark 取正文的路径一致）。"""
    headers = (
        'From: <sip:a@b>;tag=1\\r\\nTo: <sip:c@d>\\r\\n'
        'Call-ID: big-body\\r\\nCSeq: 1 MESSAGE\\r\\n'
        'Content-Type: application/sdp\\r\\n\\r\\n' + 'A' * 50000)
    return (str(number), '0.1', '10.0.0.1', '5060', '', '10.0.0.2', '5060',
            '', '1 MESSAGE', '', 'MESSAGE sip:x SIP/2.0', '', headers, '')


def test_load_sip_truncates_body_to_stored_length(db, make_task):
    """_load_sip 返回前把 info.body 截断到与入库一致的 20,000 字节；
    5,000 条 50KB 正文不再以 238MB 驻留在内存里（review-3 实测）。"""
    task = make_task()
    out = analyzer._load_sip(db, task, 'ignored.pcap',
                             rows_raw=[_big_body_row()])

    assert len(out) == 1
    info = out[0]['info']
    assert len(info.body) == analyzer.SIP_BODY_KEEP_BYTES == 20000
    row = db.get(SipMessage, out[0]['row'].id)
    assert len(row.body) == 20000


def test_message_dict_still_sees_truncated_body(db, make_task):
    """下游 _message_dict 只依赖 info.body 的真值：截断后仍为真，
    SDP 缺失的提示不受影响。"""
    task = make_task()
    out = analyzer._load_sip(db, task, 'ignored.pcap',
                             rows_raw=[_big_body_row()])
    info = out[0]['info']

    d = analyzer._message_dict(info)
    assert d['call_id'] == 'big-body'
    assert d['sdp_errors'] == ['SDP 缺少版本行']


def test_load_devices_takes_slim_info_list(db, make_task):
    """_load_devices 只吃 _run 筛出的瘦身 infos 列表（带 XML 条目的
    SipInfo），不再要求整份 sip_msgs。"""
    task = make_task()
    info = SipInfo(xml_items=[{'DeviceID': '34020000001320000001',
                                'Name': '测试设备',
                                'Manufacturer': '海康'}])
    analyzer._load_devices(db, task, [info, SipInfo()])

    rows = db.query(Device).filter(Device.task_id == task.id).all()
    assert [r.device_id for r in rows] == ['34020000001320000001']
    assert rows[0].manufacturer == '海康'
