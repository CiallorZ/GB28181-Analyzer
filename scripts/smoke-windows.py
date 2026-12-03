"""Verify the ZIP can be extracted and run with a fresh data directory."""
import argparse
import ctypes
import hashlib
import json
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from ctypes import wintypes
from pathlib import Path

# 示例包分析的期望值，绑定 frontend/public/samples/gb28181-demo.pcap
# 的当前内容；改示例包时同步改这里。
SAMPLE_PACKET_COUNT = 126
SAMPLE_FIRST_SRC_IP = bytes([192, 168, 1, 10])
SAMPLE_SESSION_COUNT = 1
SAMPLE_SIGNAL_STATUS = 'success'
SAMPLE_MEDIA_STATUS = 'received'


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]

def assert_has_icon(exe):
    """EXE 必须嵌有图标资源（RT_GROUP_ICON id 1），
    否则资源管理器里显示未知图标。

    两个打包器都把图标写成 id 1 的 RT_GROUP_ICON：
    PyInstaller 6.19.0（utils/win32/icon.py：iconid 从 1 开始）与
    winres 的 set_icon（默认 id "1"）。LOAD_LIBRARY_AS_DATAFILE 只读资源不执行。
    """
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    LOAD_LIBRARY_AS_DATAFILE = 0x2
    RT_GROUP_ICON = 14
    kernel32.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
    kernel32.LoadLibraryExW.restype = wintypes.HMODULE
    kernel32.FindResourceW.argtypes = [wintypes.HMODULE, wintypes.LPVOID, wintypes.LPVOID]
    kernel32.FindResourceW.restype = wintypes.HANDLE
    kernel32.FreeLibrary.argtypes = [wintypes.HMODULE]
    handle = kernel32.LoadLibraryExW(str(exe), None, LOAD_LIBRARY_AS_DATAFILE)
    assert handle, f'Cannot load {exe}'
    try:
        assert kernel32.FindResourceW(handle, 1, RT_GROUP_ICON), f'No icon resource in {exe}'
    finally:
        kernel32.FreeLibrary(handle)


def expect_ready(base, process):
    deadline = time.monotonic() + 14
    while time.monotonic() < deadline and process.poll() is None:
        try:
            with urllib.request.urlopen(f'{base}/api/v1/health', timeout=0.5) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError):
            time.sleep(0.2)
    raise RuntimeError('Portable application did not start within 14 seconds.')


def desktop_smoke(root):
    """Open the actual WebView2 host, close its own window, then check the engine exits."""
    port = free_port()
    base = f'http://127.0.0.1:{port}'
    exe = root / 'GB28181-Analyzer' / 'GB28181-Analyzer.exe'
    process = subprocess.Popen([exe, '--port', str(port), '--data-dir', root / 'data'])
    handles = []
    user32 = ctypes.windll.user32
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    expected_host = exe.parent / 'shell' / 'AnalyzerShell.exe'
    GA_ROOT = 2

    @callback_type
    def find_window(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not user32.IsWindowVisible(hwnd):
            return True
        # WebView2 会创建继承同一标题的子窗口，只有顶层窗口才响应关窗
        if user32.GetAncestor(hwnd, GA_ROOT) != hwnd:
            return True
        title = ctypes.create_unicode_buffer(160)
        user32.GetWindowTextW(hwnd, title, len(title))
        if '视联网分析工作台' in title.value:
            handle = kernel.OpenProcess(0x1000, False, pid.value)
            if handle:
                try:
                    path = ctypes.create_unicode_buffer(32768)
                    length = wintypes.DWORD(len(path))
                    if kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(length)) and Path(path.value) == expected_host:
                        handles.append(hwnd)
                finally:
                    kernel.CloseHandle(handle)
        return True

    try:
        expect_ready(base, process)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and process.poll() is None and not handles:
            user32.EnumWindows(find_window, 0)
            time.sleep(0.2)
        assert handles, 'Desktop workbench window missing'
        with urllib.request.urlopen(base + '/api/v1/comparisons', timeout=5) as response:
            comparisons = json.load(response)
            assert comparisons['total'] == 0 and comparisons['items'] == [], comparisons
            assert comparisons['page'] == 1 and comparisons['page_size'] == 20, comparisons
        with urllib.request.urlopen(base + '/compare', timeout=5) as response:
            assert 'GB28181 Analyzer' in response.read().decode()
        # A visible HWND may precede the WebView2 event loop being ready.
        # Retry the normal close message without treating a forced kill as success.
        hwnd = wintypes.HWND(handles[0])
        deadline = time.monotonic() + 20
        while process.poll() is None and time.monotonic() < deadline:
            if user32.IsWindow(hwnd):
                assert user32.PostMessageW(hwnd, 0x0010, 0, 0), 'WM_CLOSE could not be queued'
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                continue
        assert process.returncode == 0, f'Desktop did not exit cleanly after WM_CLOSE (rc={process.returncode})'
        with socket.socket() as probe:
            probe.settimeout(1)
            assert probe.connect_ex(('127.0.0.1', port)) != 0, 'Engine still listening'
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)


def analyze_sample(base, sample):
    boundary = 'gb28181-portable-smoke'
    body = (f'--{boundary}\r\n'
            'Content-Disposition: form-data; name="file"; filename="gb28181-demo.pcap"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n').encode()
    upload = urllib.request.Request(
        base + '/api/v1/tasks/upload', data=body + sample + f'\r\n--{boundary}--\r\n'.encode(),
        headers={'Content-Type': f'multipart/form-data; boundary={boundary}'})
    with urllib.request.urlopen(upload, timeout=10) as response:
        task_id = json.load(response)['task_id']
    endpoint = f'{base}/api/v1/tasks/{task_id}'
    with urllib.request.urlopen(urllib.request.Request(endpoint + '/analyze', data=b''), timeout=10):
        pass
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        with urllib.request.urlopen(endpoint, timeout=5) as response:
            state = json.load(response)
        if state['status'] == 'completed':
            break
        assert state['status'] not in ('failed', 'cancelled'), state
        time.sleep(0.2)
    assert state['status'] == 'completed', state
    assert state['summary']['packet_count'] == SAMPLE_PACKET_COUNT
    with urllib.request.urlopen(endpoint + '/packets?page_size=1', timeout=5) as response:
        packet = json.load(response)['items'][0]
    with urllib.request.urlopen(f"{base}/api/v1/packets/{packet['id']}", timeout=10) as response:
        detail = json.load(response)
    assert bytes.fromhex(detail['raw_hex'])[26:30] == SAMPLE_FIRST_SRC_IP
    assert any(field.get('offset') == 26 and field.get('size') == 4
               for layer in detail['layers'] for field in layer['fields']), 'Verified IP byte span missing'
    with urllib.request.urlopen(endpoint + '/report', timeout=5) as response:
        assert 'attachment' in response.headers.get('Content-Disposition', '')

    # 扩展验收链路（P2 产品走查 v1.4.6）：导入示例 → 分析 → 结论 →
    # 帧证据 → 导出报告。会话结论、时序与会话导出必须引用同一证据范围。
    with urllib.request.urlopen(endpoint + '/sessions', timeout=5) as response:
        sessions = json.load(response)
    assert sessions['total'] == SAMPLE_SESSION_COUNT, sessions
    session = sessions['items'][0]
    assert session['signal_status'] == SAMPLE_SIGNAL_STATUS, session
    assert session['media_status'] == SAMPLE_MEDIA_STATUS, session
    session_id = session['id']
    with urllib.request.urlopen(f'{base}/api/v1/sessions/{session_id}/sip', timeout=5) as response:
        sip = json.load(response)
    assert sip['items'], sip
    assert all('dialog_id' in item for item in sip['items']), sip
    sip_frames = {item['packet_id'] for item in sip['items']
                  if item['packet_id'] is not None}
    with urllib.request.urlopen(f'{base}/api/v1/sessions/{session_id}/timeline', timeout=5) as response:
        timeline = json.load(response)
    timeline_frames = {event['packet_id'] for event in timeline['items'] if event['type'] == 'sip'}
    assert timeline_frames <= sip_frames, (timeline_frames, sip_frames)
    with urllib.request.urlopen(f'{base}/api/v1/sessions/{session_id}/report', timeout=5) as response:
        assert 'attachment' in response.headers.get('Content-Disposition', '')
        session_report = response.read().decode()
    assert '会话摘要导出' in session_report
    assert '范围：session' in session_report
    if session.get('device_id'):
        assert session['device_id'] in session_report
    assert f'| {max(sip_frames)} |' in session_report, 'Session report missing frame evidence'
    with urllib.request.urlopen(f'{base}/api/v1/tasks/{task_id}/rtcp', timeout=30) as response:
        rtcp = json.load(response)
    assert 'elapsed_ms' in rtcp and rtcp['elapsed_ms'] >= 0, rtcp


def smoke(archive, browser_only=False, run_analysis=False, desktop_window=False):
    checksum_path = archive.with_suffix(archive.suffix + '.sha256')
    if checksum_path.is_file():
        expected = checksum_path.read_text(encoding='ascii').split()[0]
        with archive.open('rb') as file:
            assert hashlib.file_digest(file, 'sha256').hexdigest() == expected, 'Portable ZIP checksum mismatch'
    with tempfile.TemporaryDirectory(prefix='gb28181-smoke-', ignore_cleanup_errors=True) as temp:
        root = Path(temp)
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(root)
        # R6 图标：两个自产 exe 必须嵌有图标资源。
        # NSH 壳的图标不走 PE 资源断言：
        # nsh package 在 Windows 打包时把它嵌进 exe、同时写出
        # shell/nsh/icon.ico（运行时窗口/任务栏图标从这里读），
        # 这里断言该文件存在。浏览器包没有桌面壳。
        assert_has_icon(root / 'GB28181-Analyzer' / 'engine' / 'AnalyzerEngine.exe')
        if not browser_only:
            assert_has_icon(root / 'GB28181-Analyzer' / 'GB28181-Analyzer.exe')
            assert (root / 'GB28181-Analyzer' / 'shell' / 'nsh' / 'icon.ico').is_file(), 'NSH shell icon.ico missing'
        exe = root / 'GB28181-Analyzer' / 'engine' / 'AnalyzerEngine.exe'
        version = subprocess.check_output([exe, '--version'], text=True, timeout=10).strip()
        port = free_port()
        base = f'http://127.0.0.1:{port}'
        log_path = root / 'desktop.log'
        with log_path.open('wb') as log:
            process = subprocess.Popen(
                [exe, '--no-browser', '--port', str(port), '--data-dir', root / 'data'],
                stdout=log, stderr=subprocess.STDOUT,
            )
            try:
                health = expect_ready(base, process)
                assert health['version'] == version, health
                if health['dependencies']['tshark']:
                    assert health['status'] == 'ok', health
                else:
                    assert health['status'] == 'degraded', health
                    assert 'tshark 缺失' in health['degraded_reasons'], health
                duplicate = subprocess.run(
                    [exe, '--no-browser', '--port', str(free_port()), '--data-dir', root / 'data'],
                    capture_output=True, text=True, timeout=10, check=False,
                )
                assert duplicate.returncode == 1 and 'Another Analyzer instance' in duplicate.stderr
                with urllib.request.urlopen(f'{base}/tasks/1', timeout=5) as response:
                    assert 'GB28181 Analyzer' in response.read().decode()
                with urllib.request.urlopen(f'{base}/samples/gb28181-demo.pcap', timeout=5) as response:
                    sample = response.read()
                    assert sample[:4] == bytes.fromhex('d4 c3 b2 a1')
                with urllib.request.urlopen(f'{base}/api/v1/tasks', timeout=5) as response:
                    assert json.load(response)['items'] == []
                assert (root / 'data' / 'analyzer.db').is_file()
                if run_analysis:
                    assert health['dependencies']['tshark'], 'TShark required for the analysis smoke test'
                    analyze_sample(base, sample)
            except Exception:
                print(log_path.read_text(encoding='utf-8', errors='replace'))
                raise
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=10)
        # 桌面窗口开/关验收：引擎已退出、数据目录锁已释放后才跑，
        # 与 --browser-only 互斥（浏览器包没有桌面壳）。
        if desktop_window and not browser_only:
            desktop_smoke(root)
        starter = root / 'GB28181-Analyzer' / 'Start-Analyzer.cmd'
        if starter.is_file():
            result = subprocess.check_output(['cmd.exe', '/d', '/c', 'call', str(starter), '--version'],
                                             cwd=starter.parent, text=True, timeout=10).strip()
            assert result == version, f'Browser launcher returned an unexpected version: {result}'
        # 桌面包没有 .cmd 启动器：--browser-only 只表示“不启动 GUI 壳”，
        # 上面的引擎健康检查与分析链路已经覆盖它。
        variant = 'browser' if browser_only else 'desktop'
        print(f'Portable {variant} ZIP smoke test passed ({version}).')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--browser-only', action='store_true')
    parser.add_argument('--analyze-sample', action='store_true', help='Run the bundled PCAP through TShark and verify the analysis chain (sessions, frames, report)')
    parser.add_argument('--desktop-window', action='store_true', help='Open the real WebView2 host window, close it with WM_CLOSE and verify the engine exits (Windows only; not with --browser-only)')
    args = parser.parse_args()
    smoke(args.archive, browser_only=args.browser_only, run_analysis=args.analyze_sample, desktop_window=args.desktop_window)
