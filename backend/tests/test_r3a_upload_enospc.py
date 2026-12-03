"""第三轮后端加固 R3-P2-14：普通上传磁盘满返 507，与断点续传同口径。"""
import builtins
import errno

from app.core.config import settings


class _DiskFullFile:
    """write 即报 ENOSPC 的替身文件对象。"""

    def write(self, _chunk):
        raise OSError(errno.ENOSPC, 'No space left on device')

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_upload_disk_full_returns_507(client, tmp_path, monkeypatch):
    real_open = builtins.open
    monkeypatch.setattr(settings, 'UPLOAD_DIR', tmp_path)

    def fake_open(path, mode='r', *args, **kwargs):
        if mode == 'wb' and str(path).startswith(str(tmp_path)):
            return _DiskFullFile()
        return real_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, 'open', fake_open)
    content = b'\xd4\xc3\xb2\xa1' + b'\x00' * 100  # 合法 pcap 魔数
    resp = client.post('/api/v1/tasks/upload',
                       files={'file': ('x.pcap', content,
                                       'application/octet-stream')})
    assert resp.status_code == 507
    assert '释放空间后可重试' in resp.json()['error']
    # 残留文件已删、DB 无记录（与旧 500 行为一致）。
    assert list(tmp_path.iterdir()) == []
