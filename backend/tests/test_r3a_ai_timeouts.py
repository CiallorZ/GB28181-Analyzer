"""第三轮后端加固 R3-P2-13：AI 流式调用总时长与空闲上限。"""
import pytest

from app.services import ai


class _Response:
    def __init__(self, lines):
        self.lines = lines
        self.closed = False

    def __iter__(self):
        return iter(self.lines)

    def close(self):
        self.closed = True


class _Opener:
    def __init__(self, response):
        self.response = response

    def open(self, request, timeout):
        return self.response


def _install(monkeypatch, response):
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'test-key')
    monkeypatch.setattr(ai, 'load_config', lambda: {})
    monkeypatch.setattr(ai.urllib.request, 'build_opener',
                        lambda *args: _Opener(response))


def _clock(monkeypatch, values):
    """按调用顺序返回 fake 时间；用完后停在最后一个值。"""
    it = iter(values)

    def fake():
        try:
            return next(it)
        except StopIteration:
            return values[-1]

    monkeypatch.setattr(ai.time, 'monotonic', fake)


_CHUNK = b'data: {"choices":[{"delta":{"content":"partial"}}]}\n'
_DONE = b'data: [DONE]\n'


def test_stream_total_timeout(monkeypatch):
    _install(monkeypatch, _Response([_CHUNK, _DONE]))
    # started_at=0，第一块到达时已过 301 秒 → 总时长上限触发。
    _clock(monkeypatch, [0.0, 301.0])
    with pytest.raises(RuntimeError, match='模型连接中断'):
        ai._post({}, lambda value: None)


def test_stream_idle_timeout(monkeypatch):
    _install(monkeypatch, _Response([_CHUNK, _DONE]))
    # started_at=0，第一块到达时空闲 61 秒（无 data: 行）→ 空闲上限触发。
    _clock(monkeypatch, [0.0, 61.0])
    with pytest.raises(RuntimeError, match='模型连接中断'):
        ai._post({}, lambda value: None)


def test_stream_within_limits_still_completes(monkeypatch):
    resp = _Response([_CHUNK, _DONE])
    _install(monkeypatch, resp)
    _clock(monkeypatch, [0.0, 10.0, 10.0, 20.0])
    assert ai._post({}, lambda value: None) == 'partial'
    assert resp.closed


def test_stream_heartbeat_comments_do_not_reset_idle(monkeypatch):
    """非 data: 行（如 SSE 心跳注释）不算数据，不重置空闲计时。"""
    resp = _Response([b': ping\n', _CHUNK, _DONE])
    _install(monkeypatch, resp)
    # started_at=0；心跳在 30 秒到达（不重置），数据块在 61 秒到达 → 超限。
    _clock(monkeypatch, [0.0, 30.0, 61.0])
    with pytest.raises(RuntimeError, match='模型连接中断'):
        ai._post({}, lambda value: None)
