"""Dynamic task rubric normalization (T01).

Supported inputs are structured JSON and the explicitly defined Markdown-v1
table format. Nothing here assumes a global set of dimension names.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from typing import Any, Mapping

from .contracts import Dimension, DimensionScore, InputError, Rubric, ScoreResult

RUBRIC_SCHEMA_VERSION = "workswarm.task-rubric.v1"
RUBRIC_SCHEMA_VERSION_V2 = "workswarm.task-rubric.v2"
_APPLICABILITY_VALUES = frozenset({"always", "report_only", "optional"})
_EVIDENCE_BASIS_VALUES = frozenset({"report_self", "public_knowledge", "benchmark", "trace"})
_PROGRAMMATIC_KINDS = frozenset({"strict_json", "max_chars", "required_channels", "required_headings"})

# Checks a task rubric may require. Evidence kinds from contracts.md §2 are
# included because a rubric may demand them for its own task.
RUBRIC_CHECK_NAMES: tuple[str, ...] = (
    "output_nonempty",
    "source_unchanged",
    "scope_valid",
    "evidence_complete",
    "native_trace",
    "artifact_binding",
    "live_fetch",
    "skill_loaded",
)

_META_KEYS = ("schema_version", "rubric_id", "revision")
_DIMENSION_HEADER = ("维度", "满分", "评分规则")


def load_rubric(value: Any, *, format: str = "json") -> Rubric:
    """Normalize a task rubric.

    ``format`` is ``"json"`` (mapping or JSON text) or ``"markdown"``
    (Markdown-v1). Any structural ambiguity raises ``InputError`` with code
    ``RUBRIC_INVALID``; the loader never falls back to a built-in dimension
    list.
    """
    if format == "json":
        payload, _raw_source = _read_json(value)
    elif format == "markdown":
        payload, _raw_source = _read_markdown(value)
    elif format == "business_markdown":
        payload, _raw_source = _read_business_markdown(value)
    else:
        raise InputError("RUBRIC_INVALID", f"Unsupported rubric format: {format!r}")

    normalized = _validate_payload(payload)
    normalized = _normalize_normalized_payload_to_100(
        normalized, preserve_subitems=(format == "business_markdown")
    )
    if format == "business_markdown":
        normalized["source_document"] = _raw_source
    try:
        raw_digest = (hashlib.sha256(_raw_source.encode('utf-8')).hexdigest()
                      if isinstance(value, str) else _sha256_canonical(payload))
    except (TypeError, ValueError) as exc:
        raise InputError("RUBRIC_INVALID", f"Rubric is not serializable: {exc}") from exc

    agg = normalized.get("aggregation") or {}
    agg_kind = agg.get("kind", "sum")
    scale_min = agg.get("scale_min", 0)
    scale_max = agg.get("scale_max")
    gates_raw = normalized.get("gates") or ()
    if not gates_raw and format == "business_markdown" and normalized["major_error_rules"]:
        gate_names = re.findall(r'(?m)^\s*[-*]\s+\*\*([^*\n]*门禁)\*\*', normalized["major_error_rules"][0])
        gates_raw = tuple(
            {"gate_id": f"g{idx:02d}", "name": gname, "checker_type": "llm_gate"}
            for idx, gname in enumerate(gate_names, start=1)
        )

    return Rubric(
        rubric_id=normalized["rubric_id"],
        revision=normalized["revision"],
        schema_version=normalized["schema_version"],
        dimensions=tuple(
            Dimension(
                id=item["id"],
                name=item["name"],
                definition=item["definition"],
                max_score=item["max_score"],
                scoring_rules=tuple(item["scoring_rules"]),
                min_score=item.get("min_score", 0),
                weight=item.get("weight"),
                applicability=item.get("applicability", "always"),
                requires_trace=bool(item.get("requires_trace", False)),
                applicable_skills=tuple(item.get("applicable_skills", ())),
            )
            for item in normalized["dimensions"]
        ),
        major_error_rules=tuple(normalized["major_error_rules"]),
        required_checks=tuple(normalized["required_checks"]),
        raw_source_sha256=raw_digest,
        normalized_sha256=_sha256_canonical(normalized),
        source_document=(
            _raw_source
            if format in ("business_markdown", "markdown") and isinstance(_raw_source, str) and _raw_source.strip()
            else (
                payload.get("raw_markdown")
                if format == "json" and isinstance(payload, Mapping) and isinstance(payload.get("raw_markdown"), str) and payload.get("raw_markdown").strip()
                else None
            )
        ),
        source_kind="provided_text" if isinstance(value, str) else "structured_object",
        aggregation_kind=agg_kind,
        scale_min=scale_min,
        scale_max=scale_max,
        gates=tuple(dict(g) for g in gates_raw),
        forbidden_terms=tuple(normalized.get("forbidden_terms") or ()),
        programmatic_checks=tuple(dict(c) for c in (normalized.get("programmatic_checks") or ())),
        skill_mappings=dict(normalized.get("skill_mappings") or {}),
        excluded_dimensions=tuple(dict(e) for e in (normalized.get("excluded_dimensions") or ())),
        parse_mode=normalized.get("parse_mode", "deterministic"),
        parser_model_ref=normalized.get("parser_model_ref"),
    )


def _read_business_markdown(value: Any) -> tuple[Mapping[str, Any], str]:
    """Extract explicit numbered dimensions while retaining the complete policy."""
    if not isinstance(value, str) or not value.strip() or len(value.encode('utf-8')) > 256 * 1024:
        raise InputError("RUBRIC_INVALID", "业务量表必须是非空且不超过 256 KiB 的 UTF-8 文本")
    sections = list(re.finditer(r'(?m)^##\s+(.+?)\s*$', value))
    detail = next((i for i, match in enumerate(sections) if '评价细则' in match.group(1)), None)
    gate = next((i for i, match in enumerate(sections) if '门禁' in match.group(1)), None)
    if detail is None or gate is None or detail == gate:
        raise InputError("RUBRIC_INVALID", "业务量表缺少明确的评价细则或质量门禁段落")
    def section(index):
        return value[sections[index].start():sections[index + 1].start() if index + 1 < len(sections) else len(value)].strip()
    detail_text, gate_text = section(detail), section(gate)
    gate_names = re.findall(r'(?m)^\s*[-*]\s+\*\*([^*\n]*门禁)\*\*', gate_text)
    if not gate_names or len(set(gate_names)) != len(gate_names):
        raise InputError("RUBRIC_INVALID", "业务量表缺少明确的门禁条目")
    pattern = r'(?m)^###\s+(\d+)\.\s*(.+?)\s*[（(]\s*(\d+(?:\.\d+)?)\s*分\s*[）)]\s*$'
    headings = list(re.finditer(pattern, detail_text))
    if not headings or [int(h.group(1)) for h in headings] != list(range(1, len(headings) + 1)):
        raise InputError("RUBRIC_INVALID", "业务量表维度标题缺失或编号不连续")
    dimensions = []
    for index, heading in enumerate(headings):
        block = detail_text[heading.end():headings[index + 1].start() if index + 1 < len(headings) else len(detail_text)].strip()
        rows = []
        for line in block.splitlines():
            if not line.strip().startswith('|'): continue
            cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
            if len(cells) >= 3 and re.fullmatch(r'\d+(?:\.\d+)?', cells[1]):
                rows.append(float(cells[1]))
        maximum = float(heading.group(3))
        if not rows or not math.isclose(sum(rows), maximum):
            raise InputError("RUBRIC_INVALID", f"维度 {heading.group(2)} 子项分值无法核对")
        dimensions.append({'id':f'd{index + 1:02d}', 'name':heading.group(2).strip(),
                           'max_score':maximum, 'definition':'', 'scoring_rules':[block]})
    source_hash = hashlib.sha256(value.encode('utf-8')).hexdigest()
    return {'schema_version':RUBRIC_SCHEMA_VERSION, 'rubric_id':f'business-{source_hash[:16]}',
            'revision':source_hash, 'dimensions':dimensions, 'aggregation':{'kind':'sum'},
            'major_error_rules':[gate_text], 'required_checks':[]}, value


def _read_json(value: Any) -> tuple[Mapping[str, Any], str]:
    if isinstance(value, Mapping):
        return value, ""
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise InputError("RUBRIC_INVALID", f"Rubric JSON is invalid: {exc.msg}") from exc
        if not isinstance(parsed, Mapping):
            raise InputError("RUBRIC_INVALID", "Rubric JSON must be an object")
        return parsed, value
    raise InputError("RUBRIC_INVALID", "Rubric must be an object or JSON text")


_SLASH_SCORE_RE = re.compile(r"^(.+?)\s*[／/]\s*(\d+(?:\.\d+)?)\s*分?$")
_SCORE_CELL_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*分?$")
_SUMMARY_ROW_RE = re.compile(r"^(?:总分|合计|小计|总计|满分|total|sum|overall)$", re.IGNORECASE)
_MAJOR_HEADING_KW = ("底线", "红线", "门禁", "重大错误", "一票否决", "否决")
_MAJOR_PARA_KW = ("直接判", "一票否决", "重大事实错误", "重大问题", "结论按顺序判定", "报告未交付")
_CHECKLIST_HEADER_KW = ("核对", "交付要求", "题目", "检查项", "必检", "checklist", "requirement")
_NAME_COL_KW = ("评价项", "评价维度", "评分维度", "评分项", "维度", "指标", "项目", "dimension", "criterion", "item")
_SCORE_COL_KW = ("满分", "分值", "配分", "最高分", "max", "points", "score")
_SCORE_COL_EX = ("总分", "得分", "实得", "total", "earned", "标准", "细则", "说明")


def _strip_md(cell: str) -> str:
    return re.sub(r"[*_`]+", "", cell).strip()


def _parse_slash_score_cell(cell: str) -> tuple[str, int | float] | None:
    m = _SLASH_SCORE_RE.fullmatch(_strip_md(cell))
    if not m:
        return None
    name = m.group(1).strip()
    if not name or _SUMMARY_ROW_RE.fullmatch(name):
        return None
    val = float(m.group(2))
    if val <= 0:
        return None
    return name, (int(val) if val.is_integer() else val)


def _try_read_slash_table_markdown(value: str) -> Mapping[str, Any] | None:
    """Parse generic Markdown tables with `<name>／<score>` or `<name>/<score>` rows/headers."""
    tables: list[tuple[list[str], list[list[str]]]] = []
    lines = value.splitlines()
    idx = 0
    while idx < len(lines):
        s = lines[idx].strip()
        if s.startswith("|") and idx + 1 < len(lines):
            sep = lines[idx + 1].strip()
            sep_cells = [c.strip() for c in sep.strip("|").split("|")] if sep.startswith("|") else []
            if sep_cells and all(c and set(c) <= set("-: ") for c in sep_cells):
                header = [c.strip() for c in s.strip("|").split("|")]
                rows: list[list[str]] = []
                idx += 2
                while idx < len(lines) and lines[idx].strip().startswith("|"):
                    rc = [c.strip() for c in lines[idx].strip().strip("|").split("|")]
                    if rc and not all(c and set(c) <= set("-: ") for c in rc):
                        rows.append(rc)
                    idx += 1
                tables.append((header, rows))
                continue
        idx += 1
    if not tables:
        return None

    major_rules: list[str] = []
    seen_rules: set[str] = set()
    tier_note = ""
    sections = list(re.finditer(r"(?m)^#{2,3}\s+(.+?)\s*$", value))
    for i, match in enumerate(sections):
        if any(k in match.group(1) for k in _MAJOR_HEADING_KW):
            end = sections[i + 1].start() if i + 1 < len(sections) else len(value)
            for para in re.split(r"\n\s*\n", value[match.end() : end]):
                cleaned = " ".join(l.strip() for l in para.splitlines() if l.strip() and not l.strip().startswith("|"))
                if cleaned and cleaned not in seen_rules:
                    seen_rules.add(cleaned)
                    major_rules.append(cleaned)
    for para in re.split(r"\n\s*\n", value):
        cleaned = " ".join(l.strip() for l in para.splitlines() if l.strip() and not l.strip().startswith(("|", "#", ">")))
        if not cleaned:
            continue
        if not tier_note and any(k in cleaned for k in ("统一选档", "评分档", "四档选分", "选分", "分档")):
            tier_note = _strip_md(cleaned)
        if any(k in cleaned for k in _MAJOR_PARA_KW) and cleaned not in seen_rules:
            seen_rules.add(cleaned)
            major_rules.append(cleaned)

    dims: list[dict[str, Any]] = []
    for _header, rows in tables:
        matched = [(p[0], p[1], r[1:]) for r in rows if r and (p := _parse_slash_score_cell(r[0])) is not None]
        if len(matched) >= 2:
            for pos, (name, max_score, rest) in enumerate(matched, start=1):
                parts = [_strip_md(c) for c in rest if _strip_md(c)]
                rules = list(parts) + ([tier_note] if tier_note else [])
                dims.append({
                    "id": f"d{pos:02d}", "name": name, "definition": parts[0] if parts else "",
                    "min_score": 0, "max_score": max_score, "scoring_rules": rules or [f"满分 {max_score} 分"],
                })
            break

    if not dims:
        details_by_name: dict[str, list[str]] = {}
        for _header, rows in tables:
            for r in rows:
                if len(r) >= 2:
                    key = _strip_md(r[0])
                    if key and key not in details_by_name:
                        parts = [_strip_md(c) for c in r[1:] if _strip_md(c)]
                        if parts:
                            details_by_name[key] = parts
        for header, _rows in tables:
            matched_cols = [p for c in header if (p := _parse_slash_score_cell(c)) is not None]
            if len(matched_cols) >= 2:
                for pos, (name, max_score) in enumerate(matched_cols, start=1):
                    parts = details_by_name.get(name, [])
                    rules = list(parts) + ([tier_note] if tier_note else [])
                    dims.append({
                        "id": f"d{pos:02d}", "name": name, "definition": parts[0] if parts else "",
                        "min_score": 0, "max_score": max_score, "scoring_rules": rules or [f"满分 {max_score} 分"],
                    })
                break

    if not dims:
        for header, rows in tables:
            lower_hdr = [_strip_md(h).lower() for h in header]
            name_col = next((i for i, h in enumerate(lower_hdr) if any(k in h for k in _NAME_COL_KW)), None)
            score_col = next(
                (
                    i
                    for i, h in enumerate(lower_hdr)
                    if i != name_col
                    and any(k in h for k in _SCORE_COL_KW)
                    and not any(ex in h for ex in _SCORE_COL_EX)
                ),
                None,
            )
            if name_col is None or score_col is None:
                continue
            matched_mc: list[tuple[str, int | float, list[str]]] = []
            for r in rows:
                if max(name_col, score_col) >= len(r):
                    continue
                name = _strip_md(r[name_col])
                if not name or _SUMMARY_ROW_RE.fullmatch(name):
                    continue
                m = _SCORE_CELL_RE.fullmatch(_strip_md(r[score_col]))
                if not m:
                    continue
                val = float(m.group(1))
                if val <= 0:
                    continue
                rest = [r[j] for j in range(len(r)) if j not in (name_col, score_col)]
                matched_mc.append((name, int(val) if val.is_integer() else val, rest))
            if len(matched_mc) >= 2:
                for pos, (name, max_score, rest) in enumerate(matched_mc, start=1):
                    parts = [_strip_md(c) for c in rest if _strip_md(c)]
                    rules = list(parts) + ([tier_note] if tier_note else [])
                    dims.append({
                        "id": f"d{pos:02d}", "name": name, "definition": parts[0] if parts else "",
                        "min_score": 0, "max_score": max_score, "scoring_rules": rules or [f"满分 {max_score} 分"],
                    })
                break

    if not dims:
        return None

    dim_names = {d["name"] for d in dims}
    for header, rows in tables:
        hdr_joined = " ".join(_strip_md(h).lower() for h in header)
        if not any(k in hdr_joined for k in _CHECKLIST_HEADER_KW):
            continue
        if any(_parse_slash_score_cell(c) is not None for c in header):
            continue
        for r in rows:
            if len(r) < 2:
                continue
            first = _strip_md(r[0])
            if not first or first in dim_names or _SUMMARY_ROW_RE.fullmatch(first):
                continue
            rest_txt = "；".join(_strip_md(c) for c in r[1:] if _strip_md(c))
            if not rest_txt:
                continue
            note = f"【逐项核对】{first}：{rest_txt}"
            if note not in seen_rules:
                seen_rules.add(note)
                major_rules.append(note)

    gates: list[dict[str, Any]] = []
    seen_gnames: set[str] = set()
    for gname in re.findall(r"(?m)^\s*[-*]\s+\*\*([^*\n]*门禁)\*\*", value):
        gname = gname.strip()
        if gname and gname not in seen_gnames:
            seen_gnames.add(gname)
            gates.append({"gate_id": f"g{len(gates) + 1:02d}", "name": gname, "checker_type": "llm_gate"})
    if not gates and any(
        any(k in r for k in ("直接判", "一票否决", "重大错误", "重大问题", "结论按顺序判定", "不通过", "不可用"))
        for r in major_rules
    ):
        gates.append({"gate_id": "g01", "name": "底线与结论分级门禁", "checker_type": "llm_gate"})

    raw_sha = hashlib.sha256(value.encode("utf-8")).hexdigest()
    total = sum(float(d["max_score"]) for d in dims)
    max_total = int(total) if total.is_integer() else total
    return {
        "schema_version": RUBRIC_SCHEMA_VERSION_V2,
        "rubric_id": f"md_slash_{raw_sha[:16]}",
        "revision": raw_sha,
        "parse_mode": "deterministic",
        "aggregation": {"kind": "sum", "max_total": max_total, "scale_min": 0, "scale_max": max_total},
        "dimensions": dims,
        "gates": gates,
        "major_error_rules": major_rules,
        "required_checks": [],
    }


def _read_markdown(value: Any) -> tuple[Mapping[str, Any], str]:
    if not isinstance(value, str):
        raise InputError("RUBRIC_INVALID", "Markdown rubric must be text")
    try:
        return _read_strict_markdown_v1(value)
    except InputError:
        slash_payload = _try_read_slash_table_markdown(value)
        if slash_payload is not None:
            return slash_payload, value
        raise


def _read_strict_markdown_v1(value: str) -> tuple[Mapping[str, Any], str]:
    meta: dict[str, str] = {}
    header: list[str] | None = None
    rows: list[list[str]] = []
    major_error_rules: list[str] = []
    required_checks: list[str] = []
    section: str | None = None
    in_table = False

    for raw_line in value.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        meta_match = re.match(r"^(schema_version|rubric_id|revision)\s*[:：]\s*(.+)$", line)
        if meta_match and header is None:
            meta[meta_match.group(1)] = meta_match.group(2).strip()
            continue
        if line.startswith("#"):
            title = line.lstrip("#").strip()
            if "重大错误规则" in title:
                section = "major"
            elif "检查" in title:
                section = "checks"
            else:
                section = None
            in_table = False
            continue
        if line.startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if header is None:
                if tuple(cells[:3]) != _DIMENSION_HEADER or len(cells) not in (3, 4):
                    raise InputError(
                        "RUBRIC_INVALID",
                        "Markdown 表头必须为 维度/满分/评分规则，可选第 4 列 定义",
                    )
                if len(cells) == 4 and cells[3] != "定义":
                    raise InputError(
                        "RUBRIC_INVALID", "Markdown 第 4 列只能是 定义"
                    )
                header = cells
                in_table = True
                continue
            if in_table and all(set(cell) <= set("-: ") and cell for cell in cells):
                continue
            if not in_table:
                raise InputError("RUBRIC_INVALID", "表格行出现在表格结束后")
            if len(cells) < 3 or len(cells) > len(header):
                raise InputError("RUBRIC_INVALID", "量表表格列数不一致")
            rows.append(cells)
            continue
        item_match = re.match(r"^[-*]\s+(.+)$", line)
        if item_match:
            item = item_match.group(1).strip()
            if section == "major":
                major_error_rules.append(item)
            elif section == "checks":
                required_checks.append(item)
            else:
                raise InputError("RUBRIC_INVALID", "列表项不在已定义段落中")
            continue
        raise InputError("RUBRIC_INVALID", f"Markdown 中出现无法解释的内容: {line[:40]!r}")

    if header is None or not rows:
        raise InputError("RUBRIC_INVALID", "Markdown 缺少量表表格")

    dimensions = []
    for position, cells in enumerate(rows, start=1):
        name = cells[0]
        max_score = _parse_markdown_number(cells[1])
        rules_text = cells[2]
        rules = [part.strip() for part in re.split(r"[；;]", rules_text) if part.strip()]
        definition = cells[3] if len(cells) > 3 else ""
        dimensions.append(
            {
                "id": f"md{position:02d}",
                "name": name,
                "max_score": max_score,
                "scoring_rules": rules,
                "definition": definition,
            }
        )

    payload: dict[str, Any] = {
        "schema_version": meta.get("schema_version", RUBRIC_SCHEMA_VERSION),
        "rubric_id": meta.get("rubric_id"),
        "revision": meta.get("revision"),
        "dimensions": dimensions,
        "aggregation": {"kind": "sum"},
        "major_error_rules": major_error_rules,
        "required_checks": required_checks,
    }
    return payload, value


def _parse_markdown_number(text: str) -> float | int:
    try:
        if re.fullmatch(r"-?\d+", text):
            return int(text)
        return float(text)
    except ValueError as exc:
        raise InputError("RUBRIC_INVALID", f"满分不是数字: {text!r}") from exc


def _validate_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise InputError("RUBRIC_INVALID", "量表必须是对象")

    schema_version = payload.get("schema_version")
    is_v2 = schema_version in (RUBRIC_SCHEMA_VERSION_V2, 2)
    if not is_v2 and schema_version != RUBRIC_SCHEMA_VERSION:
        raise InputError(
            "RUBRIC_INVALID",
            f"schema_version 必须是 {RUBRIC_SCHEMA_VERSION} 或 {RUBRIC_SCHEMA_VERSION_V2}，实际 {schema_version!r}",
        )
    if is_v2:
        return _validate_payload_v2(payload)

    rubric_id = _require_text(payload.get("rubric_id"), "rubric_id")
    revision = _require_text(payload.get("revision"), "revision")

    dimensions = payload.get("dimensions")
    if not isinstance(dimensions, (list, tuple)) or not 1 <= len(dimensions) <= 100:
        raise InputError("RUBRIC_INVALID", "量表必须包含 1 至 100 个维度")

    normalized_dimensions: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    for index, item in enumerate(dimensions):
        if not isinstance(item, Mapping):
            raise InputError("RUBRIC_INVALID", f"第 {index + 1} 个维度不是对象")
        dimension_id = _require_text(item.get("id"), f"dimensions[{index}].id")
        name = _normalize_name(item.get("name"), index)
        if dimension_id in seen_ids:
            raise InputError("RUBRIC_INVALID", f"维度 id 重复: {dimension_id}")
        if name in seen_names:
            raise InputError("RUBRIC_INVALID", f"规范化后维度名重复: {name}")
        seen_ids.add(dimension_id)
        seen_names.add(name)

        max_score = _require_positive_number(
            item.get("max_score"), f"dimensions[{index}].max_score"
        )
        definition = item.get("definition", "")
        if definition is None:
            definition = ""
        if not isinstance(definition, str):
            raise InputError("RUBRIC_INVALID", f"dimensions[{index}].definition 必须是文本")
        scoring_rules = item.get("scoring_rules", [])
        if isinstance(scoring_rules, str):
            scoring_rules = [scoring_rules]
        if not isinstance(scoring_rules, (list, tuple)) or any(
            not isinstance(rule, str) for rule in scoring_rules
        ):
            raise InputError(
                "RUBRIC_INVALID", f"dimensions[{index}].scoring_rules 必须是文本数组"
            )
        normalized_dimensions.append(
            {
                "id": dimension_id,
                "name": name,
                "definition": definition,
                "max_score": _number(max_score),
                "scoring_rules": [rule for rule in scoring_rules],
            }
        )

    max_total = _number(sum(item["max_score"] for item in normalized_dimensions))

    aggregation = payload.get("aggregation")
    if not isinstance(aggregation, Mapping) or aggregation.get("kind") != "sum":
        raise InputError("RUBRIC_INVALID", "aggregation.kind 必须是 sum")
    declared_total = aggregation.get("max_total")
    if declared_total is not None:
        if not _is_number(declared_total):
            raise InputError("RUBRIC_INVALID", "aggregation.max_total 必须是有限数字")
        if not math.isclose(float(declared_total), float(max_total)):
            raise InputError(
                "RUBRIC_INVALID",
                f"aggregation.max_total={declared_total} 与维度满分和 {max_total} 不一致",
            )

    major_error_rules = payload.get("major_error_rules")
    if not isinstance(major_error_rules, (list, tuple)) or not major_error_rules:
        raise InputError("RUBRIC_INVALID", "major_error_rules 必须是非空数组")
    if any(not isinstance(rule, str) or not rule.strip() for rule in major_error_rules):
        raise InputError("RUBRIC_INVALID", "major_error_rules 每项必须是非空文本")

    required_checks = payload.get("required_checks", [])
    if isinstance(required_checks, str):
        required_checks = [required_checks]
    if not isinstance(required_checks, (list, tuple)):
        raise InputError("RUBRIC_INVALID", "required_checks 必须是数组")
    for check in required_checks:
        if check not in RUBRIC_CHECK_NAMES:
            raise InputError("RUBRIC_INVALID", f"未知检查项: {check!r}")

    return {
        "schema_version": RUBRIC_SCHEMA_VERSION,
        "rubric_id": rubric_id,
        "revision": revision,
        "dimensions": normalized_dimensions,
        "aggregation": {"kind": "sum", "max_total": max_total},
        "major_error_rules": list(major_error_rules),
        "required_checks": list(required_checks),
    }


def _validate_payload_v2(payload: Mapping[str, Any]) -> dict[str, Any]:
    rubric_id = _require_text(payload.get("rubric_id"), "rubric_id")
    revision = _require_text(payload.get("revision"), "revision")

    dimensions = payload.get("dimensions")
    if not isinstance(dimensions, (list, tuple)) or not 1 <= len(dimensions) <= 100:
        raise InputError("RUBRIC_INVALID", "量表必须包含 1 至 100 个维度")

    normalized_dimensions: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    for index, item in enumerate(dimensions):
        if not isinstance(item, Mapping):
            raise InputError("RUBRIC_INVALID", f"第 {index + 1} 个维度不是对象")
        dimension_id = _require_text(item.get("id"), f"dimensions[{index}].id")
        name = _normalize_name(item.get("name"), index)
        if dimension_id in seen_ids:
            raise InputError("RUBRIC_INVALID", f"维度 id 重复: {dimension_id}")
        if name in seen_names:
            raise InputError("RUBRIC_INVALID", f"规范化后维度名重复: {name}")
        seen_ids.add(dimension_id)
        seen_names.add(name)

        max_score = _require_positive_number(
            item.get("max_score"), f"dimensions[{index}].max_score"
        )
        min_score = item.get("min_score", 0)
        if not _is_number(min_score) or float(min_score) < 0 or float(min_score) >= float(max_score):
            raise InputError("RUBRIC_INVALID", f"dimensions[{index}].min_score 无效")
        weight = item.get("weight")
        if weight is not None and (not _is_number(weight) or float(weight) <= 0):
            raise InputError("RUBRIC_INVALID", f"dimensions[{index}].weight 必须是有限正数")
        applicability = item.get("applicability", "always")
        if applicability not in _APPLICABILITY_VALUES:
            raise InputError("RUBRIC_INVALID", f"dimensions[{index}].applicability 无效: {applicability!r}")
        requires_trace = item.get("requires_trace", False)
        if not isinstance(requires_trace, bool):
            raise InputError("RUBRIC_INVALID", f"dimensions[{index}].requires_trace 必须是布尔值")
        applicable_skills = item.get("applicable_skills", [])
        if not isinstance(applicable_skills, (list, tuple)) or any(
            not isinstance(s, str) or not s.strip() for s in applicable_skills
        ):
            raise InputError("RUBRIC_INVALID", f"dimensions[{index}].applicable_skills 必须是文本数组")
        definition = item.get("definition", "")
        if definition is None:
            definition = ""
        if not isinstance(definition, str):
            raise InputError("RUBRIC_INVALID", f"dimensions[{index}].definition 必须是文本")
        scoring_rules = item.get("scoring_rules", [])
        if isinstance(scoring_rules, str):
            scoring_rules = [scoring_rules]
        if not isinstance(scoring_rules, (list, tuple)) or any(
            not isinstance(rule, str) for rule in scoring_rules
        ):
            raise InputError("RUBRIC_INVALID", f"dimensions[{index}].scoring_rules 必须是文本数组")
        entry: dict[str, Any] = {
            "id": dimension_id,
            "name": name,
            "definition": definition,
            "min_score": _number(min_score),
            "max_score": _number(max_score),
            "weight": _number(weight) if weight is not None else None,
            "applicability": applicability,
            "requires_trace": requires_trace,
            "applicable_skills": [s.strip() for s in applicable_skills],
            "scoring_rules": [rule for rule in scoring_rules],
        }
        normalized_dimensions.append(entry)

    aggregation = payload.get("aggregation")
    if not isinstance(aggregation, Mapping):
        raise InputError("RUBRIC_INVALID", "aggregation 必须是对象")
    agg_kind = aggregation.get("kind")
    if agg_kind not in ("sum", "weighted_avg", "not_defined"):
        raise InputError("RUBRIC_INVALID", f"aggregation.kind 不支持: {agg_kind!r}")
    scale_min = aggregation.get("scale_min", 0)
    if not _is_number(scale_min) or float(scale_min) < 0:
        raise InputError("RUBRIC_INVALID", "aggregation.scale_min 必须是非负有限数字")
    scale_max = aggregation.get("scale_max")
    if scale_max is not None and (not _is_number(scale_max) or float(scale_max) <= float(scale_min)):
        raise InputError("RUBRIC_INVALID", "aggregation.scale_max 必须大于 scale_min")
    if agg_kind == "sum":
        max_total = _number(sum(item["max_score"] for item in normalized_dimensions))
        declared_total = aggregation.get("max_total")
        if declared_total is not None:
            if not _is_number(declared_total) or not math.isclose(float(declared_total), float(max_total)):
                raise InputError("RUBRIC_INVALID", f"aggregation.max_total={declared_total} 与维度满分和 {max_total} 不一致")
        agg_norm: dict[str, Any] = {
            "kind": "sum",
            "max_total": max_total,
            "scale_min": _number(scale_min),
            "scale_max": _number(scale_max) if scale_max is not None else max_total,
        }
    else:
        agg_norm = {
            "kind": agg_kind,
            "scale_min": _number(scale_min),
            "scale_max": _number(scale_max) if scale_max is not None else _number(max(item["max_score"] for item in normalized_dimensions)),
        }

    major_error_rules = payload.get("major_error_rules", [])
    if not isinstance(major_error_rules, (list, tuple)) or any(
        not isinstance(rule, str) or not rule.strip() for rule in major_error_rules
    ):
        raise InputError("RUBRIC_INVALID", "major_error_rules 必须是非空文本数组")

    required_checks = payload.get("required_checks", [])
    if isinstance(required_checks, str):
        required_checks = [required_checks]
    if not isinstance(required_checks, (list, tuple)):
        raise InputError("RUBRIC_INVALID", "required_checks 必须是数组")
    for check in required_checks:
        if check not in RUBRIC_CHECK_NAMES:
            raise InputError("RUBRIC_INVALID", f"未知检查项: {check!r}")

    gates = payload.get("gates", [])
    if not isinstance(gates, (list, tuple)):
        raise InputError("RUBRIC_INVALID", "gates 必须是数组")
    norm_gates: list[dict[str, Any]] = []
    for idx, gate in enumerate(gates):
        if not isinstance(gate, Mapping):
            raise InputError("RUBRIC_INVALID", f"gates[{idx}] 必须是对象")
        gid = _require_text(gate.get("gate_id") or f"g{idx + 1:02d}", f"gates[{idx}].gate_id")
        gname = _require_text(gate.get("name"), f"gates[{idx}].name")
        checker_type = gate.get("checker_type", "llm_gate")
        if checker_type not in ("llm_gate", "programmatic"):
            raise InputError("RUBRIC_INVALID", f"gates[{idx}].checker_type 无效: {checker_type!r}")
        norm_gates.append({"gate_id": gid, "name": gname, "checker_type": checker_type})

    forbidden_terms = payload.get("forbidden_terms", [])
    if not isinstance(forbidden_terms, (list, tuple)) or any(
        not isinstance(term, str) or not term.strip() for term in forbidden_terms
    ):
        raise InputError("RUBRIC_INVALID", "forbidden_terms 必须是非空文本数组")

    prog_checks = payload.get("programmatic_checks", [])
    if not isinstance(prog_checks, (list, tuple)):
        raise InputError("RUBRIC_INVALID", "programmatic_checks 必须是数组")
    norm_prog: list[dict[str, Any]] = []
    for idx, check in enumerate(prog_checks):
        if not isinstance(check, Mapping):
            raise InputError("RUBRIC_INVALID", f"programmatic_checks[{idx}] 必须是对象")
        cid = _require_text(check.get("id") or f"pc{idx + 1:02d}", f"programmatic_checks[{idx}].id")
        kind = check.get("kind")
        if kind not in _PROGRAMMATIC_KINDS:
            raise InputError("RUBRIC_INVALID", f"programmatic_checks[{idx}].kind 不支持: {kind!r}")
        params = check.get("params") or {}
        if not isinstance(params, Mapping):
            raise InputError("RUBRIC_INVALID", f"programmatic_checks[{idx}].params 必须是对象")
        norm_prog.append({"id": cid, "kind": kind, "params": dict(params)})

    skill_mappings = payload.get("skill_mappings", {})
    if not isinstance(skill_mappings, Mapping) or any(
        not isinstance(k, str) or not isinstance(v, str) for k, v in skill_mappings.items()
    ):
        raise InputError("RUBRIC_INVALID", "skill_mappings 必须是字符串映射")

    excluded = payload.get("excluded_dimensions", [])
    if not isinstance(excluded, (list, tuple)) or any(not isinstance(e, Mapping) for e in excluded):
        raise InputError("RUBRIC_INVALID", "excluded_dimensions 必须是对象数组")

    parse_mode = payload.get("parse_mode", "deterministic")
    if parse_mode not in ("deterministic", "llm_draft", "llm_revised"):
        raise InputError("RUBRIC_INVALID", f"parse_mode 无效: {parse_mode!r}")
    parser_model_ref = payload.get("parser_model_ref")
    if parser_model_ref is not None and not isinstance(parser_model_ref, str):
        raise InputError("RUBRIC_INVALID", "parser_model_ref 必须是文本或 null")

    return {
        "schema_version": RUBRIC_SCHEMA_VERSION_V2,
        "rubric_id": rubric_id,
        "revision": revision,
        "parse_mode": parse_mode,
        "parser_model_ref": parser_model_ref,
        "dimensions": normalized_dimensions,
        "excluded_dimensions": [dict(e) for e in excluded],
        "aggregation": agg_norm,
        "gates": norm_gates,
        "forbidden_terms": [t.strip() for t in forbidden_terms],
        "programmatic_checks": norm_prog,
        "skill_mappings": dict(skill_mappings),
        "major_error_rules": list(major_error_rules),
        "required_checks": list(required_checks),
    }


def _require_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputError("RUBRIC_INVALID", f"{field} 必须是非空文本")
    return value.strip()


def _normalize_name(value: Any, index: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputError("RUBRIC_INVALID", f"dimensions[{index}].name 必须是非空文本")
    name = unicodedata.normalize("NFC", value).strip()
    if "\n" in name or "\r" in name or "|" in name:
        raise InputError(
            "RUBRIC_INVALID", f"维度名不能包含换行或表格分隔符: {name!r}"
        )
    return name


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _require_positive_number(value: Any, field: str) -> float | int:
    if not _is_number(value) or float(value) <= 0:
        raise InputError("RUBRIC_INVALID", f"{field} 必须是有限正数")
    return value


def _number(value: float | int) -> float | int:
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _proportional_100_maxes(raw_values: list[float]) -> list[float | int]:
    total = sum(raw_values)
    if total <= 0:
        return [_number(v) for v in raw_values]
    exact = [v * 100.0 / total for v in raw_values]
    if all(abs(v - round(v)) < 1e-6 for v in exact):
        return [int(round(v)) for v in exact]
    tenths = [math.floor(v * 10.0) for v in exact]
    rem = 1000 - sum(tenths)
    order = sorted(range(len(exact)), key=lambda i: (exact[i] * 10.0 - tenths[i]), reverse=True)
    for idx in order[: max(0, rem)]:
        tenths[idx] += 1
    return [_number(round(t / 10.0, 1)) for t in tenths]


def _normalize_normalized_payload_to_100(
    normalized: dict[str, Any], *, preserve_subitems: bool = False
) -> dict[str, Any]:
    dims = normalized.get("dimensions")
    if not isinstance(dims, list) or not dims:
        return normalized
    agg = dict(normalized.get("aggregation") or {})
    kind = str(agg.get("kind") or "sum")
    if kind == "weighted_avg":
        raw_weights = [float(d["weight"]) for d in dims if isinstance(d.get("weight"), (int, float)) and not isinstance(d.get("weight"), bool)]
        if (
            len(raw_weights) == len(dims)
            and any(w > 1.0 for w in raw_weights)
            and 95.0 <= sum(raw_weights) <= 105.0
        ):
            for d in dims:
                d["weight"] = _number(round(float(d["weight"]) / 100.0, 6))
        orig_min = float(agg.get("scale_min", min(float(d.get("min_score", 0)) for d in dims)))
        orig_max = float(agg.get("scale_max", max(float(d.get("max_score", 5)) for d in dims)))
        calc_weights = [
            float(d["weight"])
            if isinstance(d.get("weight"), (int, float))
            and not isinstance(d.get("weight"), bool)
            and float(d["weight"]) > 0
            else 1.0
            for d in dims
        ]
        weight_sum = sum(calc_weights) or 1.0
        scaled_maxes = _proportional_100_maxes(calc_weights)
        for d, new_max, raw_w in zip(dims, scaled_maxes, calc_weights):
            d["min_score"] = 0
            d["max_score"] = new_max
            d["weight"] = _number(round(raw_w / weight_sum, 6))
            rules = [str(r) for r in (d.get("scoring_rules") or []) if "【百分制" not in str(r)]
            note = (
                f"【百分制分类配分】总分 100 分，本项满分 {_number(new_max)} 分"
                f"（原标准为 {_number(orig_min)}–{_number(orig_max)} 分制，占比 {_number(new_max)}%），"
                f"请直接在 0–{_number(new_max)} 分区间内打分。"
            )
            rules.append(note)
            d["scoring_rules"] = rules
        normalized["aggregation"] = {
            "kind": "sum",
            "max_total": 100,
            "scale_min": 0,
            "scale_max": 100,
            "original_aggregation_kind": "weighted_avg",
            "original_scale_min": _number(orig_min),
            "original_scale_max": _number(orig_max),
        }
        return normalized

    raw_total = sum(float(d.get("max_score") or 0) for d in dims)
    if preserve_subitems and not math.isclose(raw_total, 100.0):
        return normalized
    if raw_total > 0 and not math.isclose(raw_total, 100.0):
        scaled_maxes = _proportional_100_maxes([float(d.get("max_score") or 0) for d in dims])
        for d, new_max in zip(dims, scaled_maxes):
            old_max = float(d.get("max_score") or 0)
            d["min_score"] = 0
            d["max_score"] = new_max
            rules = [str(r) for r in (d.get("scoring_rules") or []) if "【百分制" not in str(r)]
            note = f"【百分制换算】原维度满分 {_number(old_max)} 分（原总分 {_number(raw_total)} 分），已按百分制等比折算为满分 {_number(new_max)} 分（总分 100 分）。"
            rules.append(note)
            d["scoring_rules"] = rules
        normalized["aggregation"] = {
            "kind": "sum",
            "max_total": 100,
            "scale_min": 0,
            "scale_max": 100,
            "original_scale_max": _number(raw_total),
        }
    elif raw_total > 0:
        normalized["aggregation"] = {
            "kind": "sum",
            "max_total": 100,
            "scale_min": 0,
            "scale_max": 100,
            **({"original_aggregation_kind": agg["original_aggregation_kind"]} if "original_aggregation_kind" in agg else {}),
            **({"original_scale_min": agg["original_scale_min"]} if "original_scale_min" in agg else {}),
            **({"original_scale_max": agg["original_scale_max"]} if "original_scale_max" in agg else {}),
        }
    return normalized


def _sha256_canonical(payload: Any) -> str:
    return hashlib.sha256(_canonical_bytes(payload)).hexdigest()


def _canonical_bytes(payload: Any) -> bytes:
    return json.dumps(
        _canonical_value(payload),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


_JUDGMENT_HEADER = ("维度", "满分", "得分")
_SUMMARY_NAMES = frozenset({"综合得分", "总分", "合计"})
_PARSE_REVISION = "judgment-markdown-v1"


def extract_business_subitems(rubric: Rubric) -> list[dict[str, Any]]:
    """Recover the rubric's actual scored rows, preserving dimension identity."""
    if rubric.source_document is None:raise InputError('RUBRIC_INVALID','缺少业务量表原文')
    result=[]
    for dim in rubric.dimensions:
        if len(dim.scoring_rules)!=1:raise InputError('RUBRIC_INVALID','业务量表子项不可解析')
        rows=[]
        for line in dim.scoring_rules[0].splitlines():
            if not line.strip().startswith('|'):continue
            cells=[x.strip() for x in line.strip().strip('|').split('|')]
            if len(cells)>=3 and re.fullmatch(r'\d+(?:\.\d+)?',cells[1]):
                if not cells[0] or not cells[2] or cells[0] in {x['name'] for x in rows}:raise InputError('RUBRIC_INVALID','子项名称无效或重复')
                rows.append({'id':f'{dim.id}.s{len(rows)+1:02d}','dimension_id':dim.id,'name':cells[0],
                             'max_score':_number(float(cells[1])),'criteria':' | '.join(cells[2:])})
        if not rows or not math.isclose(sum(x['max_score'] for x in rows),dim.max_score):raise InputError('RUBRIC_INVALID','子项分值无法核对')
        result.extend(rows)
    return result


def parse_subitem_judgment(text: str, rubric: Rubric, *, report: str, benchmark: str) -> ScoreResult:
    """Validate every scored rubric row and exact evidence anchors.

    Evidence matching confirms identity/location, not semantic entailment; the
    latter remains an LLM judgment. Omission is an inference over a fully read
    report and a cited independent sample, not proof of absence by string search.
    """
    report_sha=hashlib.sha256(report.encode()).hexdigest() if isinstance(report,str) else ''
    try:
        spec=extract_business_subitems(rubric);expected={x['id']:x for x in spec}
        if not isinstance(text,str) or not isinstance(report,str) or not isinstance(benchmark,str):raise ValueError()
        data=json.loads(text)
        if not isinstance(data,dict) or set(data)!={'schema','items','gates','major_error'} or data['schema']!='workswarm.subitem-judgment.v1':raise ValueError()
        if not isinstance(data['items'],list) or not isinstance(data['gates'],list):raise ValueError()
    except (ValueError,TypeError,KeyError,InputError):return _invalid_score(rubric,report_sha,('SUBITEM_JUDGMENT_INVALID',))
    errors=[];found={};valid_items=set();texts={'report':report,'benchmark':benchmark}
    def evidence_ok(value,required_kind=None):
        if not isinstance(value,list) or not value:return False
        kinds=set()
        for item in value:
            if not isinstance(item,dict) or set(item)!={'kind','excerpt'} or item.get('kind') not in texts:return False
            excerpt=item.get('excerpt')
            if not isinstance(excerpt,str) or not 2<=len(excerpt)<=4096 or excerpt not in texts[item['kind']]:return False
            kinds.add(item['kind'])
        return required_kind is None or required_kind in kinds
    for item in data['items']:
        if not isinstance(item,dict):errors.append('SUBITEM_INVALID');continue
        identifier=item.get('id');sub=expected.get(identifier)
        if sub is None or identifier in found:
            valid_items.discard(identifier);errors.append('SUBITEM_UNKNOWN_OR_DUPLICATE');continue
        found[identifier]=item;status=item.get('status');score=item.get('score');reason=item.get('reason')
        if not isinstance(reason,str) or not reason.strip():errors.append('SUBITEM_REASON_MISSING');continue
        if status in ('pending','not_applicable'):
            if score is not None:errors.append('SUBITEM_STATUS_INVALID')
            errors.append('SUBITEMS_NOT_FULLY_EVALUABLE');continue
        if status not in ('scored','omitted') or type(score) not in (int,float) or not math.isfinite(score) or not 0<=score<=sub['max_score']:
            errors.append('SUBITEM_SCORE_INVALID');continue
        if status=='omitted' and (item.get('report_scope')!='full' or not evidence_ok(item.get('evidence'),'benchmark')):
            errors.append('OMISSION_EVIDENCE_MISSING');continue
        if status=='scored' and not evidence_ok(item.get('evidence'),'report'):errors.append('SUBITEM_EVIDENCE_INVALID');continue
        valid_items.add(identifier)
    if set(found)!=set(expected):errors.append('SUBITEM_MISSING')
    gate_names=re.findall(r'(?m)^\s*[-*]\s+\*\*([^*\n]*门禁)\*\*',rubric.major_error_rules[0]);gates={}
    for gate in data['gates']:
        if not isinstance(gate,dict) or gate.get('name') not in gate_names or gate['name'] in gates:errors.append('GATE_UNKNOWN_OR_DUPLICATE');continue
        gates[gate['name']]=gate
        if gate.get('status') not in ('passed','failed','pending') or not evidence_ok(gate.get('evidence')):errors.append('GATE_EVIDENCE_INVALID')
        if gate.get('status')=='pending':errors.append('GATE_PENDING')
    if set(gates)!=set(gate_names):errors.append('GATE_MISSING')
    gate_status=('unknown' if set(gates)!=set(gate_names) else 'pending' if any(g.get('status')=='pending' for g in gates.values())
                 else 'failed' if any(g.get('status')=='failed' for g in gates.values()) else 'passed')
    major=data['major_error'];major_error='unknown';major_reasons=()
    if isinstance(major,dict) and major.get('status') in ('none','present') and isinstance(major.get('reason'),str) and major['reason'].strip() and evidence_ok(major.get('evidence')):
        major_error=major['status'];major_reasons=(major['reason'],) if major_error=='present' else ()
    else:errors.append('MAJOR_ERROR_UNVERIFIED')
    dimensions=[]
    for dim in rubric.dimensions:
        sub=[x for x in spec if x['dimension_id']==dim.id]
        if all(x['id'] in valid_items for x in sub):
            value=sum(found[x['id']]['score'] for x in sub)
            if math.isfinite(value) and 0<=value<=dim.max_score:dimensions.append(DimensionScore(id=dim.id,name=dim.name,max_score=dim.max_score,score=_number(value)))
    valid=not errors and len(dimensions)==len(rubric.dimensions)
    return ScoreResult(valid=valid,dimensions=tuple(dimensions),total=_number(sum(x.score for x in dimensions)) if valid else None,
       major_error=major_error,major_reasons=major_reasons,errors=tuple(dict.fromkeys(errors)),report_sha256=report_sha,
       rubric_source_sha256=rubric.raw_source_sha256,rubric_source_kind=rubric.source_kind,
       rubric_normalized_sha256=rubric.normalized_sha256,parser_revision='subitem-evidence-v1',gate_status=gate_status)


def requires_independent_benchmark(rubric: Rubric) -> bool:
    """Recognize explicit supported wording; absence is not proof of absence."""
    source=rubric.source_document or '\n'.join([*rubric.major_error_rules,*[rule for d in rubric.dimensions for rule in d.scoring_rules]])
    if re.search(r'无独立基准时不得[^。\n]{0,100}正式分数',source):return True
    for clause in re.split(r'[。；;\n]',source):
        if re.search(r'(?:无需|不需要|不要求|不必).{0,12}独立',clause):continue
        if re.search(r'(?:要求|需要|应|需|先|必须|建立|准备|构建|冻结|提供|使用).{0,16}独立.{0,16}(?:事实|清单|情报|基准|证据)',clause):return True
    return False


def parse_judgment(
    text: str,
    rubric: Rubric,
    *,
    report_sha256: str,
    benchmark_mode: str = "strict",
    applicable_dimension_ids: tuple[str, ...] | None = None,
) -> ScoreResult:
    """Parse one judge reply strictly against the task rubric."""
    if not isinstance(text, str) or not text.strip():
        return _invalid_score(
            rubric, report_sha256, ("JUDGMENT_EMPTY",)
        )

    active_ids = (
        tuple(applicable_dimension_ids)
        if applicable_dimension_ids is not None
        else tuple(d.id for d in rubric.dimensions)
    )
    active_set = set(active_ids)
    dimensions = {dimension.name: dimension for dimension in rubric.dimensions if dimension.id in active_set}
    header_found = False
    rows: list[list[str]] = []
    summary_rows: list[list[str]] = []
    major_line: str | None = None
    major_conflict = False

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        major_match = re.match(r"^重大错误\s*[:：]\s*(.*)$", line)
        if major_match:
            if major_line is not None:
                major_conflict = True
            major_line = major_match.group(1).strip()
            continue
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not header_found:
            if tuple(cells[:3]) != _JUDGMENT_HEADER:
                return _invalid_score(
                    rubric, report_sha256, ("JUDGMENT_HEADER_INVALID",)
                )
            header_found = True
            continue
        if all(set(cell) <= set("-: ") and cell for cell in cells):
            continue
        if len(cells) != 3:
            return _invalid_score(
                rubric, report_sha256, ("JUDGMENT_ROW_WIDTH_INVALID",)
            )
        if cells[0] in _SUMMARY_NAMES:
            summary_rows.append(cells)
            continue
        rows.append(cells)

    if not header_found:
        return _invalid_score(rubric, report_sha256, ("JUDGMENT_TABLE_MISSING",))

    errors: list[str] = []
    gate_status = None
    parsed_gates: list[dict[str, Any]] = []
    if rubric.source_document is not None:
        # In strict mode, recognize explicit prohibitions in the supplied policy.
        # In A2 optional_reference mode, independent benchmark is advisory only.
        if benchmark_mode != "optional_reference" and requires_independent_benchmark(rubric):
            errors.append("INDEPENDENT_BENCHMARK_REQUIRED")
        gate_names = re.findall(r'(?m)^\s*[-*]\s+\*\*([^*\n]*门禁)\*\*', rubric.major_error_rules[0])
        gate_states = []
        state_map = {"通过": "passed", "不通过": "failed", "待核": "pending"}
        for idx, gate_name in enumerate(gate_names, start=1):
            states = re.findall(rf'(?m)^\s*{re.escape(gate_name)}\s*[:：]\s*(通过|不通过|待核)\s*$', text)
            if len(states) != 1:
                errors.append(f"GATE_MISSING_OR_AMBIGUOUS: {gate_name}")
            else:
                gate_states.append(states[0])
                parsed_gates.append({
                    "gate_id": f"g{idx:02d}",
                    "name": gate_name,
                    "status": state_map[states[0]],
                    "checker_type": "llm_gate",
                })
        gate_status = ('unknown' if len(gate_states) != len(gate_names) else
                       'failed' if '不通过' in gate_states else
                       'pending' if '待核' in gate_states else 'passed')
        if benchmark_mode != "optional_reference":
            states = re.findall(r'(?m)^\s*子项可评估性\s*[:：]\s*(全部可评分|待核|不适用)\s*$', text)
            if len(states) != 1 or states[0] != '全部可评分':
                errors.append("SUBITEMS_NOT_FULLY_EVALUABLE")
    elif not rubric.gates:
        gate_status = None

    scores: dict[str, DimensionScore] = {}
    for cells in rows:
        name, max_text, score_text = cells
        dimension = dimensions.get(name)
        if dimension is None:
            errors.append(f"UNKNOWN_DIMENSION: {name}")
            continue
        if name in scores:
            errors.append(f"DUPLICATE_DIMENSION: {name}")
            continue
        if score_text in ("待核", "pending"):
            errors.append("DIMENSION_PENDING")
            scores[name] = DimensionScore(
                id=dimension.id,
                name=dimension.name,
                max_score=dimension.max_score,
                score=None,
                min_score=dimension.min_score,
                weight=dimension.weight,
                state="pending",
            )
            continue
        if score_text in ("不适用", "N/A", "not_applicable"):
            errors.append("JUDGE_UNAUTHORIZED_NA")
            scores[name] = DimensionScore(
                id=dimension.id,
                name=dimension.name,
                max_score=dimension.max_score,
                score=None,
                min_score=dimension.min_score,
                weight=dimension.weight,
                state="error",
            )
            continue
        try:
            declared_max = _strict_number(max_text)
            score = _strict_number(score_text)
        except ValueError:
            errors.append(f"SCORE_NOT_NUMBER: {name}")
            continue
        if not math.isclose(declared_max, float(dimension.max_score)):
            errors.append(f"MAX_SCORE_MISMATCH: {name}")
            continue
        if score < float(dimension.min_score) or score > declared_max:
            errors.append(f"SCORE_OUT_OF_RANGE: {name}")
            continue
        scores[name] = DimensionScore(
            id=dimension.id,
            name=dimension.name,
            max_score=dimension.max_score,
            score=_number(score),
            min_score=dimension.min_score,
            weight=dimension.weight,
            state="scored",
        )

    missing = [dimension.name for dimension in rubric.dimensions if dimension.id in active_set and dimension.name not in scores]
    if missing:
        errors.extend(f"DIMENSION_MISSING: {name}" for name in missing)

    if summary_rows:
        if missing or errors:
            errors.append("SUMMARY_WITHOUT_DETAIL")

    major_error = "unknown"
    major_reasons: tuple[str, ...] = ()
    if major_conflict:
        errors.append("MAJOR_ERROR_CONFLICT")
    elif major_line is None:
        errors.append("MAJOR_ERROR_MISSING")
    elif major_line == "无":
        major_error = "none"
    elif major_line.startswith("有"):
        remainder = major_line[1:].lstrip("：: ").strip()
        if not remainder:
            errors.append("MAJOR_ERROR_REASON_MISSING")
        else:
            major_error = "present"
            major_reasons = tuple(
                part.strip()
                for part in re.split(r"[；;、]", remainder)
                if part.strip()
            )
    else:
        errors.append("MAJOR_ERROR_UNKNOWN")

    ordered = tuple(
        scores[dimension.name]
        for dimension in rubric.dimensions
        if dimension.name in scores
    )
    valid = not errors
    total = _compute_total(rubric, ordered, active_ids) if valid else None
    return ScoreResult(
        valid=valid,
        dimensions=ordered,
        total=total,
        major_error=major_error,
        major_reasons=major_reasons,
        errors=tuple(errors),
        report_sha256=report_sha256,
        rubric_source_sha256=rubric.raw_source_sha256,
        rubric_source_kind=rubric.source_kind,
        rubric_normalized_sha256=rubric.normalized_sha256,
        parser_revision=_PARSE_REVISION,
        gate_status=gate_status,
        gates=tuple(parsed_gates),
        applicable_dimension_ids=active_ids,
    )


def _strict_number(text: str) -> float:
    lowered = text.strip().lower()
    if lowered in {"nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"}:
        raise ValueError("not finite")
    try:
        value = float(lowered)
    except ValueError as exc:
        raise ValueError("not a number") from exc
    if not math.isfinite(value):
        raise ValueError("not finite")
    return value


def _invalid_score(
    rubric: Rubric, report_sha256: str, errors: tuple[str, ...]
) -> ScoreResult:
    return ScoreResult(
        valid=False,
        dimensions=(),
        total=None,
        major_error="unknown",
        major_reasons=(),
        errors=errors,
        report_sha256=report_sha256,
        rubric_source_sha256=rubric.raw_source_sha256,
        rubric_source_kind=rubric.source_kind,
        rubric_normalized_sha256=rubric.normalized_sha256,
        parser_revision=_PARSE_REVISION,
    )


def _canonical_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _canonical_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical_value(item) for item in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise InputError("RUBRIC_INVALID", "数值必须是有限数字")
        return int(value) if value.is_integer() else value
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    raise InputError("RUBRIC_INVALID", f"不支持的值类型: {type(value).__name__}")


def _compute_total(
    rubric: Rubric,
    scored_dimensions: tuple[DimensionScore, ...],
    active_ids: tuple[str, ...],
) -> float | int:
    active_set = set(active_ids)
    scored = [d for d in scored_dimensions if d.id in active_set and d.state == "scored" and d.score is not None]
    if rubric.aggregation_kind == "weighted_avg":
        if not scored:
            return 0
        raw_weights = [float(d.weight) if d.weight is not None else 1.0 for d in scored]
        total_w = sum(raw_weights)
        if total_w <= 0:
            return 0
        val = sum(float(d.score) * (w / total_w) for d, w in zip(scored, raw_weights))
        return _number(round(val, 4))
    return _number(sum(d.score for d in scored))


def resolve_applicable_dimensions(
    rubric: Rubric,
    *,
    output_mode: str = "file",
    target_skills: tuple[str, ...] | list[str] = (),
    has_requirement_attachment: bool = True,
) -> tuple[str, ...]:
    """Deterministically compute experiment-level frozen applicable_dimension_ids mask.

    B0 and all candidates share this exact frozen mask to guarantee comparability
    and prevent denominator drift.
    """
    mapped_targets: set[str] = set()
    reverse_map: dict[str, set[str]] = {}
    for canonical, alias in (rubric.skill_mappings or {}).items():
        reverse_map.setdefault(alias, set()).add(canonical)
        reverse_map.setdefault(canonical, set()).add(alias)
    for skill in target_skills or ():
        if isinstance(skill, str) and skill.strip():
            s = skill.strip()
            mapped_targets.add(s)
            mapped_targets.update(reverse_map.get(s, ()))

    applicable: list[str] = []
    for dim in rubric.dimensions:
        if dim.applicability == "report_only" and output_mode != "file":
            continue
        if dim.id == "report_requirement_coverage" and not has_requirement_attachment:
            continue
        if dim.applicable_skills:
            if not mapped_targets:
                if dim.applicability == "optional":
                    continue
            else:
                dim_skills = set(dim.applicable_skills)
                expanded = set(dim_skills)
                for ds in dim_skills:
                    expanded.update(reverse_map.get(ds, ()))
                if not (expanded & mapped_targets):
                    continue
        applicable.append(dim.id)
    return tuple(applicable)


def run_programmatic_checks(
    delivery_text: str,
    rubric: Rubric,
    *,
    turn_outputs: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Run deterministic programmatic checks declared in Rubric IR v2."""
    results: list[dict[str, Any]] = []
    target_text = delivery_text
    if turn_outputs:
        last_out = turn_outputs[-1].get("output")
        if isinstance(last_out, str) and last_out.strip():
            target_text = last_out

    for check in rubric.programmatic_checks:
        cid = check.get("id", "pc")
        kind = check.get("kind")
        params = check.get("params") or {}
        passed = False
        detail = ""
        if kind == "strict_json":
            stripped = target_text.strip()
            if stripped.startswith("```"):
                lines = stripped.splitlines()
                if len(lines) >= 3 and lines[-1].strip().startswith("```"):
                    stripped = "\n".join(lines[1:-1]).strip()
            try:
                json.loads(stripped)
                passed = True
                detail = "valid JSON"
            except (ValueError, TypeError) as exc:
                passed = False
                detail = f"invalid JSON: {exc}"
        elif kind == "max_chars":
            limit = int(params.get("max_chars", 0))
            length = len(target_text)
            passed = limit > 0 and length <= limit
            detail = f"length={length}, max_chars={limit}"
        elif kind == "required_channels":
            channels = params.get("channels") or ()
            missing = [ch for ch in channels if ch not in delivery_text]
            passed = not missing
            detail = "all channels present" if passed else f"missing channels: {missing}"
        elif kind == "required_headings":
            headings = params.get("headings") or ()
            missing = [h for h in headings if h not in delivery_text]
            passed = not missing
            detail = "all headings present" if passed else f"missing headings: {missing}"
        results.append(
            {
                "id": cid,
                "kind": kind,
                "checker_type": "programmatic",
                "passed": passed,
                "detail": detail,
            }
        )
    return results


_NEGATION_PREFIX_RE = re.compile(
    r"(?:不承诺|不得|禁止|严禁|不可|不能|并非|非|切勿|杜绝|避免|勿宣传|无|不要)[^，。；;\n]{0,12}$"
)


def scan_forbidden_terms(delivery_text: str, rubric: Rubric) -> list[dict[str, Any]]:
    """Scan forbidden terms with deterministic negation context exemption."""
    findings: list[dict[str, Any]] = []
    if not isinstance(delivery_text, str) or not rubric.forbidden_terms:
        return findings
    for term in rubric.forbidden_terms:
        if not term:
            continue
        start = 0
        while True:
            idx = delivery_text.find(term, start)
            if idx == -1:
                break
            start = idx + len(term)
            ctx_left = max(0, idx - 24)
            ctx_right = min(len(delivery_text), idx + len(term) + 24)
            context = delivery_text[ctx_left:ctx_right]
            prefix = delivery_text[ctx_left:idx]
            if _NEGATION_PREFIX_RE.search(prefix):
                exemption = {
                    "exempted": True,
                    "source_kind": "deterministic_rule",
                    "context": context,
                }
            else:
                exemption = {
                    "exempted": False,
                    "source_kind": "llm_judgment_unverified",
                    "context": context,
                }
            findings.append(
                {
                    "term": term,
                    "offset": idx,
                    "negation_exempted": exemption,
                }
            )
    return findings


def _strip_json_fence(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 3 and lines[-1].strip().startswith("```"):
            return "\n".join(lines[1:-1]).strip()
    return stripped


def _iter_json_objects(text: str) -> list[dict[str, Any]]:
    """Scan top-level JSON objects using JSONDecoder.raw_decode.

    Handles multi-turn tool-call prose prefixes, markdown fences, trailing notes,
    and embedded triple-backtick fences inside JSON string values.
    """
    decoder = json.JSONDecoder()
    objs: list[dict[str, Any]] = []
    pos = 0
    length = len(text)
    while pos < length:
        start = text.find("{", pos)
        if start == -1:
            break
        try:
            obj, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            pos = start + 1
            continue
        if isinstance(obj, dict):
            objs.append(obj)
        pos = end
    return objs


def _extract_a2_judgment_payload(text: str) -> tuple[dict[str, Any] | None, str | None]:
    """Extract a single unambiguous workswarm.a2-judgment.v1 JSON object."""
    stripped = _strip_json_fence(text)
    try:
        direct = json.loads(stripped)
    except (ValueError, TypeError):
        direct = None
    if isinstance(direct, dict):
        if direct.get("schema") == "workswarm.a2-judgment.v1":
            return direct, None
        return None, "A2_JUDGMENT_SCHEMA_INVALID"

    objs = _iter_json_objects(text)
    matched = [obj for obj in objs if obj.get("schema") == "workswarm.a2-judgment.v1"]
    if len(matched) == 1:
        return matched[0], None
    if len(matched) > 1:
        return None, "A2_JUDGMENT_AMBIGUOUS"
    if objs:
        return None, "A2_JUDGMENT_SCHEMA_INVALID"
    return None, "A2_JUDGMENT_INVALID_JSON"


def parse_a2_judgment(
    text: str,
    rubric: Rubric,
    *,
    report_sha256: str,
    applicable_dimension_ids: tuple[str, ...] | None = None,
    programmatic_checks: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]] = (),
    redline_findings: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]] = (),
) -> ScoreResult:
    """Parse structured A2 JSON judgment (workswarm.a2-judgment.v1) with runner-authoritative N/A & weight renormalization."""
    active_ids = (
        tuple(applicable_dimension_ids)
        if applicable_dimension_ids is not None
        else tuple(d.id for d in rubric.dimensions)
    )
    active_set = set(active_ids)

    if not isinstance(text, str) or not text.strip():
        return _invalid_score(rubric, report_sha256, ("JUDGMENT_EMPTY",))
    data, extract_error = _extract_a2_judgment_payload(text)
    if extract_error is not None or data is None:
        return _invalid_score(rubric, report_sha256, (extract_error or "A2_JUDGMENT_INVALID_JSON",))

    raw_dims = data.get("dimensions")
    if not isinstance(raw_dims, list):
        return _invalid_score(rubric, report_sha256, ("A2_DIMENSIONS_INVALID",))

    dim_by_id = {d.id: d for d in rubric.dimensions}
    dim_by_name = {d.name: d for d in rubric.dimensions}
    errors: list[str] = []
    parsed_by_id: dict[str, DimensionScore] = {}

    # Precompute effective weights for weighted_avg over runner-determined applicable dimensions
    active_dims = [d for d in rubric.dimensions if d.id in active_set]
    raw_weights = {d.id: (float(d.weight) if d.weight is not None else 1.0) for d in active_dims}
    weight_sum = sum(raw_weights.values()) or 1.0
    effective_weights = {
        d.id: (round(raw_weights[d.id] / weight_sum, 6) if rubric.aggregation_kind == "weighted_avg" else None)
        for d in active_dims
    }

    for entry in raw_dims:
        if not isinstance(entry, Mapping):
            errors.append("DIMENSION_ENTRY_INVALID")
            continue
        dim = dim_by_id.get(str(entry.get("id", ""))) or dim_by_name.get(str(entry.get("name", "")))
        if dim is None:
            errors.append(f"UNKNOWN_DIMENSION: {entry.get('id') or entry.get('name')}")
            continue
        if dim.id not in active_set:
            # Runner already excluded this dimension; ignore judge entry for it
            continue
        if dim.id in parsed_by_id:
            errors.append(f"DUPLICATE_DIMENSION: {dim.id}")
            continue
        state = entry.get("state", "scored")
        evidence_basis = entry.get("evidence_basis")
        rationale = entry.get("rationale") if isinstance(entry.get("rationale"), str) else None
        if state == "pending":
            errors.append("DIMENSION_PENDING")
            parsed_by_id[dim.id] = DimensionScore(
                id=dim.id,
                name=dim.name,
                max_score=dim.max_score,
                score=None,
                min_score=dim.min_score,
                weight=dim.weight,
                effective_weight=effective_weights.get(dim.id),
                state="pending",
                evidence_basis=evidence_basis if evidence_basis in _EVIDENCE_BASIS_VALUES else None,
                rationale=rationale,
            )
            continue
        if state == "not_applicable":
            errors.append("JUDGE_UNAUTHORIZED_NA")
            parsed_by_id[dim.id] = DimensionScore(
                id=dim.id,
                name=dim.name,
                max_score=dim.max_score,
                score=None,
                min_score=dim.min_score,
                weight=dim.weight,
                effective_weight=effective_weights.get(dim.id),
                state="error",
                evidence_basis=evidence_basis if evidence_basis in _EVIDENCE_BASIS_VALUES else None,
                rationale=rationale,
            )
            continue
        if state != "scored":
            errors.append(f"DIMENSION_STATE_INVALID: {dim.id}")
            continue
        score = entry.get("score")
        if not _is_number(score) or float(score) < float(dim.min_score) or float(score) > float(dim.max_score):
            errors.append(f"SCORE_OUT_OF_RANGE: {dim.id}")
            continue
        if evidence_basis is not None and evidence_basis not in _EVIDENCE_BASIS_VALUES:
            errors.append(f"EVIDENCE_BASIS_INVALID: {dim.id}")
            continue
        parsed_by_id[dim.id] = DimensionScore(
            id=dim.id,
            name=dim.name,
            max_score=dim.max_score,
            score=_number(float(score)),
            min_score=dim.min_score,
            weight=dim.weight,
            effective_weight=effective_weights.get(dim.id),
            state="scored",
            evidence_basis=evidence_basis or "report_self",
            rationale=rationale,
        )

    for dim in active_dims:
        if dim.id not in parsed_by_id:
            errors.append(f"DIMENSION_MISSING: {dim.id}")

    ordered: list[DimensionScore] = []
    for dim in rubric.dimensions:
        if dim.id not in active_set:
            ordered.append(
                DimensionScore(
                    id=dim.id,
                    name=dim.name,
                    max_score=dim.max_score,
                    score=None,
                    min_score=dim.min_score,
                    weight=dim.weight,
                    effective_weight=0.0 if rubric.aggregation_kind == "weighted_avg" else None,
                    state="not_applicable",
                    evidence_basis=None,
                    rationale="runner_excluded_by_frozen_mask",
                )
            )
        elif dim.id in parsed_by_id:
            ordered.append(parsed_by_id[dim.id])

    # Parse major_error first so synthetic redline gate can reflect confirmed violations
    major = data.get("major_error")
    major_error = "unknown"
    major_reasons: tuple[str, ...] = ()
    if isinstance(major, Mapping) and major.get("status") in ("none", "present"):
        major_error = major["status"]
        raw_reasons = major.get("reasons") or ()
        if major_error == "present":
            if isinstance(raw_reasons, list) and all(isinstance(r, str) and r.strip() for r in raw_reasons) and raw_reasons:
                major_reasons = tuple(r.strip() for r in raw_reasons)
            elif isinstance(major.get("reason"), str) and major["reason"].strip():
                major_reasons = (major["reason"].strip(),)
            else:
                errors.append("MAJOR_ERROR_REASON_MISSING")
    else:
        errors.append("MAJOR_ERROR_MISSING")

    # Gates handling (A2: gate pending does NOT invalidate score; synthesize redline gate when forbidden_terms present)
    expected_gates = list(rubric.gates)
    raw_gates = data.get("gates")
    parsed_gates: list[dict[str, Any]] = []
    gates_incomplete = False
    if expected_gates:
        if not isinstance(raw_gates, list):
            errors.append("GATE_MISSING")
            gates_incomplete = True
        else:
            expected_by_id = {g["gate_id"]: g for g in expected_gates}
            expected_by_name = {g["name"]: g for g in expected_gates}
            seen_gids: set[str] = set()
            for item in raw_gates:
                if not isinstance(item, Mapping):
                    errors.append("GATE_INVALID")
                    continue
                matched = expected_by_id.get(str(item.get("gate_id", ""))) or expected_by_name.get(str(item.get("name", "")))
                if matched is None or matched["gate_id"] in seen_gids:
                    errors.append("GATE_UNKNOWN_OR_DUPLICATE")
                    continue
                status = item.get("status")
                if status not in ("passed", "failed", "pending"):
                    errors.append("GATE_STATUS_INVALID")
                    continue
                seen_gids.add(matched["gate_id"])
                parsed_gates.append(
                    {
                        "gate_id": matched["gate_id"],
                        "name": matched["name"],
                        "status": status,
                        "checker_type": matched.get("checker_type", "llm_gate"),
                        "reason": item.get("reason") if isinstance(item.get("reason"), str) else "",
                    }
                )
            if len(seen_gids) != len(expected_gates):
                errors.append("GATE_MISSING")
                gates_incomplete = True

    if rubric.forbidden_terms:
        findings_list = [dict(f) for f in redline_findings]
        unexempted = [
            f for f in findings_list
            if not (f.get("negation_exempted") or {}).get("exempted", False)
        ]
        if not findings_list:
            parsed_gates.append(
                {
                    "gate_id": "forbidden_terms",
                    "name": "合规红线词门禁",
                    "status": "passed",
                    "checker_type": "programmatic",
                    "reason": "未命中红线禁用词",
                    "negation_exempted": None,
                }
            )
        elif not unexempted:
            first_ex = dict(findings_list[0].get("negation_exempted") or {})
            parsed_gates.append(
                {
                    "gate_id": "forbidden_terms",
                    "name": "合规红线词门禁",
                    "status": "passed",
                    "checker_type": "programmatic",
                    "reason": "命中词均属确定性否定语境豁免",
                    "negation_exempted": first_ex,
                }
            )
        else:
            first_unex = dict(unexempted[0].get("negation_exempted") or {})
            redline_status = "failed" if major_error == "present" else "pending"
            parsed_gates.append(
                {
                    "gate_id": "forbidden_terms",
                    "name": "合规红线词门禁",
                    "status": redline_status,
                    "checker_type": "programmatic",
                    "reason": f"命中疑似红线词：{', '.join(dict.fromkeys(str(f.get('term', '')) for f in unexempted))}",
                    "negation_exempted": first_unex,
                }
            )

    if not expected_gates and not rubric.forbidden_terms:
        gate_status = "not_defined"
    elif gates_incomplete:
        gate_status = "unknown"
    elif any(g["status"] == "failed" for g in parsed_gates):
        gate_status = "failed"
    elif any(g["status"] == "pending" for g in parsed_gates):
        gate_status = "pending"
    else:
        gate_status = "passed"

    valid = not errors
    ordered_tuple = tuple(ordered)
    total = _compute_total(rubric, ordered_tuple, active_ids) if valid else None
    return ScoreResult(
        valid=valid,
        dimensions=ordered_tuple,
        total=total,
        major_error=major_error,
        major_reasons=major_reasons,
        errors=tuple(dict.fromkeys(errors)),
        report_sha256=report_sha256,
        rubric_source_sha256=rubric.raw_source_sha256,
        rubric_source_kind=rubric.source_kind,
        rubric_normalized_sha256=rubric.normalized_sha256,
        parser_revision="a2-judgment-v1",
        gate_status=gate_status,
        gates=tuple(parsed_gates),
        programmatic_checks=tuple(dict(c) for c in programmatic_checks),
        redline_findings=tuple(dict(f) for f in redline_findings),
        applicable_dimension_ids=active_ids,
    )


_PII_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "[REDACTED_ID]"),
    (re.compile(r"(?<!\d)\d{16,19}(?!\d)"), "[REDACTED_CARD]"),
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "[REDACTED_PHONE]"),
)


def _redact_text(text: str, secret_values: tuple[str, ...] | list[str]) -> str:
    redacted = text
    for secret in sorted((s for s in secret_values if isinstance(s, str) and s), key=len, reverse=True):
        redacted = redacted.replace(secret, "[REDACTED_SECRET]")
    for pattern, token in _PII_PATTERNS:
        redacted = pattern.sub(token, redacted)
    return redacted


def _truncate_redacted(raw_value: Any, secret_values: tuple[str, ...] | list[str], max_chars: int) -> tuple[str, str, bool]:
    if isinstance(raw_value, str):
        raw_text = raw_value
    else:
        raw_text = json.dumps(raw_value, ensure_ascii=False, sort_keys=True)
    raw_sha = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    clean = _redact_text(raw_text, secret_values)
    truncated = len(clean) > max_chars
    preview = clean[:max_chars] if truncated else clean
    return preview, raw_sha, truncated


def build_redacted_trace_summary(
    native_events: list[Mapping[str, Any]] | tuple[Mapping[str, Any], ...],
    *,
    secret_values: tuple[str, ...] | list[str] = (),
    max_chars: int = 512,
) -> dict[str, Any]:
    """Deterministically extract and redact loaded_skills and tool_calls from native events.

    Supports both real Process CLI events (`chat.tool_call` / `chat.tool_result` with
    nested `payload["tool"]`) and legacy flat events (`tool.call`, `tool_call`,
    `host_tool.requested`, `tool.result`).
    """
    loaded_skills: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    by_call_id: dict[str, dict[str, Any]] = {}

    def _add_skill(candidate: Any) -> None:
        if isinstance(candidate, str):
            cleaned = candidate.strip()
            if cleaned and cleaned not in loaded_skills:
                loaded_skills.append(cleaned)

    def _detect_skills(tool_name: str, args: Any) -> None:
        if args is None:
            return
        lower_name = tool_name.lower()
        parsed_args: Mapping[str, Any] | None = None
        if isinstance(args, Mapping):
            parsed_args = args
        elif isinstance(args, str) and args.lstrip().startswith("{"):
            try:
                loaded = json.loads(args)
                if isinstance(loaded, Mapping):
                    parsed_args = loaded
            except json.JSONDecodeError:
                parsed_args = None
        if parsed_args is not None and ("skill" in lower_name or "skill_name" in parsed_args):
            _add_skill(parsed_args.get("skill_name") or parsed_args.get("skill") or parsed_args.get("name"))
        args_str = json.dumps(args, ensure_ascii=False) if not isinstance(args, str) else args
        for match in re.finditer(r"skills/([A-Za-z0-9_-]+)/SKILL\.md", args_str):
            _add_skill(match.group(1))

    for event in native_events or ():
        if not isinstance(event, Mapping):
            continue
        ev_type = str(event.get("event_type") or event.get("type") or "")
        payload = event.get("payload") if isinstance(event.get("payload"), Mapping) else {}
        if ev_type in ("skill.loaded", "skill_loaded"):
            _add_skill(payload.get("skill_name") or payload.get("name"))
            continue

        nested_tool = payload.get("tool") if isinstance(payload.get("tool"), Mapping) else None
        is_tool_event = ev_type in (
            "chat.tool_call",
            "chat.tool_result",
            "tool.call",
            "tool_call",
            "host_tool.requested",
            "tool.result",
        ) or nested_tool is not None
        if not is_tool_event:
            continue

        name = (
            (nested_tool.get("name") if nested_tool else None)
            or payload.get("tool_name")
            or payload.get("name")
        )
        if not isinstance(name, str) or not name.strip():
            continue
        clean_name = name.strip()

        call_id = (
            (nested_tool.get("call_id") if nested_tool else None)
            or payload.get("tool_call_id")
            or payload.get("call_id")
        )
        args = None
        if nested_tool is not None and nested_tool.get("arguments") is not None:
            args = nested_tool.get("arguments")
        elif payload.get("arguments") is not None:
            args = payload.get("arguments")
        elif payload.get("input") is not None:
            args = payload.get("input")

        result_val = None
        if nested_tool is not None and nested_tool.get("result") is not None:
            result_val = nested_tool.get("result")
        elif payload.get("rendered_result") is not None:
            result_val = payload.get("rendered_result")
        elif payload.get("result") is not None:
            result_val = payload.get("result")
        elif payload.get("output") is not None:
            result_val = payload.get("output")

        if ev_type in ("chat.tool_result", "tool.result") or payload.get("success") is not None:
            success = payload.get("success")
            if isinstance(success, bool):
                status = "completed" if success else "failed"
            else:
                status = str(
                    (nested_tool.get("status") if nested_tool else None)
                    or payload.get("status")
                    or "completed"
                )
        else:
            status = str(
                (nested_tool.get("status") if nested_tool else None)
                or payload.get("status")
                or ("requested" if ev_type in ("host_tool.requested", "chat.tool_call") else "unknown")
            )

        duration_ms = (
            (nested_tool.get("duration_ms") if nested_tool else None)
            or payload.get("duration_ms")
        )

        _detect_skills(clean_name, args)

        existing = by_call_id.get(call_id) if isinstance(call_id, str) and call_id else None
        if existing is not None:
            if status and status not in ("unknown", "requested", "running"):
                existing["status"] = status
            if duration_ms is not None:
                existing["duration_ms"] = duration_ms
            if args is not None and "arguments_preview" not in existing:
                a_prev, a_sha, a_trunc = _truncate_redacted(args, secret_values, max_chars)
                existing["arguments_preview"] = a_prev
                existing["arguments_sha256"] = a_sha
                existing["arguments_truncated"] = a_trunc
            if result_val is not None:
                r_prev, r_sha, r_trunc = _truncate_redacted(result_val, secret_values, max_chars)
                existing["result_preview"] = r_prev
                existing["result_sha256"] = r_sha
                existing["result_truncated"] = r_trunc
            continue

        entry: dict[str, Any] = {
            "name": clean_name,
            "call_id": call_id,
            "status": status,
            "duration_ms": duration_ms,
        }
        if args is not None:
            a_prev, a_sha, a_trunc = _truncate_redacted(args, secret_values, max_chars)
            entry["arguments_preview"] = a_prev
            entry["arguments_sha256"] = a_sha
            entry["arguments_truncated"] = a_trunc
        if result_val is not None:
            r_prev, r_sha, r_trunc = _truncate_redacted(result_val, secret_values, max_chars)
            entry["result_preview"] = r_prev
            entry["result_sha256"] = r_sha
            entry["result_truncated"] = r_trunc
        tool_calls.append(entry)
        if isinstance(call_id, str) and call_id:
            by_call_id[call_id] = entry

    return {
        "loaded_skills": loaded_skills,
        "tool_calls": tool_calls,
    }
