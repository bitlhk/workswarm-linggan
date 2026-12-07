"""Comparison identity for scores (T02).

Only facts that make two evaluations comparable enter the digest. Wall-clock
time and run directories are deliberately absent.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

from .contracts import Rubric


def canonical_digest(value: Any) -> str:
    payload = json.dumps(
        _canonical_value(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def comparison_identity(
    *,
    rubric: Rubric,
    report_text: str = "",
    model_sampling: Mapping[str, Any] | None = None,
    prompt_revision: str = "",
    parser_revision: str = "",
    executor_ref: str | None = None,
) -> dict[str, Any]:
    parts = {
        "rubric_source_sha256": rubric.raw_source_sha256,
        "rubric_source_kind": rubric.source_kind,
        "rubric_normalized_sha256": rubric.normalized_sha256,
        "report_sha256": hashlib.sha256(report_text.encode("utf-8")).hexdigest(),
        "model_sampling": _canonical_value(model_sampling or {}),
        "prompt_revision": prompt_revision,
        "parser_revision": parser_revision,
        "executor_ref": executor_ref,
    }
    return {"digest": canonical_digest(parts), "parts": parts}


def _canonical_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _canonical_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical_value(item) for item in value]
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    return value
