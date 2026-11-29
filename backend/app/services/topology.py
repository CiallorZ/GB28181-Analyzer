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
    values = {
        'src_ip': _value(stream, 'source_ip'),
        'src_port': _value(stream, 'source_port'),
        'dst_ip': _value(stream, 'destination_ip'),
        'dst_port': _value(stream, 'destination_port'),
    }
    # 只有完整五元组才画实线；缺任意一端时不能声称观察到了媒体路径。
    if not (values['src_ip'] and values['src_port'] is not None
            and values['dst_ip'] and values['dst_port'] is not None):
        return None
    values.update({
        'ssrc': _value(stream, 'ssrc'),
        'payload_type': _value(stream, 'payload_type'),
        'transport': _value(stream, 'transport'),
        'packet_count': _value(stream, 'packet_count'),
    })
    return values


def _matches(ip, port, other_ip, other_port):
    ip_match = bool(ip and other_ip and ip == other_ip)
    port_match = (port is not None and other_port is not None
                  and port == other_port)
    return ip_match, port_match


def _session_topology(session, streams, messages):
    call_ids = set(_value(session, 'call_ids') or [])
    session_id = _value(session, 'id')
    own_messages = [m for m in messages
                    if _value(m, 'session_id') == session_id
                    or (_value(m, 'call_id') in call_ids and call_ids)]
    sdp, sdp_message = _first_sdp(own_messages)
    declared = _declared(sdp, sdp_message)

    own_streams = [s for s in streams if _value(s, 'session_id') == session_id]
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
            'message': '抓包中没有完整五元组的 RTP 流，声明地址未经实际流量验证',
        })
    if declared and actual:
        declared_ip = declared.get('ip')
        declared_port = declared.get('port')
        src_ip_match, src_port_match = _matches(
            declared_ip, declared_port, actual['src_ip'], actual['src_port'])
        dst_ip_match, dst_port_match = _matches(
            declared_ip, declared_port, actual['dst_ip'], actual['dst_port'])
        if not src_ip_match and not dst_ip_match:
            mismatches.append({
                'kind': 'ip', 'declared': declared_ip,
                'actual': f"{actual['src_ip']} → {actual['dst_ip']}",
                'message': (f"SDP 声明 {declared_ip}，实际 RTP 源/目的为 "
                            f"{actual['src_ip']} / {actual['dst_ip']}；"
                            "仅确认地址不同"),
            })
        if not src_port_match and not dst_port_match:
            mismatches.append({
                'kind': 'port', 'declared': declared_port,
                'actual': f"{actual['src_port']} → {actual['dst_port']}",
                'message': (f"SDP 声明端口 {declared_port}，实际 RTP 源/目的端口为 "
                            f"{actual['src_port']} / {actual['dst_port']}；"
                            "仅确认端口不同"),
            })

    real_mismatch = [m for m in mismatches if m['kind'] in ('ip', 'port')]
    confidence = ('confirmed' if declared and actual and real_mismatch
                  else 'suspected' if declared or actual else 'insufficient')
    source = 'sdp+rtp' if declared and actual else (
        'sdp_only' if declared else 'rtp_only' if actual else 'none')

    # NAT 只在“SDP 为私网、抓包实际源为公网”时推断；私网对私网或
    # 声明匹配源/目的时都只记录“地址不同/一致”，不生成 NAT 节点。
    nat = None
    if declared and actual:
        declared_ip = declared.get('ip')
        actual_src = actual.get('src_ip')
        if (declared_ip and actual_src and declared_ip != actual_src
                and _is_private(declared_ip) and not _is_private(actual_src)):
            nat = {
                'public_ip': actual_src,
                'public_port': actual.get('src_port'),
                'inferred': True,
                'basis': 'SDP 为私网地址，抓包实际源为公网地址',
            }

    platform_ip = (_value(session, 'initiator_ip')
                   or _value(sdp_message, 'source_ip') or '')
    if nat:
        # NAT 推断时设备节点承载 SDP 声明地址，真实公网源放在 NAT 节点；
        # 只有 NAT → 媒体 Receive 段对应验证过的实际五元组。
        device_ip = declared.get('ip') or _value(session, 'receiver_ip') or ''
        device_port = declared.get('port')
        device_label = '前端设备（SDP 声明）'
    else:
        device_ip = ((actual or {}).get('src_ip')
                     or _value(session, 'receiver_ip') or '')
        device_port = ((actual or {}).get('src_port')
                       if actual else declared.get('port') if declared else None)
        device_label = ('前端设备（观察源）' if actual and declared
                        and declared.get('ip') != device_ip else '前端设备')
    declared_addr = _addr(declared.get('ip'), declared.get('port')) if declared else None
    actual_addr = (_addr(actual.get('src_ip'), actual.get('src_port')) + ' → '
                   + _addr(actual.get('dst_ip'), actual.get('dst_port'))
                   if actual else None)
    media_ip = ((actual or {}).get('dst_ip') if actual
                else declared.get('ip') if declared else '')
    media_port = ((actual or {}).get('dst_port') if actual
                  else declared.get('port') if declared else None)
    nat_addr = _addr(nat.get('public_ip'), nat.get('public_port')) if nat else None

    nodes = [
        {'id': f'device:{session_id}', 'kind': 'device',
         'label': device_label,
         'address': _addr(device_ip, device_port) or '地址未知',
         'tone': 'neutral'},
        {'id': f'platform:{session_id}', 'kind': 'platform',
         'label': 'SIP 平台', 'address': platform_ip or '地址未知',
         'tone': 'neutral'},
        {'id': f'media:{session_id}', 'kind': 'media',
         'label': '媒体接收端',
         'address': _addr(media_ip, media_port) or '地址未知',
         'tone': 'error' if real_mismatch else 'primary'},
    ]
    if nat:
        nodes.insert(1, {'id': f'nat:{session_id}', 'kind': 'nat',
                         'label': 'NAT 出口（推断）', 'address': nat_addr,
                         'tone': 'warning', 'evidence': 'suspected'})

    edges = [{
        'id': f'control:{session_id}', 'source': f'platform:{session_id}',
        'target': f'device:{session_id}', 'kind': 'control', 'label': 'SIP 控制',
        'mismatch': False, 'evidence': 'declared',
        'detail': f'SIP 信令控制路径（{platform_ip or "平台地址未知"}）',
    }]
    if actual:
        if nat:
            # 推断链路：SDP 私网设备 → 公网 NAT。它不是实际五元组观察结果，
            # 因此只能是虚线并标注“推断/疑似”。
            edges.append({
                'id': f'inferred:{session_id}',
                'source': f'device:{session_id}', 'target': f'nat:{session_id}',
                'kind': 'inferred', 'label': '推断 NAT 映射',
                'mismatch': False, 'evidence': 'suspected',
                'detail': f"{nat['basis']}（证据等级：疑似）"})
            # 唯一实线：实际五元组的公网源 → 私网目的。
            observed_src = _addr(actual.get('src_ip'), actual.get('src_port'))
            observed_dst = _addr(actual.get('dst_ip'), actual.get('dst_port'))
            edges.append({
                'id': f'actual:{session_id}',
                'source': f'nat:{session_id}', 'target': f'media:{session_id}',
                'kind': 'actual', 'label': 'RTP 实际（五元组）',
                'mismatch': bool(real_mismatch), 'evidence': 'confirmed',
                'detail': f'抓包实际 {observed_src} → {observed_dst}'})
        else:
            edges.append({'id': f'actual:{session_id}',
                          'source': f'device:{session_id}',
                          'target': f'media:{session_id}', 'kind': 'actual',
                          'label': 'RTP 实际（五元组）',
                          'mismatch': bool(real_mismatch),
                          'evidence': 'confirmed',
                          'detail': f'抓包实际 {actual_addr}'})
    if declared:
        # SDP 声明永远虚线，即使地址恰好等于观察目的端也标明来源。
        edges.append({'id': f'declared:{session_id}',
                      'source': f'device:{session_id}',
                      'target': f'media:{session_id}', 'kind': 'declared',
                      'label': 'SDP 声明', 'mismatch': bool(real_mismatch),
                      'evidence': 'declared',
                      'detail': f'SDP 声明 {declared_addr or "无媒体行"}'})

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
    return 'SDP 声明地址与实际 RTP 源/目的地址一致'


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