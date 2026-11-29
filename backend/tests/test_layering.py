#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分层守卫：各层的依赖方向必须单向。

用 ast 静态解析 app/**/*.py —— 不 import 任何模块，因此没有副作用，
也不会因为缺少 tshark / 数据库之类的运行条件而失败。

依赖方向（允许）：
    api  ->  services  ->  parsers / models / core
禁止：
    services -> api / schemas      （服务层不得反向依赖 HTTP 契约层）
    parsers  -> api / services / models
    models   -> api / services
    api      -> parsers             （接口层应经由服务层，不直接摸解析器）

已知的存量违规放在 KNOWN_VIOLATIONS 里逐条写明容忍原因：
新增违规会让本文件失败；违规被修掉后 allowlist 会变「过期」，
由 test_allowlist_is_not_stale 提醒同步删除。
"""
from __future__ import annotations

import ast
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
APP_DIR = BACKEND_DIR / 'app'

# 层前缀 -> 该层禁止依赖的模块前缀
FORBIDDEN_IMPORTS = {
    'app.services': ('app.api', 'app.schemas'),
    'app.parsers': ('app.api', 'app.services', 'app.models'),
    'app.models': ('app.api', 'app.services'),
    'app.api': ('app.parsers',),
}

# 存量违规：暂时容忍，每条都要写清原因。
# key = (相对 backend 的文件路径, 导入的绝对模块名)
KNOWN_VIOLATIONS = {
    ('app/api/tasks.py', 'app.parsers.capture'):
        '接口层要用 capture.TSHARK 判断能否重新分析；'
        '等 capture 暴露一个服务层的工具探测接口后再收口。',
    ('app/api/diagnostics.py', 'app.parsers.capture'):
        '原始报文取证要直接调用 capture 提取 PDML 原文；'
        '等 capture 暴露证据提取服务后收口。',
    ('app/api/evidence.py', 'app.parsers.capture'):
        '证据页要直接跑 tshark 取原始报文；同上。',
    ('app/api/intake.py', 'app.parsers.capture'):
        '网卡抓包入口要调用 capture 的抓包与校验能力；同上。',
    ('app/api/settings.py', 'app.parsers.capture'):
        '工具链刷新入口要调用 capture.refresh_tools()；同上。',
}

# 历史违规：曾经存在、现在已经修掉。
# 修掉之后如果有人把导入加回来，下面的普通违规检查会直接失败。
RETIRED_VIOLATIONS = {
    ('app/services/report.py', 'app.schemas.task'):
        'A10 起报告服务自己拼 JSON 字段，不再依赖 HTTP 契约层。',
}


# ---------------------------------------------------------------
# 静态解析
# ---------------------------------------------------------------
def _module_name(path: Path) -> str:
    """app/api/tasks.py -> app.api.tasks"""
    parts = list(path.relative_to(BACKEND_DIR).with_suffix('').parts)
    if parts and parts[-1] == '__init__':
        parts = parts[:-1]
    return '.'.join(parts)


def _is_module(name: str) -> bool:
    """该绝对模块名是否对应仓库里的一个模块（文件或包）。"""
    if not name or name.startswith('.'):
        return False
    rel = Path(*name.split('.'))
    return ((BACKEND_DIR / rel).with_suffix('.py').exists()
            or (BACKEND_DIR / rel / '__init__.py').exists())


def _resolve(module_name: str, level: int, imported: str | None) -> str:
    """相对导入 -> 绝对模块名。level=1 表示当前包，level=2 表示上一级。"""
    if level == 0:
        return imported or ''
    package = module_name.split('.')[:-1]
    base = package if level == 1 else package[:len(package) - (level - 1)]
    if not base:
        return imported or ''
    return '.'.join(base + ([imported] if imported else []))


def imported_modules(path: Path) -> set[str]:
    """该文件导入到的绝对模块名集合（只看 import 语句，不执行代码）。"""
    module_name = _module_name(path)
    tree = ast.parse(path.read_text(encoding='utf-8'))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = _resolve(module_name, node.level, node.module)
            if not base:
                continue
            targets = []
            for alias in node.names:
                if alias.name == '*':
                    continue
                candidate = '%s.%s' % (base, alias.name)
                # 只有确实是子模块时才记子模块名，否则记成「从包里取一个名字」
                if _is_module(candidate):
                    targets.append(candidate)
            if targets:
                found.update(targets)
            else:
                found.add(base)
    return found


def _layer_of(module_name: str) -> str | None:
    for layer in FORBIDDEN_IMPORTS:
        if module_name == layer or module_name.startswith(layer + '.'):
            return layer
    return None


def violations() -> list[tuple[str, str, str]]:
    """返回 [(文件, 导入的模块, 规则说明)]，每个违规一条。"""
    out = []
    for path in sorted(APP_DIR.rglob('*.py')):
        rel = path.relative_to(BACKEND_DIR).as_posix()
        module_name = _module_name(path)
        layer = _layer_of(module_name)
        if not layer:
            continue
        forbidden = FORBIDDEN_IMPORTS[layer]
        for imported in sorted(imported_modules(path)):
            for prefix in forbidden:
                if imported == prefix or imported.startswith(prefix + '.'):
                    out.append((rel, imported,
                                '%s 层不得依赖 %s 层' % (layer, prefix)))
                    break
    return out


# ---------------------------------------------------------------
# 用例
# ---------------------------------------------------------------
def test_layer_rules_cover_required_directions():
    """守卫本身要覆盖任务书要求的依赖方向，别被改空了。"""
    assert 'app.api' in FORBIDDEN_IMPORTS['app.services']
    assert 'app.schemas' in FORBIDDEN_IMPORTS['app.services']
    assert 'app.api' in FORBIDDEN_IMPORTS['app.parsers']
    assert 'app.services' in FORBIDDEN_IMPORTS['app.parsers']
    assert 'app.models' in FORBIDDEN_IMPORTS['app.parsers']
    assert 'app.api' in FORBIDDEN_IMPORTS['app.models']
    assert 'app.services' in FORBIDDEN_IMPORTS['app.models']


def test_no_new_layering_violations():
    """只允许 KNOWN_VIOLATIONS 里登记过的存量违规。"""
    new = [(f, m, why) for f, m, why in violations()
           if (f, m) not in KNOWN_VIOLATIONS]
    assert not new, '\n'.join(
        '分层违规：%s 导入了 %s（%s）。\n'
        '  请改成经由服务层调用；确属必要的话，'
        '在 KNOWN_VIOLATIONS 里登记并写明原因。' % (f, m, why)
        for f, m, why in new)


def test_allowlist_is_not_stale():
    """allowlist 里的每一条都必须仍是代码里真实存在的导入。

    违规被修掉后 allowlist 就过期了，必须同步删掉这条登记。
    """
    stale = []
    for (rel, module), reason in KNOWN_VIOLATIONS.items():
        path = BACKEND_DIR / rel
        assert path.exists(), 'allowlist 指向的文件不存在：%s' % rel
        if module not in imported_modules(path):
            stale.append('%s -> %s' % (rel, module))
    assert not stale, '\n'.join(
        'allowlist 已过期：%s 已经不再导入，'
        '请从 KNOWN_VIOLATIONS 中删掉对应条目。' % item
        for item in stale)


def test_retired_violations_stay_fixed():
    """修掉的历史违规不许悄悄回来。"""
    back = []
    for (rel, module), reason in RETIRED_VIOLATIONS.items():
        path = BACKEND_DIR / rel
        if module in imported_modules(path):
            back.append('%s 又导入了 %s（%s）' % (rel, module, reason))
    assert not back, '\n'.join(back)


def test_import_extraction_finds_real_imports():
    """解析器自身要靠谱：抽查几个确实存在的导入。"""
    report = BACKEND_DIR / 'app' / 'services' / 'report.py'
    assert imported_modules(report), 'report.py 至少要导入一些模块'
    tasks = BACKEND_DIR / 'app' / 'api' / 'tasks.py'
    assert 'app.parsers.capture' in imported_modules(tasks)
    assert 'app.services.report' in imported_modules(tasks)
    assert 'app.core.analysis_control' in imported_modules(tasks)
    diagnosis = BACKEND_DIR / 'app' / 'services' / 'diagnosis.py'
    assert 'app.services.rule_meta' in imported_modules(diagnosis)
