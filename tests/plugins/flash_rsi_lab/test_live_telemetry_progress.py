"""TDD tests for generic live telemetry (call.progress heartbeat + O(1) projector tail-read)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "jiuwenswarm" / "resources" / "application_plugins" / "flash-rsi-lab"
for p in (PLUGIN_ROOT / "tools", PLUGIN_ROOT / "runner"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from flash_lab_projector import project_run
from workswarm_rsi_flash.beam_engine import run_shared_beam_plan
from workswarm_rsi_flash.contracts import EVENT_TYPES, NativeCall, NativeResult
from workswarm_rsi_flash.live_telemetry import (
    classify_tool_action,
    collect_call_live_activity,
    collect_run_live_activity,
)
from workswarm_rsi_flash.store import RunStore


def test_generic_tool_verb_classification_is_domain_agnostic() -> None:
    # Skill loading extracts dynamic skill name without hardcoding any plugin
    cat, label, skill = classify_tool_action("skill_tool", {"skill_name": "medical-triage-v2"})
    assert cat == "skill"
    assert skill == "medical-triage-v2"
    assert "medical-triage-v2" in label
    assert "skill_tool" not in label

    # Generic search/fetch/query verbs from arbitrary industries
    for name in ("pubmed_search", "fetch_webpage", "erp_lookup", "web_browse", "catalog_query"):
        cat, label, skill = classify_tool_action(name, {})
        assert cat == "search", name
        assert name not in label
        assert skill is None

    # Generic read verbs
    for name in ("read_file", "inventory_list", "doc_inspect", "schema_get"):
        cat, label, _ = classify_tool_action(name, {})
        assert cat == "read", name
        assert name not in label

    # Generic write/generate/submit verbs
    for name in ("write_file", "draft_generate", "artifact_export", "section_submit"):
        cat, label, _ = classify_tool_action(name, {})
        assert cat == "write", name
        assert name not in label

    # Generic subagent verbs
    for name in ("subagent_spawn", "delegate_task", "research_agent"):
        cat, label, _ = classify_tool_action(name, {})
        assert cat == "subagent", name
        assert name not in label

    # Judge & optimizer roles override regardless of tool name
    cat, label, _ = classify_tool_action("read_task_evidence", {"kind": "report"}, role="judge")
    assert cat == "evaluate"
    assert "read_task_evidence" not in label

    cat, label, _ = classify_tool_action("anything_unknown", {}, role="optimizer")
    assert cat == "propose"

    # Unknown tool falls back cleanly to generic process without leaking raw name
    cat, label, _ = classify_tool_action("custom_xyz_pipeline_v9", {})
    assert cat == "process"
    assert "custom_xyz_pipeline_v9" not in label


def test_collect_call_live_activity_tail_read_sqlite_turns_and_workspace_scan(tmp_path: Path) -> None:
    call_root = tmp_path / "calls" / "call_target_demo01"
    nat_dir = call_root / "native"
    nat_dir.mkdir(parents=True)
    ws = call_root / "workspace"
    (ws / "runtime").mkdir(parents=True)
    (ws / "logs").mkdir(parents=True)
    (ws / "skills" / "any-skill").mkdir(parents=True)
    (ws / "runtime" / "ignored.py").write_text("x=1", encoding="utf-8")
    (ws / "logs" / "ignored.log").write_text("log", encoding="utf-8")
    (ws / "skills" / "any-skill" / "SKILL.md").write_text("# skill", encoding="utf-8")
    (ws / "config.yaml").write_text("k: v", encoding="utf-8")
    # Real user-visible outputs (arbitrary names, no industry hardcoding)
    (ws / "outputs").mkdir()
    (ws / "outputs" / "draft_part1.txt").write_bytes(b"a" * 1200)
    (ws / "outputs" / "summary.md").write_bytes(b"b" * 3800)

    # Create a large (>70KB) native/events.jsonl to exercise O(1) tail reading
    filler = json.dumps({"type": "event", "event_type": "chat.delta", "payload": {"delta": "x" * 200}})
    tail_events = [
        json.dumps({"type": "event", "event_type": "chat.tool_call", "payload": {"tool": {"call_id": "t1", "name": "skill_tool", "arguments": {"skill_name": "legal-contract-review"}}}}),
        json.dumps({"type": "event", "event_type": "chat.final", "payload": {"content": "turn 1 done"}}),
        json.dumps({"type": "event", "event_type": "chat.final", "payload": {"content": "turn 2 done"}}),
        json.dumps({"type": "event", "event_type": "chat.tool_call", "payload": {"tool": {"call_id": "t2", "name": "clause_search", "arguments": {"q": "indemnity"}}}}),
    ]
    events_file = nat_dir / "events.jsonl"
    events_file.write_text("\n".join([filler] * 350 + tail_events) + "\n", encoding="utf-8")
    assert events_file.stat().st_size > 70_000

    # Create session_token_usage.sqlite3 with 17 model calls
    sess_dir = nat_dir / "data" / "agent" / "sessions" / "sess_live_01"
    sess_dir.mkdir(parents=True)
    con = sqlite3.connect(str(sess_dir / "session_token_usage.sqlite3"))
    con.execute("CREATE TABLE usage_events (request_id TEXT, category TEXT, input_tokens INT, output_tokens INT)")
    con.executemany(
        "INSERT INTO usage_events VALUES (?, 'main', 1000, 100)",
        [(f"req_{i}",) for i in range(17)],
    )
    con.commit()
    con.close()

    now = time.time()
    snap = collect_call_live_activity(
        call_root,
        call_id="call_target_demo01",
        role="target",
        version_id="r1_s0_gepa",
        round_index=1,
        slot_index=0,
        started_at_ts=now - 120.0,
        step_budget=250,
        turn_total=5,
        proposal_summary="收紧关键结论核验口径",
        now_ts=now,
    )
    expected_keys = {
        "call_id", "role", "version_id", "round_index", "slot_index",
        "started_at", "last_activity_at", "elapsed_seconds", "idle_seconds",
        "steps_completed", "step_budget", "turn_current", "turn_total",
        "active_skill", "action_category", "action_label",
        "output_files_count", "output_bytes", "proposal_summary",
    }
    assert expected_keys.issubset(set(snap.keys()))
    assert snap["steps_completed"] == 17
    assert snap["step_budget"] == 250
    assert snap["turn_current"] == 3  # 2 chat.final completed => currently in turn 3 of 5
    assert snap["turn_total"] == 5
    assert snap["active_skill"] == "legal-contract-review"
    assert snap["action_category"] == "search"
    assert "clause_search" not in snap["action_label"]
    assert snap["output_files_count"] == 2
    assert snap["output_bytes"] == 5000
    assert 118 <= snap["elapsed_seconds"] <= 125
    assert snap["idle_seconds"] <= 5
    assert snap["proposal_summary"] == "收紧关键结论核验口径"


def test_projector_exposes_live_activity_and_heartbeat_for_running_experiment(tmp_path: Path) -> None:
    run_root = tmp_path / "runs" / "run_live_01"
    run_root.mkdir(parents=True)
    call_id = "call_target_abc123"
    call_root = run_root / "calls" / call_id
    (call_root / "native").mkdir(parents=True)
    (call_root / "workspace").mkdir(parents=True)
    (call_root / "workspace" / "deliverable.md").write_bytes(b"hello" * 400)
    (call_root / "native" / "events.jsonl").write_text(
        json.dumps({"type": "event", "event_type": "chat.tool_call", "payload": {"tool": {"call_id": "c1", "name": "write_file", "arguments": {"path": "deliverable.md"}}}}) + "\n",
        encoding="utf-8",
    )
    plan = {
        "task_id": "t1",
        "experiment_id": "e1",
        "run_id": "run_live_01",
        "plugin_id": "generic-assistant",
        "task_input": {"name": "通用分析任务", "prompt": "执行分析", "turns": ["第一轮", "第二轮"], "output": {"mode": "file", "relative_path": "deliverable.md"}},
        "effective_config": {
            "algorithm_ref": "flashrsi_shared_beam_v1",
            "algorithm_params": {"max_rounds": 1, "candidates_per_round": 2, "beam_width": 1},
            "budget": {"target_max_turns": 180, "optimizer_max_turns": 10, "judge_max_turns": 8, "per_call_timeout_seconds": 1200, "max_wall_seconds": 4800},
        },
    }
    (run_root / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    events = [
        {"schema_version": 1, "task_id": "t1", "experiment_id": "e1", "run_id": "run_live_01", "seq": 1, "type": "run.started", "stage": "baseline", "call_id": None, "version_ref": None, "artifact_refs": [], "payload": {"effective_budget": {"target_max_turns": 180}}},
        {"schema_version": 1, "task_id": "t1", "experiment_id": "e1", "run_id": "run_live_01", "seq": 2, "type": "call.started", "stage": "baseline", "call_id": call_id, "version_ref": None, "artifact_refs": [], "payload": {"role": "target", "version_id": "b0", "workspace": str(call_root / "workspace")}},
    ]
    (run_root / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    proj = project_run(run_root)
    assert isinstance(proj.get("live_activity"), list)
    assert len(proj["live_activity"]) == 1
    item = proj["live_activity"][0]
    assert item["call_id"] == call_id
    assert item["version_id"] == "b0"
    assert item["round_index"] == 0
    assert item["slot_index"] is None
    assert item["action_category"] == "write"
    assert item["output_files_count"] == 1
    assert item["output_bytes"] == 2000
    assert item["step_budget"] == 180
    assert item["turn_total"] == 2
    assert isinstance(proj.get("live_heartbeat_at"), str) and "T" in proj["live_heartbeat_at"]


def test_runner_emits_call_progress_heartbeat_events_during_active_call(tmp_path: Path) -> None:
    assert "call.progress" in EVENT_TYPES

    src = tmp_path / "src"
    (src / "skills" / "generic").mkdir(parents=True)
    (src / "skills" / "generic" / "SKILL.md").write_text("# Generic\nRule 1.\n", encoding="utf-8")
    rubric_ir = {
        "schema_version": "workswarm.task-rubric.v2",
        "rubric_id": "test_prog",
        "revision": "rev1",
        "aggregation": {"kind": "sum", "scale_min": 0, "scale_max": 100},
        "dimensions": [{"id": "d01", "name": "质量", "min_score": 0, "max_score": 100, "scoring_rules": ["清晰"]}],
        "gates": [],
        "major_error_rules": ["不编造"],
    }

    class SlowTargetNative:
        def __init__(self) -> None:
            self.cancel = None

        async def run(self, call: NativeCall) -> NativeResult:
            if call.role == "target":
                nat = Path(call.call_root) / "native"
                nat.mkdir(parents=True, exist_ok=True)
                ev_path = nat / "events.jsonl"
                ev_path.write_text(
                    json.dumps({"type": "event", "event_type": "chat.tool_call", "payload": {"tool": {"call_id": "t1", "name": "web_search", "arguments": {"q": "test"}}}}) + "\n",
                    encoding="utf-8",
                )
                await asyncio.sleep(0.18)
                return NativeResult(status="completed", output="结果交付", event_refs=(str(ev_path),), exit_confirmed=True)
            if call.role == "optimizer":
                ev_path = Path(call.call_root) / "opt.jsonl"
                ev_path.write_text(json.dumps({"type": "event", "event_type": "chat.final", "payload": {"content": "ok"}}) + "\n", encoding="utf-8")
                return NativeResult(
                    status="completed",
                    output=json.dumps({"proposal_summary": "微调", "expected_impact": "d01", "edits": [{"op": "replace", "path": "skills/generic/SKILL.md", "target": "Rule 1.", "content": "Rule 1 improved."}]}, ensure_ascii=False),
                    event_refs=(str(ev_path),),
                    exit_confirmed=True,
                )
            # Judge
            ev_path = Path(call.call_root) / "judge.jsonl"
            reads, lines = [], []
            for idx, (kind, sha) in enumerate((call.judge_evidence or {}).items(), start=1):
                cid = f"j{idx}"
                reads.append({"kind": kind, "sha256": sha, "request_id": "r1", "session_id": "s1", "call_id": cid})
                lines.append(json.dumps({"type": "event", "event_type": "host_tool.requested", "request_id": "r1", "session_id": "s1", "payload": {"call_id": cid, "name": "read_task_evidence", "arguments": {"kind": kind}}}))
            ev_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            rp = Path(call.call_root) / "judge-read-receipt.json"
            rp.write_text(json.dumps({"complete": True, "reads": reads}), encoding="utf-8")
            return NativeResult(
                status="completed",
                output=json.dumps({"schema": "workswarm.a2-judgment.v1", "dimensions": [{"id": "d01", "state": "scored", "score": 85, "evidence_basis": "report_self", "rationale": "ok"}], "gates": [], "major_error": {"status": "none", "reasons": []}}),
                event_refs=(str(ev_path),),
                artifact_refs=(str(rp.resolve()),),
                exit_confirmed=True,
            )

    run_root = tmp_path / "runs" / "run_heartbeat"
    store = RunStore(run_root)
    plan = {
        "task_id": "t1",
        "experiment_id": "e1",
        "run_id": "run_heartbeat",
        "task_input": {"prompt": "分析", "output": {"mode": "chat_response"}},
        "rubric": rubric_ir,
        "rubric_format": "json",
        "source_root": str(src),
        "editable_paths": ["skills/generic/SKILL.md"],
        "export_paths": ["skills/generic/SKILL.md"],
        "edit_budget": 1,
        "_progress_interval_seconds": 0.05,
        "effective_config": {
            "engine_ref": "flashrsi-process-v1",
            "algorithm_ref": "flashrsi_shared_beam_v1",
            "algorithm_params": {"max_rounds": 1, "candidates_per_round": 1, "beam_width": 1, "operators": ["gepa"], "edit_budget": 1, "max_parallel_arms": 1},
            "model_refs": {"target": "m1", "optimizer": "m1", "judge": "m1"},
            "budget": {"max_wall_seconds": 60, "per_call_timeout_seconds": 30, "target_max_turns": 50, "optimizer_max_turns": 5, "judge_max_turns": 5},
            "sampling": {},
        },
    }
    asyncio.run(run_shared_beam_plan(plan, native=SlowTargetNative(), store=store))
    events = store.read_events(after_seq=0)["events"]
    prog_events = [e for e in events if e["type"] == "call.progress"]
    assert prog_events, "runner must emit call.progress heartbeat events during active call"
    first_prog = prog_events[0]["payload"]
    assert first_prog["role"] == "target"
    assert first_prog["action_category"] == "search"
    assert first_prog["step_budget"] == 50
