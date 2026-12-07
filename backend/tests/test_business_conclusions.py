#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""业务结论（v1.9.2，results-first）：报文内容结论与结果页首屏数据。

覆盖：
- parse_gb_xml 解析 RecordList/Item（录像查询响应），且与 DeviceList
  分开存放，不进设备目录；
- _check_business_flows（SIP-009）按解析出的内容生成一句话业务结论：
  目录查询（查到哪些设备/通道）、录像查询（查了谁、哪个时间段、多少条）、
  设备信息/状态；缺失内容时明说“未观察到”，不编造；
- build_verdict 把业务结论随 verdict.business_conclusions 返回前端；
- 心跳等无内容可讲的流不产生 business 摘要；diagnose 容忍不带内容字段
  的旧式 dict 消息。

构造方式与 test_r7_spec_corpus 一致：按标准示例写真实 SIP 文本，走
build_message → build_dialogs → build_sessions → diagnose/build_verdict
全链路，不用 dict 捷径。
"""
from __future__ import annotations

from app.parsers.session_builder import build_dialogs, build_sessions
from app.parsers.sip_parser import build_message, parse_gb_xml
from app.services.analyzer import _message_dict, _session_dict
from app.services.diagnosis import build_verdict, diagnose

DEV = '64010000041310000345'    # 媒体流发送者（通道）
CH1 = '64010000041310000346'
CH2 = '64010000041310000347'
SRV = '64010000002000000001'    # SIP 服务器
DEV_IP, SRV_IP = '10.0.0.3', '10.0.0.1'


def _manscdp(cmd, sn, device=DEV, extra=''):
    # 真实抓包的 MANSCDP 正文按国标用 GB18030 编码；解析器也是 GB18030 优先。
    body = ('<?xml version="1.0"?><Notify><CmdType>%s</CmdType><SN>%s</SN>'
            '<DeviceID>%s</DeviceID>%s</Notify>') % (cmd, sn, device, extra)
    return body.encode('gb18030')


def _req(method, uri, frm, from_tag, to, to_tag, call_id, cseq, branch,
         src, sport, dst, dport, extra=(), body=b'', packet=1, ts=1.0):
    start = '%s %s SIP/2.0' % (method, uri)
    via = 'SIP/2.0/UDP %s:%d;branch=%s' % (src, sport, branch)
    from_hdr = '<sip:%s@%s>;tag=%s' % (frm, src, from_tag)
    to_hdr = '<sip:%s@%s>%s' % (to, dst, ';tag=%s' % to_tag if to_tag else '')
    headers = [('Via', via), ('From', from_hdr), ('To', to_hdr),
               ('Call-ID', call_id), ('CSeq', '%d %s' % (cseq, method)),
               ('Max-Forwards', '70')] + list(extra)
    lines = [start]
    for name, value in headers:
        lines.append('%s: %s' % (name, value))
    lines.append('Content-Length: %d' % len(body))
    return {'raw_header': '\r\n'.join(lines), 'raw_body': body,
            'packet': packet, 'ts': ts, 'src': src, 'sport': sport,
            'dst': dst, 'dport': dport, 'via': via, 'from_hdr': from_hdr,
            'to_hdr': to_hdr, 'call_id': call_id,
            'cseq': '%d %s' % (cseq, method)}


def _resp(status, reason, req, packet, ts, to_tag='', extra=(), body=b''):
    start = 'SIP/2.0 %d %s' % (status, reason)
    to_hdr = req['to_hdr']
    if to_tag and ';tag=' not in to_hdr:
        to_hdr = to_hdr + ';tag=%s' % to_tag
    headers = [('Via', req['via']), ('From', req['from_hdr']), ('To', to_hdr),
               ('Call-ID', req['call_id']), ('CSeq', req['cseq']),
               ('Max-Forwards', '70')] + list(extra)
    lines = [start]
    for name, value in headers:
        lines.append('%s: %s' % (name, value))
    lines.append('Content-Length: %d' % len(body))
    return {'raw_header': '\r\n'.join(lines), 'raw_body': body,
            'packet': packet, 'ts': ts, 'src': req['dst'],
            'sport': req['dport'], 'dst': req['src'], 'dport': req['sport']}


def _msg_flow(cmd, sn, src, dst, src_ip, dst_ip, call, cseq, branch,
              packet, ts, extra_body='', device=DEV):
    req = _req('MESSAGE', 'sip:%s@%s' % (dst, dst_ip), src, 't-%s' % call,
               dst, '', call, cseq, branch, src_ip, 5060, dst_ip, 5060,
               extra=[('Content-Type', 'Application/MANSCDP+xml')],
               body=_manscdp(cmd, sn, device=device, extra=extra_body),
               packet=packet, ts=ts)
    return [req, _resp(200, 'OK', req, packet + 1, ts + 0.05)]


def _run(specs, capture_end=1000.0):
    infos = []
    for sp in specs:
        meta = {'packet_number': sp['packet'], 'timestamp': sp['ts'],
                'src_ip': sp['src'], 'src_port': sp['sport'],
                'dst_ip': sp['dst'], 'dst_port': sp['dport']}
        first = sp['raw_header'].split('\r\n')[0]
        if first.startswith('SIP/'):
            meta['status_line'] = first
            meta['status_code'] = int(first.split()[1])
        else:
            meta['request_line'] = first
        info = build_message(sp['raw_header'], sp['raw_body'], meta)
        assert info is not None, sp['packet']
        infos.append(info)
    dialogs = build_dialogs(infos)
    sessions = build_sessions(dialogs, infos)
    msg_dicts = [_message_dict(x) for x in infos]
    session_dicts = [_session_dict(s, i + 1) for i, s in enumerate(sessions)]
    diags = diagnose({'sessions': session_dicts, 'streams': [],
                      'messages': msg_dicts, 'capture_end': capture_end})
    verdict = build_verdict(diags, session_dicts, [],
                            {'count': len(msg_dicts)}, [])
    return {'infos': infos, 'diagnostics': diags, 'verdict': verdict}


def _rules(diags, rule_id):
    return [d for d in diags if d.rule_id == rule_id]


def _catalog_items_xml():
    return (
        '<DeviceList Num="3">'
        '<Item><DeviceID>%s</DeviceID><Name>大堂通道</Name>'
        '<Manufacturer>海康</Manufacturer><Model>DS-2CD</Model>'
        '<Status>ONLINE</Status></Item>'
        '<Item><DeviceID>%s</DeviceID><Name>车库通道</Name>'
        '<Manufacturer>海康</Manufacturer><Model>DS-2CD</Model>'
        '<Status>ONLINE</Status></Item>'
        '<Item><DeviceID>%s</DeviceID><Name>电梯通道</Name>'
        '<Manufacturer>大华</Manufacturer><Model>DH-IPC</Model>'
        '<Status>OFFLINE</Status></Item>'
        '</DeviceList>') % (CH1, CH2, DEV)


def _record_items_xml():
    return (
        '<RecordList Num="2">'
        '<Item><DeviceID>%s</DeviceID><Name>上午录像</Name>'
        '<FilePath>%s</FilePath><Address>20101111194617-20101111204617</Address>'
        '<StartTime>2010-11-11T19:46:17</StartTime>'
        '<EndTime>2010-11-11T20:46:17</EndTime>'
        '<Secrecy>0</Secrecy><Type>time</Type><FileSize>123456</FileSize></Item>'
        '<Item><DeviceID>%s</DeviceID><Name>下午录像</Name>'
        '<FilePath>%s</FilePath><Address>20101111204617-20101111214617</Address>'
        '<StartTime>2010-11-11T20:46:17</StartTime>'
        '<EndTime>2010-11-11T21:46:17</EndTime>'
        '<Secrecy>0</Secrecy><Type>time</Type><FileSize>234567</FileSize></Item>'
        '</RecordList>') % (CH1, CH1, CH1, CH1)


# ============================================================
# 解析层：RecordList
# ============================================================
def test_parse_gb_xml_record_list():
    body = ('<?xml version="1.0"?><Response><CmdType>RecordInfo</CmdType>'
            '<SN>17430</SN><DeviceID>%s</DeviceID><Name>通道</Name>'
            '<SumNum>2</SumNum>%s</Response>') % (DEV, _record_items_xml())
    out = parse_gb_xml(body)
    assert out['CmdType'] == 'RecordInfo'
    assert out['SumNum'] == '2'
    recs = out['records']
    assert len(recs) == 2
    assert recs[0]['DeviceID'] == CH1
    assert recs[0]['Name'] == '上午录像'
    assert recs[0]['FilePath'] == CH1
    assert recs[0]['StartTime'] == '2010-11-11T19:46:17'
    assert recs[0]['EndTime'] == '2010-11-11T20:46:17'
    assert recs[0]['Type'] == 'time'
    assert recs[0]['FileSize'] == '123456'
    assert recs[1]['Name'] == '下午录像'
    # 录像明细与设备目录分开存放，不进 items。
    assert out.get('items') is None


def test_parse_gb_xml_catalog_items_unchanged():
    body = ('<?xml version="1.0"?><Response><CmdType>Catalog</CmdType>'
            '<SN>1</SN><DeviceID>%s</DeviceID><SumNum>3</SumNum>%s</Response>'
            ) % (DEV, _catalog_items_xml())
    out = parse_gb_xml(body)
    assert len(out['items']) == 3
    assert out['items'][0]['Name'] == '大堂通道'
    assert out['items'][2]['Status'] == 'OFFLINE'
    assert out.get('records') is None


def test_build_message_keeps_records_out_of_xml_items():
    specs = _msg_flow('RecordInfo', '17430', SRV, DEV, SRV_IP, DEV_IP,
                      'rec-1', 1, 'z9hG4bK-r1', 1, 100.0,
                      extra_body='<StartTime>2010-11-11T19:46:17</StartTime>'
                                 '<EndTime>2010-11-12T19:46:17</EndTime>'
                                 '<FilePath>64010000002100000001</FilePath>'
                                 '<Type>time</Type>')
    specs += _msg_flow('RecordInfo', '17430', DEV, SRV, DEV_IP, SRV_IP,
                       'rec-2', 1, 'z9hG4bK-r2', 3, 100.1,
                       extra_body='<SumNum>2</SumNum>' + _record_items_xml())
    result = _run(specs)
    infos = result['infos']
    assert infos[2].record_items and len(infos[2].record_items) == 2
    assert infos[2].xml_items == []
    assert infos[2].gb_fields.get('SumNum') == '2'
    # 查询报文的起止时间进 gb_fields，供结论写时间范围。
    assert infos[0].gb_fields.get('StartTime') == '2010-11-11T19:46:17'
    assert infos[0].gb_fields.get('EndTime') == '2010-11-12T19:46:17'


# ============================================================
# 业务结论：目录 / 录像 / 设备信息 / 设备状态
# ============================================================
def test_catalog_business_conclusion_names_returned_devices():
    specs = []
    specs += _msg_flow('Catalog', '1', SRV, DEV, SRV_IP, DEV_IP,
                       'cat-1', 1, 'z9hG4bK-q1', 1, 100.0)
    specs += _msg_flow('Catalog', '1', DEV, SRV, DEV_IP, SRV_IP,
                       'cat-2', 1, 'z9hG4bK-q2', 3, 100.1,
                       extra_body='<SumNum>3</SumNum>' + _catalog_items_xml())
    result = _run(specs)
    ev = _rules(result['diagnostics'], 'SIP-009')
    assert len(ev) == 1, result['diagnostics']
    biz = ev[0].evidence.get('business')
    assert biz, ev[0].evidence
    assert biz['kind'] == 'Catalog'
    assert biz['total'] == 3
    assert '大堂通道' in biz['summary'] and '车库通道' in biz['summary']
    assert '返回 3 个设备/通道' in biz['summary']
    assert DEV in biz['summary']
    assert result['verdict']['business_conclusions'], result['verdict']
    assert result['verdict']['business_conclusions'][0]['kind'] == 'Catalog'
    assert result['verdict']['status'] == 'healthy', result['verdict']


def test_catalog_without_response_content_says_not_observed():
    specs = []
    specs += _msg_flow('Catalog', '1', SRV, DEV, SRV_IP, DEV_IP,
                       'cat-1', 1, 'z9hG4bK-q1', 1, 100.0)
    specs += _msg_flow('Catalog', '1', DEV, SRV, DEV_IP, SRV_IP,
                       'cat-2', 1, 'z9hG4bK-q2', 3, 100.1,
                       extra_body='<SumNum>1</SumNum>')
    result = _run(specs)
    ev = _rules(result['diagnostics'], 'SIP-009')
    biz = ev[0].evidence.get('business')
    assert biz and '未观察到目录响应内容' in biz['summary']


def test_record_info_business_conclusion_with_time_range():
    specs = []
    specs += _msg_flow('RecordInfo', '17430', SRV, DEV, SRV_IP, DEV_IP,
                       'rec-1', 1, 'z9hG4bK-r1', 1, 100.0,
                       extra_body='<StartTime>2010-11-11T19:46:17</StartTime>'
                                  '<EndTime>2010-11-12T19:46:17</EndTime>'
                                  '<FilePath>64010000002100000001</FilePath>'
                                  '<Type>time</Type>')
    specs += _msg_flow('RecordInfo', '17430', DEV, SRV, DEV_IP, SRV_IP,
                       'rec-2', 1, 'z9hG4bK-r2', 3, 100.1,
                       extra_body='<SumNum>2</SumNum>' + _record_items_xml())
    result = _run(specs)
    ev = _rules(result['diagnostics'], 'SIP-009')
    assert len(ev) == 1, result['diagnostics']
    biz = ev[0].evidence.get('business')
    assert biz and biz['kind'] == 'RecordInfo'
    assert '2010-11-11T19:46:17' in biz['summary']
    assert '2010-11-12T19:46:17' in biz['summary']
    assert '返回 2 条' in biz['summary']
    assert '上午录像' in biz['summary'] and '下午录像' in biz['summary']
    assert biz['total'] == 2
    assert result['verdict']['business_conclusions'][0]['kind'] == 'RecordInfo'


def test_record_info_sum_num_bigger_than_observed_items():
    specs = []
    specs += _msg_flow('RecordInfo', '17430', SRV, DEV, SRV_IP, DEV_IP,
                       'rec-1', 1, 'z9hG4bK-r1', 1, 100.0,
                       extra_body='<StartTime>2010-11-11T19:46:17</StartTime>'
                                  '<EndTime>2010-11-12T19:46:17</EndTime>')
    specs += _msg_flow('RecordInfo', '17430', DEV, SRV, DEV_IP, SRV_IP,
                       'rec-2', 1, 'z9hG4bK-r2', 3, 100.1,
                       extra_body='<SumNum>100</SumNum>' + _record_items_xml())
    result = _run(specs)
    ev = _rules(result['diagnostics'], 'SIP-009')
    biz = ev[0].evidence.get('business')
    # 总数以 SumNum 为准，并注明抓包内实际含有的明细条数。
    assert '返回 100 条' in biz['summary']
    assert '内含 2 条明细' in biz['summary']
    assert biz['total'] == 100


def test_device_info_business_conclusion():
    specs = []
    specs += _msg_flow('DeviceInfo', '2', SRV, DEV, SRV_IP, DEV_IP,
                       'di-1', 1, 'z9hG4bK-d1', 1, 100.0)
    specs += _msg_flow('DeviceInfo', '2', DEV, SRV, DEV_IP, SRV_IP,
                       'di-2', 1, 'z9hG4bK-d2', 3, 100.1,
                       extra_body='<DeviceName>球机</DeviceName>'
                                  '<Manufacturer>海康</Manufacturer>'
                                  '<Model>DS-2DE</Model><Firmware>V5.6</Firmware>')
    result = _run(specs)
    ev = _rules(result['diagnostics'], 'SIP-009')
    biz = ev[0].evidence.get('business')
    assert biz and biz['kind'] == 'DeviceInfo'
    assert '厂商 海康' in biz['summary']
    assert '型号 DS-2DE' in biz['summary']
    assert '固件 V5.6' in biz['summary']


def test_device_status_business_conclusion_online_offline():
    # 在线状态看 <Online>（ONLINE/OFFLINE），<Status> 是设备自报状态
    # （OK/ERROR），不是在线状态。旧测试把 Status 当 Online 是错的。
    specs = []
    specs += _msg_flow('DeviceStatus', '3', SRV, DEV, SRV_IP, DEV_IP,
                       'ds-1', 1, 'z9hG4bK-s1', 1, 100.0)
    specs += _msg_flow('DeviceStatus', '3', DEV, SRV, DEV_IP, SRV_IP,
                       'ds-2', 1, 'z9hG4bK-s2', 3, 100.1,
                       extra_body='<Online>ONLINE</Online><Status>OK</Status>'
                                  '<Result>OK</Result>')
    specs += _msg_flow('DeviceStatus', '3', DEV, SRV, DEV_IP, SRV_IP,
                       'ds-3', 1, 'z9hG4bK-s3', 5, 100.2, device=CH1,
                       extra_body='<Online>OFFLINE</Online><Status>OK</Status>'
                                  '<Result>OK</Result>')
    result = _run(specs)
    ev = _rules(result['diagnostics'], 'SIP-009')
    biz = ev[0].evidence.get('business')
    assert biz and '在线' in biz['summary']
    assert '离线' in biz['summary']


def test_parse_gb_xml_online_field():
    body = _manscdp('DeviceStatus', '1', extra=(
        '<Online>ONLINE</Online><Status>OK</Status><Result>OK</Result>'))
    out = parse_gb_xml(body.decode('gb18030'))
    assert out.get('Online') == 'ONLINE'
    assert out.get('Status') == 'OK'


def test_device_status_result_error_surfaces():
    # 真实抓包里设备状态响应只有 <Result>ERROR</Result>，没有
    # Online/Status：结论必须报出 ERROR，而不是写“未观察到状态值”。
    specs = []
    specs += _msg_flow('DeviceStatus', '19', SRV, DEV, SRV_IP, DEV_IP,
                       'ds-e1', 1, 'z9hG4bK-e1', 1, 100.0)
    specs += _msg_flow('DeviceStatus', '19', DEV, SRV, DEV_IP, SRV_IP,
                       'ds-e2', 1, 'z9hG4bK-e2', 3, 100.1,
                       extra_body='<Result>ERROR</Result>')
    result = _run(specs)
    ev = _rules(result['diagnostics'], 'SIP-009')
    biz = ev[0].evidence.get('business')
    assert biz and '状态查询返回 ERROR' in biz['summary']
    assert '未观察到状态值' not in biz['summary']


def test_subscribe_catalog_no_business_notify_carries_it():
    # 目录订阅：SUBSCRIBE 只发查询请求、不带结果，内容随 NOTIFY 推送。
    # SUBSCRIBE 组不产业务结论，NOTIFY 组结论写“目录订阅：设备 X 推送目录……”。
    sub = _req('SUBSCRIBE', 'sip:%s@%s' % (DEV, DEV_IP), SRV, 't-sub',
               DEV, '', 'call-sub', 1, 'z9hG4bK-sub', SRV_IP, 5060,
               DEV_IP, 5060,
               extra=[('Content-Type', 'Application/MANSCDP+xml'),
                      ('Event', 'Catalog;id=1894')],
               body=_manscdp('Catalog', '16', device=DEV),
               packet=1, ts=100.0)
    notify = _req('NOTIFY', 'sip:%s@%s' % (SRV, SRV_IP), DEV, 't-not',
                  SRV, '', 'call-not', 1, 'z9hG4bK-not', DEV_IP, 5060,
                  SRV_IP, 5060,
                  extra=[('Content-Type', 'Application/MANSCDP+xml'),
                         ('Event', 'Catalog;id=1894'),
                         ('Subscription-State', 'active')],
                  body=_manscdp('Catalog', '16', device=DEV,
                                extra=_catalog_items_xml()),
                  packet=3, ts=100.1)
    specs = [sub, _resp(200, 'OK', sub, 2, 100.05),
             notify, _resp(200, 'OK', notify, 4, 100.15)]
    result = _run(specs)
    ev = _rules(result['diagnostics'], 'SIP-009')
    assert len(ev) == 2
    sub_ev = [d for d in ev if d.evidence.get('method') == 'SUBSCRIBE'][0]
    not_ev = [d for d in ev if d.evidence.get('method') == 'NOTIFY'][0]
    assert 'business' not in sub_ev.evidence
    biz = not_ev.evidence.get('business')
    assert biz and biz['kind'] == 'Catalog'
    assert biz['summary'].startswith('目录订阅：')
    assert '推送目录' in biz['summary']
    assert '大堂通道' in biz['summary']
    conclusions = result['verdict']['business_conclusions']
    assert len(conclusions) == 1
    assert conclusions[0]['kind'] == 'Catalog'


def test_device_control_business_conclusion_with_result():
    specs = []
    specs += _msg_flow('DeviceControl', '4', SRV, DEV, SRV_IP, DEV_IP,
                       'dc-1', 1, 'z9hG4bK-c1', 1, 100.0,
                       extra_body='<PTZCmd>A50F010000010000E1</PTZCmd>')
    specs += _msg_flow('DeviceControl', '4', DEV, SRV, DEV_IP, SRV_IP,
                       'dc-2', 1, 'z9hG4bK-c2', 3, 100.1,
                       extra_body='<Result>OK</Result>')
    result = _run(specs)
    ev = _rules(result['diagnostics'], 'SIP-009')
    biz = ev[0].evidence.get('business')
    assert biz and '响应结果为 OK' in biz['summary']


def test_keepalive_has_no_business_summary():
    specs = []
    for i in range(3):
        specs += _msg_flow('Keepalive', str(i + 1), DEV, SRV, DEV_IP, SRV_IP,
                           'ka-1', i + 1, 'z9hG4bK-k%d' % (i + 1),
                           2 * i + 1, 100.0 + i * 60,
                           extra_body='<Status>OK</Status>')
    result = _run(specs)
    ev = _rules(result['diagnostics'], 'SIP-009')
    assert len(ev) == 1
    assert 'business' not in ev[0].evidence
    assert result['verdict']['business_conclusions'] == []
    assert result['verdict']['status'] == 'healthy', result['verdict']


def test_diagnose_tolerates_messages_without_content_fields():
    # 旧式 dict 消息（无 xml_items / record_items / gb_fields）不得崩溃，
    # SIP-009 仍只报完成数。
    msgs = [
        {'packet_number': 1, 'timestamp': 1.0, 'is_request': True,
         'method': 'MESSAGE', 'status_code': None, 'call_id': 'c1',
         'cseq_number': 1, 'cseq_method': 'MESSAGE',
         'via_branch': 'z9hG4bK-1', 'source_ip': '10.0.0.3',
         'destination_ip': '10.0.0.1', 'source_port': 5060,
         'destination_port': 5060, 'parse_errors': [], 'sdp_errors': [],
         'gb_command': 'Catalog'},
        {'packet_number': 2, 'timestamp': 1.05, 'is_request': False,
         'method': '', 'status_code': 200, 'call_id': 'c1',
         'cseq_number': 1, 'cseq_method': 'MESSAGE',
         'via_branch': 'z9hG4bK-1', 'source_ip': '10.0.0.1',
         'destination_ip': '10.0.0.3', 'source_port': 5060,
         'destination_port': 5060, 'parse_errors': [], 'sdp_errors': [],
         'gb_command': ''},
    ]
    diags = diagnose({'sessions': [], 'streams': [], 'messages': msgs,
                      'capture_end': 1000.0})
    ev = _rules(diags, 'SIP-009')
    assert len(ev) == 1
    assert ev[0].evidence['completed'] == 1
