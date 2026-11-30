# -*- coding: utf-8 -*-
"""单文件离线 HTML 报告：脱敏、转义、自包含与 1 MB 上限。"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from app.services import report


def task(summary=None):
    return SimpleNamespace(
        id=7, name='园区点播 <script>alert(1)</script>',
        summary=summary or {}, completed_at=datetime(2026, 11, 30, 10, 0, 0, tzinfo=timezone.utc))


def file():
    return SimpleNamespace(filename='现场-<img src=x onerror=alert(1)>.pcapng',
                           file_size=1024, duration=12.5)


def session(device='34020000001310000001'):
    return SimpleNamespace(
        id=1, device_id=device, channel_id='34020000001320000001',
        start_time=0.1, total_duration=10.0, signal_status='success',
        media_status='received', diagnostic_count=1)


def stream():
    return SimpleNamespace(
        ssrc=0x0A1B2C3D, transport='UDP', source_ip='192.168.1.10',
        source_port=5000, destination_ip='10.12.0.18', destination_port=9000,
        packet_count=100, avg_bitrate=1000.0, jitter_avg=2.0,
        seq_gap_count=0, codec='H.264', width=1920, height=1080)


def diagnostic(title='SSRC <script>alert(2)</script>',
               description='设备 34020000001310000001 从 192.168.1.10 发流'):
    return SimpleNamespace(
        severity='warning', rule_id='SDP-002', title=title,
        description=description, evidence_level='confirmed',
        evidence={'Authorization': 'Bearer secret-token',
                  'password': 'p@ss', 'note': '<img src=x onerror=alert(3)>'},
        possible_causes=['NAT <script>bad</script>'],
        recommendations=['核对 10.12.0.18'], device_id='34020000001310000001',
        timestamp=1.2)


def message(method='INVITE', status=None, src='192.168.1.10', dst='10.12.0.18'):
    return SimpleNamespace(timestamp=1.0, is_request=status is None,
                           method=method if status is None else None,
                           status_code=status, source_ip=src,
                           destination_ip=dst)


def summary():
    return {
        'packet_count': 120, 'session_count': 1, 'signal_success_rate': 100.0,
        'sessions_with_media': 1, 'total_streams': 1, 'avg_jitter_ms': 2.0,
        'avg_first_media_latency': 0.1,
        'diagnostics': {'critical': 0, 'warning': 1, 'info': 0},
        'verdict': {'status': 'attention', 'confidence': 'suspected',
                    'headline': '信令成功但媒体地址不一致 <b>',
                    'lead_rule_ids': ['SDP-002'],
                    'actions': ['核对 SDP <script>x</script>'],
                    'stages': [{'label': '媒体链路', 'status': 'warning',
                                'summary': '抓包点未捕获匹配 RTP'}]},
        'root_cause': {'label': 'SDP 与实际媒体不一致', 'confidence': 'suspected',
                       'chain': ['INVITE 声明 192.168.1.10', '未见 RTP'],
                       'next_check': '核对 NAT 端口'},
    }


def build(**options):
    return report.build_standalone_html(
        task(summary()), file(), [session()], [stream()], [diagnostic()],
        [message(), message(status=200, src='10.12.0.18', dst='192.168.1.10')],
        options=options or {'ip': True, 'device': True})


def test_report_is_self_contained_and_escaped():
    html = build()
    assert html.startswith('<!doctype html>')
    assert 'GB28181 抓包分析报告' in html
    assert '一眼' not in html  # 不依赖外部 Markdown 渲染
    assert '<script>alert(1)</script>' not in html
    assert '<img src=x onerror=alert(1)>' not in html
    assert '&lt;script&gt;alert(2)&lt;/script&gt;' in html
    assert '&lt;img src=x onerror=alert(1)&gt;' in html
    # 内联 CSS / JS / SVG；无外部资源引用
    assert '<style>' in html and '<script>' in html and '<svg' in html
    for bad in ('src="http', "src='http", 'href="http', "href='http",
                '@import', 'url(http'):
        assert bad not in html
    assert '192.168.1.10' not in html
    assert '10.12.0.18' not in html
    assert '34020000001310000001' not in html
    assert 'EP-A' in html and 'EP-B' in html and '[设备ID]' in html
    # 两个端点仍分属两条泳道，SIP 双向箭头不会被归并成自环。
    assert html.count('EP-A') >= 2 and html.count('EP-B') >= 2
    assert 'Bearer secret-token' not in html
    assert 'secret-token' not in html
    assert 'p@ss' not in html
    assert 'Authorization=[已移除]' in html
    assert '认证字段始终移除' in html
    assert '最可能失败环节' in html and 'SDP 与实际媒体不一致' in html
    assert '10:00:00' in html  # 时间不能被误判成 IPv6


def test_redaction_switches_keep_values_but_credentials_still_removed():
    html = build(ip=False, device=False)
    assert '192.168.1.10' in html
    assert '34020000001310000001' in html
    assert 'Bearer secret-token' not in html
    assert 'secret-token' not in html
    assert 'p@ss' not in html
    assert '本次关闭了部分脱敏' in html

    only_ip = build(device=False)
    assert 'EP-A' in only_ip and '192.168.1.10' not in only_ip
    assert '34020000001310000001' in only_ip

    only_device = build(ip=False)
    assert '192.168.1.10' in only_device
    assert '34020000001310000001' not in only_device


def test_ipv6_compressed_and_port_forms_are_redacted_stably():
    messages = [
        message(method='INVITE', src='2001:db8::1', dst='fe80::2'),
        message(status=200, src='fe80::2', dst='[2001:db8::1]:5060'),
    ]
    html = report.build_standalone_html(
        task(summary()), file(), [session()], [stream()], [diagnostic()],
        messages, options={'ip': True, 'device': True})
    for raw in ('2001:db8::1', '2001:0db8:0000:0000:0000:0000:0000:0001',
                'fe80::2', 'fe80:0000:0000:0000:0000:0000:0000:0002'):
        assert raw not in html
    assert 'EP-A' in html and 'EP-B' in html


def test_endpoint_labels_are_stable_across_sections():
    html = build()
    import re
    labels = re.findall(r'EP-[A-Z0-9]+', html)
    assert labels
    # 所有出现都用同一组稳定标签，不再残留 [IP]。
    assert '[IP]' not in html
    assert len(set(labels)) == 2


def test_credentials_in_filename_and_nested_evidence_are_removed():
    f = file()
    f.filename = 'Authorization: Bearer file-secret 192.168.1.10.pcap'
    message_obj = message()
    message_obj.source_ip = '192.168.1.10'
    html = report.build_standalone_html(
        task(summary()), f, [session()], [stream()], [diagnostic()],
        [message_obj], options={'ip': True, 'device': True})
    assert 'file-secret' not in html
    assert 'Authorization: Bearer' not in html
    # 文件名里紧邻扩展名的 IPv4 也必须替换。
    assert '192.168.1.10' not in html


def test_all_address_and_auth_forms_are_redacted_under_every_switch():
    f = file()
    f.filename = '现场-192.168.1.10.pcapng'
    st = stream()
    st.source_ip, st.source_port = '2001:db8::1', 50000
    st.destination_ip, st.destination_port = '10.12.0.18', 9000
    diag = diagnostic(
        description=('Proxy-Authenticate: Basic realm="camera" '
                     'Authentication-Info: nextnonce="abc" '
                     '媒体 2001:db8::1:50000 发往 192.168.0.0/24 与 2001:db8::/32'))
    diag.evidence = {
        'Authorization': 'Bearer header-secret',
        'Proxy-Authorization': 'Bearer proxy-secret',
        'WWW-Authenticate': 'Digest realm="r"',
        'headers': 'Proxy-Authentication-Info: nextnonce="nested"',
    }
    diag.possible_causes = ['X-Authorization: Bearer cause-secret']
    secrets = ('header-secret', 'proxy-secret', 'nextnonce', 'realm="r"',
               'cause-secret', 'camera')
    html = report.build_standalone_html(
        task(summary()), f, [session()], [st], [diag],
        [message(src='2001:db8::1', dst='10.12.0.18')],
        options={'ip': True, 'device': True})
    for raw in ('192.168.1.10', '10.12.0.18', '2001:db8::1', '192.168.0.0/24',
                '2001:db8::/32', '2001:db8::1:50000'):
        assert raw not in html
    for secret in secrets:
        assert secret not in html
    assert 'EP-A.pcapng' in html
    assert 'EP-B:50000' in html
    assert '10:00:00' in html

    for ip in (True, False):
        for device in (True, False):
            combo = report.build_standalone_html(
                task(summary()), f, [session()], [st], [diag],
                [message(src='2001:db8::1', dst='10.12.0.18')],
                options={'ip': ip, 'device': device})
            for secret in secrets:
                assert secret not in combo
            if not ip:
                assert '192.168.1.10' in combo  # 开关关闭时保留地址
                assert '2001:db8::1' in combo


def test_report_caps_at_one_megabyte_and_notes_truncation(monkeypatch):
    big_sessions = [session(device=('9' * 20) + 'x' * 4000) for _ in range(400)]
    big_streams = []
    for _ in range(400):
        item = stream()
        item.transport = 'x' * 4000
        item.source_ip = 'a' * 4000
        item.destination_ip = 'b' * 4000
        big_streams.append(item)
    big_diagnostics = [diagnostic(description='x' * 8000) for _ in range(400)]
    big_messages = [message() for _ in range(5000)]
    monkeypatch.setattr(report, 'MAX_STANDALONE_BYTES', 30_000)
    html = report.build_standalone_html(
        task(summary()), file(), big_sessions, big_streams, big_diagnostics,
        big_messages, options={'ip': True, 'device': True})
    assert len(html.encode('utf-8')) <= 30_000
    assert any(token in html for token in (
        '已自动截断', '已进一步截断', '移除全部明细', '已裁剪', '仅保留结论'))
    assert html.rstrip().endswith('</html>')


def test_arbitrary_oversized_summary_still_capped_at_one_megabyte():
    huge = '摘要' * 800_000  # 1.6 MB UTF-8 的异常摘要
    summ = summary()
    summ['verdict']['headline'] = huge
    summ['verdict']['actions'] = [huge] * 50
    summ['verdict']['stages'] = [{'label': huge, 'status': 'warning',
                                  'summary': huge}] * 20
    summ['root_cause']['chain'] = [huge] * 200
    diags = [diagnostic(description=huge * 2) for _ in range(20)]
    html = report.build_standalone_html(
        task(summ), file(), [session()] * 100, [stream()] * 100, diags,
        [message()] * 1000, options={'ip': True, 'device': True})
    assert len(html.encode('utf-8')) <= report.MAX_STANDALONE_BYTES
    assert html.rstrip().endswith('</html>')