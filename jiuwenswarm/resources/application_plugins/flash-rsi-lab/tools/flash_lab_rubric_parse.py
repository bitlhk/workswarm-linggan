"""Two-stage Rubric IR v2 parser: L1 deterministic + L2 controlled LLM draft."""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Callable, Mapping

from flash_lab_models import LabError

RUBRIC_SCHEMA_V1 = "workswarm.task-rubric.v1"
RUBRIC_SCHEMA_V2 = "workswarm.task-rubric.v2"
_TRACE_DIM_IDS = frozenset({"trigger_accuracy", "tool_execution_adherence"})


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_canonical(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _num(value: float | int) -> float | int:
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _proportional_100_maxes(raw_values: list[float]) -> list[float | int]:
    total = sum(raw_values)
    if total <= 0:
        return [_num(v) for v in raw_values]
    exact = [v * 100.0 / total for v in raw_values]
    if all(abs(v - round(v)) < 1e-6 for v in exact):
        return [int(round(v)) for v in exact]
    # 1-decimal largest-remainder rounding in tenths so total strictly sums to 100.0
    tenths = [math.floor(v * 10.0) for v in exact]
    rem = 1000 - sum(tenths)
    order = sorted(range(len(exact)), key=lambda i: (exact[i] * 10.0 - tenths[i]), reverse=True)
    for idx in order[: max(0, rem)]:
        tenths[idx] += 1
    return [_num(round(t / 10.0, 1)) for t in tenths]


def _normalize_to_100_scale(ir: dict[str, Any]) -> dict[str, Any]:
    dims = ir.get("dimensions")
    if not isinstance(dims, list) or not dims:
        return ir
    agg = dict(ir.get("aggregation") or {})
    kind = str(agg.get("kind") or "sum")
    if kind == "weighted_avg":
        orig_min = float(agg.get("scale_min", min(float(d.get("min_score", 0)) for d in dims)))
        orig_max = float(agg.get("scale_max", max(float(d.get("max_score", 5)) for d in dims)))
        raw_weights = [
            float(d["weight"])
            if isinstance(d.get("weight"), (int, float))
            and not isinstance(d.get("weight"), bool)
            and float(d["weight"]) > 0
            else 1.0
            for d in dims
        ]
        weight_sum = sum(raw_weights) or 1.0
        scaled_maxes = _proportional_100_maxes(raw_weights)
        for d, new_max, raw_w in zip(dims, scaled_maxes, raw_weights):
            d["min_score"] = 0
            d["max_score"] = new_max
            d["weight"] = _num(round(raw_w / weight_sum, 6))
            rules = [str(r) for r in (d.get("scoring_rules") or []) if "【百分制" not in str(r)]
            note = (
                f"【百分制分类配分】总分 100 分，本项满分 {_num(new_max)} 分"
                f"（原标准为 {_num(orig_min)}–{_num(orig_max)} 分制，占比 {_num(new_max)}%），"
                f"请直接在 0–{_num(new_max)} 分区间内打分。"
            )
            rules.append(note)
            d["scoring_rules"] = rules
        ir["aggregation"] = {
            "kind": "sum",
            "max_total": 100,
            "scale_min": 0,
            "scale_max": 100,
            "original_aggregation_kind": "weighted_avg",
            "original_scale_min": _num(orig_min),
            "original_scale_max": _num(orig_max),
        }
        return ir

    raw_total = sum(float(d.get("max_score") or 0) for d in dims)
    if raw_total > 0 and not math.isclose(raw_total, 100.0):
        scaled_maxes = _proportional_100_maxes([float(d.get("max_score") or 0) for d in dims])
        for d, new_max in zip(dims, scaled_maxes):
            old_max = float(d.get("max_score") or 0)
            d["min_score"] = 0
            d["max_score"] = new_max
            rules = [str(r) for r in (d.get("scoring_rules") or []) if "【百分制" not in str(r)]
            note = f"【百分制换算】原维度满分 {_num(old_max)} 分（原总分 {_num(raw_total)} 分），已按百分制等比折算为满分 {_num(new_max)} 分（总分 100 分）。"
            rules.append(note)
            d["scoring_rules"] = rules
        ir["aggregation"] = {
            "kind": "sum",
            "max_total": 100,
            "scale_min": 0,
            "scale_max": 100,
            "original_scale_max": _num(raw_total),
        }
    elif raw_total > 0:
        ir["aggregation"] = {
            "kind": "sum",
            "max_total": 100,
            "scale_min": 0,
            "scale_max": 100,
            **({"original_aggregation_kind": agg["original_aggregation_kind"]} if "original_aggregation_kind" in agg else {}),
            **({"original_scale_min": agg["original_scale_min"]} if "original_scale_min" in agg else {}),
            **({"original_scale_max": agg["original_scale_max"]} if "original_scale_max" in agg else {}),
        }
    return ir


def reallocate_active_dimensions_to_100(
    rubric_ir: dict[str, Any],
    active_ids: list[str] | tuple[str, ...],
) -> dict[str, Any]:
    """Ensure active dimensions strictly sum to 100 and move excluded items out."""
    if not isinstance(rubric_ir, dict) or not active_ids:
        return rubric_ir
    dims = rubric_ir.get("dimensions")
    if not isinstance(dims, list) or not dims:
        return rubric_ir
    active_set = {str(x) for x in active_ids if x}
    active_dims = [d for d in dims if isinstance(d, dict) and str(d.get("id") or "") in active_set]
    if not active_dims or len(active_dims) == len(dims):
        return rubric_ir
    excluded = list(rubric_ir.get("excluded_dimensions") or [])
    seen_ex = {str(e.get("id") or "") for e in excluded if isinstance(e, Mapping)}
    for d in dims:
        did = str(d.get("id") or "")
        if did and did not in active_set and did not in seen_ex:
            excluded.append({
                "id": did,
                "name": str(d.get("name") or did),
                "reason": "当前任务形态或挂载技能不涉及（已在创建前排除并重分配总分）",
            })
            seen_ex.add(did)
    active_sum = sum(float(d.get("max_score") or 0) for d in active_dims)
    if not math.isclose(active_sum, 100.0):
        raw_vals = [
            float(d.get("weight") or d.get("max_score") or 1.0)
            for d in active_dims
        ]
        safe_vals = [v if v > 0 else 1.0 for v in raw_vals]
        w_sum = sum(safe_vals) or 1.0
        allocs = _proportional_100_maxes(safe_vals)
        for d, alloc, raw_v in zip(active_dims, allocs, safe_vals):
            d["min_score"] = 0
            d["max_score"] = alloc
            d["weight"] = _num(round(raw_v / w_sum, 6))
            rules = [str(r) for r in (d.get("scoring_rules") or []) if "【百分制" not in str(r)]
            rules.append(
                f"【百分制分类配分】按适用维度重分配后总分 100 分，本项满分 {_num(alloc)} 分，请直接在 0–{_num(alloc)} 分区间内打分。"
            )
            d["scoring_rules"] = rules
    rubric_ir["dimensions"] = active_dims
    rubric_ir["excluded_dimensions"] = excluded
    agg = dict(rubric_ir.get("aggregation") or {})
    rubric_ir["aggregation"] = {
        **agg,
        "kind": "sum",
        "max_total": 100,
        "scale_min": 0,
        "scale_max": 100,
    }
    return rubric_ir


def _extract_unmapped_skills(rubric_ir: Mapping[str, Any], plugin_skills: list[str] | None) -> list[str]:
    if not plugin_skills:
        return []
    known = set(plugin_skills)
    mappings = rubric_ir.get("skill_mappings") or {}
    unmapped: list[str] = []
    seen: set[str] = set()
    for dim in rubric_ir.get("dimensions") or []:
        for skill in dim.get("applicable_skills") or []:
            mapped = mappings.get(skill, skill)
            if mapped not in known and skill not in seen:
                seen.add(skill)
                unmapped.append(skill)
    return unmapped


def _upgrade_v1_to_v2(payload: Mapping[str, Any], *, raw_sha: str) -> dict[str, Any]:
    dims = []
    for idx, item in enumerate(payload.get("dimensions") or [], start=1):
        max_score = item["max_score"]
        dims.append(
            {
                "id": str(item.get("id") or f"d{idx:02d}"),
                "name": str(item["name"]).strip(),
                "definition": str(item.get("definition") or ""),
                "min_score": _num(item.get("min_score", 0)),
                "max_score": _num(max_score),
                "weight": item.get("weight"),
                "applicability": item.get("applicability", "always"),
                "requires_trace": bool(item.get("requires_trace", False)),
                "applicable_skills": list(item.get("applicable_skills") or []),
                "scoring_rules": list(item.get("scoring_rules") or []),
            }
        )
    max_total = _num(sum(float(d["max_score"]) for d in dims))
    return _normalize_to_100_scale({
        "schema_version": RUBRIC_SCHEMA_V2,
        "rubric_id": str(payload.get("rubric_id") or f"rubric_{raw_sha[:16]}"),
        "revision": str(payload.get("revision") or raw_sha),
        "parse_mode": "deterministic",
        "parser_model_ref": None,
        "aggregation": {"kind": "sum", "max_total": max_total, "scale_min": 0, "scale_max": max_total},
        "dimensions": dims,
        "excluded_dimensions": [],
        "gates": list(payload.get("gates") or []),
        "forbidden_terms": list(payload.get("forbidden_terms") or []),
        "programmatic_checks": list(payload.get("programmatic_checks") or []),
        "skill_mappings": dict(payload.get("skill_mappings") or {}),
        "major_error_rules": list(payload.get("major_error_rules") or []),
        "required_checks": list(payload.get("required_checks") or []),
    })


def _normalize_v2_dict(
    payload: Mapping[str, Any],
    *,
    raw_sha: str,
    parse_mode: str,
    parser_model_ref: str | None,
) -> dict[str, Any]:
    dims_raw = payload.get("dimensions")
    if not isinstance(dims_raw, list) or not dims_raw:
        raise LabError("RUBRIC_INVALID", "Rubric IR 缺少维度列表")
    dims = []
    for idx, item in enumerate(dims_raw, start=1):
        if not isinstance(item, Mapping) or not item.get("name"):
            raise LabError("RUBRIC_INVALID", f"维度 {idx} 格式无效")
        did = str(item.get("id") or f"d{idx:02d}").strip()
        min_s = item.get("min_score", 0)
        max_s = item.get("max_score", 5)
        dims.append(
            {
                "id": did,
                "name": str(item["name"]).strip(),
                "definition": str(item.get("definition") or ""),
                "min_score": _num(min_s),
                "max_score": _num(max_s),
                "weight": _num(item["weight"]) if item.get("weight") is not None else None,
                "applicability": str(item.get("applicability") or "always"),
                "requires_trace": bool(item.get("requires_trace", did in _TRACE_DIM_IDS)),
                "applicable_skills": [str(s).strip() for s in (item.get("applicable_skills") or []) if str(s).strip()],
                "scoring_rules": [str(r) for r in (item.get("scoring_rules") or [])],
            }
        )
    agg_in = payload.get("aggregation") if isinstance(payload.get("aggregation"), Mapping) else {}
    kind = str(agg_in.get("kind") or "sum")
    if kind == "sum":
        max_total = _num(sum(float(d["max_score"]) for d in dims))
        agg = {
            "kind": "sum",
            "max_total": max_total,
            "scale_min": _num(agg_in.get("scale_min", 0)),
            "scale_max": _num(agg_in.get("scale_max", max_total)),
        }
    else:
        agg = {
            "kind": kind,
            "scale_min": _num(agg_in.get("scale_min", min(d["min_score"] for d in dims))),
            "scale_max": _num(agg_in.get("scale_max", max(d["max_score"] for d in dims))),
        }
    revision = raw_sha if parse_mode == "llm_draft" else str(payload.get("revision") or raw_sha)
    return _normalize_to_100_scale({
        "schema_version": RUBRIC_SCHEMA_V2,
        "rubric_id": str(payload.get("rubric_id") or f"rubric_{raw_sha[:16]}"),
        "revision": revision,
        "raw_source_sha256": raw_sha,
        "parse_mode": parse_mode,
        "parser_model_ref": parser_model_ref,
        "aggregation": agg,
        "dimensions": dims,
        "excluded_dimensions": [dict(e) for e in (payload.get("excluded_dimensions") or []) if isinstance(e, Mapping)],
        "gates": [dict(g) for g in (payload.get("gates") or []) if isinstance(g, Mapping)],
        "forbidden_terms": [str(t).strip() for t in (payload.get("forbidden_terms") or []) if str(t).strip()],
        "programmatic_checks": [dict(c) for c in (payload.get("programmatic_checks") or []) if isinstance(c, Mapping)],
        "skill_mappings": {str(k): str(v) for k, v in (payload.get("skill_mappings") or {}).items()},
        "major_error_rules": [str(r).strip() for r in (payload.get("major_error_rules") or []) if str(r).strip()],
        "required_checks": [str(c).strip() for c in (payload.get("required_checks") or []) if str(c).strip()],
    })


def _try_parse_json(value: Any) -> tuple[dict[str, Any], str] | None:
    if isinstance(value, Mapping):
        raw_sha = _sha256_canonical(value)
        obj = value
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped.startswith("{"):
            return None
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            return None
        if not isinstance(obj, Mapping):
            return None
        raw_sha = _sha256_text(value)
    else:
        return None
    sv = obj.get("schema_version")
    if sv == RUBRIC_SCHEMA_V1 and isinstance(obj.get("dimensions"), list) and obj["dimensions"]:
        return _upgrade_v1_to_v2(obj, raw_sha=raw_sha), raw_sha
    if sv in (RUBRIC_SCHEMA_V2, 2) and isinstance(obj.get("dimensions"), list) and obj["dimensions"]:
        return _normalize_v2_dict(obj, raw_sha=raw_sha, parse_mode="deterministic", parser_model_ref=None), raw_sha
    return None


def _try_parse_business_markdown(text: str) -> dict[str, Any] | None:
    sections = list(re.finditer(r"(?m)^##\s+(.+?)\s*$", text))
    detail = next((i for i, m in enumerate(sections) if "评价细则" in m.group(1)), None)
    gate = next((i for i, m in enumerate(sections) if "门禁" in m.group(1)), None)
    if detail is None or gate is None or detail == gate:
        return None

    def section(idx: int) -> str:
        return text[sections[idx].start() : sections[idx + 1].start() if idx + 1 < len(sections) else len(text)].strip()

    detail_text, gate_text = section(detail), section(gate)
    gate_names = re.findall(r"(?m)^\s*[-*]\s+\*\*([^*\n]*门禁)\*\*", gate_text)
    if not gate_names or len(set(gate_names)) != len(gate_names):
        return None
    headings = list(re.finditer(r"(?m)^###\s+(\d+)\.\s*(.+?)\s*[（(]\s*(\d+(?:\.\d+)?)\s*分\s*[）)]\s*$", detail_text))
    if not headings or [int(h.group(1)) for h in headings] != list(range(1, len(headings) + 1)):
        return None
    dims = []
    for idx, heading in enumerate(headings):
        block = detail_text[heading.end() : headings[idx + 1].start() if idx + 1 < len(headings) else len(detail_text)].strip()
        rows = []
        for line in block.splitlines():
            if not line.strip().startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 3 and re.fullmatch(r"\d+(?:\.\d+)?", cells[1]):
                rows.append(float(cells[1]))
        maximum = float(heading.group(3))
        if not rows or not math.isclose(sum(rows), maximum):
            return None
        dims.append(
            {
                "id": f"d{idx + 1:02d}",
                "name": heading.group(2).strip(),
                "definition": "",
                "min_score": 0,
                "max_score": _num(maximum),
                "weight": None,
                "applicability": "always",
                "requires_trace": False,
                "applicable_skills": [],
                "scoring_rules": [block],
            }
        )
    raw_sha = _sha256_text(text)
    max_total = _num(sum(float(d["max_score"]) for d in dims))
    return _normalize_to_100_scale({
        "schema_version": RUBRIC_SCHEMA_V2,
        "rubric_id": f"business-{raw_sha[:16]}",
        "revision": raw_sha,
        "parse_mode": "deterministic",
        "parser_model_ref": None,
        "aggregation": {"kind": "sum", "max_total": max_total, "scale_min": 0, "scale_max": max_total},
        "dimensions": dims,
        "excluded_dimensions": [],
        "gates": [{"gate_id": f"g{i:02d}", "name": g, "checker_type": "llm_gate"} for i, g in enumerate(gate_names, 1)],
        "forbidden_terms": [],
        "programmatic_checks": [],
        "skill_mappings": {},
        "major_error_rules": [gate_text],
        "required_checks": [],
    })


def _try_parse_standard_markdown(text: str) -> dict[str, Any] | None:
    if not (
        re.search(r"(?m)^\s*schema_version\s*[:：]\s*workswarm\.task-rubric\.v1\s*$", text)
        and re.search(r"(?m)^\s*\|\s*维度\s*\|\s*满分\s*\|\s*评分规则\s*\|", text)
    ):
        return None
    meta = dict(re.findall(r"(?m)^\s*(schema_version|rubric_id|revision)\s*[:：]\s*(.+?)\s*$", text))
    dims = []
    in_table = False
    major_rules: list[str] = []
    in_major = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            in_table = False
            in_major = "重大错误规则" in line
            continue
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if cells[:3] == ["维度", "满分", "评分规则"]:
                in_table = True
                continue
            if in_table and all(set(c) <= set("-: ") and c for c in cells):
                continue
            if in_table and len(cells) >= 3:
                dims.append(
                    {
                        "id": f"md{len(dims) + 1:02d}",
                        "name": cells[0],
                        "definition": cells[3] if len(cells) > 3 else "",
                        "min_score": 0,
                        "max_score": _num(float(cells[1])),
                        "weight": None,
                        "applicability": "always",
                        "requires_trace": False,
                        "applicable_skills": [],
                        "scoring_rules": [p.strip() for p in re.split(r"[；;]", cells[2]) if p.strip()],
                    }
                )
            continue
        if in_major and re.match(r"^[-*]\s+(.+)$", line):
            major_rules.append(re.sub(r"^[-*]\s+", "", line).strip())
    if not dims:
        return None
    raw_sha = _sha256_text(text)
    max_total = _num(sum(float(d["max_score"]) for d in dims))
    return _normalize_to_100_scale({
        "schema_version": RUBRIC_SCHEMA_V2,
        "rubric_id": meta.get("rubric_id") or f"md_{raw_sha[:16]}",
        "revision": meta.get("revision") or raw_sha,
        "parse_mode": "deterministic",
        "parser_model_ref": None,
        "aggregation": {"kind": "sum", "max_total": max_total, "scale_min": 0, "scale_max": max_total},
        "dimensions": dims,
        "excluded_dimensions": [],
        "gates": [],
        "forbidden_terms": [],
        "programmatic_checks": [],
        "skill_mappings": {},
        "major_error_rules": major_rules,
        "required_checks": [],
    })


def _try_parse_overview_table_markdown(text: str) -> dict[str, Any] | None:
    """Parse structured Markdown criteria with a dimension/weight overview table (e.g., CMA 13-dim rubric)."""
    # Split top-level H2 sections to isolate overview vs excluded sections
    h2_matches = list(re.finditer(r"(?m)^##\s+(.+?)\s*$", text))
    excluded_text = ""
    for idx, match in enumerate(h2_matches):
        heading = match.group(1)
        if any(tok in heading for tok in ("不适用", "排除")):
            end = h2_matches[idx + 1].start() if idx + 1 < len(h2_matches) else len(text)
            excluded_text += "\n" + text[match.start() : end]

    # Find dimension overview table (has 维度 + 权重 columns)
    lines = text.splitlines()
    table_rows: list[list[str]] = []
    header_cols: list[str] | None = None
    in_table = False
    for line in lines:
        s = line.strip()
        if not s.startswith("|"):
            if in_table and table_rows:
                break
            in_table = False
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if not in_table:
            if any("维度" in c for c in cells) and any("权重" in c for c in cells):
                header_cols = cells
                in_table = True
            continue
        if all(set(c) <= set("-: ") and c for c in cells):
            continue
        if header_cols and len(cells) >= len(header_cols):
            table_rows.append(cells)

    if not header_cols or not table_rows:
        return None

    def _col(keywords: tuple[str, ...]) -> int | None:
        for i, col in enumerate(header_cols or []):
            if any(k in col for k in keywords):
                return i
        return None

    id_col = _col(("标识", "id", "ID"))
    name_col = _col(("中文名", "名称", "维度名"))
    if name_col is None:
        name_col = next((i for i, c in enumerate(header_cols) if "维度" in c and i != id_col), None)
    weight_col = _col(("权重",))
    cat_col = _col(("类别", "类型", "分组", "适用"))
    if weight_col is None or (id_col is None and name_col is None):
        return None

    # Parse scale from document header (e.g., "1–5 分" or "1-5分")
    scale_match = re.search(r"(\d+)\s*[–—\-~至]\s*(\d+)\s*分", text[:1500])
    scale_min = int(scale_match.group(1)) if scale_match else 1
    scale_max = int(scale_match.group(2)) if scale_match else 5

    # Extract per-dimension H3 blocks for description, applicable_skills, and scoring rules
    h3_matches = list(re.finditer(r"(?m)^###\s+(.+?)\s*$", text))
    h3_blocks: dict[str, str] = {}
    for idx, match in enumerate(h3_matches):
        end = h3_matches[idx + 1].start() if idx + 1 < len(h3_matches) else len(text)
        block = text[match.start() : end].strip()
        code_ids = re.findall(r"`([A-Za-z0-9_.-]+)`", match.group(1))
        for cid in code_ids:
            h3_blocks[cid] = block
        h3_blocks[match.group(1).strip()] = block

    dimensions = []
    for idx, cells in enumerate(table_rows, start=1):
        raw_id = cells[id_col].strip("` ") if id_col is not None else f"d{idx:02d}"
        raw_name = cells[name_col].strip("` ") if name_col is not None else raw_id
        raw_weight_cell = cells[weight_col]
        weight_str = re.sub(r"[^0-9.]", "", raw_weight_cell)
        if not weight_str:
            continue
        weight = float(weight_str)
        if ("%" in raw_weight_cell or "％" in raw_weight_cell) and weight > 1.0:
            weight = round(weight / 100.0, 6)
        category = cells[cat_col] if cat_col is not None and cat_col < len(cells) else ""
        is_report_only = raw_id.startswith("report_") or "仅报告" in category or "报告类" in category
        applicability = "report_only" if is_report_only else "always"

        block = h3_blocks.get(raw_id, "")
        definition = ""
        applicable_skills: list[str] = []
        rules: list[str] = []
        if block:
            m_desc = re.search(r"(?m)^\s*[-*]\s+\*\*说明\*\*\s*[:：]\s*(.+)$", block)
            if m_desc:
                definition = m_desc.group(1).strip()
            m_skills = re.search(r"(?m)^\s*[-*]\s+\*\*适用技能\*\*\s*[:：]\s*(.+)$", block)
            if m_skills:
                applicable_skills = re.findall(r"`([A-Za-z0-9_.-]+)`", m_skills.group(1))
            rules.append(block)

        dimensions.append(
            {
                "id": raw_id,
                "name": raw_name,
                "definition": definition,
                "min_score": scale_min,
                "max_score": scale_max,
                "weight": _num(weight),
                "applicability": applicability,
                "requires_trace": raw_id in _TRACE_DIM_IDS,
                "applicable_skills": applicable_skills,
                "scoring_rules": rules or [f"按 {scale_min}-{scale_max} 分制评定 {raw_name}"],
            }
        )

    if not dimensions:
        return None

    # Normalize percentage weights (e.g. column "权重(%)" with plain numbers summing to ~100)
    numeric_weights = [float(d["weight"]) for d in dimensions if isinstance(d.get("weight"), (int, float))]
    if (
        len(numeric_weights) == len(dimensions)
        and any(w > 1.0 for w in numeric_weights)
        and 95.0 <= sum(numeric_weights) <= 105.0
    ):
        for d in dimensions:
            d["weight"] = _num(round(float(d["weight"]) / 100.0, 6))

    # Extract excluded dimensions from "## 不适用..." table
    excluded_dimensions: list[dict[str, str]] = []
    if excluded_text:
        for line in excluded_text.splitlines():
            s = line.strip()
            if not s.startswith("|"):
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) < 2 or all(set(c) <= set("-: ") and c for c in cells) or "维度" in cells[0]:
                continue
            cid_match = re.search(r"`([A-Za-z0-9_.-]+)`", cells[0])
            eid = cid_match.group(1) if cid_match else cells[0]
            excluded_dimensions.append({"id": eid, "name": cells[0], "reason": cells[1]})

    # Extract forbidden terms from "内置违规词表" fenced block
    forbidden_terms: list[str] = []
    m_forb = re.search(r"\*\*内置违规词表\*\*[\s\S]*?```[^\n]*\n([\s\S]*?)```", text)
    if m_forb:
        raw_terms = re.split(r"[、,，\n]+", m_forb.group(1))
        forbidden_terms = [t.strip() for t in raw_terms if t.strip()]

    # Keep gates=[] here; Track A deterministically synthesizes the unique
    # forbidden_terms gate from non-empty forbidden_terms without causing LLM GATE_MISSING.
    gates: list[dict[str, Any]] = []

    raw_sha = _sha256_text(text)
    return _normalize_to_100_scale({
        "schema_version": RUBRIC_SCHEMA_V2,
        "rubric_id": f"md_weighted_{raw_sha[:16]}",
        "revision": raw_sha,
        "parse_mode": "deterministic",
        "parser_model_ref": None,
        "aggregation": {"kind": "weighted_avg", "scale_min": scale_min, "scale_max": scale_max},
        "dimensions": dimensions,
        "excluded_dimensions": excluded_dimensions,
        "gates": gates,
        "forbidden_terms": forbidden_terms,
        "programmatic_checks": [],
        "skill_mappings": {},
        "major_error_rules": ["命中违规红线词或严重金融合规违规即整体判不合格"] if forbidden_terms else [],
        "required_checks": [],
    })


_SLASH_SCORE_RE = re.compile(r"^(.+?)\s*[／/]\s*(\d+(?:\.\d+)?)\s*分?$")
_SCORE_CELL_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*分?$")
_SUMMARY_ROW_RE = re.compile(r"^(?:总分|合计|小计|总计|满分|total|sum|overall)$", re.IGNORECASE)
_MAJOR_HEADING_KEYWORDS = ("底线", "红线", "门禁", "重大错误", "一票否决", "否决")
_MAJOR_PARA_KEYWORDS = ("直接判", "一票否决", "重大事实错误", "重大问题", "结论按顺序判定", "报告未交付")
_CHECKLIST_HEADER_KEYWORDS = ("核对", "交付要求", "题目", "检查项", "必检", "checklist", "requirement")
_NAME_COL_KEYWORDS = ("评价项", "评价维度", "评分维度", "评分项", "维度", "指标", "项目", "dimension", "criterion", "item")
_SCORE_COL_KEYWORDS = ("满分", "分值", "配分", "最高分", "max", "points", "score")
_SCORE_COL_EXCLUDE = ("总分", "得分", "实得", "total", "earned", "标准", "细则", "说明")


def _strip_md_inline(cell: str) -> str:
    return re.sub(r"[*_`]+", "", cell).strip()


def _parse_slash_score(cell: str) -> tuple[str, float | int] | None:
    cleaned = _strip_md_inline(cell)
    m = _SLASH_SCORE_RE.fullmatch(cleaned)
    if not m:
        return None
    name = m.group(1).strip()
    if not name or _SUMMARY_ROW_RE.fullmatch(name):
        return None
    score = float(m.group(2))
    if score <= 0:
        return None
    return name, _num(score)


def _extract_markdown_tables(text: str) -> list[tuple[list[str], list[list[str]]]]:
    tables: list[tuple[list[str], list[list[str]]]] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("|") and i + 1 < len(lines):
            sep = lines[i + 1].strip()
            sep_cells = [c.strip() for c in sep.strip("|").split("|")] if sep.startswith("|") else []
            if sep_cells and all(c and set(c) <= set("-: ") for c in sep_cells):
                header = [c.strip() for c in s.strip("|").split("|")]
                rows: list[list[str]] = []
                i += 2
                while i < len(lines) and lines[i].strip().startswith("|"):
                    row_cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                    if row_cells and not all(c and set(c) <= set("-: ") for c in row_cells):
                        rows.append(row_cells)
                    i += 1
                tables.append((header, rows))
                continue
        i += 1
    return tables


def _extract_major_rules_and_tiers(text: str) -> tuple[list[str], str]:
    rules: list[str] = []
    seen: set[str] = set()
    tier_note = ""
    sections = list(re.finditer(r"(?m)^#{2,3}\s+(.+?)\s*$", text))
    for idx, match in enumerate(sections):
        heading = match.group(1)
        if any(k in heading for k in _MAJOR_HEADING_KEYWORDS):
            end = sections[idx + 1].start() if idx + 1 < len(sections) else len(text)
            body = text[match.end() : end]
            for para in re.split(r"\n\s*\n", body):
                cleaned = " ".join(
                    line.strip() for line in para.splitlines()
                    if line.strip() and not line.strip().startswith("|")
                )
                if cleaned and cleaned not in seen:
                    seen.add(cleaned)
                    rules.append(cleaned)
    for para in re.split(r"\n\s*\n", text):
        cleaned = " ".join(
            line.strip() for line in para.splitlines()
            if line.strip() and not line.strip().startswith(("|", "#", ">"))
        )
        if not cleaned:
            continue
        if not tier_note and any(k in cleaned for k in ("统一选档", "评分档", "四档选分", "选分", "分档")):
            tier_note = _strip_md_inline(cleaned)
        if any(k in cleaned for k in _MAJOR_PARA_KEYWORDS) and cleaned not in seen:
            seen.add(cleaned)
            rules.append(cleaned)
    return rules, tier_note


def _try_parse_slash_table_markdown(text: str) -> dict[str, Any] | None:
    """Parse generic Markdown rubrics with `<dim>／<score>` or `<dim>/<score>` rows or headers."""
    tables = _extract_markdown_tables(text)
    if not tables:
        return None

    major_rules, tier_note = _extract_major_rules_and_tiers(text)
    dims: list[dict[str, Any]] = []

    # Strategy A: Row-based slash-score table (e.g. | **维度／25** | 说明 |)
    for _header, rows in tables:
        matched_rows: list[tuple[str, float | int, list[str]]] = []
        for row in rows:
            if not row:
                continue
            parsed = _parse_slash_score(row[0])
            if parsed is not None:
                matched_rows.append((parsed[0], parsed[1], row[1:]))
        if len(matched_rows) >= 2:
            for idx, (name, max_score, rest) in enumerate(matched_rows, start=1):
                detail_parts = [_strip_md_inline(c) for c in rest if _strip_md_inline(c)]
                definition = detail_parts[0] if detail_parts else ""
                scoring_rules = list(detail_parts)
                if tier_note:
                    scoring_rules.append(tier_note)
                dims.append(
                    {
                        "id": f"d{idx:02d}",
                        "name": name,
                        "definition": definition,
                        "min_score": 0,
                        "max_score": max_score,
                        "weight": None,
                        "applicability": "always",
                        "requires_trace": False,
                        "applicable_skills": [],
                        "scoring_rules": scoring_rules or [f"满分 {max_score} 分"],
                    }
                )
            break

    # Strategy B: Header-based slash-score table (e.g. | 对象 | 维度A／25 | 维度B／25 | 总分／100 |)
    if not dims:
        detail_lookup: dict[str, list[str]] = {}
        for _header, rows in tables:
            for row in rows:
                if len(row) >= 2:
                    key = _strip_md_inline(row[0])
                    if key and key not in detail_lookup:
                        parts = [_strip_md_inline(c) for c in row[1:] if _strip_md_inline(c)]
                        if parts:
                            detail_lookup[key] = parts
        for header, _rows in tables:
            matched_cols = [p for cell in header if (p := _parse_slash_score(cell)) is not None]
            if len(matched_cols) >= 2:
                for idx, (name, max_score) in enumerate(matched_cols, start=1):
                    details = detail_lookup.get(name, [])
                    definition = details[0] if details else ""
                    scoring_rules = list(details)
                    if tier_note:
                        scoring_rules.append(tier_note)
                    dims.append(
                        {
                            "id": f"d{idx:02d}",
                            "name": name,
                            "definition": definition,
                            "min_score": 0,
                            "max_score": max_score,
                            "weight": None,
                            "applicability": "always",
                            "requires_trace": False,
                            "applicable_skills": [],
                            "scoring_rules": scoring_rules or [f"满分 {max_score} 分"],
                        }
                    )
                break

    # Strategy C: Generic multi-column scoring table (e.g. | 评价项 | 满分 | 满分标准 |)
    if not dims:
        for header, rows in tables:
            lower_hdr = [_strip_md_inline(h).lower() for h in header]
            name_col = next(
                (i for i, h in enumerate(lower_hdr) if any(k in h for k in _NAME_COL_KEYWORDS)),
                None,
            )
            score_col = next(
                (
                    i
                    for i, h in enumerate(lower_hdr)
                    if i != name_col
                    and any(k in h for k in _SCORE_COL_KEYWORDS)
                    and not any(ex in h for ex in _SCORE_COL_EXCLUDE)
                ),
                None,
            )
            if name_col is None or score_col is None:
                continue
            matched_mc: list[tuple[str, float | int, list[str]]] = []
            for row in rows:
                if max(name_col, score_col) >= len(row):
                    continue
                name = _strip_md_inline(row[name_col])
                if not name or _SUMMARY_ROW_RE.fullmatch(name):
                    continue
                score_match = _SCORE_CELL_RE.fullmatch(_strip_md_inline(row[score_col]))
                if not score_match:
                    continue
                score_val = float(score_match.group(1))
                if score_val <= 0:
                    continue
                rest = [row[j] for j in range(len(row)) if j not in (name_col, score_col)]
                matched_mc.append((name, _num(score_val), rest))
            if len(matched_mc) >= 2:
                for idx, (name, max_score, rest) in enumerate(matched_mc, start=1):
                    detail_parts = [_strip_md_inline(c) for c in rest if _strip_md_inline(c)]
                    definition = detail_parts[0] if detail_parts else ""
                    scoring_rules = list(detail_parts)
                    if tier_note:
                        scoring_rules.append(tier_note)
                    dims.append(
                        {
                            "id": f"d{idx:02d}",
                            "name": name,
                            "definition": definition,
                            "min_score": 0,
                            "max_score": max_score,
                            "weight": None,
                            "applicability": "always",
                            "requires_trace": False,
                            "applicable_skills": [],
                            "scoring_rules": scoring_rules or [f"满分 {max_score} 分"],
                        }
                    )
                break

    if not dims:
        return None

    # Preserve non-primary checklist/per-item tables (e.g. "## 二 每题快速核对")
    dim_names = {d["name"] for d in dims}
    seen_rules = set(major_rules)
    for header, rows in tables:
        hdr_joined = " ".join(_strip_md_inline(h).lower() for h in header)
        if not any(k in hdr_joined for k in _CHECKLIST_HEADER_KEYWORDS):
            continue
        if any(_parse_slash_score(c) is not None for c in header):
            continue
        for row in rows:
            if len(row) < 2:
                continue
            first = _strip_md_inline(row[0])
            if not first or first in dim_names or _SUMMARY_ROW_RE.fullmatch(first):
                continue
            rest_txt = "；".join(_strip_md_inline(c) for c in row[1:] if _strip_md_inline(c))
            if not rest_txt:
                continue
            note = f"【逐项核对】{first}：{rest_txt}"
            if note not in seen_rules:
                seen_rules.add(note)
                major_rules.append(note)

    # Extract explicit gate definitions (bullets ending with 门禁, or bottom-line/conclusion gate)
    gates: list[dict[str, Any]] = []
    explicit_gates = re.findall(r"(?m)^\s*[-*]\s+\*\*([^*\n]*门禁)\*\*", text)
    seen_gnames: set[str] = set()
    for gname in explicit_gates:
        gname = gname.strip()
        if gname and gname not in seen_gnames:
            seen_gnames.add(gname)
            gates.append({"gate_id": f"g{len(gates) + 1:02d}", "name": gname, "checker_type": "llm_gate"})
    if not gates and any(
        any(k in r for k in ("直接判", "一票否决", "重大错误", "重大问题", "结论按顺序判定", "不通过", "不可用"))
        for r in major_rules
    ):
        gates.append({"gate_id": "g01", "name": "底线与结论分级门禁", "checker_type": "llm_gate"})

    raw_sha = _sha256_text(text)
    max_total = _num(sum(float(d["max_score"]) for d in dims))
    return _normalize_to_100_scale({
        "schema_version": RUBRIC_SCHEMA_V2,
        "rubric_id": f"md_slash_{raw_sha[:16]}",
        "revision": raw_sha,
        "raw_source_sha256": raw_sha,
        "parse_mode": "deterministic",
        "parser_model_ref": None,
        "aggregation": {"kind": "sum", "max_total": max_total, "scale_min": 0, "scale_max": max_total},
        "dimensions": dims,
        "excluded_dimensions": [],
        "gates": gates,
        "forbidden_terms": [],
        "programmatic_checks": [],
        "skill_mappings": {},
        "major_error_rules": major_rules,
        "required_checks": [],
    })


def parse_rubric_deterministic(content: Any, *, format: str = "auto") -> tuple[dict[str, Any], str] | None:
    """Attempt L1 deterministic parsing without calling any model."""
    fmt = str(format or "auto").lower()
    if fmt in ("auto", "json"):
        parsed_json = _try_parse_json(content)
        if parsed_json is not None:
            return parsed_json
        if fmt == "json":
            return None

    if not isinstance(content, str) or not content.strip():
        return None
    raw_sha = _sha256_text(content)
    if fmt in ("auto", "business_markdown"):
        biz = _try_parse_business_markdown(content)
        if biz is not None:
            return biz, raw_sha
        if fmt == "business_markdown":
            return None
    if fmt in ("auto", "markdown"):
        std = _try_parse_standard_markdown(content)
        if std is not None:
            return std, raw_sha
        overview = _try_parse_overview_table_markdown(content)
        if overview is not None:
            return overview, raw_sha
        slash_tbl = _try_parse_slash_table_markdown(content)
        if slash_tbl is not None:
            return slash_tbl, raw_sha
    return None


def parse_rubric(
    content: Any,
    *,
    format: str = "auto",
    model_ref: str | None = None,
    plugin_skills: list[str] | None = None,
    llm_parser: Callable[..., Mapping[str, Any]] | None = None,
    revision_prompt: str | None = None,
    current_rubric_ir: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Parse rubric content via L1 deterministic parser or L2 controlled LLM draft/revision."""
    rev_text = str(revision_prompt or "").strip()
    is_revision = bool(rev_text)

    if not is_revision:
        det = parse_rubric_deterministic(content, format=format)
        if det is not None:
            rubric_ir, raw_sha = det
            ir_sha = _sha256_canonical(rubric_ir)
            return {
                "parse_mode": "deterministic",
                "parser_model_ref": None,
                "raw_source_sha256": raw_sha,
                "rubric_ir_sha256": ir_sha,
                "requires_confirmation": False,
                "unmapped_skills": _extract_unmapped_skills(rubric_ir, plugin_skills),
                "rubric_ir": rubric_ir,
            }

    content_str = str(content or "")
    has_text = bool(content_str.strip())
    has_ir = isinstance(current_rubric_ir, Mapping) and bool(current_rubric_ir)
    if not has_text and not (is_revision and has_ir):
        raise LabError("RUBRIC_INVALID", "评价标准内容不能为空")
    if not isinstance(model_ref, str) or not model_ref.strip():
        msg = "请先在步骤 ① 选择评价模型，再发起评分标准二次修改" if is_revision else "自由文本评价标准归一化需要先选择评价模型 (model_ref)"
        raise LabError("MODEL_REQUIRED", msg)
    if llm_parser is None:
        raise LabError("RUBRIC_PARSE_UNAVAILABLE", "当前环境未配置自由文本评价标准 LLM 归一化服务")

    import inspect

    existing_sha = (
        current_rubric_ir.get("raw_source_sha256")
        if isinstance(current_rubric_ir, Mapping)
        else None
    )
    source_basis = content_str if has_text else json.dumps(current_rubric_ir, ensure_ascii=False, sort_keys=True)
    if is_revision and isinstance(existing_sha, str) and len(existing_sha) == 64:
        raw_sha = existing_sha
    else:
        raw_sha = _sha256_text(source_basis)
    sig = inspect.signature(llm_parser)
    params = sig.parameters
    accepts_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if is_revision and (accepts_kw or ("revision_prompt" in params and "current_rubric_ir" in params)):
        draft_raw = llm_parser(
            raw_text=content_str,
            model_ref=model_ref.strip(),
            plugin_skills=list(plugin_skills or []),
            revision_prompt=rev_text,
            current_rubric_ir=dict(current_rubric_ir) if isinstance(current_rubric_ir, Mapping) else None,
        )
    elif is_revision:
        merged_prompt = (
            f"=== 当前分类评分方案 ===\n{json.dumps(current_rubric_ir or {}, ensure_ascii=False, indent=2)}\n\n"
            f"=== 原始标准文本 ===\n{content_str}\n\n"
            f"=== 修改意见 ===\n{rev_text}"
        )
        draft_raw = llm_parser(raw_text=merged_prompt, model_ref=model_ref.strip(), plugin_skills=list(plugin_skills or []))
    else:
        draft_raw = llm_parser(raw_text=content_str, model_ref=model_ref.strip(), plugin_skills=list(plugin_skills or []))

    out_mode = "llm_revised" if is_revision else "llm_draft"
    rubric_ir = _normalize_v2_dict(
        draft_raw,
        raw_sha=raw_sha,
        parse_mode=out_mode,
        parser_model_ref=model_ref.strip(),
    )
    ir_sha = _sha256_canonical(rubric_ir)
    return {
        "parse_mode": out_mode,
        "parser_model_ref": model_ref.strip(),
        "raw_source_sha256": raw_sha,
        "rubric_ir_sha256": ir_sha,
        "requires_confirmation": True,
        **({"revision_prompt": rev_text} if is_revision else {}),
        "unmapped_skills": _extract_unmapped_skills(rubric_ir, plugin_skills),
        "rubric_ir": rubric_ir,
    }


def compute_applicable_dimension_ids(
    rubric_ir: Mapping[str, Any],
    *,
    output_mode: str = "file",
    target_skills: list[str] | tuple[str, ...] = (),
    has_requirement_attachment: bool = True,
) -> list[str]:
    """Deterministic experiment-level applicable_dimension_ids mask matching Track A."""
    reverse_map: dict[str, set[str]] = {}
    for canonical, alias in (rubric_ir.get("skill_mappings") or {}).items():
        reverse_map.setdefault(alias, set()).add(canonical)
        reverse_map.setdefault(canonical, set()).add(alias)
    mapped_targets: set[str] = set()
    for skill in target_skills or ():
        if isinstance(skill, str) and skill.strip():
            s = skill.strip()
            mapped_targets.add(s)
            mapped_targets.update(reverse_map.get(s, ()))

    applicable: list[str] = []
    for dim in rubric_ir.get("dimensions") or []:
        did = str(dim.get("id") or "")
        if not did:
            continue
        app = str(dim.get("applicability") or "always")
        if app == "report_only" and output_mode != "file":
            continue
        if did == "report_requirement_coverage" and not has_requirement_attachment:
            continue
        dim_skills = [s for s in (dim.get("applicable_skills") or []) if isinstance(s, str) and s.strip()]
        if dim_skills:
            if not mapped_targets:
                if app == "optional":
                    continue
            else:
                expanded = set(dim_skills)
                for ds in dim_skills:
                    expanded.update(reverse_map.get(ds, ()))
                if not (expanded & mapped_targets):
                    continue
        applicable.append(did)
    return applicable
