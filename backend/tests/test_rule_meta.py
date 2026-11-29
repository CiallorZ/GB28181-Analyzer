#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则元数据是单一事实来源：必须与实际实现保持一致。"""
from __future__ import annotations

from app.services import rule_meta
from app.services.diagnosis import RULES, RULE_IMPLEMENTED


def test_every_implemented_rule_has_metadata():
    missing = sorted(RULE_IMPLEMENTED - set(rule_meta._RULE_META))
    assert not missing, '缺少规则元数据：%s' % missing


def test_metadata_does_not_cover_unimplemented_rules():
    extra = sorted(set(rule_meta._RULE_META) - set(RULES))
    assert not extra, '元数据里有未注册规则：%s' % extra


def test_all_stages_are_known_labels():
    for rule_id in RULE_IMPLEMENTED:
        stage = rule_meta.stage_of(rule_id)
        assert stage in rule_meta.STAGE_LABELS, rule_id


def test_root_stages_reference_known_failure_stages():
    for rule_id, (_stage, _family, root) in rule_meta._RULE_META.items():
        if root is not None:
            assert root in rule_meta.ROOT_STAGES, rule_id


def test_rule_prefix_matches_declared_stage():
    """阶段归属必须与规则前缀一致，避免 SDP 规则被划到媒体阶段。"""
    prefix_stage = {
        'SIP-': 'signal',
        'SDP-': 'negotiation',
        'CAP-': 'capture',
    }
    for rule_id in RULE_IMPLEMENTED:
        stage = rule_meta.stage_of(rule_id)
        for prefix, expected in prefix_stage.items():
            if rule_id.startswith(prefix):
                assert stage == expected, rule_id
        if rule_id.startswith('MED-'):
            assert stage in ('media', 'codec'), rule_id


def test_media_quality_family_only_contains_media_stage_rules():
    """质量类规则必须落在媒体阶段，避免根因与阶段互相矛盾。"""
    for rule_id in RULE_IMPLEMENTED:
        family = rule_meta.family_of(rule_id)
        if family in ('gap', 'jitter', 'peer_loss'):
            assert rule_meta.stage_of(rule_id) == 'media', rule_id


def test_unknown_rule_falls_into_other_stage():
    assert rule_meta.stage_of('ZZZ-999') == 'other'
    assert rule_meta.family_of('ZZZ-999') == 'unknown'
    assert rule_meta.root_stage_of('ZZZ-999') is None


def test_stage_rule_lookup_is_consistent():
    for stage in rule_meta.STAGE_ORDER:
        for rule_id in rule_meta.rules_in_stage(stage):
            assert rule_meta.stage_of(rule_id) == stage
    for root in rule_meta.ROOT_STAGES:
        for rule_id in rule_meta.rules_for_root(root):
            assert rule_meta.root_stage_of(rule_id) == root
