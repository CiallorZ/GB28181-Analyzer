"""架构-③（第一步）：services/ai.py 在 context is None 且 db is None 时
自建短生命周期 SessionLocal，不再依赖调用方 session。"""
import pytest

from app.models.entities import TaskStatus
from app.services import ai


def test_analyze_with_db_none_builds_own_session(db, make_task, monkeypatch):
    """db=None + context=None 时能正常建 context 并返回，不依赖调用方 session。"""
    task = make_task(status=TaskStatus.COMPLETED)
    seen = {}

    def fake_post(body, on_delta=None, cancel_event=None):
        seen['body'] = body
        return '报告'

    monkeypatch.setattr(ai, '_post', fake_post)
    monkeypatch.setattr(ai, 'load_config', lambda: {})
    assert ai.analyze(None, task.id) == '报告'
    user_content = seen['body']['messages'][1]['content']
    assert '点播会话' in user_content


def test_chat_with_db_none_builds_own_session(db, make_task, monkeypatch):
    task = make_task(status=TaskStatus.COMPLETED)
    monkeypatch.setattr(ai, '_post', lambda body, on_delta=None, cancel_event=None: '答复')
    monkeypatch.setattr(ai, 'load_config', lambda: {})
    assert ai.chat(None, task.id, [], '会话有几个？') == '答复'


def test_analyze_with_db_none_and_no_data_still_errors(db, make_task, monkeypatch):
    """无数据的任务：自建 session 读到空 context，仍按原口径报错。"""
    monkeypatch.setattr(ai, 'load_config', lambda: {})
    with pytest.raises(RuntimeError, match='没有可供分析的数据'):
        ai.analyze(None, 999999)


def test_worker_receives_no_request_session(db, make_task, monkeypatch):
    """架构-③（第二步）：SSE worker 收到 db=None，不触碰请求 Session。

    路由入口仍在请求线程内用 db 建 context（合规）；worker 线程内
    收到的必须是 None，否则就是跨线程传 Session。
    """
    from app.api import ai as api_ai
    from app.models.entities import TaskStatus

    task = make_task(status=TaskStatus.COMPLETED)
    seen = {}

    def fake_analyze(db_arg, task_id, on_delta=None, context=None,
                     expert='general', cancel_event=None):
        seen['db'] = db_arg
        seen['context'] = context
        return '报告'

    def fake_chat(db_arg, task_id, history, question, on_delta=None,
                  context=None, expert='general', cancel_event=None):
        seen['chat_db'] = db_arg
        return '答复'

    monkeypatch.setattr(api_ai.ai, 'analyze', fake_analyze)
    monkeypatch.setattr(api_ai.ai, 'chat', fake_chat)

    captured = {}
    original_response = api_ai.StreamingResponse

    class CapturingResponse(original_response):
        def __init__(self, content, *args, **kwargs):
            captured['gen'] = content
            super().__init__(content, *args, **kwargs)

    monkeypatch.setattr(api_ai, 'StreamingResponse', CapturingResponse)

    api_ai.analyze_stream(task.id, api_ai.AnalyzeIn(), db)
    assert 'event: done' in ''.join(captured['gen'])
    assert seen['db'] is None
    assert seen['context'] is not None

    api_ai.chat(task.id, api_ai.ChatIn(question='q'), db)
    assert 'event: done' in ''.join(captured['gen'])
    assert seen['chat_db'] is None


def test_own_session_is_closed_after_build(db, make_task, monkeypatch):
    """自建的 SessionLocal 用完即关（不泄漏连接）。"""
    task = make_task(status=TaskStatus.COMPLETED)
    closed = []
    real_session_local = ai.SessionLocal

    def tracking_session_local():
        s = real_session_local()
        real_close = s.close
        s.close = lambda: (closed.append(1), real_close())
        return s

    monkeypatch.setattr(ai, 'SessionLocal', tracking_session_local)
    monkeypatch.setattr(ai, '_post', lambda body, on_delta=None, cancel_event=None: 'OK')
    monkeypatch.setattr(ai, 'load_config', lambda: {})
    ai.analyze(None, task.id)
    assert closed, '自建 session 未关闭'
