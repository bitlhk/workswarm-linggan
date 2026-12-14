# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Reuse AgentMoss text scans inside the private observation process only."""

from __future__ import annotations

import hashlib
import logging
from collections import OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import replace
from functools import wraps
from importlib import metadata
from typing import Any

logger = logging.getLogger(__name__)
_SUPPORTED_VERSION = "0.0.1b2"
_MIN_CHARS = 16 * 1024
_MAX_ENTRIES = 128
_MAX_RESULT_CHARS = 64 * 1024
_MAX_VALUES = 1024


def _memoize_scan(scan: Callable, *, facts: bool) -> Callable:
    """Cache only derived values, never the prompt or a propagated graph label."""

    @wraps(scan)
    def cached(self: Any, text: str, findings: Iterable[str]) -> Any:
        # AgentMoss serializes analysis under its analyzer lock. The cache belongs
        # to that detector and expires with it. Other callers use the SDK as-is.
        if len(text) < _MIN_CHARS or not isinstance(findings, tuple):
            return scan(self, text, findings)
        if len(findings) > _MAX_VALUES or not all(isinstance(item, str) for item in findings):
            return scan(self, text, findings)
        if sum(map(len, findings)) > _MAX_RESULT_CHARS:
            return scan(self, text, findings)
        digest = hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).digest()
        key = (facts, digest, findings, tuple(self.sensitive_patterns))
        cache = self._swarm_scan_cache
        if key in cache:
            cache.move_to_end(key)
            result = cache[key]
            if facts:
                return replace(result, text=text, resources=set(result.resources), fingerprints=set(result.fingerprints))
            return list(result)

        result = scan(self, text, findings)
        if facts:
            if len(result.resources) + len(result.fingerprints) > _MAX_VALUES:
                return result
            size = sum(map(len, result.resources)) + sum(map(len, result.fingerprints))
            if size > _MAX_RESULT_CHARS:
                return result
            snapshot = replace(result, text="", resources=set(result.resources), fingerprints=set(result.fingerprints))
        else:
            if len(result) > _MAX_VALUES or sum(map(len, result)) > _MAX_RESULT_CHARS:
                return result
            snapshot = tuple(result)
        cache[key] = snapshot
        if len(cache) > _MAX_ENTRIES:
            cache.popitem(last=False)
        return result

    return cached


def apply_ssas_moss_patch() -> None:
    """Patch the SDK policy factory before any observation analyzers are built."""
    try:
        if metadata.version("openjiuwen-security") != _SUPPORTED_VERSION:
            logger.warning("Unverified AgentSSAS version, retaining original AgentMoss scans")
            return
        from agent_ssas.core.detection_modules.agent_moss.engine import agent_behavior_graph, policy

        base = agent_behavior_graph.AgentBehaviorGraphDetector
        if policy.AgentBehaviorGraphDetector is not base:
            return

        class CachedDetector(base):
            _facts = _memoize_scan(base._facts, facts=True)
            _sensitive_kinds = _memoize_scan(base._sensitive_kinds, facts=False)

            def __init__(self, config: dict[str, Any] | None = None) -> None:
                super().__init__(config)
                self._swarm_scan_cache = OrderedDict()

        policy.AgentBehaviorGraphDetector = CachedDetector
    except (ImportError, AttributeError):
        logger.warning("AgentMoss scan cache unavailable, retaining original detector", exc_info=True)
