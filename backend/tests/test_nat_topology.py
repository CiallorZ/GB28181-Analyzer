# -*- coding: utf-8 -*-
"""NAT / SDP 拓扑摘要：正常、端口不一致、IP 不一致、无 SDP 媒体行。"""
from __future__ import annotations

from app.services import topology


def session(**extra):
    row = dict(id=1, device_id='34020000001310000001',
               channel_id='34020000001320000001', session_type='live',
               initiator_ip='10.12.0.18', receiver_ip='192.168.1.10',
               call_ids=['call-1'])
    row.update(extra)
    return row


def stream(**extra):
    row = dict(id=1, session_id=1, ssrc=0x0A1B2C3D, payload_type=96,
               source_ip='192.168.1.10', source_port=5000,
               destination_ip='10.12.0.18', destination_port=9000,
               transport='UDP', packet_count=300)
    row.update(extra)
    return row


def message(sdp, **extra):
    row = dict(id=1, session_id=1, call_id='call-1', sdp=sdp,
               packet_number=4, is_request=False)
    row.update(extra)
    return row


def sdp(ip='192.168.1.10', port=9000):
    return {'connection_address': ip, 'setup': 'active', 'y_ssrc': '0A1B2C3D',
            'media': [{'type': 'video', 'port': port, 'protocol': 'RTP/AVP'}]}


def test_nat_ip_inference_and_private_address():
    data = topology.summarize(
        [session()],
        [stream(source_ip='1.2.3.4', source_port=5000,
                destination_ip='10.12.0.18', destination_port=9000)],
        [message(sdp(ip='192.168.1.10', port=9000))])
    item = data['sessions'][0]
    assert data['available'] is True
    assert item['source'] == 'sdp+rtp'
    assert item['confidence'] == 'confirmed'
    assert {m['kind'] for m in item['mismatches']} == {'ip'}
    assert item['nat']['inferred'] is True
    assert item['nat']['public_ip'] == '1.2.3.4'
    assert any(node['kind'] == 'nat' for node in item['nodes'])
    actual_edges = [e for e in item['edges'] if e['id'].startswith('actual:')]
    assert actual_edges[0]['target'].startswith('nat:')
    assert data['summary']['mismatched'] == 1


def test_declared_matching_actual_source_is_not_a_mismatch():
    data = topology.summarize([session()], [stream()],
                              [message(sdp(ip='192.168.1.10', port=5000))])
    item = data['sessions'][0]
    assert item['mismatches'] == []
    assert item['nat'] is None
    assert item['source'] == 'sdp+rtp'


def test_port_mismatch_without_nat_node():
    data = topology.summarize([session()], [stream()],
                              [message(sdp(ip='192.168.1.10', port=9100))])
    item = data['sessions'][0]
    kinds = {m['kind'] for m in item['mismatches']}
    assert kinds == {'port'}
    assert item['nat'] is None
    assert any(edge['kind'] == 'declared' and edge['mismatch']
               for edge in item['edges'])
    assert '端口' in item['summary']


def test_ip_mismatch_between_two_public_addresses():
    data = topology.summarize(
        [session()],
        [stream(destination_ip='198.51.100.8', destination_port=9000)],
        [message(sdp(ip='203.0.113.5', port=9000))])
    item = data['sessions'][0]
    assert {m['kind'] for m in item['mismatches']} == {'ip'}
    assert item['nat'] is None
    assert item['declared']['ip'] == '203.0.113.5'
    assert item['actual']['dst_ip'] == '198.51.100.8'


def test_private_to_private_address_difference_is_not_nat():
    data = topology.summarize(
        [session()],
        [stream(source_ip='192.168.1.20', source_port=5000,
                destination_ip='10.12.0.18', destination_port=9000)],
        [message(sdp(ip='192.168.1.10', port=9000))])
    item = data['sessions'][0]
    assert {m['kind'] for m in item['mismatches']} == {'ip'}
    assert item['nat'] is None
    assert '仅确认地址不同' in item['mismatches'][0]['message']


def test_incomplete_five_tuple_does_not_draw_actual_path():
    data = topology.summarize([session()], [stream(source_port=None)],
                              [message(sdp())])
    item = data['sessions'][0]
    assert item['actual'] is None
    assert 'media_missing' in {m['kind'] for m in item['mismatches']}
    assert not any(e['id'].startswith('actual:') for e in item['edges'])


def test_missing_sdp_media_line_is_explicit():
    data = topology.summarize([session()], [stream()], [])
    item = data['sessions'][0]
    kinds = {m['kind'] for m in item['mismatches']}
    assert 'sdp_missing' in kinds
    assert item['confidence'] == 'suspected'
    assert item['source'] == 'rtp_only'
    assert item['declared'] is None
    assert item['nat'] is None


def test_no_sdp_and_no_media_is_insufficient():
    data = topology.summarize([session()], [], [])
    item = data['sessions'][0]
    assert {'sdp_missing', 'media_missing'} <= {m['kind'] for m in item['mismatches']}
    assert item['confidence'] == 'insufficient'
    assert item['source'] == 'none'
    assert item['nodes']  # 节点仍然标注“地址未知”，但不伪造流向


def test_empty_task_returns_available_false():
    data = topology.summarize([], [], [])
    assert data['available'] is False
    assert data['sessions'] == []
    assert data['summary']['sessions'] == 0