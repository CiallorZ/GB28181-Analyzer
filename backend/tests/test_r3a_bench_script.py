"""第三轮后端加固 R3-P2-21：bench-100mb.py 的 --python 对齐与依赖缺失口径。

用系统解释器（无 dotenv）实跑脚本验证 ImportError 分支；跑完清理
脚本写出的 build/bench-100mb.json 与 bench-data，不污染工作区。
"""
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = ROOT / 'scripts' / 'bench-100mb.py'
OUT = ROOT / 'build' / 'bench-100mb.json'
BENCH_DATA = ROOT / 'build' / 'bench-data'


def test_docstring_and_argparse_agree_on_python_option():
    text = SCRIPT.read_text(encoding='utf-8')
    assert '--python' not in text, 'docstring 与 argparse 仍不一致'


def test_missing_dependency_is_skipped_not_failed():
    assert OUT.parent.exists() or True
    proc = subprocess.run(
        ['/usr/bin/python3', str(SCRIPT), '--size-mb', '1', '--keep'],
        capture_output=True, text=True, timeout=120)
    try:
        assert proc.returncode == 0, proc.stderr[-2000:]
        result = json.loads(OUT.read_text(encoding='utf-8'))
        assert result['extract']['status'] == 'skipped'
        assert '依赖缺失' in result['extract']['reason']
        assert 'dotenv' in result['extract']['reason']
        assert result['parser']['packets'] > 0
    finally:
        OUT.unlink(missing_ok=True)
        shutil.rmtree(BENCH_DATA, ignore_errors=True)
        # --keep 留下的 pcap 在 /tmp 的 bench 临时目录里，随系统清理；
        # build/bench-data 是脚本的 DATA_DIR，也一并清理。
