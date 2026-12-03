"""第三轮后端加固 R3-P2-18：extract_fields 回退分支记带 task_id 的警告。"""
from app.parsers import capture
from app.services import analyzer


def test_load_sip_fallback_logs_task_id(db, make_task, monkeypatch, caplog):
    task = make_task()
    called = {}

    def fake_extract(path, fields, display_filter=None, separator='\x1f'):
        called['path'] = path
        return []

    monkeypatch.setattr(capture, 'extract_fields', fake_extract)
    with caplog.at_level('WARNING', logger='gb28181.analyzer'):
        out = analyzer._load_sip(db, task, 'ignored.pcap', rows_raw=None)
    assert out == []
    assert called['path'] == 'ignored.pcap'
    assert any('任务 #%s' % task.id in r.message and 'extract_fields' in r.message
               for r in caplog.records)


def test_load_sip_with_rows_raw_logs_no_fallback_warning(
        db, make_task, caplog):
    """主链路传 rows_raw 时不走回退分支，不应出现该警告。"""
    task = make_task()
    with caplog.at_level('WARNING', logger='gb28181.analyzer'):
        analyzer._load_sip(db, task, 'ignored.pcap', rows_raw=[])
    assert not any('extract_fields' in r.message for r in caplog.records)
