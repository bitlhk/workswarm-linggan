# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Regression coverage for the observation-only AgentMoss compatibility patch."""

from __future__ import annotations

import re
from unittest.mock import Mock

import pytest
from agent_ssas.core.detection_modules.agent_moss.engine import agent_behavior_graph, policy
from agent_ssas.core.detection_modules.agent_moss.engine.events import EventRecord

from jiuwenswarm.server.runtime.agent_adapter import ssas_moss_patch as patch


_ORIGINAL = agent_behavior_graph.AgentBehaviorGraphDetector
_TEXT = "example " * 2200 + "marker /project/document.txt"


@pytest.fixture
def original_factory(monkeypatch):
    monkeypatch.setattr(policy, "AgentBehaviorGraphDetector", _ORIGINAL)


def test_unknown_sdk_keeps_native_detector(original_factory, monkeypatch):
    monkeypatch.setattr(patch.metadata, "version", lambda name: "0.0.1b3")
    patch.apply_ssas_moss_patch()
    assert policy.AgentBehaviorGraphDetector is _ORIGINAL


def test_scan_reuse_does_not_share_mutable_results_or_plaintext(original_factory, monkeypatch):
    scan = Mock(wraps=_ORIGINAL._facts)
    monkeypatch.setattr(_ORIGINAL, "_facts", scan)
    patch.apply_ssas_moss_patch()
    factory = policy.AgentBehaviorGraphDetector
    patch.apply_ssas_moss_patch()
    assert policy.AgentBehaviorGraphDetector is factory
    detector = policy.PolicyEngine({}).agent_behavior_graph
    first = detector._facts(_TEXT, ())
    first.resources.clear()
    first.fingerprints.add("unrelated")
    second = detector._facts(_TEXT, ())
    assert second.text == _TEXT
    assert "/project/document.txt" in second.resources
    assert "unrelated" not in second.fingerprints
    assert scan.call_count == 1
    assert _TEXT not in repr(detector._swarm_scan_cache)
    factory()._facts(_TEXT, ())
    assert scan.call_count == 2


def test_rules_text_and_findings_change_the_result(original_factory):
    patch.apply_ssas_moss_patch()
    detector = policy.AgentBehaviorGraphDetector()
    kinds = detector._sensitive_kinds(_TEXT, ())
    kinds.append("foreign")
    assert detector._sensitive_kinds(_TEXT, ()) == []
    detector.sensitive_patterns.append(("custom", re.compile("marker")))
    assert detector._sensitive_kinds(_TEXT, ()) == ["custom"]
    assert detector._sensitive_kinds(_TEXT, ("sensitive:other",)) == ["custom", "other"]
    assert detector._sensitive_kinds(_TEXT.replace("marker", "normal"), ()) == []


def test_cache_bounds_and_short_inputs(original_factory, monkeypatch):
    monkeypatch.setattr(patch, "_MAX_ENTRIES", 2)
    patch.apply_ssas_moss_patch()
    detector = policy.AgentBehaviorGraphDetector()
    detector._facts("short", ())
    detector._facts(_TEXT, iter(()))
    assert not detector._swarm_scan_cache
    for i in range(3):
        detector._facts(_TEXT + str(i), ())
    assert len(detector._swarm_scan_cache) == 2
    monkeypatch.setattr(patch, "_MAX_RESULT_CHARS", 1)
    limited = policy.AgentBehaviorGraphDetector()
    assert limited._facts(_TEXT, ()).resources
    assert not limited._swarm_scan_cache


def test_history_rebuild_matches_unpatched_graph_and_policy(original_factory):
    config = {"sensitive_patterns": [{"name": "custom", "pattern": "marker"}]}
    original = policy.PolicyEngine(config)
    patch.apply_ssas_moss_patch()
    patched = policy.PolicyEngine(config)
    record = EventRecord(event_type="model_call", payload={"messages": [_TEXT]}, timestamp=1)
    for text in (_TEXT, _TEXT, _TEXT.replace("marker", "normal")):
        record.payload["messages"][0] = text
        payload = {"params": {"path": "/project/document.txt"}}
        expected = original.agent_behavior_graph.inspect(
            event_type="tool_call", subject="read_file", payload=payload, history=[record],
        )
        actual = patched.agent_behavior_graph.inspect(
            event_type="tool_call", subject="read_file", payload=payload, history=[record],
        )
        assert expected.graph.nodes and actual == expected
        assert patched.evaluate_event(
            event_type="tool_call", subject="read_file", payload=payload, history=[record],
        ) == original.evaluate_event(
            event_type="tool_call", subject="read_file", payload=payload, history=[record],
        )
