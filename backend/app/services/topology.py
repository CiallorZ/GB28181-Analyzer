"""SDP 声明地址与 RTP 实际流向的拓扑摘要（只读）。

本模块只使用已经解析入库的 SIP/SDP 与 RTP 五元组，不启动 tshark，
也不推断没有证据的节点。前端据此绘制“设备 → NAT → SIP 平台 → 媒体服务器”
的声明/实际双线拓扑；当 SDP 地址与实际目的地址不一致时标出 mismatch。
"""
from __future__ import annotations

import ipaddress


def _value(row, key, default=None):
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def _is_private(ip: str | None) -> bool:
    if not ip:
        return False
    try:
        return ipaddress.ip_address(ip).is_private
    except ValueError:
        return False


def _addr(ip: str | None, port: int | None) -> str | None:
    if not ip:
        return None
    return f'{ip}:{port}' if port is not None else ip


def _first_sdp(messages):
    for message in messages:
        sdp = _value(message, 'sdp')
        if isinstance(sdp, dict) and sdp.get('connection_address'):
            return sdp, message
    return None, None


def _declared(sdp, message):
    if not sdp:
        return None
    media = (sdp.get('media') or [{}])[0] if sdp.get('media') else {}
    return {
        'ip': sdp.get('connection_address'),
        'port': media.get('port'),
        'transport': media.get('protocol') or sdp.get('setup'),
        'ssrc': sdp.get('y_ssrc'),
        'mode': sdp.get('stream_mode'),
        'packet': _value(message, 'packet_number') if message is not None else None,
    }


def _actual(stream):
    if stream is None:
        return None
    return {
        'src_ip': _value(stream, 'source_ip'),
        'src_port': _value(stream, 'source_port'),
        'dst_ip': _value(stream, 'destination_ip'),
        'dst_port': _value(stream, 'destination_port'),
        'ssrc': _value(stream, 'ssrc'),
        'payload_type': _value(stream, 'payload_type'),
        'transport': _value(stream, 'transport'),
        'packet_count': _value(stream, 'packet_count'),
    }


def _session_topology(session, streams, messages):
    call_ids = set(_value(session, 'call_ids') or [])
    session_id = _value(session, 'id')
    own_messages = [m for m in messages
                    if _value(m, 'session_id') == session_id
                    or (_value(m, 'call_id') in call_ids and call_ids)]
    sdp, sdp_message = _first_sdp(own_messages)
    declared = _declared(sdp, sdp_message)

    own_streams = [s for s in streams if _value(s, 'session_id') == session_id]
    # 优先有包数、有 SSRC 的流；纯信令会话没有媒体流时保持 None。
    primary = max(own_streams, key=lambda s: (_value(s, 'packet_count') or 0),
                  default=None)
    actual = _actual(primary)

    mismatches = []
    if not declared:
        mismatches.append({
            'kind': 'sdp_missing',
            'declared': None, 'actual': _addr((actual or {}).get('dst_ip'),
                                              (actual or {}).get('dst_port')),
            'message': '未发现可用的 SDP 媒体行，无法核对声明地址',
        })
    if not actual:
        mismatches.append({
            'kind': 'media_missing',
            'declared': _addr(declared.get('ip'), declared.get('port')) if declared else None,
            'actual': None,
            'message': '抓包中没有该会话的 RTP 流，声明地址未经实际流量验证',
        })
    if declared and actual:
        if declared['ip'] and actual['dst_ip'] and declared['ip'] != actual['dst_ip']:
            mismatches.append({
                'kind': 'ip', 'declared': declared['ip'], 'actual': actual['dst_ip'],
                'message': f"SDP 声明 {declared['ip']}，实际 RTP 目的地址 {actual['dst_ip']}",
            })
        if (declared['port'] is not None and actual['dst_port'] is not None
                and declared['port'] != actual['dst_port']):
            mismatches.append({
                'kind': 'port',
                'declared': declared['port'], 'actual': actual['dst_port'],
                'message': f"SDP 声明端口 {declared['port']}，实际 RTP 目的端口 {actual['dst_port']}",
            })

    real_mismatch = [m for m in mismatches if m['kind'] in ('ip', 'port')]
    confidence = ('confirmed' if declared and actual and real_mismatch
                  else 'suspected' if declared or actual else 'insufficient')
    source = 'sdp+rtp' if declared and actual else (
        'sdp_only' if declared else 'rtp_only' if actual else 'none')

    # NAT 出口只在实际目的地址与声明不同、且声明地址是私网时给出推断；
    # 不把任何公开地址强行标成 NAT。
    nat = None
    if declared and actual and real_mismatch:
        if (_is_private(declared.get('ip'))
                and not _is_private(actual.get('dst_ip'))):
            nat = {
                'public_ip': actual.get('dst_ip'),
                'public_port': actual.get('dst_port'),
                'inferred': True,
                'basis': 'SDP 为私网地址，抓包实际目的为公网地址',
            }
        elif declared.get('ip') != actual.get('dst_ip'):
            nat = {
                'public_ip': actual.get('dst_ip'),
                'public_port': actual.get('dst_port'),
                'inferred': True,
                'basis': '声明地址与抓包实际目的地址不一致',
            }

    device_ip = (_value(session, 'receiver_ip')
                 or (actual or {}).get('src_ip') or '')
    platform_ip = (_value(session, 'initiator_ip')
                   or (actual or {}).get('dst_ip') or '')
    declared_addr = _addr(declared.get('ip'), declared.get('port')) if declared else None
    actual_addr = _addr((actual or {}).get('dst_ip'), (actual or {}).get('dst_port'))
    nat_addr = _addr(nat.get('public_ip'), nat.get('public_port')) if nat else None

    nodes = [
        {'id': f'device:{session_id}', 'kind': 'device',
         'label': '前端设备',
         'address': _addr(device_ip, (actual or {}).get('src_port')) or '地址未知',
         'tone': 'neutral'},
        {'id': f'platform:{session_id}', 'kind': 'platform',
         'label': 'SIP 平台', 'address': platform_ip or '地址未知',
         'tone': 'neutral'},
        {'id': f'media:{session_id}', 'kind': 'media',
         'label': '媒体接收端',
         'address': actual_addr or declared_addr or '地址未知',
         'tone': 'error' if real_mismatch else 'primary'},
    ]
    if nat:
        nodes.insert(1, {'id': f'nat:{session_id}', 'kind': 'nat',
                         'label': 'NAT 出口', 'address': nat_addr,
                         'tone': 'warning'})
    edges = [
        {'id': f'control:{session_id}', 'source': f'platform:{session_id}',
         'target': f'device:{session_id}', 'kind': 'control', 'label': 'SIP',
         'mismatch': False, 'detail': 'SIP 信令控制路径'},
        {'id': f'actual:{session_id}',
         'source': f'device:{session_id}',
         'target': f'media:{session_id}', 'kind': 'actual', 'label': 'RTP 实际',
         'mismatch': bool(real_mismatch),
         'detail': f'抓包实际流向 {actual_addr or "未捕获"}'},
        {'id': f'declared:{session_id}',
         'source': f'device:{session_id}',
         'target': f'media:{session_id}', 'kind': 'declared', 'label': 'SDP 声明',
         'mismatch': bool(real_mismatch),
         'detail': f'SDP 声明 {declared_addr or "无媒体行"}'},
    ]
    if nat:
        edges.append({'id': f'nat:{session_id}', 'source': f'nat:{session_id}',
                      'target': f'media:{session_id}', 'kind': 'actual',
                      'label': 'NAT 后实际', 'mismatch': True,
                      'detail': nat['basis']})

    return {
        'session_id': session_id,
        'device_id': _value(session, 'device_id'),
        'channel_id': _value(session, 'channel_id'),
        'session_type': _value(session, 'session_type'),
        'declared': declared,
        'actual': actual,
        'nat': nat,
        'mismatches': mismatches,
        'confidence': confidence,
        'source': source,
        'nodes': nodes,
        'edges': edges,
        'summary': _summary(declared, actual, real_mismatch),
    }


def _summary(declared, actual, mismatches) -> str:
    if not declared and not actual:
        return '没有可用于拓扑核对的 SDP 或 RTP 数据'
    if not declared:
        return '只观察到 RTP 实际流向，缺少 SDP 声明地址'
    if not actual:
        return f"SDP 声明 {_addr(declared.get('ip'), declared.get('port'))}，未捕获 RTP"
    if mismatches:
        kinds = '、'.join('IP' if m['kind'] == 'ip' else '端口' for m in mismatches)
        return f"SDP 声明与实际 RTP 的 {kinds} 不一致"
    return 'SDP 声明地址与实际 RTP 目的地址一致'


def summarize(sessions, streams, messages) -> dict:
    """构建任务级拓扑摘要。纯函数，便于单测覆盖四类输入。"""
    items = [_session_topology(s, streams, messages) for s in sessions]
    mismatched = sum(1 for item in items
                     if any(m['kind'] in ('ip', 'port') for m in item['mismatches']))
    notes = [
        '拓扑只使用已解析的 SDP 与 RTP 五元组，不启动外部抓包工具。',
        '虚线为 SDP 声明路径，实线为抓包观察到的实际流向；没有 RTP 时不画实际线。',
    ]
    if not items:
        notes.append('该任务没有可用的业务会话，无法生成拓扑。')
    return {
        'available': bool(items),
        'sessions': items,
        'summary': {
            'sessions': len(items),
            'mismatched': mismatched,
            'with_media': sum(1 for item in items if item['actual']),
            'with_sdp': sum(1 for item in items if item['declared']),
        },
        'notes': notes,
    }