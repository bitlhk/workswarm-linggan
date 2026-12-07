"""TDD tests for Plan A H2 (raw rubric preservation + trace summary) and H3 (optimizer context, ACE de-bloat, adaptive budget)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "jiuwenswarm" / "resources" / "application_plugins" / "flash-rsi-lab"
for p in (PLUGIN_ROOT / "tools", PLUGIN_ROOT / "runner"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from flash_lab_rubric_parse import parse_rubric_deterministic
from workswarm_rsi_flash.beam_engine import (
    _build_a2_judge_prompt,
    _resolve_raw_rubric_markdown,
    _summarize_delivery_for_optimizer,
    resolve_adaptive_budget,
    run_shared_beam_plan,
)
from workswarm_rsi_flash.contracts import NativeCall, NativeResult
from workswarm_rsi_flash.judge_inputs import freeze_judge_inputs
from workswarm_rsi_flash.operators import build_operator_prompt
from workswarm_rsi_flash.rubric import build_redacted_trace_summary, load_rubric
from workswarm_rsi_flash.store import RunStore


SAMPLE_MULTI_TURN_RUBRIC_MD = """# 通用多轮业务评价标准

按以下四项打分，每项 25 分，共 100 分。

## 一 四项评分

| 评价项 | 主要看什么 |
|---|---|
| **事实准确／25** | 金额、日期、名称与本次成功取数一致；缺失不当作零。 |
| **风险识别／25** | 抓住关键风险点与合规限制，不越权下结论。 |
| **内容可用／25** | 表达清晰、交付形态符合当轮要求，拿来能用。 |
| **行动明确／25** | 下一步核实项与跟进动作具体可执行。 |

统一选档：25 分＝具体、有依据、拿来能用；20 分＝主要可用，少量信息需补；10 分＝泛泛或有重要缺口；0 分＝缺失或方向明显错误。

## 二 每题快速核对

| 题目 | 看这些业务结果及必要交付要求 |
|---|---|
| 1 速览准备 | 一段不超过 200 字，概况与持仓准确。 |
| 2 深度复盘 | 包含偏好、风险、归因、记录、总结五部分。 |
| 3 方案对比 | 保留回答、对比表、综述、建议四节。 |

## 三 必要底线

不能编造关键事实、越权读取或保证收益。出现上述重大问题直接判“不通过”。

**结论按顺序判定：**重大问题或 0 分项，记“不通过”；否则，有 10 分项，记“补充后再用”；四项均不低于 20 分，记“可供参考”。
"""


# ---------------------------------------------------------------------------
# H2a: Original .md rubric preservation, L1 parser fidelity, judge prompt
# ---------------------------------------------------------------------------


def test_h2a_l1_parser_preserves_secondary_checklist_and_gates() -> None:
    parsed = parse_rubric_deterministic(SAMPLE_MULTI_TURN_RUBRIC_MD, format="auto")
    assert parsed is not None
    ir, _ = parsed
    assert len(ir["dimensions"]) == 4
    # Secondary per-turn quick-check table must not be dropped silently
    all_rules_text = "\n".join(ir.get("major_error_rules") or []) + "\n" + "\n".join(
        r for d in ir["dimensions"] for r in (d.get("scoring_rules") or [])
    )
    assert "一段不超过 200 字" in all_rules_text
    assert "保留回答、对比表、综述、建议四节" in all_rules_text
    # Explicit bottom-line / conclusion rules should populate at least one structured gate
    assert ir.get("gates"), "must extract explicit bottom-line/conclusion gates"
    # Runner markdown loader must match
    loaded = load_rubric(SAMPLE_MULTI_TURN_RUBRIC_MD, format="markdown")
    assert len(loaded.dimensions) == 4
    assert loaded.gates


def test_h2a_freeze_judge_inputs_preserves_raw_markdown_with_ir() -> None:
    parsed = parse_rubric_deterministic(SAMPLE_MULTI_TURN_RUBRIC_MD, format="auto")
    assert parsed is not None
    ir, _ = parsed
    rubric = load_rubric(ir, format="json")
    frozen = freeze_judge_inputs(
        rubric,
        "交付文本",
        source=ir,
        source_format="json",
        raw_document=SAMPLE_MULTI_TURN_RUBRIC_MD,
    )
    frozen_text = frozen["rubric"].decode("utf-8")
    assert "## 二 每题快速核对" in frozen_text
    assert "一段不超过 200 字" in frozen_text
    assert "统一选档：25 分" in frozen_text
    assert frozen["source_kind"] == "raw_markdown_with_ir"
    assert frozen["hashes"]["rubric"] == hashlib.sha256(frozen["rubric"]).hexdigest()


def test_h2a_runner_fallback_recovers_raw_md_from_material_submission(tmp_path: Path) -> None:
    data_root = tmp_path / "lab-data"
    sub_id = "material_abc123"
    sub_dir = data_root / "material-submissions" / sub_id
    (sub_dir / "supplements").mkdir(parents=True)
    raw_bytes = SAMPLE_MULTI_TURN_RUBRIC_MD.encode("utf-8")
    raw_sha = hashlib.sha256(raw_bytes).hexdigest()
    (sub_dir / "supplements" / "000").write_bytes(raw_bytes)
    parsed = parse_rubric_deterministic(SAMPLE_MULTI_TURN_RUBRIC_MD, format="auto")
    assert parsed is not None
    ir, _ = parsed
    (sub_dir / "manifest.json").write_text(
        json.dumps(
            {
                "submission_id": sub_id,
                "supplements": [
                    {"name": "业务评价标准.md", "sha256": raw_sha, "snapshot_path": "supplements/000"}
                ],
                "rubric": {
                    "status": "found",
                    "format": "json",
                    "sha256": raw_sha,
                    "source": {"kind": "supplement", "request_id": "业务评价标准.md"},
                    "value": ir,
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    run_root = data_root / "runs" / "run_test1"
    run_root.mkdir(parents=True)
    rubric = load_rubric(ir, format="json")
    plan = {
        "reference_material_submission_id": sub_id,
        "rubric": ir,
        "rubric_format": "json",
    }
    recovered = _resolve_raw_rubric_markdown(plan, run_root, rubric)
    assert recovered == SAMPLE_MULTI_TURN_RUBRIC_MD


def test_h2a_judge_prompt_mentions_tier_discipline_and_json_quotes() -> None:
    parsed = parse_rubric_deterministic(SAMPLE_MULTI_TURN_RUBRIC_MD, format="auto")
    assert parsed is not None
    ir, _ = parsed
    rubric = load_rubric(ir, format="json")
    prompt = _build_a2_judge_prompt(
        rubric,
        tuple(d.id for d in rubric.dimensions),
        has_benchmark=False,
        has_trace=True,
        programmatic_checks=[],
        redline_findings=[],
    )
    assert "分档" in prompt
    assert "双引号" in prompt or "转义" in prompt


# ---------------------------------------------------------------------------
# H2b: build_redacted_trace_summary alignment with real Process CLI events
# ---------------------------------------------------------------------------


def test_h2b_trace_summary_parses_process_cli_nested_tool_events() -> None:
    events = [
        {
            "type": "event",
            "event_type": "chat.tool_call",
            "sequence": 12,
            "payload": {
                "tool": {
                    "call_id": "tc_001",
                    "name": "skill_tool",
                    "arguments": {"skill_name": "first-impression", "action": "load"},
                    "status": "running",
                }
            },
        },
        {
            "type": "event",
            "event_type": "chat.tool_result",
            "sequence": 13,
            "payload": {
                "success": True,
                "rendered_result": "Skill first-impression loaded.",
                "tool": {
                    "call_id": "tc_001",
                    "name": "skill_tool",
                    "status": "completed",
                },
            },
        },
        {
            "type": "event",
            "event_type": "chat.tool_call",
            "sequence": 20,
            "payload": {
                "tool": {
                    "call_id": "tc_002",
                    "name": "customer_profile_get",
                    "arguments": {"customer_id": "C001", "phone": "13812345678"},
                }
            },
        },
        {
            "type": "event",
            "event_type": "chat.tool_result",
            "sequence": 21,
            "payload": {
                "success": True,
                "rendered_result": "assets=680000 token=super_secret_val",
                "tool": {
                    "call_id": "tc_002",
                    "name": "customer_profile_get",
                    "status": "completed",
                },
            },
        },
        # Legacy flat event must stay backward-compatible
        {
            "event_type": "tool.call",
            "payload": {
                "call_id": "legacy_1",
                "name": "read_file",
                "arguments": {"path": "skills/product-comparison/SKILL.md"},
            },
        },
    ]
    summary = build_redacted_trace_summary(events, secret_values=("super_secret_val",))
    assert "first-impression" in summary["loaded_skills"]
    assert "product-comparison" in summary["loaded_skills"]
    names = [item["name"] for item in summary["tool_calls"]]
    assert names == ["skill_tool", "customer_profile_get", "read_file"]
    c2 = summary["tool_calls"][1]
    assert c2["status"] == "completed"
    assert "[REDACTED_PHONE]" in c2["arguments_preview"]
    assert "[REDACTED_SECRET]" in c2["result_preview"]
    assert "super_secret_val" not in c2["result_preview"]


# ---------------------------------------------------------------------------
# H3a: Optimizer multi-turn/rationale/turns-usage context & ACE de-bloat
# ---------------------------------------------------------------------------


def test_h3a_operator_prompts_carry_full_turns_rationale_and_ace_allows_trimming() -> None:
    parsed = parse_rubric_deterministic(SAMPLE_MULTI_TURN_RUBRIC_MD, format="auto")
    assert parsed is not None
    rubric = load_rubric(parsed[0], format="json")
    task = {
        "prompt": "第1轮提问：200字速览",
        "turns": [
            "第1轮提问：200字速览",
            "第2轮提问：持仓复盘分析",
            "第3轮提问：两只产品对比",
        ],
    }
    parent = {
        "version_id": "b0",
        "operator": "baseline",
        "total": 90,
        "dimensions": [
            {"id": "d01", "name": "事实准确", "state": "scored", "score": 22, "max_score": 25, "rationale": "缺少报告期口径"},
            {"id": "d03", "name": "内容可用", "state": "scored", "score": 20, "max_score": 25, "rationale": "首轮超200字"},
        ],
        "gates": [{"gate_id": "g01", "name": "底线门禁", "status": "passed", "reason": "ok"}],
        "trace_summary": {"loaded_skills": ["first-impression"], "tool_calls": [{"name": "skill_tool"}]},
        "execution_metrics": {"model_calls": 79, "max_turns": 100, "utilization_ratio": 0.79},
        "judge_reply": '{"dimensions":[{"id":"d03","rationale":"首轮超200字"}]}',
        "delivery_preview": "[Turn 1] ...\n[Turn 2] ...\n[Turn 3] ...",
    }
    editable = {"editable_files": [{"path": "skills/demo/SKILL.md", "content": "# Demo\n" + ("rule\n" * 220)}]}

    for op in ("gepa", "opro", "ace"):
        prompt = build_operator_prompt(
            op,
            slot_index=0,
            round_num=1,
            task=task,
            parent=parent,
            rubric=rubric,
            editable_materials=editable,
            history=[parent],
        )
        assert "第2轮提问：持仓复盘分析" in prompt, f"{op} missing turn 2 prompt"
        assert "第3轮提问：两只产品对比" in prompt, f"{op} missing turn 3 prompt"
        assert "缺少报告期口径" in prompt, f"{op} missing judge rationale"
        assert "79" in prompt and "100" in prompt, f"{op} missing execution turn usage"
        assert "first-impression" in prompt, f"{op} missing trace_summary"
        if op == "ace":
            assert "严禁删除或改写既有规则" not in prompt
            assert "ADD-only" not in prompt
            assert "[Turn 3]" in prompt


def test_h3a_balanced_delivery_summary_covers_all_turns_and_html_body() -> None:
    multi_turn_payload = json.dumps(
        {
            "mode": "chat_response",
            "kind": "multi_turn",
            "turns": [
                {"turn_index": i, "prompt": f"P{i}", "output": f"TURN_{i}_START " + ("x" * 2000) + f" TURN_{i}_END"}
                for i in range(1, 6)
            ],
            "final_output": "TURN_5_END",
            "json_valid": False,
        },
        ensure_ascii=False,
    )
    summary_mt = _summarize_delivery_for_optimizer(multi_turn_payload, delivery_mode="chat_response")
    for i in range(1, 6):
        assert f"TURN_{i}_START" in summary_mt
        assert f"TURN_{i}_END" in summary_mt

    html_doc = (
        "<!doctype html><html><head><style>"
        + (".cls { color: red; margin: 0; }\n" * 400)
        + "</style><script>console.log('noise');</script></head><body>"
        + "<h1>核心价值结论</h1><p>开头关键事实段</p>"
        + ("<div>" + ("中段正文数据" * 200) + "</div>")
        + "<h2>行动清单</h2><p>末尾可执行动作与核验清单</p>"
        + "</body></html>"
    )
    summary_html = _summarize_delivery_for_optimizer(html_doc, delivery_mode="file")
    assert ".cls { color: red;" not in summary_html
    assert "核心价值结论" in summary_html
    assert "行动清单" in summary_html
    assert "末尾可执行动作与核验清单" in summary_html


def test_h3a_beam_engine_allows_ace_trimming_without_add_only_rejection(tmp_path: Path) -> None:
    src = tmp_path / "src"
    (src / "skills" / "demo").mkdir(parents=True)
    skill_path = src / "skills" / "demo" / "SKILL.md"
    skill_path.write_text("# Demo\n旧的冗长规则段落：重复检查三次。\n核心底线：禁止编造事实。\n", encoding="utf-8")

    rubric_ir = {
        "schema_version": "workswarm.task-rubric.v2",
        "rubric_id": "test_ace_trim",
        "revision": "rev1",
        "aggregation": {"kind": "sum", "scale_min": 0, "scale_max": 100},
        "dimensions": [
            {"id": "d01", "name": "质量", "min_score": 0, "max_score": 100, "scoring_rules": ["完整准确"]}
        ],
        "gates": [],
        "major_error_rules": ["不得编造事实"],
    }

    class FakeNative:
        def __init__(self) -> None:
            self.cancel = None

        async def run(self, call: NativeCall) -> NativeResult:
            # Optimizer also emits valid native event trace
            if call.role == "optimizer":
                ev_path = Path(call.call_root) / "opt-events.jsonl"
                ev_path.write_text(
                    json.dumps({"type": "event", "event_type": "chat.final", "payload": {"content": "ok"}}) + "\n",
                    encoding="utf-8",
                )
                # ACE consolidates/trims target (target NOT preserved verbatim!)
                patch = {
                    "proposal_summary": "精简冗长重复检查条款，降低执行轮次",
                    "expected_impact": "d01",
                    "edits": [
                        {
                            "op": "replace",
                            "path": "skills/demo/SKILL.md",
                            "target": "旧的冗长规则段落：重复检查三次。",
                            "content": "精简规则：一次核验即可。",
                        }
                    ],
                }
                return NativeResult(
                    status="completed",
                    output=json.dumps(patch, ensure_ascii=False),
                    event_refs=(str(ev_path),),
                    exit_confirmed=True,
                )
            if call.role == "target":
                text = (Path(call.workspace) / "skills" / "demo" / "SKILL.md").read_text(encoding="utf-8")
                is_trimmed = "精简规则" in text
                ev_path = Path(call.call_root) / "events.jsonl"
                ev_path.write_text(
                    json.dumps({"type": "event", "event_type": "chat.tool_call", "payload": {"tool": {"call_id": "t1", "name": "skill_tool", "arguments": {"skill_name": "demo"}}}}) + "\n",
                    encoding="utf-8",
                )
                return NativeResult(
                    status="completed",
                    output="精简优化后交付" if is_trimmed else "基线交付",
                    event_refs=(str(ev_path),),
                    usage={"model_call_count": 10 if is_trimmed else 20, "input_tokens": 1000, "output_tokens": 200},
                    exit_confirmed=True,
                )
            # Judge
            assert call.judge_evidence is not None
            ev_path = Path(call.call_root) / "judge-events.jsonl"
            reads = []
            ev_lines = []
            for idx, (kind, sha) in enumerate(call.judge_evidence.items(), start=1):
                cid = f"jcall_{idx}"
                reads.append({"kind": kind, "sha256": sha, "request_id": "req1", "session_id": "sess1", "call_id": cid})
                ev_lines.append(
                    json.dumps(
                        {
                            "type": "event",
                            "event_type": "host_tool.requested",
                            "request_id": "req1",
                            "session_id": "sess1",
                            "payload": {"call_id": cid, "name": "read_task_evidence", "arguments": {"kind": kind}},
                        }
                    )
                )
            ev_path.write_text("\n".join(ev_lines) + "\n", encoding="utf-8")
            receipt_path = Path(call.call_root) / "judge-read-receipt.json"
            receipt_path.write_text(json.dumps({"complete": True, "reads": reads}), encoding="utf-8")
            report_text = (Path(call.workspace) / ".rsi-judge" / "delivery.json").read_text(encoding="utf-8")
            score = 92 if "精简优化后交付" in report_text else 80
            reply = json.dumps(
                {
                    "schema": "workswarm.a2-judgment.v1",
                    "dimensions": [{"id": "d01", "state": "scored", "score": score, "evidence_basis": "report_self", "rationale": "ok"}],
                    "gates": [],
                    "major_error": {"status": "none", "reasons": []},
                }
            )
            return NativeResult(
                status="completed",
                output=reply,
                event_refs=(str(ev_path),),
                artifact_refs=(str(receipt_path.resolve()),),
                exit_confirmed=True,
            )

    run_root = tmp_path / "runs" / "run_ace_test"
    store = RunStore(run_root)
    plan = {
        "task_id": "t1",
        "experiment_id": "e1",
        "run_id": "run_ace_test",
        "task_input": {"prompt": "请输出测试内容", "output": {"mode": "chat_response"}},
        "rubric": rubric_ir,
        "rubric_format": "json",
        "source_root": str(src),
        "editable_paths": ["skills/demo/SKILL.md"],
        "export_paths": ["skills/demo/SKILL.md"],
        "edit_budget": 3,
        "effective_config": {
            "engine_ref": "flashrsi-process-v1",
            "algorithm_ref": "flashrsi_shared_beam_v1",
            "algorithm_params": {
                "max_rounds": 1,
                "candidates_per_round": 1,
                "beam_width": 1,
                "operators": ["ace"],
                "edit_budget": 3,
                "max_parallel_arms": 1,
            },
            "model_refs": {"target": "m1", "optimizer": "m1", "judge": "m1"},
            "budget": {
                "max_wall_seconds": 600,
                "per_call_timeout_seconds": 120,
                "target_max_turns": 50,
                "optimizer_max_turns": 8,
                "judge_max_turns": 8,
            },
            "sampling": {},
        },
    }
    final = asyncio.run(run_shared_beam_plan(plan, native=FakeNative(), store=store))
    assert final["accepted"] is True, f"unexpected final: reason_codes={final.get('reason_codes')} checks={final.get('checks')} versions={[(v.get('version_id'), v.get('total'), v.get('rejection_reason')) for v in final.get('versions', [])]}"
    assert final["outcome"] == "improvement"
    ace_ver = next(v for v in final["versions"] if v["operator"] == "ace")
    assert ace_ver["total"] == 92
    assert ace_ver["rejection_reason"] is None
    assert ace_ver["trace_summary"]["loaded_skills"] == ["demo"]
    assert ace_ver["execution_metrics"]["model_calls"] == 10


# ---------------------------------------------------------------------------
# H3b (#325): Generic adaptive target_max_turns & max_wall_seconds
# ---------------------------------------------------------------------------


def test_h3b_adaptive_budget_scales_with_source_complexity_and_respects_overrides(tmp_path: Path) -> None:
    data_root = tmp_path / "lab-data"
    sub_id = "material_complex_01"
    sub_dir = data_root / "material-submissions" / sub_id
    sub_dir.mkdir(parents=True)
    # Simulate a deep multi-step research session with 120 tool calls
    records = [
        {"request_id": "req_1", "role": "user", "content": "生成深度分析报告"},
        *[
            {"request_id": "req_1", "event_type": "chat.tool_call", "payload": {"tool": {"call_id": f"c{i}", "name": "bash"}}}
            for i in range(120)
        ],
    ]
    (sub_dir / "selected-records.json").write_text(json.dumps(records), encoding="utf-8")
    (sub_dir / "manifest.json").write_text(
        json.dumps(
            {
                "submission_id": sub_id,
                "request_ids": ["req_1"],
                "records_file": "selected-records.json",
                "reports": [{"name": "report.md", "size": 35000}],
            }
        ),
        encoding="utf-8",
    )
    run_root = data_root / "runs" / "run_complex"
    run_root.mkdir(parents=True)

    # 1. Default UI budget (100 / 4800 / 1200) on a 120-step source session should adaptively lift
    plan_default = {
        "reference_material_submission_id": sub_id,
        "task_input": {"output": {"mode": "file", "relative_path": "report.md"}},
        "effective_config": {
            "budget": {
                "target_max_turns": 100,
                "optimizer_max_turns": 10,
                "judge_max_turns": 8,
                "per_call_timeout_seconds": 1200,
                "max_wall_seconds": 4800,
            }
        },
    }
    adj = resolve_adaptive_budget(plan_default, run_root)
    assert 240 <= adj["target_max_turns"] <= 400
    assert adj["max_wall_seconds"] >= 4800

    # 2. High per_call_timeout_seconds >= 1800 with default 100 lifts to >= 300 and wall >= per_call * 4
    plan_timeout = {
        "task_input": {"output": {"mode": "file", "relative_path": "report.md"}},
        "effective_config": {
            "budget": {
                "target_max_turns": 100,
                "optimizer_max_turns": 10,
                "judge_max_turns": 8,
                "per_call_timeout_seconds": 2400,
                "max_wall_seconds": 4800,
            }
        },
    }
    adj2 = resolve_adaptive_budget(plan_timeout, run_root)
    assert adj2["target_max_turns"] >= 300
    assert adj2["max_wall_seconds"] >= 9600

    # 3. Explicit custom user override (e.g. target_max_turns=350 or 25) is strictly respected
    plan_override = {
        "reference_material_submission_id": sub_id,
        "task_input": {"output": {"mode": "file", "relative_path": "report.md"}},
        "effective_config": {
            "budget": {
                "target_max_turns": 350,
                "optimizer_max_turns": 10,
                "judge_max_turns": 8,
                "per_call_timeout_seconds": 1200,
                "max_wall_seconds": 10800,
            }
        },
    }
    adj3 = resolve_adaptive_budget(plan_override, run_root)
    assert adj3["target_max_turns"] == 350
    assert adj3["max_wall_seconds"] == 10800
