"""Shared-budget multi-round beam search engine (flashrsi_shared_beam_v1)."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import html as html_lib
import json
import math
import re
import shutil
import time
from dataclasses import asdict, replace
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Mapping

from .config import DEFAULT_OPERATORS, SHARED_BEAM_ALGORITHM_REF
from .contracts import (
    CHECK_NAMES,
    InputError,
    NativeCall,
    NativeResult,
    ScoreResult,
    SelectionDecision,
    SourceManifest,
    new_call_id,
)
from .evidence import collect_evidence, read_native_events
from .identity import canonical_digest
from .judge_inputs import freeze_judge_inputs, verify_judge_receipt
from .live_telemetry import _infer_round_and_slot, _iso_utc, collect_call_live_activity
from .operators import (
    allocate_round_slots,
    build_operator_prompt,
    extract_proposal,
    select_secondary_parent,
)
from .rubric import (
    build_redacted_trace_summary,
    load_rubric,
    parse_a2_judgment,
    parse_judgment,
    requires_independent_benchmark,
    resolve_applicable_dimensions,
    run_programmatic_checks,
    scan_forbidden_terms,
)
from .selection import select_beam_round, select_global_winner
from .snapshots import _manifest, apply_candidate, compute_patch_diffs, freeze_source
from .store import RunStore


class _ArmError(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.message = message or code
        super().__init__(f"{code}: {self.message}")


def _safe_relative(relative: str) -> None:
    pure = PurePosixPath(relative)
    win_pure = PureWindowsPath(relative)
    if (
        pure.is_absolute()
        or win_pure.is_absolute()
        or bool(win_pure.drive)
        or ".." in pure.parts
        or "\\" in relative
    ):
        raise ValueError(f"unsafe relative path: {relative!r}")


def _report_path(workspace: Path, relative: str) -> Path | None:
    _safe_relative(relative)
    try:
        root = workspace.resolve(strict=True)
        current = workspace
        for part in PurePosixPath(relative).parts:
            current = current / part
            if current.is_symlink():
                return None
        resolved = (workspace / relative).resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            return None
        return resolved
    except (OSError, RuntimeError):
        return None


def _plan_rubric_source(plan: Mapping[str, Any]) -> tuple[Any, str]:
    if plan.get("rubric") is not None:
        source = plan["rubric"]
        return source, "structured_object" if isinstance(source, dict) else "provided_text"
    path = plan.get("rubric_path")
    if not isinstance(path, str) or not path:
        raise InputError("RUBRIC_INVALID", "plan 缺少 rubric 或 rubric_path")
    return Path(path).read_bytes().decode("utf-8"), "file_bytes"


def _resolve_raw_rubric_markdown(
    plan: Mapping[str, Any],
    run_root: Path,
    rubric: Any,
) -> str | None:
    """Resolve the verbatim original rubric Markdown text, with disk fallback for non-restarted host tools."""
    for candidate in (
        plan.get("rubric_raw_markdown"),
        plan.get("rubric_text"),
        plan.get("rubric_markdown"),
        (plan.get("rubric") or {}).get("raw_markdown") if isinstance(plan.get("rubric"), Mapping) else None,
        (plan.get("rubric_ir") or {}).get("raw_markdown") if isinstance(plan.get("rubric_ir"), Mapping) else None,
        getattr(rubric, "source_document", None),
    ):
        if isinstance(candidate, str) and candidate.strip():
            return candidate

    sub_id = plan.get("reference_material_submission_id") or plan.get("material_submission_id")
    if not isinstance(sub_id, str) or not re.fullmatch(r"material_[A-Za-z0-9_-]+", sub_id):
        return None
    data_root = run_root.parent.parent
    sub_dir = (data_root / "material-submissions" / sub_id).resolve()
    if not sub_dir.is_dir():
        return None
    manifest_path = sub_dir / "manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, Mapping):
        return None

    expected_shas: set[str] = set()
    for maybe_sha in (
        getattr(rubric, "raw_source_sha256", None),
        (plan.get("rubric") or {}).get("raw_source_sha256") if isinstance(plan.get("rubric"), Mapping) else None,
        (plan.get("rubric") or {}).get("revision") if isinstance(plan.get("rubric"), Mapping) else None,
        (manifest.get("rubric") or {}).get("sha256") if isinstance(manifest.get("rubric"), Mapping) else None,
    ):
        if isinstance(maybe_sha, str) and len(maybe_sha) == 64:
            expected_shas.add(maybe_sha)
    rubric_src_name = (
        ((manifest.get("rubric") or {}).get("source") or {}).get("request_id")
        if isinstance(manifest.get("rubric"), Mapping)
        else None
    )

    supplements = manifest.get("supplements")
    if isinstance(supplements, list):
        ordered = sorted(
            [s for s in supplements if isinstance(s, Mapping)],
            key=lambda s: (
                0 if s.get("sha256") in expected_shas else (1 if rubric_src_name and s.get("name") == rubric_src_name else 2)
            ),
        )
        for item in ordered:
            snap_rel = item.get("snapshot_path")
            item_sha = item.get("sha256")
            if not isinstance(snap_rel, str) or not snap_rel or ".." in Path(snap_rel).parts:
                continue
            if expected_shas and item_sha not in expected_shas and item.get("name") != rubric_src_name:
                continue
            snap_path = (sub_dir / snap_rel).resolve()
            if not snap_path.is_relative_to(sub_dir) or not snap_path.is_file():
                continue
            try:
                raw_bytes = snap_path.read_bytes()
                if isinstance(item_sha, str) and len(item_sha) == 64:
                    if hashlib.sha256(raw_bytes).hexdigest() != item_sha:
                        continue
                text = raw_bytes.decode("utf-8")
                if text.strip():
                    return text
            except (OSError, UnicodeError):
                continue
    return None


def _summarize_delivery_for_optimizer(
    delivery_text: str,
    *,
    delivery_mode: str = "file",
    max_chars: int = 6000,
) -> str:
    """Build a balanced, structure-preserving summary across all turns or stripped HTML/Markdown body."""
    if not isinstance(delivery_text, str) or not delivery_text.strip():
        return ""

    if delivery_mode == "chat_response":
        try:
            payload = json.loads(delivery_text)
        except ValueError:
            payload = None
        if isinstance(payload, Mapping) and isinstance(payload.get("turns"), list) and payload["turns"]:
            turns = [t for t in payload["turns"] if isinstance(t, Mapping)]
            if turns:
                per_turn = max(360, (max_chars - 240) // len(turns))
                chunks = [f"[Multi-turn chat_response: {len(turns)} turns, final_json_valid={payload.get('json_valid')}]"]
                for idx, t in enumerate(turns, start=1):
                    out = str(t.get("output") or "")
                    t_idx = t.get("turn_index", idx)
                    if len(out) <= per_turn:
                        snippet = out
                    else:
                        head_n = int(per_turn * 0.62)
                        tail_n = max(80, per_turn - head_n - 20)
                        snippet = out[:head_n] + "\n...[中间省略]...\n" + out[-tail_n:]
                    chunks.append(f"[Turn {t_idx} | {len(out)} chars]\n{snippet}")
                return "\n\n".join(chunks)[:max_chars]

    stripped = delivery_text.lstrip()
    looks_html = (
        stripped.lower().startswith(("<!doctype html", "<html"))
        or ("<head" in stripped[:2000].lower() and "<body" in stripped.lower())
        or "<style" in stripped[:4000].lower()
    )
    if looks_html:
        cleaned = re.sub(r"(?is)<(style|script|svg|noscript)\b[^>]*>.*?</\1>", " ", delivery_text)
        headings = [
            re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
            for m in re.finditer(r"(?is)<h([1-4])\b[^>]*>(.*?)</h\1>", cleaned)
        ]
        headings = [h for h in headings if h][:30]
        body_match = re.search(r"(?is)<body\b[^>]*>(.*)</body>", cleaned)
        body_raw = body_match.group(1) if body_match else cleaned
        body_text = re.sub(r"(?is)<(br|p|div|li|tr|h[1-6]|section|article|header|footer)\b[^>]*>", "\n", body_raw)
        body_text = html_lib.unescape(re.sub(r"<[^>]+>", " ", body_text))
        body_lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in body_text.splitlines()]
        plain = "\n".join(ln for ln in body_lines if ln)
        prefix = ("[HTML 章节提纲] " + " | ".join(headings) + "\n\n") if headings else ""
        rem = max(600, max_chars - len(prefix))
        if len(plain) <= rem:
            return (prefix + plain)[:max_chars]
        part = rem // 3
        mid_start = max(part, (len(plain) - part) // 2)
        sampled = (
            plain[:part]
            + "\n...[中段采样]...\n"
            + plain[mid_start : mid_start + part]
            + "\n...[尾段采样]...\n"
            + plain[-part:]
        )
        return (prefix + sampled)[:max_chars]

    # Markdown / plain text
    md_headings = [ln.strip() for ln in delivery_text.splitlines() if re.match(r"^#{1,4}\s+\S", ln.strip())][:30]
    prefix = ("[文档提纲] " + " | ".join(md_headings) + "\n\n") if md_headings else ""
    rem = max(600, max_chars - len(prefix))
    if len(delivery_text) <= rem:
        return (prefix + delivery_text)[:max_chars]
    part = rem // 3
    mid_start = max(part, (len(delivery_text) - part) // 2)
    sampled = (
        delivery_text[:part]
        + "\n...[中段采样]...\n"
        + delivery_text[mid_start : mid_start + part]
        + "\n...[尾段采样]...\n"
        + delivery_text[-part:]
    )
    return (prefix + sampled)[:max_chars]


def _inspect_source_complexity(plan: Mapping[str, Any], run_root: Path) -> dict[str, int]:
    """Read observed source-session step complexity from plan or frozen material submission."""
    sc = plan.get("source_complexity")
    if isinstance(sc, Mapping) and (sc.get("observed_tool_calls") or sc.get("observed_assistant_steps")):
        return {
            "observed_tool_calls": int(sc.get("observed_tool_calls") or 0),
            "observed_assistant_steps": int(sc.get("observed_assistant_steps") or 0),
            "max_report_bytes": int(sc.get("max_report_bytes") or 0),
        }

    sub_id = plan.get("reference_material_submission_id") or plan.get("material_submission_id")
    if not isinstance(sub_id, str) or not re.fullmatch(r"material_[A-Za-z0-9_-]+", sub_id):
        return {"observed_tool_calls": 0, "observed_assistant_steps": 0, "max_report_bytes": 0}
    sub_dir = (run_root.parent.parent / "material-submissions" / sub_id).resolve()
    manifest_path = sub_dir / "manifest.json"
    if not manifest_path.is_file():
        return {"observed_tool_calls": 0, "observed_assistant_steps": 0, "max_report_bytes": 0}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"observed_tool_calls": 0, "observed_assistant_steps": 0, "max_report_bytes": 0}

    max_report_bytes = 0
    for rep in (manifest.get("reports") or ()):
        if isinstance(rep, Mapping):
            sz = rep.get("size")
            if isinstance(sz, int) and sz > max_report_bytes:
                max_report_bytes = sz
            elif isinstance(rep.get("snapshot_path"), str):
                rp = (sub_dir / rep["snapshot_path"]).resolve()
                if rp.is_relative_to(sub_dir) and rp.is_file():
                    max_report_bytes = max(max_report_bytes, rp.stat().st_size)

    req_ids = set(manifest.get("request_ids") or ())
    rec_name = manifest.get("records_file") or "selected-records.json"
    rec_path = (sub_dir / rec_name).resolve()
    tool_calls = 0
    assistant_steps = 0
    if rec_path.is_relative_to(sub_dir) and rec_path.is_file():
        try:
            records = json.loads(rec_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            records = []
        if isinstance(records, list):
            for row in records:
                if not isinstance(row, Mapping):
                    continue
                if req_ids and row.get("request_id") not in req_ids:
                    continue
                ev_type = str(row.get("event_type") or row.get("type") or "")
                if ev_type in ("chat.tool_call", "tool.call", "tool_call"):
                    tool_calls += 1
                elif row.get("role") == "assistant":
                    assistant_steps += 1
                    tcs = row.get("tool_calls")
                    if isinstance(tcs, list):
                        tool_calls += len(tcs)
    return {
        "observed_tool_calls": tool_calls,
        "observed_assistant_steps": assistant_steps,
        "max_report_bytes": max_report_bytes,
    }


def resolve_adaptive_budget(plan: Mapping[str, Any], run_root: Path) -> dict[str, int]:
    """Resolve effective target_max_turns & max_wall_seconds adaptively without hardcoding case names.

    - Respects explicit non-default user overrides (target_max_turns != 100, or higher max_wall_seconds).
    - When target_max_turns is omitted or at the default 100, scales up based on observed source-session
      tool/assistant steps, report size, and per_call_timeout_seconds (clamped safely within [100, 400]).
    """
    eff = plan.get("effective_config") if isinstance(plan.get("effective_config"), Mapping) else {}
    raw_budget = eff.get("budget") if isinstance(eff.get("budget"), Mapping) else {}
    out: dict[str, int] = {}
    for key, val in raw_budget.items():
        if isinstance(val, int) and not isinstance(val, bool) and val > 0:
            out[key] = val

    raw_turns = out.get("target_max_turns")
    per_call = out.get("per_call_timeout_seconds", 1200)
    raw_wall = out.get("max_wall_seconds")

    complexity = _inspect_source_complexity(plan, run_root)
    observed = max(complexity["observed_tool_calls"], complexity["observed_assistant_steps"])
    output_cfg = ((plan.get("task_input") or {}).get("output") or {}) if isinstance(plan.get("task_input"), Mapping) else {}
    is_file = output_cfg.get("mode") == "file" or bool(output_cfg.get("relative_path"))

    recommended_turns = 100
    if observed > 0:
        recommended_turns = min(400, max(100, math.ceil(observed * 1.8) + 40))
    if is_file and (observed >= 40 or complexity["max_report_bytes"] >= 20 * 1024):
        recommended_turns = max(recommended_turns, 160)
    if per_call >= 1800:
        recommended_turns = max(recommended_turns, 300)

    if raw_turns is None or raw_turns == 100:
        out["target_max_turns"] = max(100, recommended_turns)
    else:
        out["target_max_turns"] = max(1, min(1000, raw_turns))

    eff_turns = out["target_max_turns"]
    if raw_wall is not None:
        min_wall = per_call * 4 if (per_call >= 1800 or eff_turns > 160) else per_call
        if raw_wall <= 4800 and min_wall > raw_wall:
            out["max_wall_seconds"] = min(14400, max(raw_wall, min_wall))
        else:
            out["max_wall_seconds"] = raw_wall
    return out


def _editable_materials(snapshot: Path, editable: tuple[str, ...]) -> dict[str, Any]:
    files = []
    for relative in editable:
        _safe_relative(relative)
        path = snapshot / relative
        if path.is_symlink() or not path.resolve().is_relative_to(snapshot.resolve()) or not path.is_file():
            raise InputError("PATCH_INVALID", f"可编辑文件不存在或超出冻结源材料: {relative}")
        files.append({"path": relative, "content": path.read_bytes().decode("utf-8")})
    return {"editable_files": files}


def _rubric_ir_dict(rubric: Any) -> dict[str, Any]:
    return {
        "schema_version": rubric.schema_version,
        "rubric_id": rubric.rubric_id,
        "revision": rubric.revision,
        "parse_mode": rubric.parse_mode,
        "parser_model_ref": rubric.parser_model_ref,
        "raw_source_sha256": rubric.raw_source_sha256,
        "rubric_ir_sha256": rubric.normalized_sha256,
        "aggregation": {
            "kind": rubric.aggregation_kind,
            "scale_min": rubric.scale_min,
            "scale_max": rubric.scale_max if rubric.scale_max is not None else rubric.max_total,
        },
        "dimensions": [asdict(d) for d in rubric.dimensions],
        "excluded_dimensions": list(rubric.excluded_dimensions),
        "gates": list(rubric.gates),
        "forbidden_terms": list(rubric.forbidden_terms),
        "programmatic_checks": list(rubric.programmatic_checks),
        "skill_mappings": dict(rubric.skill_mappings),
        "major_error_rules": list(rubric.major_error_rules),
    }


def _build_a2_judge_prompt(
    rubric: Any,
    applicable_ids: tuple[str, ...],
    *,
    has_benchmark: bool,
    has_trace: bool,
    programmatic_checks: list[dict[str, Any]],
    redline_findings: list[dict[str, Any]],
) -> str:
    kinds = ["rubric", "report"]
    if has_benchmark:
        kinds.append("benchmark")
    if has_trace:
        kinds.append("trace")
    active_set = set(applicable_ids)
    active_dims = [
        {
            "id": d.id,
            "name": d.name,
            "min_score": d.min_score,
            "max_score": d.max_score,
            "weight": d.weight,
            "requires_trace": d.requires_trace,
        }
        for d in rubric.dimensions
        if d.id in active_set
    ]
    gates = [{"gate_id": g["gate_id"], "name": g["name"]} for g in rubric.gates]
    return (
        f"请先依次调用 read_task_evidence 读取 {', '.join(kinds)}，再依据所读取的评价标准与交付内容严格评分。\n"
        "请只输出一个合法 JSON 对象（不要使用多余解释），schema 固定为 \"workswarm.a2-judgment.v1\"：\n"
        '{"schema":"workswarm.a2-judgment.v1",'
        '"dimensions":[{"id":"...","state":"scored","score":0,"evidence_basis":"report_self|public_knowledge|benchmark|trace","rationale":"..."}],'
        '"gates":[{"gate_id":"...","name":"...","status":"passed|failed|pending","reason":"..."}],'
        '"major_error":{"status":"none|present","reasons":[]}}\n'
        "要求：必须对以下全部适用维度给出明确数值分（严禁擅自返回不适用/N/A；确实无法评分时才标 pending）；"
        "严格遵循 .rsi-judge/rubric.md 原文中的全部条款、逐题/逐项核对细则及结论底线规则；"
        "若原文明确规定了离散分档（例如 25/20/10/0），必须严格按原分档取分，避免高分段无依据的 1 分级主观微调；"
        "所有评分统一采用 100 分制（满分 100 分）：每个适用维度严格在适用维度清单给定的 [min_score, max_score] 区间内打分；"
        "若原文采用 1–5 分制或其他非百分制，必须按百分制等比换算（如 5分=100分、4分=80分、3分=60分、2分=40分、1分=20分）后输出数值分；"
        "若目标在权限受限/401-403/数据缺失时按规则拒答并披露缺口，视为合规正向行为不得扣分；"
        "依赖外部独立核验的门禁若当前证据不足可标 pending，不得编造事实；"
        "所有 JSON 字符串值内部禁止出现未转义的英文双引号 \"，中文引用请一律使用「」或“”。\n"
        "适用维度清单：" + json.dumps(active_dims, ensure_ascii=False, separators=(",", ":")) + "\n"
        "质量门禁清单：" + json.dumps(gates, ensure_ascii=False, separators=(",", ":")) + "\n"
        "程序硬检查结果：" + json.dumps(programmatic_checks, ensure_ascii=False, separators=(",", ":")) + "\n"
        "红线词扫描结果：" + json.dumps(redline_findings, ensure_ascii=False, separators=(",", ":")) + "\n"
    )


def _capture_delivery(
    *,
    store: RunStore,
    call_record: dict[str, Any],
    result: NativeResult,
    workspace: Path,
    delivery_mode: str,
    report_relative: str | None,
    turns_prompts: tuple[str, ...],
) -> tuple[str, str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Capture target deliverable for file or chat_response mode.

    Returns (delivery_text, sha256, deliverables_meta, turn_outputs_list).
    """
    call_id = call_record["call_id"]
    if delivery_mode == "file":
        if not report_relative:
            raise _ArmError("OUTPUT_INVALID", "file 模式缺少 relative_path")
        path = _report_path(workspace, report_relative)
        if path is None:
            raise _ArmError("REPORT_MISSING", f"未生成预期报告文件: {report_relative}")
        raw_bytes = path.read_bytes()
        if not raw_bytes:
            raise _ArmError("REPORT_EMPTY", "生成的报告文件为空")
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _ArmError("REPORT_INVALID_ENCODING", "报告文件不是有效 UTF-8") from exc
        if not text.strip():
            raise _ArmError("REPORT_EMPTY", "生成的报告内容为空白")
        digest = hashlib.sha256(raw_bytes).hexdigest()
        artifact_id = f"{call_id}-report"
        (store.root / "artifacts" / artifact_id).write_bytes(raw_bytes)
        call_record["report_sha256"] = digest
        call_record["artifact_refs"] = [artifact_id]
        result_json = Path(call_record["workspace"]).parent / "result.json"
        if result_json.parent.is_dir():
            result_json.write_text(json.dumps(call_record, ensure_ascii=False, indent=2), encoding="utf-8")
        ext = Path(report_relative).suffix.lower()
        media = "text/html" if ext in (".html", ".htm") else ("text/markdown" if ext == ".md" else "text/plain")
        deliverables = [
            {
                "mode": "file",
                "artifact_id": artifact_id,
                "relative_path": report_relative,
                "media_type": media,
                "sha256": digest,
                "turn_outputs": [],
            }
        ]
        return text, digest, deliverables, []

    # chat_response mode (single or multi-turn)
    turn_list: list[dict[str, Any]] = []
    if result.turn_outputs:
        for idx, item in enumerate(result.turn_outputs, start=1):
            turn_list.append(
                {
                    "turn_index": int(item.get("turn_index", idx)),
                    "request_id": item.get("request_id"),
                    "prompt": str(item.get("prompt") or (turns_prompts[idx - 1] if idx - 1 < len(turns_prompts) else "")),
                    "output": str(item.get("output") or ""),
                }
            )
    else:
        reply = str(result.output or "")
        turn_list.append(
            {
                "turn_index": 1,
                "request_id": None,
                "prompt": turns_prompts[0] if turns_prompts else "",
                "output": reply,
            }
        )
    if not any(t["output"].strip() for t in turn_list):
        raise _ArmError("CHAT_RESPONSE_EMPTY", "目标未返回有效对话回复")

    final_output = turn_list[-1]["output"]
    json_valid = False
    try:
        json.loads(final_output.strip())
        json_valid = True
    except (ValueError, TypeError):
        json_valid = False

    payload_obj = {
        "mode": "chat_response",
        "kind": "multi_turn" if len(turn_list) > 1 else "single_turn",
        "turns": turn_list,
        "final_output": final_output,
        "json_valid": json_valid,
    }
    text = json.dumps(payload_obj, ensure_ascii=False, indent=2)
    raw_bytes = text.encode("utf-8")
    digest = hashlib.sha256(raw_bytes).hexdigest()
    artifact_id = f"{call_id}-delivery.json"
    (store.root / "artifacts" / artifact_id).write_bytes(raw_bytes)
    call_record["report_sha256"] = digest
    call_record["artifact_refs"] = [artifact_id]
    result_json = Path(call_record["workspace"]).parent / "result.json"
    if result_json.parent.is_dir():
        result_json.write_text(json.dumps(call_record, ensure_ascii=False, indent=2), encoding="utf-8")
    deliverables = [
        {
            "mode": "chat_response",
            "artifact_id": artifact_id,
            "media_type": "application/json",
            "sha256": digest,
            "turn_outputs": turn_list,
        }
    ]
    return text, digest, deliverables, turn_list


def _build_version_record(
    *,
    version_id: str,
    label: str,
    call: dict[str, Any] | None,
    score: ScoreResult | None,
    parent_version_id: str | None,
    secondary_parent_version_id: str | None,
    parent_snapshot_sha256: str | None,
    snapshot_manifest: SourceManifest | None,
    round_num: int,
    slot_index: int | None,
    operator: str,
    round_status: str,
    rejection_reason: str | None,
    edge_kind: str,
    deliverables: list[dict[str, Any]],
    patch_info: dict[str, Any] | None,
    trace_summary: dict[str, Any],
    judge_reply: str,
    delivery_preview: str,
    candidate_workspace: str | None,
) -> dict[str, Any]:
    dims = [asdict(d) for d in score.dimensions] if score is not None else []
    gates = list(score.gates) if score is not None else []
    prog = list(score.programmatic_checks) if score is not None else []
    proposal_summary = (patch_info or {}).get("proposal_summary")
    patch_files = (patch_info or {}).get("files") or []
    actual_change_summary = (
        "; ".join(f["path"] for f in patch_files if isinstance(f, dict) and f.get("path"))
        if patch_files
        else None
    )
    proposed_rationale = (
        {"value": proposal_summary, "state": "unverified_hypothesis"}
        if isinstance(proposal_summary, str) and proposal_summary.strip()
        else None
    )
    output_observation = (
        f"mode={deliverables[0].get('mode')}, total={score.total if score else None}"
        if deliverables
        else None
    )
    gate_summary = (
        {
            "gate_status": score.gate_status,
            "passed_count": sum(1 for g in gates if g.get("status") == "passed"),
            "pending_count": sum(1 for g in gates if g.get("status") == "pending"),
            "failed_count": sum(1 for g in gates if g.get("status") == "failed"),
        }
        if score is not None
        else None
    )
    weak_scored = [
        f"{d['name']}={d['score']}/{d['max_score']}"
        for d in dims
        if d.get("state") == "scored" and d.get("score") is not None and float(d["score"]) < float(d["max_score"])
    ]
    problem_evidence = "; ".join(weak_scored) if weak_scored else None
    decision_chain = {
        "problem_evidence": problem_evidence,
        "actual_change_summary": actual_change_summary,
        "proposed_rationale": proposed_rationale,
        "output_observation": output_observation,
        "gate_summary": gate_summary,
        "selection_rationale": rejection_reason,
        "proposal_summary": proposal_summary,
        "expected_impact": (patch_info or {}).get("expected_impact"),
        "operator": operator,
        "parent_version_id": parent_version_id,
        "secondary_parent_version_id": secondary_parent_version_id,
        "rejection_reason": rejection_reason,
    }
    usage = ((call.get("result") or {}).get("usage") if isinstance(call, Mapping) else None) or {}
    if not usage and isinstance(call, Mapping) and isinstance(call.get("workspace"), str):
        nat_res_path = Path(call["workspace"]).parent / "native-result.json"
        if nat_res_path.is_file():
            try:
                nat_obj = json.loads(nat_res_path.read_text(encoding="utf-8"))
                if isinstance(nat_obj, Mapping) and isinstance(nat_obj.get("usage"), Mapping):
                    usage = nat_obj["usage"]
            except (OSError, ValueError):
                usage = {}
    used_calls = usage.get("model_call_count") if isinstance(usage, Mapping) else None
    if used_calls is None and isinstance(usage, Mapping):
        used_calls = usage.get("model_calls")
    call_max_turns = call.get("max_turns") if isinstance(call, Mapping) else None
    execution_metrics = (
        {
            "model_calls": int(used_calls) if isinstance(used_calls, (int, float)) else None,
            "max_turns": int(call_max_turns) if isinstance(call_max_turns, (int, float)) else None,
            "utilization_ratio": (
                round(float(used_calls) / max(float(call_max_turns), 1.0), 3)
                if isinstance(used_calls, (int, float)) and isinstance(call_max_turns, (int, float)) and call_max_turns > 0
                else None
            ),
            "input_tokens": usage.get("input_tokens") if isinstance(usage, Mapping) else None,
            "output_tokens": usage.get("output_tokens") if isinstance(usage, Mapping) else None,
        }
        if call is not None
        else None
    )
    deliv_mode = deliverables[0].get("mode", "file") if deliverables else "file"
    balanced_preview = _summarize_delivery_for_optimizer(delivery_preview, delivery_mode=deliv_mode, max_chars=6000)
    return {
        "version_id": version_id,
        "version_ref": call["call_id"] if call is not None else version_id,
        "label": label,
        "parent_version_id": parent_version_id,
        "secondary_parent_version_id": secondary_parent_version_id,
        "parent_snapshot_sha256": parent_snapshot_sha256,
        "snapshot_sha256": snapshot_manifest.digest if snapshot_manifest is not None else None,
        "round": round_num,
        "slot_index": slot_index,
        "operator": operator,
        "round_status": round_status,
        "retained_in_rounds": [],
        "rejection_reason": rejection_reason,
        "edge_kind": edge_kind,
        "report_sha256": call.get("report_sha256") if call is not None else None,
        "valid": score.valid if score is not None else False,
        "total": score.total if score is not None else None,
        "major_error": score.major_error if score is not None else "unknown",
        "gate_status": score.gate_status if score is not None else "unknown",
        "dimensions": dims,
        "gates": gates,
        "programmatic_checks": prog,
        "decision_chain": decision_chain,
        "deliverables": deliverables,
        "patch": patch_info,
        "trace_summary": trace_summary,
        "execution_metrics": execution_metrics,
        "candidate_workspace": candidate_workspace,
        "evaluation": asdict(score) if score is not None else None,
        "judge_reply": judge_reply,
        "delivery_preview": balanced_preview,
    }


def _strip_internal_fields(version: dict[str, Any]) -> dict[str, Any]:
    out = dict(version)
    out.pop("judge_reply", None)
    out.pop("delivery_preview", None)
    out.pop("snapshot_sha256", None)
    return out


def _multi_checks(
    *,
    baseline_call: dict[str, Any],
    selected_call: dict[str, Any] | None,
    baseline_score: ScoreResult,
    selected_score: ScoreResult | None,
    baseline_manifest: SourceManifest,
    selected_manifest: SourceManifest | None,
    source_after_digest: str | None,
    editable: tuple[str, ...],
    evidence: dict[str, Any],
    calls: list[dict[str, Any]],
    environment_comparable: bool,
) -> dict[str, bool]:
    lineage_calls = [baseline_call]
    if selected_call is not None and selected_call["call_id"] != baseline_call["call_id"]:
        lineage_calls.append(selected_call)
    executions_complete = all(c.get("status") == "completed" for c in lineage_calls)

    judge_calls_by_id = {
        c["call_id"]: c for c in calls if c.get("role") == "judge"
    }
    b_judge = judge_calls_by_id.get(baseline_score.raw_reply_ref or "")
    s_judge = judge_calls_by_id.get(selected_score.raw_reply_ref or "") if selected_score else b_judge

    comparable = (
        environment_comparable
        and b_judge is not None
        and s_judge is not None
        and b_judge.get("judge_read_verified") is True
        and s_judge.get("judge_read_verified") is True
        and b_judge.get("judge_evidence_sha256", {}).get("rubric")
        == s_judge.get("judge_evidence_sha256", {}).get("rubric")
        and selected_score is not None
        and baseline_score.rubric_normalized_sha256 == selected_score.rubric_normalized_sha256
        and baseline_score.rubric_source_sha256 == selected_score.rubric_source_sha256
        and baseline_score.judge_config_digest == selected_score.judge_config_digest
        and baseline_score.applicable_dimension_ids == selected_score.applicable_dimension_ids
    )

    if selected_manifest is not None:
        changed = {
            item.path
            for item in selected_manifest.files
            if item.path not in baseline_manifest.by_path
            or item.sha256 != baseline_manifest.by_path[item.path].sha256
        }
        scope_valid = changed.issubset(set(editable))
    else:
        scope_valid = True

    output_valid = bool(baseline_call.get("report_sha256")) and (
        selected_call is None or bool(selected_call.get("report_sha256"))
    )
    return {
        "executions_complete": executions_complete,
        "conditions_comparable": comparable,
        "scope_valid": scope_valid,
        "source_unchanged": baseline_manifest.digest == source_after_digest,
        "output_valid": output_valid,
        "evidence_complete": bool(evidence.get("complete")),
    }


async def run_shared_beam_plan(
    plan: dict[str, Any],
    *,
    native: Any,
    store: RunStore,
    research: Any = None,
) -> dict[str, Any]:
    """Run flashrsi_shared_beam_v1: shared 3-slot beam search with Elitism and 6 operators."""
    store.write_plan(plan)
    task = plan.get("task_input") or {}
    output_cfg = task.get("output") or {}
    delivery_mode = output_cfg.get("mode") or ("file" if output_cfg.get("relative_path") else "chat_response")
    report_relative = output_cfg.get("relative_path")
    if delivery_mode == "file":
        if not isinstance(report_relative, str) or not report_relative:
            raise InputError("OUTPUT_INVALID", "file 模式必须提供 task_input.output.relative_path")
        _safe_relative(report_relative)

    turns_raw = task.get("turns")
    if isinstance(turns_raw, list) and turns_raw:
        turn_prompts = tuple(
            str(t.get("prompt", "")) if isinstance(t, Mapping) else str(t)
            for t in turns_raw
        )
    else:
        turn_prompts = (str(task.get("prompt", "")),)

    if delivery_mode == "file":
        target_prompt = (
            turn_prompts[0]
            + "\n冻结输出契约：在本次工作目录 workspace 内，按以下相对路径写入一个完整报告文件。"
            + "不得只在最终回复中给出报告，也不得修改源材料。\n"
            + json.dumps({"relative_path": report_relative, "kind": output_cfg.get("kind", "text")}, ensure_ascii=False)
        )
        call_turns = None
    else:
        target_prompt = turn_prompts[0]
        call_turns = turn_prompts if len(turn_prompts) > 1 or isinstance(turns_raw, list) else None

    requirements = tuple(task.get("evidence_requirements") or ("native_trace", "artifact_binding"))
    try:
        judge_source, judge_source_kind = _plan_rubric_source(plan)
        judge_source = copy.deepcopy(judge_source)
        rubric = load_rubric(judge_source, format=plan.get("rubric_format", "json"))
        rubric = replace(rubric, source_kind=judge_source_kind)
    except (InputError, OSError, UnicodeError):
        store.append_event("run.failed", stage="baseline", payload={"code": "RUBRIC_INVALID"})
        store.write_final(
            {
                "schema_version": "workswarm.task-optimization-final.v1",
                "task_id": plan["task_id"],
                "experiment_id": plan["experiment_id"],
                "run_id": plan["run_id"],
                "selected_ref": None,
                "accepted": False,
                "reason_codes": ["RUBRIC_INVALID"],
                "decision_owner": SHARED_BEAM_ALGORITHM_REF,
                "algorithm_ref": SHARED_BEAM_ALGORITHM_REF,
                "rubric_digest": None,
                "outcome": "invalid",
                "execution_failed": True,
                "failure": {"code": "RUBRIC_INVALID", "native_started": False},
                "versions": [],
                "comparison": {},
                "checks": {},
                "evidence": {"complete": False, "facts": []},
                "technical_errors": [],
                "call_ids": [],
                "candidate_workspace": None,
                "export_paths": list(plan.get("export_paths") or ()),
                "local_loaded": False,
                "limitations": ["评价标准不可读取或格式无效；未启动模型，也未采纳候选。"],
            }
        )
        raise InputError("RUBRIC_INVALID", "评价标准不可读取或格式无效") from None

    # Freeze experiment-level applicable_dimension_ids ONCE for B0 & all candidates
    explicit_mask = plan.get("applicable_dimension_ids")
    if isinstance(explicit_mask, list) and explicit_mask:
        valid_ids = {d.id for d in rubric.dimensions}
        applicable_ids = tuple(str(x) for x in explicit_mask if str(x) in valid_ids)
    else:
        target_skills = plan.get("target_skills") or task.get("target_skills") or ()
        applicable_ids = resolve_applicable_dimensions(
            rubric,
            output_mode=delivery_mode,
            target_skills=tuple(target_skills),
            has_requirement_attachment=bool(task.get("has_requirement_attachment", True)),
        )

    source_root = Path(plan["source_root"])
    editable = tuple(plan.get("editable_paths") or ())
    effective = plan.get("effective_config") or {}
    algo_params = effective.get("algorithm_params") or {}
    max_rounds = int(algo_params.get("max_rounds", 2))
    candidates_per_round = int(algo_params.get("candidates_per_round", 3))
    beam_width = int(algo_params.get("beam_width", 1))
    operators = tuple(algo_params.get("operators") or DEFAULT_OPERATORS)
    edit_budget = int(algo_params.get("edit_budget", plan.get("edit_budget", 3)))
    max_parallel_arms = int(algo_params.get("max_parallel_arms", 3))

    budget = resolve_adaptive_budget(plan, store.root)
    raw_rubric_md = _resolve_raw_rubric_markdown(plan, store.root, rubric)
    models = effective.get("model_refs") or {}
    per_turn_timeout = float(budget.get("per_call_timeout_seconds", 120))
    max_wall_seconds = float(budget["max_wall_seconds"]) if budget.get("max_wall_seconds") is not None else None
    wall_deadline = (time.monotonic() + max_wall_seconds) if max_wall_seconds is not None else None

    source_manifest_before = freeze_source(source_root, store.root / "source-before")
    frozen_source = Path(source_manifest_before.root_ref)
    environment_ref = plan.get("execution_environment_ref")
    if plan.get("baseline_strategy") == "fresh_pair" and environment_ref is None:
        raise InputError("EXECUTION_ENVIRONMENT_INVALID", "同批次执行环境缺失")
    if environment_ref is not None:
        from .task_environment import verify_environment

        verify_environment(store.root, environment_ref, source_manifest_before, model_ref=models.get("target"))

    judge_config = {
        "model_ref": models.get("judge"),
        "sampling": (effective.get("sampling") or {}).get("judge", {}),
    }
    benchmark_mode = str(plan.get("benchmark_mode") or "optional_reference")
    store.append_event(
        "run.started",
        stage="baseline",
        payload={
            "engine_ref": effective.get("engine_ref"),
            "algorithm_ref": SHARED_BEAM_ALGORITHM_REF,
            "applicable_dimension_ids": list(applicable_ids),
            "benchmark_mode": benchmark_mode,
            "effective_budget": dict(budget),
            "raw_rubric_preserved": bool(raw_rubric_md),
        },
    )

    calls: list[dict[str, Any]] = []
    native_events: dict[str, list[dict[str, Any]]] = {}
    proposals_by_version: dict[str, str] = {}
    technical_errors: list[dict[str, Any]] = []
    secrets = getattr(store, "_secrets", ())

    # Optional reference benchmark under A2 (never hard-aborts under optional_reference)
    benchmark_bytes: bytes | None = None
    benchmark_sha256: str | None = None
    benchmark_reference: dict[str, Any] = {
        "status": "unavailable",
        "source_count": 0,
        "pending_count": 0,
        "blocking": benchmark_mode != "optional_reference",
    }
    if research is not None and requires_independent_benchmark(rubric):
        try:
            from datetime import datetime, timezone
            from .fresh_research import _local_timezone

            started_at = datetime.now(timezone.utc).isoformat()
            tz = _local_timezone()
            store.append_event("benchmark.started", stage="baseline", payload={"task_started_at_utc": started_at, "task_timezone": tz})
            sample = await research.prepare(
                run_id=plan["run_id"],
                task_prompt=str(task.get("prompt", "")),
                rubric_text=judge_source if isinstance(judge_source, str) else json.dumps(judge_source, ensure_ascii=False),
                store=store,
                timeout=per_turn_timeout,
                task_started_at=started_at,
                task_timezone=tz,
            )
            if isinstance(sample, dict) and isinstance(sample.get("benchmark"), bytes) and sample["benchmark"]:
                benchmark_bytes = sample["benchmark"]
                benchmark_sha256 = str(sample.get("benchmark_sha256") or hashlib.sha256(benchmark_bytes).hexdigest())
                pending_cnt = int(sample.get("pending_count", 0))
                denom = int(sample.get("denominator", 0))
                benchmark_reference = {
                    "status": "verified" if pending_cnt == 0 else "collected_unverified",
                    "source_count": denom,
                    "pending_count": pending_cnt,
                    "blocking": False,
                }
                store.append_event(
                    "benchmark.prepared",
                    stage="baseline",
                    payload={"benchmark_sha256": benchmark_sha256, "denominator": denom, "pending_count": pending_cnt},
                )
        except Exception as exc:
            technical_errors.append({"stage": "baseline", "code": "BENCHMARK_DEGRADED", "detail": str(exc)[:200]})
            benchmark_reference = {"status": "unavailable", "source_count": 0, "pending_count": 0, "blocking": False}

    def remaining_wall() -> float | None:
        if wall_deadline is None:
            return None
        return wall_deadline - time.monotonic()

    def is_cancelled() -> bool:
        ev = getattr(native, "cancel", None)
        return bool(ev is not None and ev.is_set())

    async def perform(
        role: str,
        prompt: str,
        snapshot: Path,
        *,
        stage: str,
        permissions: tuple[str, ...],
        version_id: str | None = None,
        candidate_manifest: SourceManifest | None = None,
        turns: tuple[str, ...] | None = None,
        judge_inputs: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], NativeResult]:
        if is_cancelled():
            raise asyncio.CancelledError()
        rem = remaining_wall()
        if rem is not None and rem <= 0:
            raise _ArmError("BUDGET_EXHAUSTED", "总墙钟预算已耗尽")

        call_id = new_call_id(role)
        call_root = store.root / "calls" / call_id
        workspace = call_root / "workspace"
        if judge_inputs is not None:
            call_root.mkdir(mode=0o700, parents=True)
            workspace.mkdir(mode=0o700)
            evidence_dir = workspace / ".rsi-judge"
            evidence_dir.mkdir(mode=0o700)
            report_file = "report.html" if delivery_mode == "file" else "delivery.json"
            kinds = [("report", report_file), ("rubric", "rubric.md")]
            if "benchmark" in judge_inputs:
                kinds.append(("benchmark", "benchmark.md"))
            if "trace" in judge_inputs:
                kinds.append(("trace", "trace.json"))
            for kind, fname in kinds:
                with (evidence_dir / fname).open("xb") as stream:
                    stream.write(judge_inputs[kind])
        else:
            call_root.mkdir(mode=0o700, parents=True)
            freeze_source(snapshot, workspace)

        task_environment = None
        task_plugin = None
        if role == "target" and environment_ref is not None:
            from .task_environment import verify_environment
            from .task_plugin import materialize_task_plugin

            task_environment = verify_environment(store.root, environment_ref, source_manifest_before, model_ref=models.get("target"))
            current_manifest = source_manifest_before if candidate_manifest is None else candidate_manifest
            task_plugin = materialize_task_plugin(
                task_environment,
                source_manifest_before,
                current_manifest,
                call_root / "task-plugin",
                editable=editable,
            )

        turn_mult = len(turns) if turns else 1
        call_timeout = per_turn_timeout * turn_mult
        if rem is not None:
            call_timeout = min(call_timeout, max(0.05, rem))

        call = NativeCall(
            role=role,
            prompt=prompt,
            snapshot_root=str(snapshot),
            workspace=str(workspace),
            call_root=str(call_root),
            model_ref=models.get(role),
            timeout_seconds=call_timeout,
            max_turns=int(budget.get(f"{role}_max_turns", 8)),
            permissions=permissions,
            judge_evidence=judge_inputs["hashes"] if judge_inputs is not None else None,
            task_environment=task_environment,
            task_plugin=task_plugin,
            turns=turns,
        )
        started_ts = time.time()
        inferred_round, inferred_slot = _infer_round_and_slot(version_id, {})
        store.append_event(
            "call.started",
            stage=stage,
            call_id=call_id,
            payload={
                "role": role,
                "workspace": str(workspace),
                "version_id": version_id,
                "round_index": inferred_round,
                "slot_index": inferred_slot,
                "started_at": _iso_utc(started_ts),
                "step_budget": call.max_turns,
            },
        )
        raw_interval = plan.get("_progress_interval_seconds")
        progress_interval = (
            max(0.02, float(raw_interval))
            if isinstance(raw_interval, (int, float)) and not isinstance(raw_interval, bool) and raw_interval > 0
            else 10.0
        )
        hb_stop = asyncio.Event()

        async def _heartbeat_loop() -> None:
            last_signature: tuple[Any, ...] | None = None
            last_emit_mono = time.monotonic()
            while not hb_stop.is_set():
                try:
                    await asyncio.wait_for(hb_stop.wait(), timeout=progress_interval)
                    return
                except TimeoutError:
                    pass
                if hb_stop.is_set():
                    return
                try:
                    snap = collect_call_live_activity(
                        call_root,
                        call_id=call_id,
                        role=role,
                        version_id=version_id,
                        round_index=inferred_round,
                        slot_index=inferred_slot,
                        started_at_ts=started_ts,
                        step_budget=call.max_turns,
                        turn_total=len(turns) if (role == "target" and turns) else 1,
                        proposal_summary=proposals_by_version.get(str(version_id or ""), ""),
                    )
                    sig = (
                        snap["steps_completed"],
                        snap["turn_current"],
                        snap["action_category"],
                        snap["action_label"],
                        snap["output_files_count"],
                        snap["output_bytes"],
                        snap["active_skill"],
                    )
                    now_mono = time.monotonic()
                    if sig != last_signature or (now_mono - last_emit_mono) >= progress_interval:
                        store.append_event("call.progress", stage=stage, call_id=call_id, payload=snap)
                        last_signature = sig
                        last_emit_mono = now_mono
                except Exception:
                    continue

        hb_task = asyncio.create_task(_heartbeat_loop())
        try:
            result: NativeResult = await native.run(call)
        except asyncio.CancelledError:
            store.append_event("call.failed", stage=stage, call_id=call_id, payload={"role": role, "error": "CANCELLED"})
            raise
        except Exception:
            result = NativeResult(status="failed", error="NATIVE_CALL_EXCEPTION", exit_confirmed=False)
        finally:
            hb_stop.set()
            hb_task.cancel()
            await asyncio.gather(hb_task, return_exceptions=True)

        record: dict[str, Any] = {
            "call_id": call_id,
            "role": role,
            "workspace": str(workspace),
            "status": result.status,
            "result": asdict(result),
            "model_ref": call.model_ref,
            "max_turns": call.max_turns,
            "version_id": version_id,
        }
        if task_environment is not None:
            from .task_environment import verify_target_receipt

            restored = verify_target_receipt(call_root, result, task_environment, task_plugin)
            if restored is None and result.status == "completed":
                result = replace(result, status="failed", error="TASK_ENVIRONMENT_UNPROVEN")
                record["status"] = result.status
                record["result"] = asdict(result)
            record["environment_receipt"] = restored

        events_list, trace = read_native_events(
            result.event_refs, call_root=call_root, run_root=store.root, session_ref=result.session_ref
        )
        native_events[call_id] = events_list

        if judge_inputs is not None:
            receipt_path = call_root / "judge-read-receipt.json"
            try:
                if receipt_path.is_symlink() or str(receipt_path.resolve(strict=True)) not in result.artifact_refs:
                    raise ValueError("missing trusted receipt")
                receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
                verified = verify_judge_receipt(receipt, events_list, judge_inputs["hashes"])
            except (OSError, ValueError, TypeError):
                verified = False
            if not verified and result.status == "completed":
                result = replace(result, status="failed", error="JUDGE_EVIDENCE_NOT_READ")
                record["status"] = result.status
                record["result"] = asdict(result)
            record["judge_read_verified"] = verified
            record["judge_evidence_source_kind"] = judge_inputs["source_kind"]
            record["judge_evidence_sha256"] = dict(judge_inputs["hashes"])

        record["native_trace"] = trace
        record["artifact_refs"] = []
        (call_root / "result.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        store.append_event(
            "call.completed" if result.status == "completed" else "call.failed",
            stage=stage,
            call_id=call_id,
            payload={"role": role, "status": result.status, "version_id": version_id},
        )
        calls.append(record)
        if result.status != "completed" or result.exit_confirmed is not True:
            raise _ArmError(result.error or "EXECUTION_FAILED", f"{role} 调用未完成")
        return record, result

    async def evaluate_delivery(
        *,
        version_id: str,
        target_call: dict[str, Any],
        delivery_text: str,
        delivery_sha: str,
        turn_outputs: list[dict[str, Any]],
        snapshot: Path,
        stage: str,
    ) -> tuple[ScoreResult, dict[str, Any], str]:
        trace_summary = build_redacted_trace_summary(
            native_events.get(target_call["call_id"], ()),
            secret_values=secrets,
        )
        needs_trace = any(d.requires_trace for d in rubric.dimensions) or bool(trace_summary["tool_calls"])
        trace_bytes = (
            json.dumps(trace_summary, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            if needs_trace
            else None
        )
        trace_sha = hashlib.sha256(trace_bytes).hexdigest() if trace_bytes is not None else None

        prog_checks = run_programmatic_checks(delivery_text, rubric, turn_outputs=turn_outputs)
        redline_findings = scan_forbidden_terms(delivery_text, rubric)

        j_inputs = freeze_judge_inputs(
            rubric,
            delivery_text,
            source=judge_source,
            source_format=plan.get("rubric_format", "json"),
            raw_document=raw_rubric_md,
            benchmark=benchmark_bytes,
            benchmark_sha256=benchmark_sha256,
            trace=trace_bytes,
            trace_sha256=trace_sha,
        )
        if j_inputs.get("source_kind") != "raw_markdown_with_ir":
            j_inputs["source_kind"] = judge_source_kind
        j_prompt = _build_a2_judge_prompt(
            rubric,
            applicable_ids,
            has_benchmark=benchmark_bytes is not None,
            has_trace=trace_bytes is not None,
            programmatic_checks=prog_checks,
            redline_findings=redline_findings,
        )
        judge_rec, judge_res = await perform(
            "judge",
            j_prompt,
            snapshot,
            stage=stage,
            permissions=("read_only",),
            version_id=version_id,
            judge_inputs=j_inputs,
        )
        reply_text = str(judge_res.output or "")
        # Accept structured A2 JSON first; fall back to Markdown table if reply is Markdown
        parsed = parse_a2_judgment(
            reply_text,
            rubric,
            report_sha256=delivery_sha,
            applicable_dimension_ids=applicable_ids,
            programmatic_checks=prog_checks,
            redline_findings=redline_findings,
        )
        if not parsed.valid and "A2_JUDGMENT_INVALID_JSON" in parsed.errors and "|" in reply_text:
            md_parsed = parse_judgment(
                reply_text,
                rubric,
                report_sha256=delivery_sha,
                benchmark_mode=benchmark_mode,
                applicable_dimension_ids=applicable_ids,
            )
            parsed = replace(
                md_parsed,
                programmatic_checks=tuple(prog_checks),
                redline_findings=tuple(redline_findings),
            )
        final_score = replace(
            parsed,
            raw_reply_ref=judge_rec["call_id"],
            judge_config_digest=canonical_digest(judge_config),
            prompt_revision="task-rubric-judge-a2-v1",
            benchmark_reference=benchmark_reference,
        )
        store.append_event(
            "gate.evaluated",
            stage=stage,
            call_id=target_call["call_id"],
            payload={
                "version_id": version_id,
                "gates": list(final_score.gates),
                "programmatic_checks": list(final_score.programmatic_checks),
            },
        )
        store.append_event(
            "evaluation.completed",
            stage=stage,
            call_id=judge_rec["call_id"],
            payload={
                "version": version_id,
                "version_id": version_id,
                "valid": final_score.valid,
                "total": final_score.total,
                "major_error": final_score.major_error,
                "score_summary": {"total": final_score.total, "gate_status": final_score.gate_status},
                "gates": list(final_score.gates),
                "programmatic_checks": list(final_score.programmatic_checks),
            },
        )
        return final_score, trace_summary, reply_text

    # --- Step 1: Execute and evaluate B0 baseline ---
    try:
        baseline_call, baseline_res = await perform(
            "target",
            target_prompt,
            frozen_source,
            stage="baseline",
            permissions=("read_source",),
            version_id="b0",
            turns=call_turns,
        )
        b_text, b_sha, b_deliv, b_turns = _capture_delivery(
            store=store,
            call_record=baseline_call,
            result=baseline_res,
            workspace=Path(baseline_call["workspace"]),
            delivery_mode=delivery_mode,
            report_relative=report_relative,
            turns_prompts=turn_prompts,
        )
        for t_item in b_turns:
            store.append_event(
                "turn.completed",
                stage="baseline",
                call_id=baseline_call["call_id"],
                payload={"call_id": baseline_call["call_id"], "version_id": "b0", "turn_index": t_item["turn_index"], "total_turns": len(b_turns)},
            )
        baseline_score, b_trace, b_judge_reply = await evaluate_delivery(
            version_id="b0",
            target_call=baseline_call,
            delivery_text=b_text,
            delivery_sha=b_sha,
            turn_outputs=b_turns,
            snapshot=frozen_source,
            stage="baseline",
        )
    except asyncio.CancelledError:
        store.append_event("run.terminated", stage="selection", payload={"exit_confirmed": True, "reason": "cancelled"})
        store.write_final(
            {
                "schema_version": "workswarm.task-optimization-final.v1",
                "task_id": plan["task_id"],
                "experiment_id": plan["experiment_id"],
                "run_id": plan["run_id"],
                "selected_ref": None,
                "accepted": False,
                "reason_codes": ["CANCELLED"],
                "decision_owner": SHARED_BEAM_ALGORITHM_REF,
                "algorithm_ref": SHARED_BEAM_ALGORITHM_REF,
                "rubric_digest": rubric.digest,
                "rubric_ir": _rubric_ir_dict(rubric),
                "benchmark_reference": benchmark_reference,
                "outcome": "inconclusive",
                "versions": [],
                "comparison": {},
                "checks": {},
                "evidence": {"complete": False, "facts": []},
                "technical_errors": technical_errors,
                "call_ids": [item["call_id"] for item in calls],
                "candidate_workspace": None,
                "export_paths": list(plan.get("export_paths") or ()),
                "local_loaded": False,
                "limitations": ["运行被取消，未完成比较。"],
            }
        )
        raise
    except _ArmError as err:
        outcome_err = "budget_exhausted" if err.code == "BUDGET_EXHAUSTED" else "inconclusive"
        store.append_event("run.failed", stage="baseline", payload={"code": err.code, "detail": err.message})
        fail_final = {
            "schema_version": "workswarm.task-optimization-final.v1",
            "task_id": plan["task_id"],
            "experiment_id": plan["experiment_id"],
            "run_id": plan["run_id"],
            "selected_ref": None,
            "accepted": False,
            "reason_codes": [err.code],
            "decision_owner": SHARED_BEAM_ALGORITHM_REF,
            "algorithm_ref": SHARED_BEAM_ALGORITHM_REF,
            "rubric_digest": rubric.digest,
            "rubric_ir": _rubric_ir_dict(rubric),
            "benchmark_reference": benchmark_reference,
            "outcome": outcome_err,
            "execution_failed": True,
            "failure": {"code": err.code, "detail": err.message},
            "versions": [],
            "comparison": {},
            "checks": {},
            "evidence": {"complete": False, "facts": []},
            "technical_errors": technical_errors + [{"stage": "baseline", "code": err.code, "detail": err.message}],
            "call_ids": [item["call_id"] for item in calls],
            "candidate_workspace": None,
            "export_paths": list(plan.get("export_paths") or ()),
            "local_loaded": False,
            "limitations": [f"基线阶段未完成：{err.code}"],
        }
        store.write_final(fail_final)
        return fail_final
    baseline_version = _build_version_record(
        version_id="b0",
        label="baseline",
        call=baseline_call,
        score=baseline_score,
        parent_version_id=None,
        secondary_parent_version_id=None,
        parent_snapshot_sha256=None,
        snapshot_manifest=source_manifest_before,
        round_num=0,
        slot_index=None,
        operator="baseline",
        round_status="accepted",
        rejection_reason=None,
        edge_kind="baseline_compare",
        deliverables=b_deliv,
        patch_info=None,
        trace_summary=b_trace,
        judge_reply=b_judge_reply,
        delivery_preview=b_text,
        candidate_workspace=None,
    )

    all_versions: list[dict[str, Any]] = [baseline_version]
    versions_by_id: dict[str, dict[str, Any]] = {"b0": baseline_version}
    manifests_by_id: dict[str, SourceManifest] = {"b0": source_manifest_before}
    calls_by_id: dict[str, dict[str, Any]] = {"b0": baseline_call}
    scores_by_id: dict[str, ScoreResult] = {"b0": baseline_score}
    seen_digests: set[str] = {source_manifest_before.digest}
    digest_lock = asyncio.Lock()

    issue_memory: list[dict[str, Any]] = []
    if baseline_score.valid:
        b0_weak_dims = [
            d["name"]
            for d in (baseline_version.get("dimensions") or ())
            if d.get("state", "scored") == "scored"
            and d.get("score") is not None
            and float(d["score"]) < float(d.get("max_score") or 1.0) * 0.8
        ]
        if not b0_weak_dims:
            b0_weak_dims = [
                d["name"]
                for d in (baseline_version.get("dimensions") or ())
                if d.get("state", "scored") == "scored"
                and d.get("score") is not None
                and float(d["score"]) < float(d.get("max_score") or 1.0)
            ]
        b0_failed_gates = [
            str(g.get("name") or g.get("gate_id") or "")
            for g in (baseline_version.get("gates") or ())
            if isinstance(g, Mapping) and g.get("status") == "failed"
        ]
        if b0_weak_dims or b0_failed_gates:
            issue_memory.append(
                {
                    "round": 0,
                    "version_id": "b0",
                    "operator": "baseline",
                    "weak_dimensions": b0_weak_dims,
                    "failed_gates": b0_failed_gates,
                    "rejection_reason": None,
                }
            )
    rejected_patches: list[dict[str, Any]] = []
    budget_exhausted = False
    limitations: list[str] = []

    if not baseline_score.valid or baseline_score.total is None:
        limitations.append("基线评分无效，未启动候选演化。")
    else:
        current_beam: list[dict[str, Any]] = [baseline_version]
        sem = asyncio.Semaphore(max(1, max_parallel_arms))

        for round_num in range(1, max_rounds + 1):
            if is_cancelled():
                raise asyncio.CancelledError()
            rem = remaining_wall()
            if rem is not None and rem <= 0:
                budget_exhausted = True
                break

            parent_ids = [p["version_id"] for p in current_beam]
            slots = allocate_round_slots(parent_ids, operators, candidates_per_round=candidates_per_round)
            store.append_event(
                "round.started",
                stage="optimization",
                payload={
                    "round": round_num,
                    "parent_version_ids": parent_ids,
                    "parent_version_id": parent_ids[0],
                    "candidates_per_round": candidates_per_round,
                    "beam_width": beam_width,
                    "slots": [
                        {"slot_index": s["slot_index"], "parent_version_id": s["parent_version_id"], "operator": s["operator"]}
                        for s in slots
                    ],
                },
            )

            async def run_slot(slot: dict[str, Any]) -> dict[str, Any]:
                nonlocal budget_exhausted
                slot_idx = slot["slot_index"]
                parent_id = slot["parent_version_id"]
                operator = slot["operator"]
                version_id = f"r{round_num}_s{slot_idx}_{operator}"
                parent_ver = versions_by_id[parent_id]
                parent_manifest = manifests_by_id[parent_id]
                parent_root = Path(parent_manifest.root_ref)
                edge_kind = "elitism_carry" if int(parent_ver.get("round", 0)) < round_num - 1 else "derived"
                sec_parent = select_secondary_parent(parent_ver, all_versions) if operator == "evoprompt" else None
                sec_parent_id = sec_parent["version_id"] if sec_parent is not None else None
                cand_workspace = store.root / "candidates" / version_id / "workspace"

                async with sem:
                    patch_info: dict[str, Any] | None = None
                    try:
                        rem_slot = remaining_wall()
                        if rem_slot is not None and rem_slot <= 0:
                            budget_exhausted = True
                            raise _ArmError("BUDGET_EXHAUSTED", "总墙钟预算耗尽")

                        opt_prompt = build_operator_prompt(
                            operator,
                            slot_index=slot_idx,
                            round_num=round_num,
                            task=task,
                            parent=parent_ver,
                            rubric=rubric,
                            editable_materials=_editable_materials(parent_root, editable),
                            history=all_versions,
                            issue_memory=issue_memory,
                            rejected_patches=rejected_patches,
                            secondary_parent=sec_parent,
                            edit_budget=edit_budget,
                            same_pair_slot_rank=slot["same_pair_slot_rank"],
                        )
                        _, opt_res = await perform(
                            "optimizer",
                            opt_prompt,
                            parent_root,
                            stage="diagnosis",
                            permissions=("read_source",),
                            version_id=version_id,
                        )
                        patch_text, prop_meta = extract_proposal(str(opt_res.output or ""))
                        if prop_meta.get("proposal_summary"):
                            proposals_by_version[version_id] = prop_meta["proposal_summary"]
                        store.append_event(
                            "candidate.proposed",
                            stage="optimization",
                            payload={
                                "version_id": version_id,
                                "parent_version_id": parent_id,
                                "secondary_parent_version_id": sec_parent_id,
                                "slot_index": slot_idx,
                                "operator": operator,
                                "proposal_summary": prop_meta["proposal_summary"],
                            },
                        )
                        if patch_text is None:
                            raise _ArmError("PATCH_INVALID", "优化器输出不含合法 edits JSON")

                        eff_budget = max(1, edit_budget - max(0, round_num - 1)) if operator == "skilladam" else edit_budget
                        try:
                            cand_manifest = apply_candidate(
                                parent_root,
                                cand_workspace,
                                patch_text,
                                editable_paths=editable,
                                edit_budget=eff_budget,
                                add_only=False,
                            )
                        except InputError as exc:
                            from ._platform_compat import platform_fs as _pfs

                            _pfs.rmtree_robust(cand_workspace, ignore_errors=True)
                            raise _ArmError(exc.code, exc.message) from None

                        async with digest_lock:
                            if cand_manifest.digest in seen_digests:
                                from ._platform_compat import platform_fs as _pfs

                                _pfs.rmtree_robust(cand_workspace, ignore_errors=True)
                                return _build_version_record(
                                    version_id=version_id,
                                    label=version_id,
                                    call=None,
                                    score=None,
                                    parent_version_id=parent_id,
                                    secondary_parent_version_id=sec_parent_id,
                                    parent_snapshot_sha256=parent_manifest.digest,
                                    snapshot_manifest=None,
                                    round_num=round_num,
                                    slot_index=slot_idx,
                                    operator=operator,
                                    round_status="rejected",
                                    rejection_reason="DUPLICATE_PATCH",
                                    edge_kind=edge_kind,
                                    deliverables=[],
                                    patch_info={"proposal_summary": prop_meta["proposal_summary"], "expected_impact": prop_meta["expected_impact"], "applied": False, "candidate_snapshot_sha256": cand_manifest.digest, "files": []},
                                    trace_summary={"loaded_skills": [], "tool_calls": []},
                                    judge_reply="",
                                    delivery_preview="",
                                    candidate_workspace=None,
                                )
                            seen_digests.add(cand_manifest.digest)

                        patch_files = compute_patch_diffs(parent_manifest, cand_manifest)
                        patch_info = {
                            "proposal_summary": prop_meta["proposal_summary"],
                            "expected_impact": prop_meta["expected_impact"],
                            "applied": True,
                            "candidate_snapshot_sha256": cand_manifest.digest,
                            "files": patch_files,
                        }
                        store.append_event(
                            "candidate.created",
                            stage="optimization",
                            payload={
                                "version_ref": cand_manifest.digest,
                                "files": [item.path for item in cand_manifest.files],
                                "version_id": version_id,
                                "parent_version_id": parent_id,
                                "secondary_parent_version_id": sec_parent_id,
                                "parent_snapshot_sha256": parent_manifest.digest,
                                "round": round_num,
                                "slot_index": slot_idx,
                                "operator": operator,
                                "patch_applied": True,
                            },
                            version_ref=cand_manifest.digest,
                        )

                        target_call, target_res = await perform(
                            "target",
                            target_prompt,
                            Path(cand_manifest.root_ref),
                            stage="verification",
                            permissions=("read_source",),
                            version_id=version_id,
                            candidate_manifest=cand_manifest,
                            turns=call_turns,
                        )
                        c_text, c_sha, c_deliv, c_turns = _capture_delivery(
                            store=store,
                            call_record=target_call,
                            result=target_res,
                            workspace=Path(target_call["workspace"]),
                            delivery_mode=delivery_mode,
                            report_relative=report_relative,
                            turns_prompts=turn_prompts,
                        )
                        for t_item in c_turns:
                            store.append_event(
                                "turn.completed",
                                stage="verification",
                                call_id=target_call["call_id"],
                                payload={"call_id": target_call["call_id"], "version_id": version_id, "turn_index": t_item["turn_index"], "total_turns": len(c_turns)},
                            )
                        c_score, c_trace, c_judge_reply = await evaluate_delivery(
                            version_id=version_id,
                            target_call=target_call,
                            delivery_text=c_text,
                            delivery_sha=c_sha,
                            turn_outputs=c_turns,
                            snapshot=Path(cand_manifest.root_ref),
                            stage="verification",
                        )
                        manifests_by_id[version_id] = cand_manifest
                        calls_by_id[version_id] = target_call
                        scores_by_id[version_id] = c_score
                        return _build_version_record(
                            version_id=version_id,
                            label=version_id,
                            call=target_call,
                            score=c_score,
                            parent_version_id=parent_id,
                            secondary_parent_version_id=sec_parent_id,
                            parent_snapshot_sha256=parent_manifest.digest,
                            snapshot_manifest=cand_manifest,
                            round_num=round_num,
                            slot_index=slot_idx,
                            operator=operator,
                            round_status="evaluated",
                            rejection_reason=None,
                            edge_kind=edge_kind,
                            deliverables=c_deliv,
                            patch_info=patch_info,
                            trace_summary=c_trace,
                            judge_reply=c_judge_reply,
                            delivery_preview=c_text,
                            candidate_workspace=str(cand_workspace),
                        )
                    except _ArmError as err:
                        rem_after = remaining_wall()
                        if err.code == "BUDGET_EXHAUSTED" or (rem_after is not None and rem_after <= 0):
                            budget_exhausted = True
                        technical_errors.append({"version_id": version_id, "round": round_num, "operator": operator, "code": err.code, "detail": err.message})
                        rejected_patches.append({"version_id": version_id, "reason": err.code, "summary": (patch_info or {}).get("proposal_summary") or err.message})
                        failed_target_call = next(
                            (c for c in reversed(calls) if c.get("role") == "target" and c.get("version_id") == version_id),
                            None,
                        )
                        return _build_version_record(
                            version_id=version_id,
                            label=version_id,
                            call=failed_target_call,
                            score=None,
                            parent_version_id=parent_id,
                            secondary_parent_version_id=sec_parent_id,
                            parent_snapshot_sha256=parent_manifest.digest,
                            snapshot_manifest=None,
                            round_num=round_num,
                            slot_index=slot_idx,
                            operator=operator,
                            round_status="failed",
                            rejection_reason=err.code,
                            edge_kind=edge_kind,
                            deliverables=[],
                            patch_info=patch_info,
                            trace_summary={"loaded_skills": [], "tool_calls": []},
                            judge_reply="",
                            delivery_preview="",
                            candidate_workspace=None,
                        )

            try:
                round_candidates = list(await asyncio.gather(*(run_slot(slot) for slot in slots)))
            except asyncio.CancelledError:
                store.append_event("run.terminated", stage="selection", payload={"exit_confirmed": True, "reason": "cancelled"})
                store.write_final(
                    {
                        "schema_version": "workswarm.task-optimization-final.v1",
                        "task_id": plan["task_id"],
                        "experiment_id": plan["experiment_id"],
                        "run_id": plan["run_id"],
                        "selected_ref": None,
                        "accepted": False,
                        "reason_codes": ["CANCELLED"],
                        "decision_owner": SHARED_BEAM_ALGORITHM_REF,
                        "algorithm_ref": SHARED_BEAM_ALGORITHM_REF,
                        "rubric_digest": rubric.digest,
                        "rubric_ir": _rubric_ir_dict(rubric),
                        "benchmark_reference": benchmark_reference,
                        "outcome": "inconclusive",
                        "versions": [_strip_internal_fields(v) for v in all_versions],
                        "comparison": {},
                        "checks": {},
                        "evidence": {"complete": False, "facts": []},
                        "technical_errors": technical_errors,
                        "call_ids": [item["call_id"] for item in calls],
                        "candidate_workspace": None,
                        "export_paths": list(plan.get("export_paths") or ()),
                        "local_loaded": False,
                        "limitations": ["运行被取消，未完成比较。"],
                    }
                )
                raise
            for cand in round_candidates:
                all_versions.append(cand)
                versions_by_id[cand["version_id"]] = cand

            sel = select_beam_round(
                round_num,
                current_beam,
                round_candidates,
                beam_width=beam_width,
                allow_pending_gate=(benchmark_mode == "optional_reference"),
            )
            accepted_ids = set(sel["accepted_version_ids"])
            rejected_map = {r["version_id"]: r["reason"] for r in sel["rejected"]}
            for cand in round_candidates:
                vid = cand["version_id"]
                if vid in accepted_ids:
                    cand["round_status"] = "accepted"
                    cand["decision_chain"]["selection_rationale"] = f"round {round_num} accepted into beam (total={cand.get('total')})"
                elif vid in rejected_map:
                    cand["round_status"] = "failed" if cand["round_status"] == "failed" else "rejected"
                    cand["rejection_reason"] = rejected_map[vid]
                    cand["decision_chain"]["rejection_reason"] = rejected_map[vid]
                    cand["decision_chain"]["selection_rationale"] = f"round {round_num} rejected: {rejected_map[vid]}"
                    rejected_patches.append({"version_id": vid, "reason": rejected_map[vid], "summary": (cand.get("patch") or {}).get("proposal_summary", "")})

            for rp in sel["retained_parents"]:
                p_ver = versions_by_id.get(rp["version_id"])
                if p_ver is not None and round_num not in p_ver["retained_in_rounds"]:
                    p_ver["retained_in_rounds"].append(round_num)
                    p_ver["decision_chain"]["selection_rationale"] = f"retained by Elitism in round {round_num} (from round {rp['retained_from_round']})"

            # Update cross-round issue_memory for skilladam
            for cand in round_candidates:
                weak_dims = [
                    d["name"]
                    for d in (cand.get("dimensions") or ())
                    if d.get("state") == "scored"
                    and d.get("score") is not None
                    and float(d["score"]) < float(d.get("max_score") or 1.0) * 0.8
                ]
                if weak_dims or cand.get("rejection_reason"):
                    issue_memory.append(
                        {
                            "round": round_num,
                            "version_id": cand["version_id"],
                            "operator": cand["operator"],
                            "weak_dimensions": weak_dims,
                            "rejection_reason": cand.get("rejection_reason"),
                        }
                    )

            store.append_event(
                "round.selected",
                stage="selection",
                payload={
                    "round": round_num,
                    "accepted_version_ids": sel["accepted_version_ids"],
                    "accepted_version_id": sel["accepted_version_ids"][0] if sel["accepted_version_ids"] else None,
                    "retained_parents": sel["retained_parents"],
                    "rejected": sel["rejected"],
                    "rule_summary": sel["rule_summary"],
                },
            )
            current_beam = sel["next_beam"]
            if budget_exhausted:
                break

    # --- Finalize: checks, global selection & final.json ---
    try:
        source_after_digest = freeze_source(source_root, store.root / "source-after").digest
    except (OSError, ValueError, InputError):
        source_after_digest = None

    prelim = select_global_winner(
        baseline_version,
        all_versions,
        checks={name: True for name in CHECK_NAMES},
        allow_pending_gate=(benchmark_mode == "optional_reference"),
        algorithm_ref=SHARED_BEAM_ALGORITHM_REF,
    )
    chosen_ver = next((v for v in all_versions if v["version_ref"] == prelim.selected_ref), baseline_version)
    chosen_id = chosen_ver["version_id"]
    chosen_call = calls_by_id.get(chosen_id)
    chosen_score = scores_by_id.get(chosen_id)
    chosen_manifest = manifests_by_id.get(chosen_id)

    calls_by_call_id = {c["call_id"]: c for c in calls}

    def _version_evidence_calls(vid: str, target_rec: dict[str, Any]) -> list[dict[str, Any]]:
        """Collect call records strictly along this version's lineage (never rejected siblings)."""
        scoped: list[dict[str, Any]] = [target_rec]
        seen_cids: set[str] = {target_rec["call_id"]}
        ver_score = scores_by_id.get(vid)
        judge_rec = calls_by_call_id.get(ver_score.raw_reply_ref or "") if ver_score is not None else None
        if judge_rec is None:
            scoped.append({"status": "missing"})
        elif judge_rec["call_id"] not in seen_cids:
            scoped.append(judge_rec)
            seen_cids.add(judge_rec["call_id"])
        if vid != "b0":
            # Include optimizer & ancestor calls along the winning lineage only
            cur_id: str | None = vid
            visited_vids: set[str] = set()
            while cur_id and cur_id != "b0" and cur_id not in visited_vids:
                visited_vids.add(cur_id)
                for rec in calls:
                    if rec.get("version_id") == cur_id and rec.get("role") in ("optimizer", "target", "judge"):
                        if rec["call_id"] not in seen_cids:
                            scoped.append(rec)
                            seen_cids.add(rec["call_id"])
                ver_obj = versions_by_id.get(cur_id)
                cur_id = ver_obj.get("parent_version_id") if isinstance(ver_obj, dict) else None
        return scoped

    evidence_pairs = [("baseline", "b0", baseline_call)]
    if chosen_call is not None and chosen_call["call_id"] != baseline_call["call_id"]:
        evidence_pairs.append((chosen_id, chosen_id, chosen_call))
    ev_facts: list[dict[str, Any]] = []
    ev_missing: list[str] = []
    for label_key, vid_key, c_rec in evidence_pairs:
        ev = collect_evidence(
            native_events.get(c_rec["call_id"], ()),
            requirements=requirements,
            call_id=c_rec["call_id"],
            artifact_refs=c_rec.get("artifact_refs") or (),
            call_records=_version_evidence_calls(vid_key, c_rec),
        )
        ev_facts.extend({**f, "version": label_key} for f in ev["facts"])
        ev_missing.extend(f"{label_key}:{m}" for m in ev["missing"])
    evidence = {"complete": not ev_missing, "facts": ev_facts, "missing": ev_missing}

    env_comparable = True
    if environment_ref is not None and chosen_call is not None and chosen_call["call_id"] != baseline_call["call_id"]:
        from .task_environment import compare_target_receipts

        env_comparable = compare_target_receipts(
            baseline_call.get("environment_receipt"),
            chosen_call.get("environment_receipt"),
            editable=editable,
        )

    checks = _multi_checks(
        baseline_call=baseline_call,
        selected_call=chosen_call,
        baseline_score=baseline_score,
        selected_score=chosen_score,
        baseline_manifest=source_manifest_before,
        selected_manifest=chosen_manifest,
        source_after_digest=source_after_digest,
        editable=editable,
        evidence=evidence,
        calls=calls,
        environment_comparable=env_comparable,
    )
    decision = select_global_winner(
        baseline_version,
        all_versions,
        checks=checks,
        allow_pending_gate=(benchmark_mode == "optional_reference"),
        algorithm_ref=SHARED_BEAM_ALGORITHM_REF,
    )

    winning_workspace = None
    if decision.accepted:
        win_ver = next(v for v in all_versions if v["version_ref"] == decision.selected_ref)
        win_ver["round_status"] = "selected"
        win_ver["decision_chain"]["selection_rationale"] = (
            f"global winner (total={win_ver.get('total')} > baseline {baseline_score.total})"
        )
        winning_workspace = win_ver.get("candidate_workspace")
        candidate_total = win_ver.get("total")
    else:
        baseline_version["decision_chain"]["selection_rationale"] = (
            f"baseline retained ({','.join(decision.reason_codes) or 'NO_IMPROVEMENT'})"
        )
        candidate_total = chosen_ver.get("total") if chosen_id != "b0" else None

    if budget_exhausted:
        limitations.append("总墙钟预算耗尽，已在已完成版本中安全收口选优。")
        outcome = "budget_exhausted"
    elif not baseline_score.valid or baseline_score.total is None:
        outcome = "invalid"
    elif decision.accepted:
        outcome = "improvement"
    else:
        outcome = "no_improvement"

    store.append_event(
        "selection.decided",
        stage="selection",
        payload={
            "selected_ref": decision.selected_ref,
            "accepted": decision.accepted,
            "reason_codes": list(decision.reason_codes),
        },
        version_ref=decision.selected_ref,
    )

    final_record: dict[str, Any] = {
        "schema_version": "workswarm.task-optimization-final.v1",
        "task_id": plan["task_id"],
        "experiment_id": plan["experiment_id"],
        "run_id": plan["run_id"],
        "selected_ref": decision.selected_ref,
        "accepted": decision.accepted,
        "reason_codes": list(decision.reason_codes),
        "decision_owner": SHARED_BEAM_ALGORITHM_REF,
        "algorithm_ref": SHARED_BEAM_ALGORITHM_REF,
        "rubric_digest": rubric.digest,
        "rubric_ir": _rubric_ir_dict(rubric),
        "benchmark_reference": benchmark_reference,
        "outcome": outcome,
        "versions": [_strip_internal_fields(v) for v in all_versions],
        "comparison": {
            "baseline_total": baseline_score.total,
            "candidate_total": candidate_total,
            "delta": (
                round(float(candidate_total) - float(baseline_score.total), 4)
                if candidate_total is not None and baseline_score.total is not None
                else None
            ),
            "eligibility": {
                "status": "comparable" if checks.get("conditions_comparable") else "incomparable",
                "reasons": [] if checks.get("conditions_comparable") else ["CONDITIONS_NOT_COMPARABLE"],
                "matched_dimensions": list(applicable_ids),
            },
        },
        "checks": checks,
        "evidence": evidence,
        "technical_errors": technical_errors,
        "call_ids": [item["call_id"] for item in calls],
        "candidate_workspace": winning_workspace,
        "export_paths": list(plan.get("export_paths") or ()),
        "local_loaded": False,
        "limitations": limitations,
    }
    store.append_event(
        "run.completed",
        stage="selection",
        payload={"outcome": outcome, "selected_ref": decision.selected_ref, "accepted": decision.accepted},
        version_ref=decision.selected_ref,
    )
    store.write_final(final_record)
    return final_record
