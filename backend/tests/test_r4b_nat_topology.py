"""第四轮后端复查 R3-P2-26：nat_topology 瘦身查询。

旧实现全量拉三张表（SIP 消息含大正文、全部媒体流）；新实现只取
summarize 用到的列、每会话只取 packet_count 最大的流、只取带 SDP
连接地址的消息。本测试用同一批种子数据，把端点响应与旧全量加载
的 summarize 结果逐字节比对，并断言 SQL 不再取 body/headers 等大列。
"""
from sqlalchemy import event

from app.core import db as db_module
from app.models.entities import (
    BusinessSession, MediaStream, SipMessage, TaskStatus)
from app.services import topology


def _seed(db, task):
    task.status = TaskStatus.COMPLETED
    s1 = BusinessSession(task_id=task.id, call_ids=['call-1'],
                         device_id='34020000001310000001',
                         channel_id='34020000001320000001',
                         session_type='live', initiator_ip='10.12.0.18',
                         receiver_ip='192.168.1.10', start_time=0.0)
    s2 = BusinessSession(task_id=task.id, call_ids=['call-2'],
                         device_id='34020000001310000002',
                         channel_id='34020000001320000002',
                         session_type='live', initiator_ip='10.0.0.5',
                         receiver_ip='10.0.0.6', start_time=1.0)
    db.add_all([s1, s2])
    db.flush()
    streams = [
        MediaStream(task_id=task.id, session_id=s1.id, ssrc=7,
                    transport='UDP', source_ip='192.168.1.10',
                    source_port=5000, destination_ip='10.12.0.18',
                    destination_port=9000, packet_count=100,
                    start_time=0.0, end_time=5.0),
        MediaStream(task_id=task.id, session_id=s1.id, ssrc=7,
                    transport='UDP', source_ip='192.168.1.10',
                    source_port=5000, destination_ip='10.12.0.18',
                    destination_port=9000, packet_count=300,
                    start_time=0.0, end_time=5.0),
        # 与上一条并列最大：Python max 取 id 更小的那条，SQL 同理。
        MediaStream(task_id=task.id, session_id=s1.id, ssrc=8,
                    transport='UDP', source_ip='192.168.1.11',
                    source_port=5001, destination_ip='10.12.0.18',
                    destination_port=9001, packet_count=300,
                    start_time=0.0, end_time=5.0),
        MediaStream(task_id=task.id, session_id=s2.id, ssrc=9,
                    transport='UDP', source_ip='10.0.0.5',
                    source_port=6000, destination_ip='10.0.0.6',
                    destination_port=7000, packet_count=50,
                    start_time=1.0, end_time=6.0),
        # 无会话归属：旧实现加载后也匹配不到任何会话。
        MediaStream(task_id=task.id, session_id=None, ssrc=10,
                    transport='UDP', source_ip='10.9.9.9',
                    source_port=6001, destination_ip='10.9.9.10',
                    destination_port=7001, packet_count=999,
                    start_time=2.0, end_time=7.0),
    ]
    db.add_all(streams)
    sdp1 = {'connection_address': '192.168.1.10', 'setup': 'active',
            'media': [{'type': 'video', 'port': 9000,
                       'protocol': 'RTP/AVP'}]}
    sdp2 = {'connection_address': '10.0.0.9', 'setup': 'active',
            'media': [{'type': 'video', 'port': 7000,
                       'protocol': 'RTP/AVP'}]}
    sdp2_late = {'connection_address': '10.0.0.99', 'setup': 'active',
                 'media': [{'type': 'video', 'port': 7999,
                            'protocol': 'RTP/AVP'}]}
    no_addr = {'media': [{'type': 'video', 'port': 9000,
                          'protocol': 'RTP/AVP'}]}
    messages = [
        # 最早但无 connection_address：_first_sdp 会跳过。
        SipMessage(task_id=task.id, session_id=s1.id, call_id='call-1',
                   timestamp=0.05, sdp=no_addr, packet_id=1,
                   source_ip='192.168.1.10', body='v=0\r\n' + 'x' * 5000,
                   headers={'Via': 'SIP/2.0/UDP x'}),
        SipMessage(task_id=task.id, session_id=s1.id, call_id='call-1',
                   timestamp=0.1, sdp=sdp1, packet_id=2,
                   source_ip='192.168.1.10'),
        # session_id 为空、靠 call_id 归属会话 2。
        SipMessage(task_id=task.id, session_id=None, call_id='call-2',
                   timestamp=0.2, sdp=sdp2, packet_id=3,
                   source_ip='10.0.0.5'),
        SipMessage(task_id=task.id, session_id=s2.id, call_id='call-2',
                   timestamp=0.15, sdp=None, packet_id=4,
                   source_ip='10.0.0.5'),
        SipMessage(task_id=task.id, session_id=s2.id, call_id='call-2',
                   timestamp=0.3, sdp=sdp2_late, packet_id=5,
                   source_ip='10.0.0.5'),
    ]
    db.add_all(messages)
    db.commit()
    return s1, s2


def test_nat_topology_matches_full_load(client, db, make_task):
    """端点响应与旧全量加载的 summarize 结果完全一致。"""
    from sqlalchemy import select
    task = make_task()
    _seed(db, task)
    # 旧实现的全量加载（复制重构前的三条查询）。
    sessions = db.execute(
        select(BusinessSession).where(BusinessSession.task_id == task.id)
        .order_by(BusinessSession.start_time, BusinessSession.id)
    ).scalars().all()
    streams = db.execute(
        select(MediaStream).where(MediaStream.task_id == task.id)
        .order_by(MediaStream.id)
    ).scalars().all()
    messages = db.execute(
        select(SipMessage).where(SipMessage.task_id == task.id)
        .order_by(SipMessage.timestamp, SipMessage.id)
    ).scalars().all()
    expected = topology.summarize(sessions, streams, messages)

    r = client.get('/api/v1/tasks/%d/nat-topology' % task.id)
    assert r.status_code == 200
    assert r.json() == expected
    # 主流应为 packet_count 300、id 更小的那条（source 192.168.1.10）。
    item1 = r.json()['sessions'][0]
    assert item1['actual']['src_ip'] == '192.168.1.10'
    assert item1['actual']['packet_count'] == 300
    # 会话 2 的 SDP 来自 call_id 归属的消息（10.0.0.9，非 10.0.0.99）。
    assert r.json()['sessions'][1]['declared']['ip'] == '10.0.0.9'


def test_nat_topology_queries_are_slim(client, db, make_task):
    """SIP 查询只取瘦身列（含 json_extract 过滤），不取 body/headers。"""
    task = make_task()
    _seed(db, task)
    seen = []

    def _before(conn, cursor, statement, params, context, executemany):
        if 'FROM sip_message' in statement:
            seen.append(statement)

    event.listen(db_module.engine, 'before_cursor_execute', _before)
    try:
        r = client.get('/api/v1/tasks/%d/nat-topology' % task.id)
    finally:
        event.remove(db_module.engine, 'before_cursor_execute', _before)
    assert r.status_code == 200
    assert len(seen) == 1, seen
    stmt = seen[0]
    assert 'json_extract' in stmt, stmt
    assert 'body' not in stmt and 'headers' not in stmt, stmt
