"""第三轮后端加固 R3-P1-01 / R3-P2-07：统一错误体兜底与脏 IP 校验。"""
from fastapi.testclient import TestClient


def test_unhandled_exception_returns_unified_json_body(monkeypatch):
    """R3-P1-01：未预料异常不再返回 Starlette 纯文本 500。"""
    from app.services import diagnosis

    def boom():
        raise RuntimeError('boom-probe')

    monkeypatch.setattr(diagnosis, 'rule_catalog', boom)
    from app.main import app
    with TestClient(app, raise_server_exceptions=False) as c:
        resp = c.get('/api/v1/rules')
    assert resp.status_code == 500
    assert resp.headers['content-type'].startswith('application/json')
    body = resp.json()
    assert body == {'error': '服务内部错误，请稍后重试',
                    'status': 500, 'code': 'internal_error'}
    # 不回显异常原文
    assert 'boom-probe' not in resp.text


def test_stream_capture_dirty_ip_returns_422(client, db, make_task, tmp_path):
    """R3-P2-07：source_ip 非法时 422，而不是 500 纯文本。"""
    from app.models.entities import MediaStream

    pcap = tmp_path / 'x.pcap'
    pcap.write_bytes(b'\x00')
    task = make_task(path=str(pcap))
    stream = MediaStream(task_id=task.id, source_ip='not-an-ip',
                         destination_ip='10.0.0.2', source_port=5000,
                         destination_port=9000, transport='UDP', ssrc=1,
                         start_time=0.0, end_time=1.0)
    db.add(stream)
    db.commit()
    resp = client.get(f'/api/v1/streams/{stream.id}/capture')
    assert resp.status_code == 422
    assert resp.json()['error'] == '媒体端点地址无效'
