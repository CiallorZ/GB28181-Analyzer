import sys

import pytest

from app.core import toolchain
from app.parsers import capture


@pytest.fixture(autouse=True)
def reset_tool_config():
    toolchain.clear_config()
    capture.refresh_tools()
    yield
    toolchain.clear_config()
    capture.refresh_tools()


def test_manual_path_wins_over_environment(tmp_path, monkeypatch):
    manual = tmp_path / 'manual-tshark.exe'
    environment = tmp_path / 'env-tshark.exe'
    manual.write_bytes(b'MZ')
    environment.write_bytes(b'MZ')
    monkeypatch.setenv('TSHARK_PATH', str(environment))

    toolchain.save_config({'tshark': str(manual)})
    assert toolchain.find_tool('tshark') == str(manual)
    state = toolchain.status()['tools']['tshark']
    assert state['source'] == 'manual'
    assert state['available'] is True

    toolchain.clear_config()
    assert toolchain.find_tool('tshark') == str(environment)


def test_tool_api_saves_and_resets_manual_path(client, tmp_path):
    manual = tmp_path / 'custom-tshark.exe'
    manual.write_bytes(b'MZ')

    response = client.put('/api/v1/settings/tools', json={'tshark': str(manual)})
    assert response.status_code == 200
    assert response.json()['tools']['tshark']['source'] == 'manual'
    # P2-23：health 不再回显 tshark_path 等绝对路径，只留可用性布尔值。
    health = client.get('/api/v1/health').json()
    assert 'tshark_path' not in health
    assert health['dependencies']['tshark'] is True

    reset = client.delete('/api/v1/settings/tools')
    assert reset.status_code == 200
    assert reset.json()['tools']['tshark']['configured'] is None


def test_tool_api_probes_version(client):
    response = client.post('/api/v1/settings/tools/probe', json={
        'name': 'tshark', 'path': sys.executable,
    })
    assert response.status_code == 200
    body = response.json()
    assert body['ok'] is True
    assert body['version']


def test_tool_api_rejects_missing_path(client, tmp_path):
    response = client.put('/api/v1/settings/tools', json={
        'ffmpeg': str(tmp_path / 'missing.exe'),
    })
    assert response.status_code == 400
    assert '路径不存在' in response.json()['error']


def test_install_requires_packaged_loopback_desktop(client):
    assert client.post('/api/v1/settings/tools/install').status_code == 403


def test_refresh_reads_one_configuration_snapshot(monkeypatch):
    calls = []
    def snapshot():
        calls.append(True)
        return {}
    monkeypatch.setattr(toolchain, 'load_config', snapshot)
    capture.refresh_tools()
    assert len(calls) == 1
