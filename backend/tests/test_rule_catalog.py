#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则清单必须诚实反映实现状态

历史上 `/api/rules` 把全部规则都列出来，但只有一部分有检测逻辑。
用户看到"规则清单"会默认这些规则都在跑，从而把"没报错"误读成"没问题"。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services import diagnosis


def test_catalog_marks_every_rule():
    catalog = diagnosis.rule_catalog()
    # 规则数量随能力演进变化，这里断言「清单与规则表一致」而不是写死个数。
    assert len(catalog) == len(diagnosis.RULES)
    assert {r['id'] for r in catalog} == set(diagnosis.RULES)
    assert all(isinstance(r['implemented'], bool) for r in catalog)
    assert sum(1 for r in catalog if r['implemented']) == len(
        diagnosis.RULE_IMPLEMENTED)


def test_implemented_set_matches_source():
    """防止清单与实际检测逻辑漂移：源码里出现的 rule_id 才算已接入"""
    src = Path(diagnosis.__file__).read_text(encoding='utf-8')
    used = set(re.findall(r"rule_id='([A-Z]+-\d+)'", src))
    assert used == set(diagnosis.RULE_IMPLEMENTED)
    assert used <= set(diagnosis.RULES)


def test_implemented_set_is_derived_from_detection_code():
    """RULE_IMPLEMENTED 必须等于检测代码真的能产出的规则集合。

    用 ast 精确找出 Diagnostic(rule_id='XXX') 构造调用 ——
    规则 ID 出现在别处（例如展示用的映射表）不代表有检测逻辑。
    """
    import ast

    src = Path(diagnosis.__file__).read_text(encoding='utf-8')
    emitted = set()
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Name) and func.id == 'Diagnostic'):
            continue
        for kw in node.keywords:
            if kw.arg == 'rule_id' and isinstance(kw.value, ast.Constant) \
                    and isinstance(kw.value.value, str):
                emitted.add(kw.value.value)

    assert emitted == set(diagnosis.RULE_IMPLEMENTED), (
        '检测代码能产出的规则与 RULE_IMPLEMENTED 不一致：'
        '多出来 %s，缺少 %s' % (sorted(emitted - set(diagnosis.RULE_IMPLEMENTED)),
                                sorted(set(diagnosis.RULE_IMPLEMENTED) - emitted)))
    # 源码读不到时的兜底清单也必须与扫描结果一致
    assert emitted == set(diagnosis._RULE_IMPLEMENTED_FALLBACK)
    assert emitted <= set(diagnosis.RULES)


def test_unimplemented_rules_are_deliberate_placeholders():
    """有名字、没检测逻辑的规则必须显式登记成占位。"""
    missing = set(diagnosis.RULES) - set(diagnosis.RULE_IMPLEMENTED)
    assert missing == set(diagnosis.RULE_PLACEHOLDERS), (
        '以下规则有名字却没有检测逻辑：%s。'
        '要么补上检测代码，要么登记进 RULE_PLACEHOLDERS，'
        '否则 /api/rules 会把「没实现」说成「已实现」。' % sorted(missing))


def test_catalog_marks_exactly_the_implemented_rules():
    """catalog 里的 implemented 必须逐条对应 RULE_IMPLEMENTED。"""
    catalog = diagnosis.rule_catalog()
    assert {r['id'] for r in catalog} == set(diagnosis.RULES)
    for item in catalog:
        assert item['implemented'] == (item['id'] in diagnosis.RULE_IMPLEMENTED), (
            '规则 %s 的实现状态不对' % item['id'])
    assert sum(1 for r in catalog if r['implemented']) == len(
        diagnosis.RULE_IMPLEMENTED)


def test_rules_endpoint_exposes_status(client):
    r = client.get('/api/v1/rules')
    assert r.status_code == 200
    data = r.json()
    assert data['total'] == len(diagnosis.RULES)
    assert data['implemented'] == len(diagnosis.RULE_IMPLEMENTED)
    assert any(x['implemented'] for x in data['rules'])
    assert all(x['implemented'] for x in data['rules'])
