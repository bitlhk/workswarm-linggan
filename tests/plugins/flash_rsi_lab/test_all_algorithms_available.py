"""End-to-end TDD tests verifying ALL FinRSI algorithms and ALL 6 orthogonal operators (#438)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "jiuwenswarm" / "resources" / "application_plugins" / "flash-rsi-lab"
for _p in (str(PLUGIN_ROOT), str(PLUGIN_ROOT / "tools"), str(PLUGIN_ROOT / "runner")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import flash_lab_plugin_upgrade as plugin_upgrade
import flash_lab_preparation as preparation
from flash_lab_projector import list_runs, project_run
from workswarm_rsi_flash import engine as patch_engine
from workswarm_rsi_flash.beam_engine import run_shared_beam_plan
from workswarm_rsi_flash.config import (
    LEGACY_PATCH_ALGORITHM_REF,
    SHARED_BEAM_ALGORITHM_REF,
    SUPPORTED_OPERATORS,
    resolve_effective_config,
    shared_beam_algorithm_spec,
)
from workswarm_rsi_flash.contracts import InputError, NativeCall, NativeResult
from workswarm_rsi_flash.store import RunStore


def _write_file(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _make_plugin_source(root: Path, *, multi_skill: bool = True) -> tuple[Path, list[str]]:
    source = root / "source_plugin"
    _write_file(
        source / "manifest.json",
        json.dumps(
            {
                "id": "demo-all-alg-plugin",
                "package_type": "plugin",
                "name": "Demo All Alg Plugin",
                "display_name": {"zh": "全算法验收助手", "en": "Demo All Alg Plugin"},
                "version": "1.0.0",
            },
            ensure_ascii=False,
        ),
    )
    _write_file(source / "skills" / "skill_a" / "SKILL.md", "# Skill A\nRULE_A_V0\n")
    editable = ["skills/skill_a/SKILL.md"]
    if multi_skill:
        _write_file(source / "skills" / "skill_b" / "SKILL.md", "# Skill B\nRULE_B_V0\n")
        editable.append("skills/skill_b/SKILL.md")
    return source, editable


def _catalog() -> dict:
    return {
        "models": {
            "workswarm:demo": {
                "configured": True,
                "available": True,
                "model_name": "demo-model",
                "endpoint_profile": "openai_compatible",
            }
        },
        "algorithms": {
            SHARED_BEAM_ALGORITHM_REF: shared_beam_algorithm_spec(),
            LEGACY_PATCH_ALGORITHM_REF: {
                "available": True,
                "parameters": {
                    "max_attempts": {"const": 1},
                    "candidate_limit": {"const": 1},
                    "edit_budget": {"const": 1},
                },
                "verification": {
                    "executions_per_version": {"const": 1},
                    "judgments_per_version": {"const": 1},
                },
            },
        },
        "capabilities": {"local_only": True, "docker": False},
    }


def _weighted_20pt_rubric_md() -> str:
    return """# 通用 20 分制加权评测标准（验证自动转 100 分制）

评分档位：0-4 分制。

## 维度总览

| 维度ID | 维度名称 | 权重 |
|---|---|---|
| `d1` | 事实准确 | 50% |
| `d2` | 风险提示与闭环 | 50% |

## 一票否决红线
- **严禁编造数据**：不得虚构任何客户信息或产品数据。
"""


def _sum_50pt_rubric_md() -> str:
    return """# 通用 50 分累计制评测标准（验证自动折算 100 分制）

## 评分项

| 评价项 | 评分说明 |
|---|---|
| **研究深度 / 25** | 覆盖核心产业链环节。 |
| **策略可行性 / 25** | 给出明确落地建议与独立核验要点。 |
| 总分 / 50 | 汇总分 |

## 红线底线
不得编造独立数据；出现严重失实直接判不通过。
"""


class _DeterministicFakeNative:
    """Simulated native executor recording optimizer prompts & producing valid receipts/scores."""

    def __init__(self, *, score_fn, patch_fn, delivery_mode: str = "chat_response", report_rel: str = "report.md"):
        self.score_fn = score_fn
        self.patch_fn = patch_fn
        self.delivery_mode = delivery_mode
        self.report_rel = report_rel
        self.optimizer_prompts: list[str] = []
        self.target_calls: list[NativeCall] = []
        self.judge_calls: list[NativeCall] = []
        self._opt_idx = 0

    async def run(self, call: NativeCall) -> NativeResult:
        call_root = Path(call.call_root)
        ws = Path(call.workspace)
        native_dir = call_root / "native"
        native_dir.mkdir(parents=True, exist_ok=True)
        events_path = native_dir / "events.jsonl"
        session_ref = f"sess_{call_root.name}"

        if call.role == "target":
            self.target_calls.append(call)
            skill_a = (ws / "skills" / "skill_a" / "SKILL.md").read_text(encoding="utf-8")
            skill_b_path = ws / "skills" / "skill_b" / "SKILL.md"
            skill_b = skill_b_path.read_text(encoding="utf-8") if skill_b_path.is_file() else ""
            marker = f"A=[{skill_a.strip()}]|B=[{skill_b.strip()}]"

            ev_lines = [
                {
                    "type": "event",
                    "session_id": session_ref,
                    "event_type": "chat.tool_call",
                    "payload": {
                        "tool": {"name": "skill_tool", "arguments": {"skill_name": "skill_a"}, "tool_call_id": "tc1"}
                    },
                },
                {
                    "type": "event",
                    "session_id": session_ref,
                    "event_type": "chat.tool_result",
                    "payload": {"tool_call_id": "tc1", "success": True, "result": "loaded skill_a"},
                },
            ]
            events_path.write_text("\n".join(json.dumps(x) for x in ev_lines) + "\n", encoding="utf-8")

            if self.delivery_mode == "file":
                report_path = ws / self.report_rel
                report_path.parent.mkdir(parents=True, exist_ok=True)
                report_path.write_text(f"# 交付报告\n{marker}\n", encoding="utf-8")
                return NativeResult(
                    status="completed",
                    output=f"已生成 {self.report_rel}",
                    artifact_refs=(),
                    event_refs=(str(events_path),),
                    session_ref=session_ref,
                    exit_confirmed=True,
                )

            turns = call.turns or (call.prompt,)
            turn_outputs = tuple(
                {
                    "turn_index": i + 1,
                    "prompt": t,
                    "output": f"第{i + 1}轮回答：{marker}" if i + 1 < len(turns) else json.dumps({"summary": marker}, ensure_ascii=False),
                }
                for i, t in enumerate(turns)
            )
            return NativeResult(
                status="completed",
                output=turn_outputs[-1]["output"],
                artifact_refs=(),
                event_refs=(str(events_path),),
                session_ref=session_ref,
                exit_confirmed=True,
                turn_outputs=turn_outputs,
            )

        if call.role == "judge":
            self.judge_calls.append(call)
            ev_hashes = call.judge_evidence or {}
            reads = []
            ev_lines = []
            req_id = f"req_{call_root.name}"
            for idx_k, (kind, expected_sha) in enumerate(ev_hashes.items(), start=1):
                cid = f"hc_{kind}_{idx_k}"
                ev_lines.append(
                    {
                        "type": "event",
                        "session_id": session_ref,
                        "request_id": req_id,
                        "event_type": "host_tool.requested",
                        "payload": {"call_id": cid, "name": "read_task_evidence", "arguments": {"kind": kind}},
                    }
                )
                reads.append(
                    {
                        "kind": kind,
                        "sha256": expected_sha,
                        "call_id": cid,
                        "request_id": req_id,
                        "session_id": session_ref,
                    }
                )
            events_path.write_text("\n".join(json.dumps(x) for x in ev_lines) + "\n", encoding="utf-8")
            receipt_path = call_root / "judge-read-receipt.json"
            receipt_path.write_text(json.dumps({"complete": True, "reads": reads}), encoding="utf-8")

            judge_dir = ws / ".rsi-judge"
            delivery_text = ""
            for candidate_name in ("delivery.json", "report.html", "report.md", "report.txt", "output.md"):
                cand = judge_dir / candidate_name
                if cand.is_file():
                    delivery_text = cand.read_text(encoding="utf-8")
                    break
            if not delivery_text and judge_dir.is_dir():
                for cand in sorted(judge_dir.iterdir()):
                    if cand.is_file() and cand.name not in ("rubric.json", "rubric.md", "trace_summary.json", "benchmark.json", "inputs.json"):
                        delivery_text = cand.read_text(encoding="utf-8")
                        break
            judgment_json = self.score_fn(delivery_text, call.prompt)
            return NativeResult(
                status="completed",
                output=json.dumps(judgment_json, ensure_ascii=False),
                artifact_refs=(str(receipt_path.resolve()),),
                event_refs=(str(events_path),),
                session_ref=session_ref,
                exit_confirmed=True,
            )

        if call.role == "optimizer":
            self.optimizer_prompts.append(call.prompt)
            self._opt_idx += 1
            events_path.write_text(
                json.dumps({"type": "event", "session_id": session_ref, "event_type": "chat.final", "payload": {}}) + "\n",
                encoding="utf-8",
            )
            patch_obj = self.patch_fn(self._opt_idx, call.prompt, ws)
            return NativeResult(
                status="completed",
                output=json.dumps(patch_obj, ensure_ascii=False),
                artifact_refs=(),
                event_refs=(str(events_path),),
                session_ref=session_ref,
                exit_confirmed=True,
            )

        raise AssertionError(f"Unexpected role: {call.role}")


# ---------------------------------------------------------------------------
# 1. Config validation for both algorithms & all 6 operators
# ---------------------------------------------------------------------------


def test_config_accepts_both_algorithms_and_all_6_operators() -> None:
    cat = _catalog()
    base_req = {
        "model_refs": {"target": "workswarm:demo", "optimizer": "workswarm:demo", "judge": "workswarm:demo"},
        "budget": {
            "max_wall_seconds": 3600,
            "per_call_timeout_seconds": 600,
            "target_max_turns": 100,
            "optimizer_max_turns": 10,
            "judge_max_turns": 8,
        },
        "verification": {"executions_per_version": 1, "judgments_per_version": 1},
    }

    # Both operator triplets + single-operator + max_rounds=1..3 + beam_width=1..3
    for ops in (["gepa", "opro", "ace"], ["evoprompt", "skilladam", "skillopt"], ["evoprompt"]):
        for rounds in (1, 2, 3):
            for bw in (1, 2, 3):
                res = resolve_effective_config(
                    {
                        **base_req,
                        "algorithm_ref": SHARED_BEAM_ALGORITHM_REF,
                        "algorithm_params": {
                            "max_rounds": rounds,
                            "candidates_per_round": 3,
                            "beam_width": bw,
                            "elitism": True,
                            "operators": ops,
                        },
                    },
                    {},
                    cat,
                )
                assert res["effective_config"]["algorithm_params"]["operators"] == ops
                assert res["effective_config"]["algorithm_params"]["max_rounds"] == rounds
                assert res["effective_config"]["algorithm_params"]["beam_width"] == bw

    # Legacy single-candidate algorithm
    res_patch = resolve_effective_config(
        {
            **base_req,
            "algorithm_ref": LEGACY_PATCH_ALGORITHM_REF,
            "algorithm_params": {"max_attempts": 1, "candidate_limit": 1, "edit_budget": 1},
        },
        {},
        cat,
    )
    assert res_patch["effective_config"]["algorithm_ref"] == LEGACY_PATCH_ALGORITHM_REF

    # Reject unknown operator or >3 operators
    with pytest.raises(InputError):
        resolve_effective_config(
            {
                **base_req,
                "algorithm_ref": SHARED_BEAM_ALGORITHM_REF,
                "algorithm_params": {"operators": ["gepa", "opro", "ace", "evoprompt"]},
            },
            {},
            cat,
        )


# ---------------------------------------------------------------------------
# 2. flashrsi_task_patch_v1 E2E: multi-turn chat_response + 20pt->100pt + P5 upgrade
# ---------------------------------------------------------------------------


def test_task_patch_v1_e2e_multiturn_chat_response_weighted_20pt_to_100pt_and_p5_upgrade(tmp_path: Path) -> None:
    from flash_lab_rubric_parse import parse_rubric_deterministic

    data_root = tmp_path / ".jiuwenswarm" / "flash-rsi-lab"
    source, editable = _make_plugin_source(tmp_path, multi_skill=True)
    raw_md = _weighted_20pt_rubric_md()
    parsed = parse_rubric_deterministic(raw_md, format="auto")
    assert parsed is not None
    rubric_ir, _ = parsed

    eff = resolve_effective_config(
        {
            "model_refs": {"target": "workswarm:demo", "optimizer": "workswarm:demo", "judge": "workswarm:demo"},
            "algorithm_ref": LEGACY_PATCH_ALGORITHM_REF,
            "algorithm_params": {"max_attempts": 1, "candidate_limit": 1, "edit_budget": 1},
            "verification": {"executions_per_version": 1, "judgments_per_version": 1},
            "budget": {
                "max_wall_seconds": 1800,
                "per_call_timeout_seconds": 300,
                "target_max_turns": 100,
                "optimizer_max_turns": 10,
                "judge_max_turns": 8,
            },
        },
        {},
        _catalog(),
    )["effective_config"]

    run_id = "run_patch_chat_e2e"
    run_root = data_root / "runs" / run_id
    plan = {
        "task_id": "task_patch_1",
        "experiment_id": "exp_patch_1",
        "run_id": run_id,
        "plugin_id": "demo-all-alg-plugin",
        "baseline_plugin_fingerprint": "fp_orig",
        "benchmark_mode": "optional_reference",
        "source_root": str(source),
        "editable_paths": editable,
        "export_paths": editable,
        "edit_budget": 1,
        "rubric": rubric_ir,
        "rubric_ir": rubric_ir,
        "rubric_raw_markdown": raw_md,
        "rubric_format": "json",
        "effective_config": eff,
        "task_input": {
            "name": "任务",
            "prompt": "第1轮问题",
            "turns": [{"prompt": "第1轮问题"}, {"prompt": "第2轮追问"}],
            "output": {"mode": "chat_response"},
        },
    }

    def _score_fn(delivery_text: str, _prompt: str) -> dict:
        improved = "RULE_A_PATCHED" in delivery_text
        return {
            "schema": "workswarm.a2-judgment.v1",
            "dimensions": [
                {"id": "d1", "state": "scored", "score": 47.5 if improved else 40, "rationale": "事实核查", "evidence_basis": "report_self"},
                {"id": "d2", "state": "scored", "score": 47.5 if improved else 40, "rationale": "风险闭环", "evidence_basis": "report_self"},
            ],
            "gates": [],
            "major_error": {"status": "none", "reasons": []},
            "benchmark_note": "optional",
        }

    def _patch_fn(_idx: int, _prompt: str, _ws: Path) -> dict:
        return {
            "proposal_summary": "在 Skill A 中强化风险提示与结构闭环",
            "expected_impact": "提升风险提示与事实准确度",
            "edits": [
                {
                    "op": "replace",
                    "path": "skills/skill_a/SKILL.md",
                    "target": "RULE_A_V0",
                    "content": "RULE_A_PATCHED",
                }
            ],
        }

    native = _DeterministicFakeNative(score_fn=_score_fn, patch_fn=_patch_fn, delivery_mode="chat_response")
    store = RunStore(run_root)
    final = asyncio.run(patch_engine.run_plan(plan, native=native, store=store))

    assert final.get("execution_failed") is not True
    assert final["algorithm_ref"] == LEGACY_PATCH_ALGORITHM_REF
    assert final["accepted"] is True
    assert final["outcome"] == "improvement"
    assert final["comparison"]["baseline_total"] == 80
    assert final["comparison"]["candidate_total"] == 95
    assert final["comparison"]["delta"] == 15
    assert final["local_loaded"] is False
    assert final["rubric_ir"]["aggregation"]["scale_max"] == 100
    assert len(native.target_calls) == 2
    assert native.target_calls[0].turns == ("第1轮问题", "第2轮追问")
    # Candidate version carries rich deliverables + unified diff + candidate_workspace for P4 & P5
    cand_ver = next(v for v in final["versions"] if v["label"] != "baseline")
    assert cand_ver["deliverables"][0]["mode"] == "chat_response"
    assert len(cand_ver["deliverables"][0]["turn_outputs"]) == 2
    assert cand_ver["patch"]["files"][0]["path"] == "skills/skill_a/SKILL.md"
    assert cand_ver["patch"]["proposal_summary"]

    # Projection & list_runs
    proj = project_run(run_root)
    assert proj["status"] == "completed"
    assert proj["accepted"] is True
    assert proj["selection"]["status"] == "recorded"
    assert proj["selection"]["local_loaded"] is False
    assert proj["plugin_display_name"] == "全算法验收助手"
    listed = list_runs(data_root)["runs"][0]
    assert listed["algorithm"] == LEGACY_PATCH_ALGORITHM_REF
    assert listed["baseline_total"] == 80
    assert listed["candidate_total"] == 95
    assert listed["delta"] == 15

    # P5 preflight succeeds on winning flashrsi_task_patch_v1 candidate!
    pf = plugin_upgrade.preflight(
        data_root,
        run_root,
        services=SimpleNamespace(data_root=data_root),
        agent_replace=lambda params: (
            True,
            {
                "plugin_dir": str(source),
                "current_version": "1.0.0",
                "next_version": "1.0.1",
                "current_fingerprint": "fp_orig",
            },
        ),
    )
    assert pf["preflight"]["ready"] is True
    assert pf["preflight"]["target_version"] == "1.0.1"
    assert pf["preflight"]["evaluated_patch"]["files"][0]["path"] == "skills/skill_a/SKILL.md"


# ---------------------------------------------------------------------------
# 3. flashrsi_task_patch_v1 E2E: file mode + 50pt->100pt + optional_reference benchmark
# ---------------------------------------------------------------------------


def test_task_patch_v1_e2e_file_mode_50pt_to_100pt_non_blocking_benchmark(tmp_path: Path) -> None:
    from flash_lab_rubric_parse import parse_rubric_deterministic

    data_root = tmp_path / ".jiuwenswarm" / "flash-rsi-lab"
    source, editable = _make_plugin_source(tmp_path, multi_skill=False)
    raw_md = _sum_50pt_rubric_md()
    parsed = parse_rubric_deterministic(raw_md, format="auto")
    assert parsed is not None
    rubric_ir, _ = parsed

    eff = resolve_effective_config(
        {
            "model_refs": {"target": "workswarm:demo", "optimizer": "workswarm:demo", "judge": "workswarm:demo"},
            "algorithm_ref": LEGACY_PATCH_ALGORITHM_REF,
            "algorithm_params": {"max_attempts": 1, "candidate_limit": 1, "edit_budget": 1},
            "verification": {"executions_per_version": 1, "judgments_per_version": 1},
            "budget": {
                "max_wall_seconds": 1800,
                "per_call_timeout_seconds": 300,
                "target_max_turns": 100,
                "optimizer_max_turns": 10,
                "judge_max_turns": 8,
            },
        },
        {},
        _catalog(),
    )["effective_config"]

    run_root = data_root / "runs" / "run_patch_file_e2e"
    plan = {
        "task_id": "task_pf",
        "experiment_id": "exp_pf",
        "run_id": "run_patch_file_e2e",
        "plugin_id": "demo-all-alg-plugin",
        "benchmark_mode": "optional_reference",
        "source_root": str(source),
        "editable_paths": editable,
        "export_paths": editable,
        "edit_budget": 1,
        "rubric": rubric_ir,
        "rubric_ir": rubric_ir,
        "rubric_raw_markdown": raw_md,
        "rubric_format": "json",
        "effective_config": eff,
        "task_input": {
            "name": "研究报告任务",
            "prompt": "生成行业研究报告",
            "output": {"mode": "file", "relative_path": "report.md", "kind": "markdown"},
        },
    }

    def _score_fn(delivery_text: str, _prompt: str) -> dict:
        improved = "RULE_A_FILE_V1" in delivery_text
        return {
            "schema": "workswarm.a2-judgment.v1",
            "dimensions": [
                {"id": "d01", "state": "scored", "score": 48 if improved else 40, "rationale": "研究深度", "evidence_basis": "report_self"},
                {"id": "d02", "state": "scored", "score": 47 if improved else 40, "rationale": "策略可行", "evidence_basis": "report_self"},
            ],
            "gates": [
                {
                    "gate_id": "g01",
                    "name": "底线与结论分级门禁",
                    "status": "pending",
                    "reason": "独立基准待核（optional_reference 非阻断）",
                }
            ],
            "major_error": {"status": "none", "reasons": []},
            "benchmark_note": "optional",
        }

    def _patch_fn(_idx: int, _prompt: str, _ws: Path) -> dict:
        return {
            "proposal_summary": "强化产业链深度与落地建议",
            "expected_impact": "提升双维度得分",
            "edits": [
                {
                    "op": "replace",
                    "path": "skills/skill_a/SKILL.md",
                    "target": "RULE_A_V0",
                    "content": "RULE_A_FILE_V1",
                }
            ],
        }

    native = _DeterministicFakeNative(score_fn=_score_fn, patch_fn=_patch_fn, delivery_mode="file", report_rel="report.md")
    final = asyncio.run(patch_engine.run_plan(plan, native=native, store=RunStore(run_root)))
    assert final.get("execution_failed") is not True
    assert final["accepted"] is True
    assert final["comparison"]["baseline_total"] == 80
    assert final["comparison"]["candidate_total"] == 95
    assert final["comparison"]["delta"] == 15


# ---------------------------------------------------------------------------
# 4. flashrsi_shared_beam_v1 ALL 6 Operators E2E:
#    Group A [gepa, opro, ace] + Group B [evoprompt, skilladam, skillopt]
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operators", "beam_width", "expect_crossover"),
    [
        (["gepa", "opro", "ace"], 1, False),
        (["evoprompt", "skilladam", "skillopt"], 2, True),
    ],
)
def test_shared_beam_all_6_operators_e2e_r1_r2(
    tmp_path: Path,
    operators: list[str],
    beam_width: int,
    expect_crossover: bool,
) -> None:
    from flash_lab_rubric_parse import parse_rubric_deterministic

    data_root = tmp_path / ".jiuwenswarm" / "flash-rsi-lab"
    source, editable = _make_plugin_source(tmp_path, multi_skill=True)
    raw_md = _weighted_20pt_rubric_md()
    rubric_ir, _ = parse_rubric_deterministic(raw_md, format="auto")

    eff = resolve_effective_config(
        {
            "model_refs": {"target": "workswarm:demo", "optimizer": "workswarm:demo", "judge": "workswarm:demo"},
            "algorithm_ref": SHARED_BEAM_ALGORITHM_REF,
            "algorithm_params": {
                "max_rounds": 2,
                "candidates_per_round": 3,
                "beam_width": beam_width,
                "elitism": True,
                "operators": operators,
                "edit_budget": 3,
                "max_parallel_arms": 3,
            },
            "verification": {"executions_per_version": 1, "judgments_per_version": 1},
            "budget": {
                "max_wall_seconds": 3600,
                "per_call_timeout_seconds": 600,
                "target_max_turns": 100,
                "optimizer_max_turns": 10,
                "judge_max_turns": 8,
            },
        },
        {},
        _catalog(),
    )["effective_config"]

    run_id = f"run_beam_{'_'.join(operators)}"
    run_root = data_root / "runs" / run_id
    plan = {
        "task_id": f"task_{run_id}",
        "experiment_id": f"exp_{run_id}",
        "run_id": run_id,
        "plugin_id": "demo-all-alg-plugin",
        "benchmark_mode": "optional_reference",
        "source_root": str(source),
        "editable_paths": editable,
        "export_paths": editable,
        "edit_budget": 3,
        "rubric": rubric_ir,
        "rubric_ir": rubric_ir,
        "rubric_raw_markdown": raw_md,
        "rubric_format": "json",
        "effective_config": eff,
        "task_input": {
            "name": "任务",
            "prompt": "多技能验证任务",
            "turns": [{"prompt": "第1轮"}, {"prompt": "第2轮"}],
            "output": {"mode": "chat_response"},
        },
    }

    def _score_fn(delivery_text: str, _prompt: str) -> dict:
        if "V_OPT_5" in delivery_text or "V_OPT_6" in delivery_text:
            d1, d2 = 48, 49
        elif "V_OPT_4" in delivery_text:
            d1, d2 = 47.5, 47.5
        elif "V_OPT_2" in delivery_text:
            d1, d2 = 46, 41  # strong on d1, weak on d2
        elif "V_OPT_1" in delivery_text:
            d1, d2 = 41, 47  # strong on d2, weak on d1 (orthogonal for EvoPrompt crossover!)
        elif "V_OPT_3" in delivery_text:
            d1, d2 = 44, 44
        else:
            d1, d2 = 37.5, 35  # baseline b0 (both < 80% -> seeds issue_memory!)
        return {
            "schema": "workswarm.a2-judgment.v1",
            "dimensions": [
                {"id": "d1", "state": "scored", "score": d1, "rationale": f"d1={d1}", "evidence_basis": "report_self"},
                {"id": "d2", "state": "scored", "score": d2, "rationale": f"d2={d2}", "evidence_basis": "report_self"},
            ],
            "gates": [],
            "major_error": {"status": "none", "reasons": []},
            "benchmark_note": "optional",
        }

    def _patch_fn(idx: int, prompt: str, ws: Path) -> dict:
        # Read actual current file line so R2 patches always match parent content uniquely!
        a_lines = (ws / "skills" / "skill_a" / "SKILL.md").read_text(encoding="utf-8").splitlines()
        b_lines = (ws / "skills" / "skill_b" / "SKILL.md").read_text(encoding="utf-8").splitlines()
        cur_a = a_lines[-1]
        cur_b = b_lines[-1]
        edits = [
            {
                "op": "replace",
                "path": "skills/skill_a/SKILL.md",
                "target": cur_a,
                "content": f"V_OPT_{idx}_A",
            }
        ]
        # SkillOpt tests multi-skill simultaneous edit across skill_a + skill_b
        if "算子：skillopt" in prompt:
            edits.append(
                {
                    "op": "replace",
                    "path": "skills/skill_b/SKILL.md",
                    "target": cur_b,
                    "content": f"V_OPT_{idx}_B",
                }
            )
        return {
            "proposal_summary": f"算子方案 #{idx}",
            "expected_impact": "提升双维度",
            "edits": edits,
        }

    native = _DeterministicFakeNative(score_fn=_score_fn, patch_fn=_patch_fn, delivery_mode="chat_response")
    final = asyncio.run(run_shared_beam_plan(plan, native=native, store=RunStore(run_root)))

    assert final.get("execution_failed") is not True
    assert final["accepted"] is True
    assert final["outcome"] == "improvement"
    assert len(final["versions"]) == 7  # b0 + 3 R1 + 3 R2
    seen_ops = {v["operator"] for v in final["versions"] if v["round"] > 0}
    assert seen_ops == set(operators)
    assert final["comparison"]["baseline_total"] == 72.5
    assert final["comparison"]["candidate_total"] >= 95

    if expect_crossover:
        r2_evo = next(v for v in final["versions"] if v["round"] == 2 and v["operator"] == "evoprompt")
        assert r2_evo["secondary_parent_version_id"] is not None
        assert r2_evo["secondary_parent_version_id"] != r2_evo["parent_version_id"]
        # Verify R2 EvoPrompt prompt included secondary parent's actual diff + primary trace/judge context
        evo_r2_prompts = [p for p in native.optimizer_prompts if "算子：evoprompt，第 2 轮" in p]
        assert evo_r2_prompts
        assert "双亲交叉模式" in evo_r2_prompts[0]
        assert "patch_diffs" in evo_r2_prompts[0]
        # Verify SkillAdam got seeded R1 baseline issue_memory (not empty!) + decaying edit_budget in R2
        adam_r1_prompts = [p for p in native.optimizer_prompts if "算子：skilladam，第 1 轮" in p]
        adam_r2_prompts = [p for p in native.optimizer_prompts if "算子：skilladam，第 2 轮" in p]
        assert adam_r1_prompts and '"b0"' in adam_r1_prompts[0]
        assert adam_r2_prompts and "edit_budget=2" in adam_r2_prompts[0]
        # Verify SkillOpt received multi-skill tree & trace loaded_skills AND edited both skills
        opt_prompts = [p for p in native.optimizer_prompts if "算子：skillopt" in p]
        assert opt_prompts and "editable_paths" in opt_prompts[0] and "loaded_skills" in opt_prompts[0]
        r1_skillopt = next(v for v in final["versions"] if v["round"] == 1 and v["operator"] == "skillopt")
        assert len(r1_skillopt["patch"]["files"]) == 2

    proj = project_run(run_root)
    assert proj["status"] == "completed"
    assert proj["selection"]["status"] == "recorded"
    assert proj["selection"]["local_loaded"] is False
    listed = list_runs(data_root)["runs"][0]
    assert listed["accepted"] is True
    assert listed["delta"] > 0


# ---------------------------------------------------------------------------
# 5. Preparation request builder + projector live summary for both algorithms
# ---------------------------------------------------------------------------


def test_preparation_and_live_summary_support_both_algorithms_and_all_6_operators(tmp_path: Path) -> None:
    import flash_lab_preparation as prep
    import flash_lab_projector as projector

    cat = _catalog()
    beam_req = prep._runner_request(
        {
            "algorithm_ref": "flashrsi_shared_beam_v1",
            "algorithm_params": {
                "max_rounds": 2,
                "candidates_per_round": 3,
                "beam_width": 2,
                "elitism": True,
                "operators": ["evoprompt", "skilladam", "skillopt"],
            },
            "model_refs": {"target": "workswarm:demo", "optimizer": "workswarm:demo", "judge": "workswarm:demo"},
            "budget": {
                "max_wall_seconds": 3600,
                "per_call_timeout_seconds": 600,
                "target_max_turns": 100,
                "optimizer_max_turns": 10,
                "judge_max_turns": 8,
            },
        }
    )
    beam_cfg = resolve_effective_config(beam_req, {}, cat)["effective_config"]
    assert beam_cfg["algorithm_ref"] == "flashrsi_shared_beam_v1"
    assert beam_cfg["algorithm_params"]["operators"] == ["evoprompt", "skilladam", "skillopt"]
    beam_live = projector._build_live_summary(tmp_path, {"effective_config": beam_cfg}, [])
    assert beam_live["total_versions"] == 7

    patch_req = prep._runner_request(
        {
            "algorithm_ref": "flashrsi_task_patch_v1",
            "model_refs": {"target": "workswarm:demo", "optimizer": "workswarm:demo", "judge": "workswarm:demo"},
            "budget": {
                "max_wall_seconds": 3600,
                "per_call_timeout_seconds": 600,
                "target_max_turns": 100,
                "optimizer_max_turns": 10,
                "judge_max_turns": 8,
            },
        }
    )
    patch_cfg = resolve_effective_config(patch_req, {}, cat)["effective_config"]
    assert patch_cfg["algorithm_ref"] == "flashrsi_task_patch_v1"
    assert patch_cfg["algorithm_params"] == {"max_attempts": 1, "candidate_limit": 1, "edit_budget": 1}
    patch_live = projector._build_live_summary(tmp_path, {"effective_config": patch_cfg}, [])
    assert patch_live["total_versions"] == 2


# ---------------------------------------------------------------------------
# 6. Frontend algorithm switcher, 6-operator guard & flowchart localization
# ---------------------------------------------------------------------------


def test_frontend_algorithm_toggle_6_operator_guard_and_flowchart_localization() -> None:
    fe_src = PLUGIN_ROOT / "frontend" / "src"
    fe_dist = PLUGIN_ROOT / "frontend" / "dist" / "src"
    assert fe_src.is_dir() and fe_dist.is_dir()

    app_src = (fe_src / "flashLabApp.js").read_text(encoding="utf-8")
    state_src = (fe_src / "flashLabState.js").read_text(encoding="utf-8")
    flow_src = (fe_src / "flashLabFlowchart.js").read_text(encoding="utf-8")
    form_src = (fe_src / "flashLabForm.js").read_text(encoding="utf-8")

    # All 6 orthogonal operators exposed in state & selectable in UI
    for op in ("gepa", "opro", "ace", "evoprompt", "skilladam", "skillopt"):
        assert f"id: '{op}'" in state_src

    # Initial disabled state + >3 guard on 6-operator checkboxes
    assert "defaultOnCount >= 3" in app_src
    assert "if (on.length > 3)" in app_src

    # Algorithm toggle hides/shows beam controls vs task_patch hint
    assert "data-task-patch-hint" in app_src
    assert "syncAlgorithmUi" in app_src
    assert "flashrsi_task_patch_v1" in app_src
    assert "flashrsi_shared_beam_v1" in app_src
    assert "algorithmRef !== 'flashrsi_shared_beam_v1'" in form_src

    # Flowchart & Presentation localize task_patch and render EvoPrompt dashed teal crossover edge
    pres_src = (fe_src / "flashLabPresentation.js").read_text(encoding="utf-8")
    assert "if (operatorId === 'task_patch') return '单轮快速补丁';" in pres_src
    assert "candidate accepted" in pres_src and "已采纳更优候选" in pres_src
    assert "单轮快速补丁" in flow_src
    assert "secondaryParentRef" in flow_src
    assert "var(--fr-teal)" in flow_src

    # Retry prefill preserves algorithm_ref and algorithm_params (operators / beam_width / max_rounds)
    assert "algorithm_ref: detail.config?.algorithm_ref" in app_src
    assert "algorithm_params: detail.config?.algorithm_params" in app_src
    assert "if (rp.algorithm_ref)" in app_src
    assert "if (rp.algorithm_params && typeof rp.algorithm_params === 'object')" in app_src

    # Built dist assets are in sync and contain zero .innerHTML usage
    for fname in ("flashLabApp.js", "flashLabState.js", "flashLabFlowchart.js", "flashLabForm.js", "flashLabPresentation.js"):
        src_text = (fe_src / fname).read_text(encoding="utf-8")
        dist_text = (fe_dist / fname).read_text(encoding="utf-8")
        assert src_text == dist_text, f"frontend/dist/{fname} is out of sync with src/"
        assert ".innerHTML" not in src_text


# ---------------------------------------------------------------------------
# 7. #458/#459 Single-dict edits normalization & strict validation
# ---------------------------------------------------------------------------


def test_single_dict_edits_patch_accepted_and_invalid_shapes_rejected(tmp_path: Path) -> None:
    from workswarm_rsi_flash.operators import extract_proposal
    from workswarm_rsi_flash.snapshots import apply_candidate

    source, editable = _make_plugin_source(tmp_path, multi_skill=False)
    single_dict_payload = {
        "proposal_summary": "单对象 edits 兼容测试",
        "expected_impact": "修复 edit_budget=1 时模型返回单对象 edits 的 PATCH_INVALID",
        "edits": {
            "op": "replace",
            "path": "skills/skill_a/SKILL.md",
            "target": "RULE_A_V0",
            "content": "RULE_A_SINGLE_DICT_OK",
        },
    }
    raw_json = json.dumps(single_dict_payload, ensure_ascii=False)

    # 1. Both extract_proposal and engine._extract_patch recognize single-dict edits
    cand_text, meta = extract_proposal(raw_json)
    assert cand_text is not None
    assert meta["proposal_summary"] == "单对象 edits 兼容测试"
    assert patch_engine._extract_patch(f"```json\n{raw_json}\n```") is not None

    # 2. apply_candidate normalizes single-dict edits -> [edit] and applies cleanly
    dest = tmp_path / "cand_single_dict"
    manifest = apply_candidate(source, dest, cand_text, editable_paths=tuple(editable), edit_budget=1)
    assert "RULE_A_SINGLE_DICT_OK" in (Path(manifest.root_ref) / "skills" / "skill_a" / "SKILL.md").read_text(encoding="utf-8")

    # 3. Empty dict / non-dict / non-list / wrong op MUST STILL fail strictly with PATCH_INVALID
    for bad in (
        {"edits": {}},
        {"edits": []},
        {"edits": "replace"},
        {"edits": 123},
        {"edits": {"op": "delete", "path": "skills/skill_a/SKILL.md", "target": "RULE_A_V0", "content": "X"}},
        {"edits": {"op": "replace", "path": "skills/skill_a/SKILL.md", "target": "RULE_A_V0"}},
    ):
        bad_raw = json.dumps(bad, ensure_ascii=False)
        with pytest.raises(InputError) as exc_info:
            apply_candidate(source, tmp_path / f"bad_{abs(hash(bad_raw))}", bad_raw, editable_paths=tuple(editable), edit_budget=1)
        assert exc_info.value.code == "PATCH_INVALID"

    assert extract_proposal(json.dumps({"edits": {}}))[0] is None
    assert patch_engine._extract_patch(json.dumps({"edits": {}})) is None

    # 4. Full flashrsi_task_patch_v1 E2E run succeeds with single-dict edits
    from flash_lab_rubric_parse import parse_rubric_deterministic

    raw_md = _weighted_20pt_rubric_md()
    rubric_ir, _ = parse_rubric_deterministic(raw_md, format="markdown")
    data_root = tmp_path / ".jiuwenswarm" / "flash-rsi-lab"
    run_id = "run_task_patch_single_dict_edits"
    run_root = data_root / "runs" / run_id
    eff = resolve_effective_config(
        {
            "algorithm_ref": LEGACY_PATCH_ALGORITHM_REF,
            "algorithm_params": {"max_attempts": 1, "candidate_limit": 1, "edit_budget": 1},
            "model_refs": {"target": "workswarm:demo", "optimizer": "workswarm:demo", "judge": "workswarm:demo"},
            "budget": {
                "max_wall_seconds": 3600,
                "per_call_timeout_seconds": 600,
                "target_max_turns": 100,
                "optimizer_max_turns": 10,
                "judge_max_turns": 8,
            },
        },
        {},
        _catalog(),
    )["effective_config"]
    plan = {
        "task_id": f"task_{run_id}",
        "experiment_id": f"exp_{run_id}",
        "run_id": run_id,
        "plugin_id": "demo-all-alg-plugin",
        "benchmark_mode": "optional_reference",
        "source_root": str(source),
        "editable_paths": editable,
        "export_paths": editable,
        "edit_budget": 1,
        "rubric": rubric_ir,
        "rubric_ir": rubric_ir,
        "rubric_raw_markdown": raw_md,
        "rubric_format": "json",
        "effective_config": eff,
        "task_input": {
            "name": "单对象补丁回归",
            "prompt": "第1轮问题",
            "output": {"mode": "chat_response"},
        },
    }

    def _score_fn(delivery_text: str, _prompt: str) -> dict:
        improved = "RULE_A_SINGLE_DICT_OK" in delivery_text
        return {
            "schema": "workswarm.a2-judgment.v1",
            "dimensions": [
                {"id": "d1", "state": "scored", "score": 48 if improved else 40, "rationale": "d1", "evidence_basis": "report_self"},
                {"id": "d2", "state": "scored", "score": 48 if improved else 40, "rationale": "d2", "evidence_basis": "report_self"},
            ],
            "gates": [],
            "major_error": {"status": "none", "reasons": []},
            "benchmark_note": "optional",
        }

    native = _DeterministicFakeNative(
        score_fn=_score_fn,
        patch_fn=lambda _i, _p, _ws: single_dict_payload,
        delivery_mode="chat_response",
    )
    final = asyncio.run(patch_engine.run_plan(plan, native=native, store=RunStore(run_root)))
    assert final["accepted"] is True
    assert final["outcome"] == "improvement"
    assert final["comparison"]["baseline_total"] == 80
    assert final["comparison"]["candidate_total"] == 96
    assert final["comparison"]["delta"] == 16
