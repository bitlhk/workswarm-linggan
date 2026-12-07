"""Standalone FlashRSI task-optimization runner.

The package owns rubric normalization, snapshots, native call orchestration,
gate/selection and run persistence. It must not import ``corsi`` or read
CO-RSI job/archive data.
"""

from .contracts import (
    CHECK_NAMES,
    EVENT_TYPES,
    OUTCOMES,
    PLAN_SCHEMA_VERSION,
    ROLES,
    RUNTIME_EVENT_SCHEMA_VERSION,
    RUN_STATUSES,
    STAGES,
    Dimension,
    InputError,
    NativeCall,
    NativeResult,
    Rubric,
    ScoreResult,
    SelectionDecision,
    SourceFile,
    SourceManifest,
    new_call_id,
    new_experiment_id,
    new_run_id,
    new_task_id,
)

__all__ = [
    "CHECK_NAMES",
    "EVENT_TYPES",
    "OUTCOMES",
    "PLAN_SCHEMA_VERSION",
    "ROLES",
    "RUNTIME_EVENT_SCHEMA_VERSION",
    "RUN_STATUSES",
    "STAGES",
    "Dimension",
    "InputError",
    "NativeCall",
    "NativeResult",
    "Rubric",
    "ScoreResult",
    "SelectionDecision",
    "SourceFile",
    "SourceManifest",
    "new_call_id",
    "new_experiment_id",
    "new_run_id",
    "new_task_id",
]

__version__ = "0.1.0"
