"""TDD contract tests for P0-3, P0-4, P0-5, and P1-5 backend deliverables (#382)."""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

_TOOLS_DIR = (
    Path(__file__).resolve().parents[3]
    / "jiuwenswarm"
    / "resources"
    / "application_plugins"
    / "flash-rsi-lab"
    / "tools"
)
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

import flash_lab_api
import flash_lab_plugin_upgrade as plugin_upgrade
from flash_lab_projector import _failure, list_runs, project_run


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_events(path: Path, events: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for ev in events:
            fh.write(json.dumps(ev, ensure_ascii=False) + "\n")


def _make_recorded_run(
    tmp_path: Path,
    *,
    run_id: str = "run_demo_001",
    plugin_id: str = "generic-helper-pack",
    manifest: dict | None = None,
    accepted: bool = True,
    outcome: str = "improvement",
    baseline_total: float = 82.0,
    candidate_total: float | None = 91.0,
    delta: float | None = 9.0,
    local_loaded_in_final: bool | None = None,
) -> tuple[Path, Path, Path]:
    """Create a minimal valid recorded run under tmp_path/data_root/runs/<run_id>."""
    home_root = tmp_path / ".jiuwenswarm"
    data_root = home_root / "flash-rsi-lab"
    plugin_dir = home_root / "agent" / "workspace" / "plugins" / "plugin_packages" / "local" / plugin_id
    plugin_dir.mkdir(parents=True, exist_ok=True)
    if manifest is not None:
        _write_json(plugin_dir / "manifest.json", manifest)
    (plugin_dir / "skills" / "main").mkdir(parents=True, exist_ok=True)
    before_bytes = b"# Original instructions\n"
    after_bytes = b"# Improved instructions\n"
    (plugin_dir / "skills" / "main" / "SKILL.md").write_bytes(before_bytes)

    run_root = data_root / "runs" / run_id
    cand_ws = run_root / "candidates" / "r1_s0_gepa" / "workspace"
    (cand_ws / "skills" / "main").mkdir(parents=True, exist_ok=True)
    (cand_ws / "skills" / "main" / "SKILL.md").write_bytes(after_bytes)

    task_id = f"task_{run_id}"
    exp_id = f"exp_{run_id}"
    plan = {
        "task_id": task_id,
        "experiment_id": exp_id,
        "run_id": run_id,
        "plugin_id": plugin_id,
        "source_root": str(plugin_dir),
        "baseline_plugin_fingerprint": "fp_before_001",
        "editable_paths": ["skills/main/SKILL.md"],
        "effective_config": {
            "engine_ref": "flashrsi",
            "algorithm_ref": "workswarm.beam_gepa_opro_ace.v1",
            "algorithm_params": {"max_rounds": 2, "candidates_per_round": 3, "beam_width": 1},
        },
        "task_input": {
            "name": "任务",
            "turns": [{"prompt": "turn 1"}, {"prompt": "turn 2"}],
            "output": {"mode": "file", "relative_path": "report.md"},
        },
    }
    _write_json(run_root / "plan.json", plan)

    selected_ref = "call_cand_1" if accepted else "call_base_1"
    versions = [
        {"version_id": "b0", "label": "baseline", "version_ref": "call_base_1", "total": baseline_total, "valid": True, "major_error": "none"},
        {
            "version_id": "r1_s0_gepa",
            "label": "r1_s0_gepa",
            "version_ref": "call_cand_1",
            "total": candidate_total,
            "valid": True,
            "major_error": "none",
            "candidate_workspace": "candidates/r1_s0_gepa/workspace",
            "patch": {"candidate_snapshot_sha256": hashlib.sha256(after_bytes).hexdigest()},
        },
    ]
    reason_codes = [] if accepted else ["NO_IMPROVEMENT"]
    final = {
        "schema_version": "workswarm.task-optimization-final.v1",
        "task_id": task_id,
        "experiment_id": exp_id,
        "run_id": run_id,
        "selected_ref": selected_ref,
        "accepted": accepted,
        "outcome": outcome,
        "reason_codes": reason_codes,
        "versions": versions,
        "comparison": {
            "baseline_total": baseline_total,
            "candidate_total": candidate_total,
            "delta": delta,
        },
        "local_loaded": local_loaded_in_final,
    }
    _write_json(run_root / "final.json", final)

    events = [
        {
            "seq": 1,
            "type": "selection.decided",
            "stage": "selection",
            "task_id": task_id,
            "experiment_id": exp_id,
            "run_id": run_id,
            "version_ref": selected_ref,
            "payload": {"selected_ref": selected_ref, "accepted": accepted, "reason_codes": reason_codes},
        },
        {
            "seq": 2,
            "type": "run.completed",
            "stage": "selection",
            "task_id": task_id,
            "experiment_id": exp_id,
            "run_id": run_id,
            "version_ref": selected_ref,
            "payload": {"selected_ref": selected_ref, "accepted": accepted, "outcome": outcome},
        },
    ]
    _write_events(run_root / "events.jsonl", events)
    return data_root, run_root, plugin_dir


# ---------------------------------------------------------------------------
# P0-3: Real plugin_display_name & complete P5 upgrade receipt
# ---------------------------------------------------------------------------


def test_p0_3_plugin_display_name_resolves_localized_and_string_and_never_literal_renwu(tmp_path: Path):
    data_root, run_root, _ = _make_recorded_run(
        tmp_path,
        run_id="run_localized",
        plugin_id="acme-workflow-pack",
        manifest={
            "id": "acme-workflow-pack",
            "package_type": "plugin",
            "name": "Acme Workflow Pack",
            "display_name": {"zh": "通用流程协作助手", "en": "Acme Workflow Pack"},
            "version": "1.0.0",
        },
    )

    proj = project_run(run_root)
    assert proj["plugin_display_name"] == "通用流程协作助手"
    assert proj["plugin_upgrade"]["plugin_display_name"] == "通用流程协作助手"

    listed = list_runs(data_root)
    assert listed["runs"][0]["plugin_display_name"] == "通用流程协作助手"

    # Missing manifest falls back to plugin_id, NEVER literal "任务"
    data_root_no_manifest, run_root_no_manifest, _ = _make_recorded_run(
        tmp_path / "case_missing",
        run_id="run_no_manifest",
        plugin_id="raw-id-helper",
        manifest=None,
    )
    proj_fallback = project_run(run_root_no_manifest)
    assert proj_fallback["plugin_display_name"] == "raw-id-helper"
    assert proj_fallback["plugin_display_name"] != "任务"
    listed_fallback = list_runs(data_root_no_manifest)
    assert listed_fallback["runs"][0]["plugin_display_name"] == "raw-id-helper"


def test_p0_3_upgrade_preflight_apply_status_rollback_expose_display_name_and_full_receipt(tmp_path: Path):
    data_root, run_root, plugin_dir = _make_recorded_run(
        tmp_path,
        run_id="run_p5_full",
        plugin_id="universal-doc-pack",
        manifest={
            "id": "universal-doc-pack",
            "package_type": "plugin",
            "display_name": {"zh": "通用文档整理插件", "en": "Universal Doc Pack"},
            "version": "2.0.0",
        },
    )
    receipts_dir = tmp_path / "receipts"
    receipts_dir.mkdir(parents=True, exist_ok=True)
    applied_ts = 1733300000.0
    rollback_ts = 1733300500.0

    def fake_agent_replace(params: dict):
        action = params["local_replace_action"]
        if action == "preflight":
            return True, {
                "plugin_dir": str(plugin_dir),
                "current_version": "2.0.0",
                "next_version": "2.0.1",
                "current_fingerprint": "fp_before_001",
            }
        if action == "apply":
            return True, {
                "previous_version": "2.0.0",
                "new_version": "2.0.1",
                "backup_id": params["backup_id"],
                "backup_dir": params["backup_dir"],
                "previous_fingerprint": "fp_before_001",
                "new_fingerprint": "fp_after_002",
                "live_unload_confirmed": True,
                "applied_at": applied_ts,
            }
        if action == "rollback":
            return True, {
                "restored_version": "2.0.0",
                "restored_fingerprint": "fp_before_001",
                "rolled_back_at": rollback_ts,
            }
        raise AssertionError(f"Unexpected action: {action}")

    services = SimpleNamespace(
        data_root=data_root,
        plugin_load_receipts_dir=receipts_dir,
        local_plugin_replace=fake_agent_replace,
    )

    pf = plugin_upgrade.preflight(data_root, run_root, services=services)
    assert pf["preflight"]["plugin_display_name"] == "通用文档整理插件"

    applied = plugin_upgrade.apply(
        data_root,
        run_root,
        idempotency_key="idem-p5-1",
        services=services,
    )
    up = applied["plugin_upgrade"]
    assert up["plugin_display_name"] == "通用文档整理插件"
    assert up["backup_id"]
    assert up["backup_dir"]
    assert up["applied_at"] == applied_ts

    # Status while pending reload must STILL return backup_dir, applied_at, plugin_display_name
    status_pending = plugin_upgrade.read_upgrade_status(data_root, "run_p5_full", services=services)
    assert status_pending["state"] == "installed_pending_reload"
    assert status_pending["plugin_display_name"] == "通用文档整理插件"
    assert status_pending["backup_id"] == up["backup_id"]
    assert status_pending["backup_dir"] == up["backup_dir"]
    assert status_pending["applied_at"] == applied_ts

    # Write a new-session load receipt -> state transitions to loaded_in_new_session with complete receipt
    _write_json(
        receipts_dir / "universal-doc-pack.json",
        {
            "plugin_id": "universal-doc-pack",
            "session_id": "sess_new_888",
            "request_id": "req_new_999",
            "loaded_version": "2.0.1",
            "fingerprint": "fp_after_002",
            "loaded_at": applied_ts + 25.0,
        },
    )
    status_loaded = plugin_upgrade.read_upgrade_status(data_root, "run_p5_full", services=services)
    assert status_loaded["state"] == "loaded_in_new_session"
    assert status_loaded["backup_dir"] == up["backup_dir"]
    assert status_loaded["applied_at"] == applied_ts
    assert status_loaded["loaded_session_receipt"] == {
        "session_id": "sess_new_888",
        "request_id": "req_new_999",
        "loaded_version": "2.0.1",
        "fingerprint": "fp_after_002",
        "loaded_at": applied_ts + 25.0,
    }

    # Rollback preserves plugin_display_name, backup_dir, rolled_back_at, restored_version
    rb = plugin_upgrade.rollback(
        data_root,
        run_root,
        backup_id=up["backup_id"],
        services=services,
    )
    assert rb["plugin_upgrade"]["plugin_display_name"] == "通用文档整理插件"
    assert rb["plugin_upgrade"]["state"] == "rolled_back_pending_reload"
    status_rb = plugin_upgrade.read_upgrade_status(data_root, "run_p5_full", services=services)
    assert status_rb["rolled_back_at"] == rollback_ts
    assert status_rb["restored_version"] == "2.0.0"
    assert status_rb["backup_dir"] == up["backup_dir"]


# ---------------------------------------------------------------------------
# P0-4: /api/runs business summary (completed, running dynamic grid, failed)
# ---------------------------------------------------------------------------


def test_p0_4_list_runs_returns_business_summaries_and_dynamic_running_live_summary(tmp_path: Path, monkeypatch):
    # 1) Completed run
    data_root, _, _ = _make_recorded_run(
        tmp_path,
        run_id="run_completed_1",
        plugin_id="pack-alpha",
        manifest={"id": "pack-alpha", "package_type": "plugin", "name": "Alpha 助手"},
        accepted=True,
        outcome="improvement",
        baseline_total=80.0,
        candidate_total=92.5,
        delta=12.5,
    )

    # 2) Running run with non-default 1 round x 2 candidates = 3 total versions (NO hardcoded 7!)
    run_running = data_root / "runs" / "run_running_1"
    _write_json(
        run_running / "plan.json",
        {
            "task_id": "t_run",
            "experiment_id": "e_run",
            "run_id": "run_running_1",
            "plugin_id": "pack-alpha",
            "effective_config": {
                "engine_ref": "flashrsi",
                "algorithm_ref": "workswarm.beam_gepa_opro_ace.v1",
                "algorithm_params": {"max_rounds": 1, "candidates_per_round": 2, "beam_width": 1},
            },
            "task_input": {"name": "任务", "prompt": "single prompt", "output": {"mode": "chat_response"}},
        },
    )
    _write_json(run_running / "process.json", {"pid": 99999, "state": "running"})
    _write_events(
        run_running / "events.jsonl",
        [
            {"seq": 1, "type": "evaluation.completed", "stage": "baseline", "payload": {"version_id": "b0"}},
            {"seq": 2, "type": "round.started", "stage": "optimization", "payload": {"round": 1, "candidates_per_round": 2}},
            {"seq": 3, "type": "evaluation.completed", "stage": "verification", "payload": {"version_id": "r1_s0_gepa"}},
            {
                "seq": 4,
                "type": "call.started",
                "stage": "verification",
                "call_id": "call_r1_s1",
                "payload": {"role": "target", "version_id": "r1_s1_opro"},
            },
        ],
    )
    import flash_lab_projector

    monkeypatch.setattr(flash_lab_projector, "_owned", lambda proc, root: True)
    monkeypatch.setattr(
        flash_lab_projector,
        "_collect_run_live_activity",
        lambda root, plan, events: (
            [
                {
                    "call_id": "call_r1_s1",
                    "role": "target",
                    "version_id": "r1_s1_opro",
                    "action_label": "正在调用工具执行任务",
                    "idle_seconds": 14,
                }
            ],
            "2026-12-04T05:00:00Z",
        ),
    )

    # 3) Failed run
    run_failed = data_root / "runs" / "run_failed_1"
    _write_json(
        run_failed / "plan.json",
        {
            "task_id": "t_fail",
            "experiment_id": "e_fail",
            "run_id": "run_failed_1",
            "plugin_id": "pack-alpha",
            "effective_config": {"engine_ref": "flashrsi", "algorithm_ref": "workswarm.beam_gepa_opro_ace.v1"},
            "task_input": {"name": "任务", "prompt": "fail test"},
        },
    )
    _write_json(
        run_failed / "final.json",
        {
            "schema_version": "workswarm.task-optimization-final.v1",
            "task_id": "t_fail",
            "experiment_id": "e_fail",
            "run_id": "run_failed_1",
            "execution_failed": True,
            "outcome": "inconclusive",
            "accepted": False,
            "reason_codes": [
                'NATIVE_PROCESS_FAILED: {"code": "TURN_LIMIT_EXCEEDED", "message": "Run reached max_turns before completion."}'
            ],
            "failure": {
                "code": 'NATIVE_PROCESS_FAILED: {"code": "TURN_LIMIT_EXCEEDED", "message": "Run reached max_turns before completion."}',
                "detail": "target 调用未完成",
            },
        },
    )

    # Also test API dispatch passes services through cleanly
    api_resp = flash_lab_api.dispatch(
        "GET",
        "/api/runs",
        {"limit": 20},
        {},
        services=SimpleNamespace(data_root=data_root),
    )
    assert api_resp["success"] is True
    by_id = {row["run_id"]: row for row in api_resp["runs"]}

    comp_row = by_id["run_completed_1"]
    assert comp_row["plugin_id"] == "pack-alpha"
    assert comp_row["plugin_display_name"] == "Alpha 助手"
    assert comp_row["output_mode"] == "file"
    assert comp_row["turn_count"] == 2
    assert comp_row["outcome"] == "improvement"
    assert comp_row["accepted"] is True
    assert comp_row["baseline_total"] == 80.0
    assert comp_row["candidate_total"] == 92.5
    assert comp_row["delta"] == 12.5
    assert comp_row["upgrade_status"] == "not_upgraded"
    assert comp_row["live_summary"] is None
    assert comp_row["failure_summary"] is None

    run_row = by_id["run_running_1"]
    assert run_row["status"] == "running"
    assert run_row["live_summary"] is not None
    assert run_row["live_summary"]["round_index"] == 1
    assert run_row["live_summary"]["current_round"] == 1
    assert run_row["live_summary"]["max_rounds"] == 1
    assert run_row["live_summary"]["completed_versions"] == 2
    assert run_row["live_summary"]["total_versions"] == 3  # 1 + 1 * 2, NOT hardcoded 7!
    assert run_row["live_summary"]["idle_seconds"] == 14
    assert run_row["live_summary"]["action_label"] == "正在调用工具执行任务"

    fail_row = by_id["run_failed_1"]
    assert fail_row["status"] == "failed"
    assert fail_row["failure_summary"] is not None
    assert fail_row["failure_summary"]["code"] == "TURN_LIMIT_EXCEEDED"
    assert fail_row["failure_summary"]["label"]
    assert fail_row["failure_summary"]["recovery_hint"]


# ---------------------------------------------------------------------------
# P0-5: Accurate failure codes & Chinese hints in _failure()
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("failure_obj", "reason_codes", "expected_code", "expected_reason", "expected_role"),
    [
        (
            {
                "code": 'NATIVE_PROCESS_FAILED: {"code": "TURN_LIMIT_EXCEEDED", "message": "Run reached max_turns before completion.", "retryable": false}',
                "detail": "target 调用未完成",
            },
            ["NATIVE_PROCESS_FAILED"],
            "TURN_LIMIT_EXCEEDED",
            "turn_limit_exceeded",
            "target",
        ),
        (
            {
                "code": 'NATIVE_PROCESS_FAILED: {"code": "SHUTDOWN_FAILED", "message": "Runtime cleanup failed."}',
                "detail": "target 调用未完成",
            },
            [],
            "SHUTDOWN_FAILED",
            "shutdown_failed",
            "target",
        ),
        (
            {
                "code": 'NATIVE_PROCESS_FAILED: {"code": "RUNTIME_ERROR", "message": "[181001] model call failed, reason: openAI API async stream error: APIConnectionError: Connection error."}',
                "detail": "target 调用未完成",
            },
            [],
            "API_CONNECTION_ERROR",
            "connection_error",
            "target",
        ),
        (
            {
                "code": "NATIVE_PROCESS_FAILED: JUDGE_EVIDENCE_NOT_READ",
                "detail": "judge 调用未完成",
            },
            [],
            "JUDGE_EVIDENCE_NOT_READ",
            "judge_evidence_not_read",
            "judge",
        ),
        (
            {"code": "BUDGET_EXHAUSTED", "detail": "token budget exceeded"},
            ["BUDGET_EXHAUSTED"],
            "BUDGET_EXHAUSTED",
            "budget_exhausted",
            None,
        ),
        (
            {"code": "WALL_TIMEOUT", "detail": "run exceeded max wall seconds"},
            ["WALL_TIMEOUT"],
            "WALL_TIMEOUT",
            "wall_timeout",
            None,
        ),
        (
            {"code": "EXECUTION_TIMEOUT", "detail": "call timed out", "role": "optimizer"},
            [],
            "EXECUTION_TIMEOUT",
            "timeout",
            "optimizer",
        ),
        (
            {"code": "PLUGIN_SELECTION_REQUIRED", "detail": "missing plugin"},
            [],
            "PLUGIN_SELECTION_REQUIRED",
            "plugin_selection_required",
            None,
        ),
        (
            {"code": "RUBRIC_INVALID", "native_started": False, "detail": "no dimensions"},
            [],
            "RUBRIC_INVALID",
            "rubric_invalid",
            None,
        ),
        (
            {"error": "AuthenticationError: HTTP 401 unauthorized", "role": "target"},
            [],
            "AUTHENTICATION_ERROR",
            "authentication_error",
            "target",
        ),
        (
            {
                "code": "NATIVE_PROCESS_FAILED: ValueError: source_dir must contain components.yaml",
                "detail": "target 调用未完成",
            },
            [],
            "NATIVE_PROCESS_FAILED",
            "native_process_failed",
            "target",
        ),
    ],
)
def test_p0_5_failure_preserves_code_detail_and_chinese_hints(
    failure_obj: dict,
    reason_codes: list[str],
    expected_code: str,
    expected_reason: str,
    expected_role: str | None,
):
    final = {
        "execution_failed": True,
        "reason_codes": reason_codes,
        "failure": failure_obj,
    }
    events = [{"seq": 1, "type": "run.failed", "stage": "baseline", "payload": {"code": failure_obj.get("code")}}]
    res = _failure(final, events)
    assert res is not None
    assert res["code"] == expected_code
    assert res["reason"] == expected_reason
    assert res["reason"] != "unknown"
    assert isinstance(res["detail"], str) and res["detail"].strip()
    assert isinstance(res["label"], str) and res["label"].strip()
    assert isinstance(res["recovery_hint"], str) and res["recovery_hint"].strip()
    if expected_role is not None:
        assert res["role"] == expected_role


# ---------------------------------------------------------------------------
# P1-5: selection.local_loaded aligned with plugin_upgrade.state
# ---------------------------------------------------------------------------


def test_p1_5_selection_local_loaded_aligns_with_plugin_upgrade_state(tmp_path: Path):
    data_root, run_root, _ = _make_recorded_run(
        tmp_path,
        run_id="run_loaded_align",
        plugin_id="align-pack",
        manifest={"id": "align-pack", "package_type": "plugin", "name": "对齐测试插件"},
        local_loaded_in_final=None,  # Legacy final.json had None
    )
    receipts_dir = tmp_path / "receipts"
    receipts_dir.mkdir(parents=True, exist_ok=True)
    services = SimpleNamespace(data_root=data_root, plugin_load_receipts_dir=receipts_dir)

    # 1) not_upgraded -> False (never None!)
    proj_before = project_run(run_root, services=services)
    assert proj_before["plugin_upgrade"]["state"] == "not_upgraded"
    assert proj_before["selection"]["local_loaded"] is False

    # 2) installed_pending_reload -> False
    record_path = data_root / "plugin-upgrades" / "by-run" / "run_loaded_align.json"
    _write_json(
        record_path,
        {
            "run_id": "run_loaded_align",
            "plugin_id": "align-pack",
            "state": "installed_pending_reload",
            "installed_version": "1.0.0",
            "target_version": "1.0.1",
            "backup_id": "bkp_1",
            "backup_dir": str(data_root / "plugin-upgrades" / "align-pack" / "backups" / "bkp_1"),
            "installed_fingerprint": "fp_new",
            "applied_at": 1733300000.0,
            "loaded_session_receipt": None,
        },
    )
    proj_pending = project_run(run_root, services=services)
    assert proj_pending["plugin_upgrade"]["state"] == "installed_pending_reload"
    assert proj_pending["selection"]["local_loaded"] is False

    # 3) loaded_in_new_session -> True
    _write_json(
        receipts_dir / "align-pack.json",
        {
            "plugin_id": "align-pack",
            "session_id": "sess_loaded",
            "request_id": "req_loaded",
            "loaded_version": "1.0.1",
            "fingerprint": "fp_new",
            "loaded_at": 1733300020.0,
        },
    )
    proj_loaded = project_run(run_root, services=services)
    assert proj_loaded["plugin_upgrade"]["state"] == "loaded_in_new_session"
    assert proj_loaded["selection"]["local_loaded"] is True

    # 4) rolled_back_pending_reload -> False
    _write_json(
        record_path,
        {
            "run_id": "run_loaded_align",
            "plugin_id": "align-pack",
            "state": "rolled_back_pending_reload",
            "installed_version": "1.0.0",
            "target_version": "1.0.1",
            "restored_version": "1.0.0",
            "restored_fingerprint": "fp_old",
            "backup_id": "bkp_1",
            "backup_dir": str(data_root / "plugin-upgrades" / "align-pack" / "backups" / "bkp_1"),
            "applied_at": 1733300000.0,
            "rolled_back_at": 1733300100.0,
            "loaded_session_receipt": None,
        },
    )
    proj_rb = project_run(run_root, services=services)
    assert proj_rb["plugin_upgrade"]["state"] == "rolled_back_pending_reload"
    assert proj_rb["selection"]["local_loaded"] is False


def test_audit_389_project_run_falls_back_to_plan_rubric_and_exposes_raw_markdown(tmp_path: Path):
    data_root = tmp_path / ".jiuwenswarm" / "flash-rsi-lab"
    run_root = data_root / "runs" / "run_failed_baseline_rubric"
    rubric_payload = {
        "schema_version": "workswarm.rubric-ir.v1",
        "dimensions": [{"id": "d01", "name": "准确度", "max_score": 100}],
    }
    raw_md = "# 评分标准\n- d01 准确度 100分\n"
    _write_json(
        run_root / "plan.json",
        {
            "task_id": "t_rub",
            "experiment_id": "e_rub",
            "run_id": "run_failed_baseline_rubric",
            "plugin_id": "generic-pack",
            "rubric": rubric_payload,
            "rubric_raw_markdown": raw_md,
            "rubric_format": "markdown",
            "task_input": {"name": "任务", "prompt": "demo"},
        },
    )
    _write_json(
        run_root / "final.json",
        {
            "schema_version": "workswarm.task-optimization-final.v1",
            "task_id": "t_rub",
            "experiment_id": "e_rub",
            "run_id": "run_failed_baseline_rubric",
            "execution_failed": True,
            "outcome": "inconclusive",
            "accepted": False,
            "reason_codes": ["TURN_LIMIT_EXCEEDED"],
            "failure": {"code": "TURN_LIMIT_EXCEEDED", "detail": "target 调用未完成"},
        },
    )

    proj = project_run(run_root)
    assert proj["rubric_ir"] == rubric_payload
    assert proj["rubric_raw_markdown"] == raw_md
    assert proj["rubric_format"] == "markdown"
