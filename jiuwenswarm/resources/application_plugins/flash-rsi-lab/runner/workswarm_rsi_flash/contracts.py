"""Immutable data models shared by the runner, plugin API and projector.

Only this module defines these shapes. The plugin and the frontend must not
re-declare fields with a different meaning.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Mapping

PLAN_SCHEMA_VERSION = "workswarm.task-optimization.v1"
RUNTIME_EVENT_SCHEMA_VERSION = 1
RUNNER_CONTROL_SCHEMA_VERSION = 1

ROLES: tuple[str, ...] = ("target", "optimizer", "judge")

STAGES: tuple[str, ...] = (
    "baseline",
    "diagnosis",
    "optimization",
    "verification",
    "selection",
)

EVENT_TYPES: tuple[str, ...] = (
    "run.started",
    "call.started",
    "call.progress",
    "call.completed",
    "call.failed",
    "candidate.created",
    "candidate.proposed",
    "round.started",
    "round.selected",
    "turn.completed",
    "gate.evaluated",
    "evaluation.completed",
    "evaluation.blocked",
    "evaluation.partial",
    "environment.checked",
    "benchmark.prepared",
    "benchmark.started",
    "selection.decided",
    "run.completed",
    "run.failed",
    "run.terminated",
)

RUN_STATUSES: tuple[str, ...] = (
    "created",
    "queued",
    "running",
    "completed",
    "failed",
    "terminated",
    "incomplete",
)

OUTCOMES: tuple[str, ...] = (
    "improvement",
    "no_improvement",
    "invalid",
    "inconclusive",
    "budget_exhausted",
)

CHECK_NAMES: tuple[str, ...] = (
    "executions_complete",
    "conditions_comparable",
    "scope_valid",
    "source_unchanged",
    "output_valid",
    "evidence_complete",
)

MAJOR_ERROR_STATES: tuple[str, ...] = ("none", "present", "unknown")


class InputError(Exception):
    """Structured input/configuration error.

    ``str(error)`` always contains ``code`` so the plugin can map it and tests
    can assert on it.
    """

    def __init__(self, code: str, message: str = "", *, details: Any = None) -> None:
        self.code = code
        self.message = message
        self.details = details
        super().__init__(f"{code}: {message}" if message else code)


@dataclass(frozen=True)
class Dimension:
    id: str
    name: str
    definition: str
    max_score: float
    scoring_rules: tuple[str, ...] = ()
    min_score: float = 0
    weight: float | None = None
    applicability: str = "always"
    requires_trace: bool = False
    applicable_skills: tuple[str, ...] = ()


@dataclass(frozen=True)
class Rubric:
    rubric_id: str
    revision: str
    schema_version: str
    dimensions: tuple[Dimension, ...]
    major_error_rules: tuple[str, ...]
    required_checks: tuple[str, ...]
    raw_source_sha256: str
    normalized_sha256: str
    source_document: str | None = None
    source_kind: str = "structured_object"
    aggregation_kind: str = "sum"
    scale_min: float = 0
    scale_max: float | None = None
    gates: tuple[Mapping[str, Any], ...] = ()
    forbidden_terms: tuple[str, ...] = ()
    programmatic_checks: tuple[Mapping[str, Any], ...] = ()
    skill_mappings: Mapping[str, str] = field(default_factory=dict)
    excluded_dimensions: tuple[Mapping[str, Any], ...] = ()
    parse_mode: str = "deterministic"
    parser_model_ref: str | None = None

    @property
    def max_total(self) -> float:
        if self.aggregation_kind == "weighted_avg":
            if self.scale_max is not None:
                return int(self.scale_max) if float(self.scale_max).is_integer() else float(self.scale_max)
            top = max((dimension.max_score for dimension in self.dimensions), default=0)
            return int(top) if float(top).is_integer() else float(top)
        total = sum(dimension.max_score for dimension in self.dimensions)
        return int(total) if float(total).is_integer() else float(total)

    @property
    def digest(self) -> str:
        return self.normalized_sha256


@dataclass(frozen=True)
class DimensionScore:
    id: str
    name: str
    max_score: float
    score: float | None
    min_score: float = 0
    weight: float | None = None
    effective_weight: float | None = None
    state: str = "scored"
    evidence_basis: str | None = None
    rationale: str | None = None
    source_kind: str | None = None


@dataclass(frozen=True)
class ScoreResult:
    valid: bool
    dimensions: tuple[DimensionScore, ...]
    total: float | None
    major_error: str
    major_reasons: tuple[str, ...]
    errors: tuple[str, ...]
    raw_reply_ref: str | None = None
    report_sha256: str | None = None
    rubric_source_sha256: str | None = None
    rubric_source_kind: str | None = None
    rubric_normalized_sha256: str | None = None
    judge_config_digest: str | None = None
    prompt_revision: str | None = None
    parser_revision: str | None = None
    gate_status: str | None = None
    gates: tuple[Mapping[str, Any], ...] = ()
    programmatic_checks: tuple[Mapping[str, Any], ...] = ()
    redline_findings: tuple[Mapping[str, Any], ...] = ()
    applicable_dimension_ids: tuple[str, ...] = ()
    benchmark_reference: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class SelectionDecision:
    selected_ref: str | None
    accepted: bool
    reason_codes: tuple[str, ...]
    decision_owner: str
    algorithm_ref: str
    algorithm_revision: str | None = None
    comparison_ref: str | None = None
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceFile:
    path: str
    sha256: str
    size: int
    executable: bool = False


@dataclass(frozen=True)
class SourceManifest:
    digest: str
    files: tuple[SourceFile, ...]
    root_ref: str

    @property
    def by_path(self) -> Mapping[str, SourceFile]:
        return {item.path: item for item in self.files}


@dataclass(frozen=True)
class NativeCall:
    role: str
    prompt: str
    snapshot_root: str
    workspace: str
    call_root: str
    model_ref: str | None
    timeout_seconds: float
    max_turns: int
    permissions: tuple[str, ...] = ()
    judge_evidence: Mapping[str, str] | None = None
    task_environment: Mapping[str, Any] | None = None
    task_plugin: Mapping[str, Any] | None = None
    experimental_frozen_plugin: Mapping[str, Any] | None = None
    experimental_manual_permission: Mapping[str, Any] | None = None
    experimental_system_input: Mapping[str, str] | None = None
    experimental_permission_disabled: bool | None = None
    skill_load_evidence: Mapping[str, str] | None = None
    turns: tuple[str, ...] | None = None


@dataclass(frozen=True)
class NativeResult:
    status: str
    output: str | None = None
    artifact_refs: tuple[str, ...] = ()
    event_refs: tuple[str, ...] = ()
    usage: Mapping[str, Any] | None = None
    session_ref: str | None = None
    exit_confirmed: bool = False
    error: str | None = None
    turn_outputs: tuple[Mapping[str, Any], ...] = ()


def new_task_id() -> str:
    return "task_" + secrets.token_hex(8)


def new_experiment_id() -> str:
    return "exp_" + secrets.token_hex(8)


def new_run_id() -> str:
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    return f"run_{stamp}_{secrets.token_hex(4)}"


def new_call_id(role: str) -> str:
    if role not in ROLES:
        raise InputError("UNKNOWN_ROLE", f"Unknown native role: {role!r}")
    return f"call_{role}_{secrets.token_hex(6)}"


def make_event(
    *,
    task_id: str,
    experiment_id: str,
    run_id: str,
    seq: int,
    event_type: str,
    stage: str,
    payload: Mapping[str, Any],
    call_id: str | None = None,
    version_ref: str | None = None,
    artifact_refs: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Build one versioned JSONL event envelope.

    ``seq`` is assigned by the single writer of the run and must start at 1.
    """
    if event_type not in EVENT_TYPES:
        raise InputError("UNKNOWN_EVENT_TYPE", f"Unknown event type: {event_type!r}")
    if stage not in STAGES:
        raise InputError("UNKNOWN_STAGE", f"Unknown stage: {stage!r}")
    if not isinstance(seq, int) or seq < 1:
        raise InputError("INVALID_SEQUENCE", f"seq must be a positive integer: {seq!r}")
    return {
        "schema_version": RUNTIME_EVENT_SCHEMA_VERSION,
        "task_id": task_id,
        "experiment_id": experiment_id,
        "run_id": run_id,
        "seq": seq,
        "type": event_type,
        "stage": stage,
        "call_id": call_id,
        "version_ref": version_ref,
        "artifact_refs": list(artifact_refs),
        "payload": dict(payload),
    }
