"""Shared-budget 3-slot allocation and 6-operator native prompt builders."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any, Mapping, Sequence

from .contracts import InputError, Rubric

OPERATOR_ORDER: tuple[str, ...] = (
    "gepa",
    "opro",
    "ace",
    "evoprompt",
    "skilladam",
    "skillopt",
)


def allocate_round_slots(
    parent_version_ids: Sequence[str],
    operators: Sequence[str],
    *,
    candidates_per_round: int = 3,
) -> list[dict[str, Any]]:
    """Deterministically map 3 shared-budget slots via (P[i % len(P)], O[i % len(O)]).

    Increasing beam_width NEVER multiplies total candidates beyond candidates_per_round.
    """
    if not parent_version_ids:
        raise InputError("BEAM_EMPTY", "parent_version_ids 不能为空")
    if not operators:
        raise InputError("UNSUPPORTED_PARAMETER", "operators 不能为空")
    slots: list[dict[str, Any]] = []
    pair_counts: dict[tuple[str, str], int] = {}
    for i in range(candidates_per_round):
        parent_id = str(parent_version_ids[i % len(parent_version_ids)])
        operator = str(operators[i % len(operators)])
        rank = pair_counts.get((parent_id, operator), 0)
        pair_counts[(parent_id, operator)] = rank + 1
        slots.append(
            {
                "slot_index": i,
                "parent_version_id": parent_id,
                "operator": operator,
                "same_pair_slot_rank": rank,
            }
        )
    return slots


def select_secondary_parent(
    primary: Mapping[str, Any],
    history: Sequence[Mapping[str, Any]],
) -> Mapping[str, Any] | None:
    """Select an orthogonal secondary parent for EvoPrompt crossover (R2+).

    Picks the valid historical version with distinct snapshot content that scores
    highest on primary's weakest scored dimension. Returns None in R1 (single parent).
    """
    primary_id = primary.get("version_id")
    primary_sha = primary.get("snapshot_sha256")
    candidates = [
        item
        for item in history
        if item.get("valid") is True
        and item.get("version_id") != primary_id
        and (primary_sha is None or item.get("snapshot_sha256") != primary_sha)
    ]
    if not candidates:
        return None

    weakest_dim_id: str | None = None
    weakest_ratio = float("inf")
    for dim in primary.get("dimensions") or ():
        if dim.get("state", "scored") != "scored" or dim.get("score") is None:
            continue
        max_s = float(dim.get("max_score") or 1.0)
        ratio = float(dim["score"]) / max(max_s, 1e-9)
        if ratio < weakest_ratio:
            weakest_ratio = ratio
            weakest_dim_id = str(dim.get("id") or dim.get("name"))

    def _score_on_weakest(item: Mapping[str, Any]) -> tuple[float, float, str]:
        dim_score = -1.0
        if weakest_dim_id is not None:
            for dim in item.get("dimensions") or ():
                if str(dim.get("id") or dim.get("name")) == weakest_dim_id and dim.get("score") is not None:
                    dim_score = float(dim["score"])
                    break
        total = float(item.get("total") or 0.0)
        return (-dim_score, -total, str(item.get("version_id") or ""))

    return min(candidates, key=_score_on_weakest)


def _rubric_summary(rubric: Rubric) -> dict[str, Any]:
    return {
        "schema_version": rubric.schema_version,
        "rubric_id": rubric.rubric_id,
        "aggregation_kind": rubric.aggregation_kind,
        "dimensions": [asdict(d) for d in rubric.dimensions],
        "gates": list(rubric.gates),
        "forbidden_terms": list(rubric.forbidden_terms),
        "major_error_rules": list(rubric.major_error_rules),
    }


def _format_task_description(task: Mapping[str, Any]) -> str:
    turns = task.get("turns")
    if isinstance(turns, (list, tuple)) and len(turns) > 1:
        lines = [f"共 {len(turns)} 轮连续对话任务："]
        for idx, item in enumerate(turns, start=1):
            text = str(item.get("prompt", "")) if isinstance(item, Mapping) else str(item)
            lines.append(f"第 {idx} 轮：{text}")
        return "\n".join(lines)
    return str(task.get("prompt", ""))


def _compact_trace_summary(trace_summary: Any) -> dict[str, Any]:
    if not isinstance(trace_summary, Mapping):
        return {"loaded_skills": [], "tool_call_count": 0, "tool_names": []}
    loaded = [str(s) for s in (trace_summary.get("loaded_skills") or ()) if isinstance(s, str) and s.strip()]
    raw_calls = trace_summary.get("tool_calls") or ()
    counts: dict[str, int] = {}
    failed: list[str] = []
    for item in raw_calls:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        counts[name] = counts.get(name, 0) + 1
        if item.get("status") == "failed":
            failed.append(name)
    return {
        "loaded_skills": loaded,
        "tool_call_count": sum(counts.values()),
        "tool_counts": counts,
        "failed_tools": failed[:10],
    }


def _execution_budget_note(parent: Mapping[str, Any], history: Sequence[Mapping[str, Any]]) -> str:
    metrics = parent.get("execution_metrics") if isinstance(parent.get("execution_metrics"), Mapping) else {}
    used = metrics.get("model_calls")
    limit = metrics.get("max_turns")
    hit_limit = any(
        "TURN_LIMIT_EXCEEDED" in str(h.get("rejection_reason") or "")
        for h in (history or ())
    )
    parts: list[str] = []
    if used is not None and limit is not None:
        ratio = float(used) / max(float(limit), 1.0)
        parts.append(f"父本执行轮次消耗：{used}/{limit}（占用率 {ratio:.0%}）")
        if ratio >= 0.65:
            parts.append("注意：父本轮次占用较高，严禁追加大段全量核查/循环检索条款，优先精简冗余规则或精准改写既有条款。")
    if hit_limit:
        parts.append("历史候选曾触发 TURN_LIMIT_EXCEEDED（撞步数上限），请务必控制新增指令长度与工具调用深度。")
    return ("执行预算提示：" + " ".join(parts) + "\n") if parts else ""


def build_operator_prompt(
    operator: str,
    *,
    slot_index: int,
    round_num: int,
    task: Mapping[str, Any],
    parent: Mapping[str, Any],
    rubric: Rubric,
    editable_materials: Mapping[str, Any],
    history: Sequence[Mapping[str, Any]] = (),
    issue_memory: Sequence[Mapping[str, Any]] = (),
    rejected_patches: Sequence[Mapping[str, Any]] = (),
    secondary_parent: Mapping[str, Any] | None = None,
    edit_budget: int = 3,
    same_pair_slot_rank: int = 0,
) -> str:
    """Build operator-specific native optimizer prompt returning unified JSON edits."""
    effective_budget = edit_budget
    if operator == "skilladam":
        effective_budget = max(1, edit_budget - max(0, round_num - 1))

    header = (
        f"你是 Flash RSI 原生优化器（算子：{operator}，第 {round_num} 轮，槽位 slot_index={slot_index}）。\n"
        f"请提出不超过 {effective_budget} 条精准替换补丁，严格只输出一个 JSON 对象（不要额外解释）：\n"
        '{"proposal_summary":"一句话概括改法假设","expected_impact":"预期提升维度",'
        '"edits":[{"op":"replace","path":"...","target":"...","content":"..."}]}\n'
        "约束：仅允许修改 editable_files 中的文件；每条 target 必须精确匹配对应文件中的唯一原文片段。\n"
    )
    if same_pair_slot_rank > 0:
        header += (
            f"[SLOT_DIVERSITY] 当前 (parent, operator) 已被前置槽位使用 {same_pair_slot_rank} 次，"
            f"请本槽位（slot_index={slot_index}）采用与前槽明显不同的改法假设与切入点。\n"
        )

    parts = [
        header,
        f"任务描述：\n{_format_task_description(task)}\n",
        _execution_budget_note(parent, history),
        "可编辑文件原文：\n" + json.dumps(editable_materials, ensure_ascii=False) + "\n",
        "评价量表：\n" + json.dumps(_rubric_summary(rubric), ensure_ascii=False) + "\n",
    ]

    if operator == "gepa":
        parts.append(
            "【GEPA 局部轨迹定向修补模式】聚焦父本扣分维度、门禁/硬检查失败项与原生轨迹，做高精度定点修补：\n"
            + json.dumps(
                {
                    "parent_version_id": parent.get("version_id"),
                    "total": parent.get("total"),
                    "dimensions": parent.get("dimensions"),
                    "gates": parent.get("gates"),
                    "programmatic_checks": parent.get("programmatic_checks"),
                    "execution_metrics": parent.get("execution_metrics"),
                    "trace_summary": _compact_trace_summary(parent.get("trace_summary")),
                },
                ensure_ascii=False,
            )
            + "\n父本裁判回复摘要：\n"
            + str(parent.get("judge_reply") or "")[:6000]
            + "\n父本交付产物摘要：\n"
            + str(parent.get("delivery_preview") or "")[:6000]
            + "\n"
        )
    elif operator == "opro":
        ranked_history = sorted(
            [h for h in history if h.get("total") is not None],
            key=lambda h: (float(h.get("total") or 0.0), str(h.get("version_id") or "")),
        )
        failed_history = [h for h in history if h.get("total") is None and h.get("rejection_reason")]
        score_table = [
            {
                "version_id": h.get("version_id"),
                "operator": h.get("operator"),
                "total": h.get("total"),
                "dimensions": [
                    {
                        "id": d.get("id"),
                        "name": d.get("name"),
                        "score": d.get("score"),
                        "max_score": d.get("max_score"),
                        "rationale": d.get("rationale"),
                    }
                    for d in (h.get("dimensions") or ())
                    if d.get("state", "scored") == "scored"
                ],
                "gates": h.get("gates"),
                "execution_metrics": h.get("execution_metrics"),
                "trace_summary": _compact_trace_summary(h.get("trace_summary")),
                "patch_summary": (h.get("patch") or {}).get("proposal_summary"),
                "rejection_reason": h.get("rejection_reason"),
            }
            for h in (ranked_history + failed_history)
        ]
        lead = ranked_history[-1] if ranked_history else parent
        parts.append(
            "【OPRO 全局升序得分历史归纳模式】结合逐维裁判扣分理由、轨迹与轮次消耗，从低分到高分归纳有效策略与失败教训，提出高性价比改进（避免无节制堆砌规则导致步数溢出）：\n"
            + json.dumps(score_table, ensure_ascii=False)
            + "\n当前领先版本裁判回复摘要：\n"
            + str(lead.get("judge_reply") or "")[:4000]
            + "\n当前领先交付片段：\n"
            + str(lead.get("delivery_preview") or "")[:5000]
            + "\n"
        )
    elif operator == "ace":
        editable_files = editable_materials.get("editable_files") if isinstance(editable_materials, Mapping) else ()
        total_lines = sum(len(str(f.get("content") or "").splitlines()) for f in (editable_files or ()) if isinstance(f, Mapping))
        debloat_hint = (
            f"当前可编辑文件已达 {total_lines} 行，属于高成熟度指令集：优先做定向修订、合并重复条款与精简冗余说明，避免规则堆积拉高执行轮次。"
            if total_lines >= 180
            else "优先针对裁判指出的具体扣分点做精炼修补或规则重组，避免无效文字堆积。"
        )
        parts.append(
            "【ACE 精准策展与去冗余模式】在严守业务合规底线与核心能力的前提下，允许定向修订、合并重复条款或精简冗长规则，以消除失分点并控制执行步数。\n"
            + debloat_hint
            + "\n父本失分、轨迹与预算摘要：\n"
            + json.dumps(
                {
                    "parent_version_id": parent.get("version_id"),
                    "total": parent.get("total"),
                    "dimensions": parent.get("dimensions"),
                    "gates": parent.get("gates"),
                    "programmatic_checks": parent.get("programmatic_checks"),
                    "execution_metrics": parent.get("execution_metrics"),
                    "trace_summary": _compact_trace_summary(parent.get("trace_summary")),
                },
                ensure_ascii=False,
            )
            + "\n父本裁判回复摘要：\n"
            + str(parent.get("judge_reply") or "")[:5000]
            + "\n父本交付产物摘要：\n"
            + str(parent.get("delivery_preview") or "")[:5000]
            + "\n"
        )
    elif operator == "evoprompt":
        primary_payload = {
            "version_id": parent.get("version_id"),
            "total": parent.get("total"),
            "dimensions": parent.get("dimensions"),
            "gates": parent.get("gates"),
            "programmatic_checks": parent.get("programmatic_checks"),
            "execution_metrics": parent.get("execution_metrics"),
            "trace_summary": _compact_trace_summary(parent.get("trace_summary")),
        }
        if secondary_parent is not None:
            sec_patch = secondary_parent.get("patch") if isinstance(secondary_parent.get("patch"), Mapping) else {}
            sec_files = sec_patch.get("files") if isinstance(sec_patch.get("files"), (list, tuple)) else ()
            sec_diffs = [
                {
                    "path": str(item.get("path") or ""),
                    "unified_diff": str(item.get("unified_diff") or "")[:3000],
                }
                for item in sec_files
                if isinstance(item, Mapping) and item.get("path")
            ]
            parts.append(
                "【EvoPrompt 双亲交叉模式】结合主父本与辅助亲本的互补优势与实际改动 diff 生成融合补丁：\n"
                + json.dumps(
                    {
                        "primary_parent": primary_payload,
                        "secondary_parent": {
                            "version_id": secondary_parent.get("version_id"),
                            "total": secondary_parent.get("total"),
                            "dimensions": secondary_parent.get("dimensions"),
                            "patch_summary": sec_patch.get("proposal_summary"),
                            "patch_diffs": sec_diffs,
                        },
                    },
                    ensure_ascii=False,
                )
                + "\n主父本裁判回复摘要：\n"
                + str(parent.get("judge_reply") or "")[:4000]
                + "\n主父本交付产物摘要：\n"
                + str(parent.get("delivery_preview") or "")[:4000]
                + "\n"
            )
        else:
            parts.append(
                "【EvoPrompt R1 单父本保约束结构重组模式】当前尚无辅助亲本，请在保留全部业务约束前提下对父本指令结构重组优化：\n"
                + json.dumps(
                    {
                        "primary_parent": primary_payload,
                    },
                    ensure_ascii=False,
                )
                + "\n主父本裁判回复摘要：\n"
                + str(parent.get("judge_reply") or "")[:4000]
                + "\n主父本交付产物摘要：\n"
                + str(parent.get("delivery_preview") or "")[:4000]
                + "\n"
            )
    elif operator == "skilladam":
        parts.append(
            f"【SkillAdam 跨轮问题记忆模式】当前自适应收敛编辑预算 edit_budget={effective_budget}，"
            "请结合问题记忆与父本裁判/轨迹诊断，规避历史无效尝试，针对顽固问题做稳健收敛修补：\n"
            + json.dumps(
                {
                    "parent_version_id": parent.get("version_id"),
                    "total": parent.get("total"),
                    "dimensions": parent.get("dimensions"),
                    "gates": parent.get("gates"),
                    "programmatic_checks": parent.get("programmatic_checks"),
                    "execution_metrics": parent.get("execution_metrics"),
                    "trace_summary": _compact_trace_summary(parent.get("trace_summary")),
                    "issue_memory": list(issue_memory),
                },
                ensure_ascii=False,
            )
            + "\n父本裁判回复摘要：\n"
            + str(parent.get("judge_reply") or "")[:4000]
            + "\n父本交付产物摘要：\n"
            + str(parent.get("delivery_preview") or "")[:4000]
            + "\n"
        )
    elif operator == "skillopt":
        editable_files = editable_materials.get("editable_files") if isinstance(editable_materials, Mapping) else ()
        editable_paths_list = [
            str(item.get("path"))
            for item in (editable_files or ())
            if isinstance(item, Mapping) and item.get("path")
        ]
        parts.append(
            "【SkillOpt 多 Skill 树协同与负样本回避模式】协同检查多文件 Skill 树与已加载技能轨迹，对照成功/失分维度并避免重复历史被拒补丁：\n"
            + json.dumps(
                {
                    "parent_version_id": parent.get("version_id"),
                    "total": parent.get("total"),
                    "editable_paths": editable_paths_list,
                    "dimensions": parent.get("dimensions"),
                    "gates": parent.get("gates"),
                    "programmatic_checks": parent.get("programmatic_checks"),
                    "execution_metrics": parent.get("execution_metrics"),
                    "trace_summary": _compact_trace_summary(parent.get("trace_summary")),
                    "rejected_patches": list(rejected_patches),
                },
                ensure_ascii=False,
            )
            + "\n父本裁判回复摘要：\n"
            + str(parent.get("judge_reply") or "")[:4000]
            + "\n父本交付产物摘要：\n"
            + str(parent.get("delivery_preview") or "")[:4000]
            + "\n"
        )
    else:
        raise InputError("UNSUPPORTED_PARAMETER", f"未知算子: {operator!r}")

    return "".join(parts)


def extract_proposal(text: str) -> tuple[str | None, dict[str, str]]:
    """Extract a single unambiguous JSON proposal containing edits and optional metadata."""
    if not isinstance(text, str) or not text.strip():
        return None, {"proposal_summary": "", "expected_impact": ""}
    decoder = json.JSONDecoder()
    matches: list[tuple[str, dict[str, Any]]] = []
    pos = 0
    length = len(text)
    while pos < length:
        start = text.find("{", pos)
        if start == -1:
            break
        try:
            payload, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            pos = start + 1
            continue
        edits_val = payload.get("edits") if isinstance(payload, dict) else None
        if isinstance(edits_val, list) or (isinstance(edits_val, dict) and bool(edits_val)):
            matches.append((text[start:end], payload))
        pos = end
    if len(matches) != 1:
        return None, {"proposal_summary": "", "expected_impact": ""}
    candidate, payload = matches[0]
    summary = payload.get("proposal_summary")
    impact = payload.get("expected_impact")
    meta = {
        "proposal_summary": summary.strip() if isinstance(summary, str) else "",
        "expected_impact": impact.strip() if isinstance(impact, str) else "",
    }
    return candidate, meta
