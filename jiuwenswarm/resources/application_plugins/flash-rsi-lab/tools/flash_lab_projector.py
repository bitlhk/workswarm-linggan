"""Read-only projection of Flash runner records (T09)."""

from __future__ import annotations

import copy
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

from flash_lab_process import plan_digest, _owned

_RUNNER_DIR = str(Path(__file__).resolve().parent.parent / "runner")
if _RUNNER_DIR not in sys.path:
    sys.path.insert(0, _RUNNER_DIR)

try:
    from workswarm_rsi_flash.live_telemetry import collect_run_live_activity as _collect_run_live_activity
except Exception:  # noqa: BLE001 - fallback cleanly if runner unavailable
    _collect_run_live_activity = None

TERMINAL = {"completed", "failed", "terminated", "incomplete"}


def list_runs(data_root: Path, *, cursor: int = 0, limit: int = 20,
              status: str | None = None, services: Any = None) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    droot = Path(data_root)
    runs_root = droot / "runs"
    display_name_cache: dict[tuple[str | None, str | None], str | None] = {}
    if runs_root.is_dir():
        for run_root in sorted(runs_root.iterdir()):
            project = _read_json(run_root / "plan.json")
            if not project:
                continue
            final = _read_json(run_root / "final.json")
            state = _state(run_root, final)
            if status and state != status:
                continue
            task_in = project.get("task_input") if isinstance(project.get("task_input"), dict) else {}
            output_cfg = task_in.get("output") if isinstance(task_in.get("output"), dict) else {}
            output_mode = output_cfg.get("mode") or ("file" if output_cfg.get("relative_path") else "chat_response")
            turns = task_in.get("turns") if isinstance(task_in.get("turns"), list) else None
            turn_count = len(turns) if turns else (1 if task_in.get("prompt") else 0)
            run_id_val = project.get("run_id") or run_root.name
            plugin_id = project.get("plugin_id")
            cache_key = (plugin_id if isinstance(plugin_id, str) else None,
                         project.get("source_root") if isinstance(project.get("source_root"), str) else None)
            if cache_key not in display_name_cache:
                display_name_cache[cache_key] = _resolve_plugin_display_name(
                    plugin_id, plan=project, data_root=droot, services=services
                )
            plugin_display_name = display_name_cache[cache_key]
            upgrade_info = _read_upgrade_state(droot, run_id_val, plan=project, services=services)
            rubric_ir_row = (final or {}).get("rubric_ir") or project.get("rubric_ir") or project.get("rubric")
            scale_factor, orig_scale_max = _rubric_scale_to_100_factor(rubric_ir_row)
            baseline_total, candidate_total, delta = _score_summary(final)
            if scale_factor != 1.0:
                if _is_number(baseline_total):
                    baseline_total = _scale_num_100(baseline_total, scale_factor)
                if _is_number(candidate_total):
                    candidate_total = _scale_num_100(candidate_total, scale_factor)
                if _is_number(baseline_total) and _is_number(candidate_total):
                    delta = _scale_num_100(float(candidate_total) - float(baseline_total), 1.0)
                elif _is_number(delta):
                    delta = _scale_num_100(delta, scale_factor)
            live_summary = None
            failure_summary = None
            if state == "running":
                events, _ = _events(run_root)
                live_summary = _build_live_summary(run_root, project, events)
            elif state == "failed" or (isinstance(final, dict) and final.get("execution_failed") is True):
                events, _ = _events(run_root)
                fail_info = _failure(final, events)
                if fail_info:
                    failure_summary = {
                        "code": fail_info.get("code"),
                        "reason": fail_info.get("reason"),
                        "label": fail_info.get("label"),
                        "recovery_hint": fail_info.get("recovery_hint"),
                        "role": fail_info.get("role"),
                        "stage": fail_info.get("stage"),
                    }
            raw_name = task_in.get("name")
            raw_prompt = " ".join(str(task_in.get("prompt") or "").split()).strip()
            prompt_preview = (raw_prompt[:60] + "…") if len(raw_prompt) > 60 else (raw_prompt or None)
            if isinstance(raw_name, str) and raw_name.strip() and raw_name.strip() != "任务":
                task_summary = raw_name.strip()
            elif raw_prompt:
                task_summary = (raw_prompt[:36] + "…") if len(raw_prompt) > 36 else raw_prompt
            else:
                task_summary = None
            rows.append({
                "run_id": run_id_val,
                "name": task_summary or raw_name,
                "task_summary": task_summary,
                "prompt_preview": prompt_preview,
                "plugin_id": plugin_id,
                "plugin_display_name": plugin_display_name or upgrade_info.get("plugin_display_name"),
                "output_mode": output_mode,
                "turn_count": turn_count,
                "engine": (project.get("effective_config") or {}).get("engine_ref"),
                "algorithm": (project.get("effective_config") or {}).get("algorithm_ref"),
                "status": state,
                "outcome": (final or {}).get("outcome"),
                "selected_ref": (final or {}).get("selected_ref"),
                "accepted": (final or {}).get("accepted"),
                "baseline_total": baseline_total,
                "candidate_total": candidate_total,
                "delta": delta,
                "scale_max": 100,
                **({"original_scale_max": orig_scale_max} if orig_scale_max is not None else {}),
                "upgrade_status": upgrade_info.get("state"),
                "live_summary": live_summary,
                "failure_summary": failure_summary,
                "updated_at": _mtime(run_root),
            })
    rows.sort(key=lambda row: row["updated_at"] or 0, reverse=True)
    start = max(int(cursor or 0), 0)
    page = rows[start:start + max(int(limit or 20), 1)]
    return {"runs": page, "next_cursor": start + len(page),
            "has_more": start + len(page) < len(rows)}


def project_run(run_root: Path, *, services=None) -> dict[str, Any]:
    root = Path(run_root)
    plan = _read_json(root / "plan.json") or {}
    historical=bool(plan.get('baseline_input') or plan.get('material_submission_id'))
    environment={'verified':False,'missing':['原任务执行时完整插件版本、工具及运行配置尚未验证']}
    if historical and services is not None:
        from flash_lab_equivalence import check_preflight
        environment=check_preflight(services,root.parent.parent,plan.get('material_submission_id'),
                                    (plan.get('task_input') or {}).get('source_task'))
    final = _read_json(root / "final.json")
    events, events_complete = _events(root)
    ids = ("task_id", "experiment_id", "run_id")
    events_bound = bool(final and final.get("schema_version") == "workswarm.task-optimization-final.v1" and events_complete
        and all(isinstance(plan.get(key), str) and plan[key] and final.get(key) == plan[key] for key in ids)
        and all(type(event.get("seq")) is int and event["seq"] == index
                and isinstance(event.get("type"), str) and isinstance(event.get("payload"), dict)
                and all(event.get(key) == plan[key] for key in ids)
                for index, event in enumerate(events, 1)))
    run_id_val = plan.get("run_id") or root.name
    plugin_upgrade_info = _read_upgrade_state(root.parent.parent, run_id_val, plan=plan, services=services)
    plugin_display_name = (
        plugin_upgrade_info.get("plugin_display_name")
        or _resolve_plugin_display_name(
            plan.get("plugin_id"), plan=plan, data_root=root.parent.parent, services=services
        )
    )
    selection = _selection(
        events,
        final,
        events_complete=events_complete,
        events_bound=events_bound,
        plugin_upgrade=plugin_upgrade_info,
    )
    stages: list[str] = []
    for event in events:
        stage = event.get("stage")
        if stage and stage not in stages:
            stages.append(stage)
    calls = []
    usage: dict[str, int | float] = {}
    artifacts = []
    artifact_ids = set()
    calls_root = root / "calls"
    if calls_root.is_dir():
        for call_root in sorted(calls_root.iterdir()):
            record = _read_json(call_root / "result.json")
            if record:
                calls.append({"call_id": record.get("call_id"),
                              "role": record.get("role"),
                              "status": record.get("status"),
                              "usage": (record.get("result") or {}).get("usage"),
                              "artifact_refs": record.get("artifact_refs") or []})
                for key, value in ((record.get("result") or {}).get("usage") or {}).items():
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        usage[key] = usage.get(key, 0) + value
                for reference in record.get("artifact_refs") or []:
                    if isinstance(reference, str) and reference not in artifact_ids:
                        artifact_ids.add(reference)
                        artifacts.append({"artifact_id": reference, "call_id": record.get("call_id")})
    for path in sorted((root / "artifacts").glob("*")):
        if path.is_file() and not path.is_symlink() and path.name not in artifact_ids:
            artifacts.append({"artifact_id": path.name, "call_id": None})
    rounds = _summarize_rounds(events)
    live_activity: list[dict[str, Any]] = []
    live_heartbeat_at: str | None = None
    if _collect_run_live_activity is not None:
        try:
            live_activity, live_heartbeat_at = _collect_run_live_activity(root, plan, events)
            if final is not None:
                live_activity = []
        except Exception:  # noqa: BLE001 - telemetry must never break projection
            live_activity = []
    raw_rubric_ir = (final or {}).get("rubric_ir") or plan.get("rubric_ir") or plan.get("rubric")
    norm_versions, norm_comparison, norm_rubric_ir = _normalize_projection_to_100(
        (final or {}).get("versions") or [],
        (final or {}).get("comparison") or {},
        raw_rubric_ir,
    )
    return {
        "schema_version": 1,
        "run_id": run_id_val,
        "historical": historical,
        "plugin_id": plan.get("plugin_id"),
        "plugin_display_name": plugin_display_name,
        **({"baseline_strategy":"fresh_pair",
            "reference_material_submission_id":plan.get("reference_material_submission_id"),
            "reference_report_sha256":plan.get("reference_report_sha256")}
           if plan.get("baseline_strategy")=="fresh_pair" else {}),
        **({"environment_equivalence":environment} if historical else {}),
        "status": _state(root, final),
        "plan_digest": plan_digest(plan),
        "config": plan.get("effective_config") or {},
        "task": plan.get("task_input") or {},
        "actual_stages": stages,
        "rounds": rounds,
        "live_activity": live_activity,
        "live_heartbeat_at": live_heartbeat_at,
        "progress": {"events": len(events),
                     "calls_started": sum(1 for e in events if e.get("type") == "call.started"),
                     "calls_completed": sum(1 for e in events if e.get("type") == "call.completed")},
        "calls": calls,
        "usage": usage,
        "artifacts": artifacts,
        "evidence": (final or {}).get("evidence") or {},
        "accepted": (final or {}).get("accepted"),
        "versions": norm_versions,
        "comparison": norm_comparison,
        "checks": (final or {}).get("checks") or {},
        "selection": selection,
        "outcome": (final or {}).get("outcome"),
        "rubric_ir": norm_rubric_ir,
        "rubric_raw_markdown": (final or {}).get("rubric_raw_markdown") or plan.get("rubric_raw_markdown"),
        "rubric_format": (final or {}).get("rubric_format") or plan.get("rubric_format"),
        "benchmark_reference": (final or {}).get("benchmark_reference"),
        "technical_errors": (final or {}).get("technical_errors") or [],
        "plugin_upgrade": plugin_upgrade_info,
        "failure": _failure(final, events),
        "limitations": (final or {}).get("limitations") or [],
        "missing": [] if final else ["final"],
    }


_VALID_STAGES = ("baseline", "diagnosis", "optimization", "verification", "selection")
_VALID_ROLES = ("target", "optimizer", "judge")
_UPPER_CODE_RE = re.compile(r"\b([A-Z][A-Z0-9_]{2,})\b")

_FAILURE_CATALOG: dict[str, tuple[str, str, str]] = {
    "TURN_LIMIT_EXCEEDED": (
        "turn_limit_exceeded",
        "执行步数达到上限",
        "任务步数触及单次执行上限，建议增加步数预算或简化任务步骤后重试",
    ),
    "BUDGET_EXHAUSTED": (
        "budget_exhausted",
        "调用或 Token 预算耗尽",
        "实验触及预算配额上限，请调高预算限制或缩减轮次/候选数后重新运行",
    ),
    "WALL_TIMEOUT": (
        "wall_timeout",
        "实验总时长超时",
        "实验运行总时长超过上限，建议放宽总时长限制或缩减演化规模后重试",
    ),
    "SHUTDOWN_FAILED": (
        "shutdown_failed",
        "执行子进程清理异常",
        "原生执行进程退出清理异常，可直接重试；若反复出现请检查本地运行环境",
    ),
    "JUDGE_EVIDENCE_NOT_READ": (
        "judge_evidence_not_read",
        "评审未读取完整交付证据",
        "评审模型未按要求读取完整交付物或轨迹文件，建议重试或检查评审模型稳定性",
    ),
    "API_CONNECTION_ERROR": (
        "connection_error",
        "模型接口连接失败",
        "上游模型接口网络中断或流式连接失败（如 181001），请检查网络与 API 连通性后重试",
    ),
    "EXECUTION_TIMEOUT": (
        "timeout",
        "单次调用超时",
        "单次模型或工具调用超时，请适当调大单次超时或检查模型响应速度后重试",
    ),
    "AUTHENTICATION_ERROR": (
        "authentication_error",
        "模型鉴权失败 (401)",
        "API Key 无效、过期或无权限，请在模型配置中核对密钥后重试",
    ),
    "PLUGIN_SELECTION_REQUIRED": (
        "plugin_selection_required",
        "尚未选择目标插件",
        "请先选择要优化的目标插件包后再创建实验",
    ),
    "RUBRIC_INVALID": (
        "rubric_invalid",
        "评分标准无效",
        "请检查评分标准维度、分值或格式是否完整有效后重新提交",
    ),
    "JUDGE_INPUT_PREPARATION_FAILED": (
        "judge_input_preparation_failed",
        "评审输入准备失败",
        "交付物或基线产物缺失导致无法构造评审输入，请确认任务产物完整后重试",
    ),
    "NATIVE_PROCESS_FAILED": (
        "native_process_failed",
        "原生执行进程异常",
        "子进程执行返回错误，请查看错误详情排查插件配置或运行时依赖后重试",
    ),
}


def _extract_embedded_error(text: str) -> tuple[str | None, str | None]:
    """Extract inner error code/message from wrapped strings like 'NATIVE_PROCESS_FAILED: {...}'."""
    if not text:
        return None, None
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                inner_code = parsed.get("code") or parsed.get("error_code")
                inner_msg = parsed.get("message") or parsed.get("error") or parsed.get("detail")
                return (
                    str(inner_code).strip() if isinstance(inner_code, str) and inner_code.strip() else None,
                    str(inner_msg).strip() if isinstance(inner_msg, str) and inner_msg.strip() else None,
                )
        except json.JSONDecodeError:
            pass
    if ":" in text:
        prefix, rest = text.split(":", 1)
        rest_clean = rest.strip()
        if prefix.strip() == "NATIVE_PROCESS_FAILED" and rest_clean:
            m = _UPPER_CODE_RE.fullmatch(rest_clean)
            if m:
                return m.group(1), rest_clean
            return None, rest_clean
    return None, None


def _classify_failure_code(
    raw_code: str,
    inner_code: str | None,
    corpus_lower: str,
    corpus_upper: str,
) -> tuple[str, str, str, str]:
    # 1. Specific high-signal network / auth / timeout patterns (even inside RUNTIME_ERROR)
    if (
        "apiconnectionerror" in corpus_lower
        or "connection error" in corpus_lower
        or "181001" in corpus_lower
        or "api_connection_error" in corpus_lower
    ):
        reason, label, hint = _FAILURE_CATALOG["API_CONNECTION_ERROR"]
        return "API_CONNECTION_ERROR", reason, label, hint
    if (
        "authenticationerror" in corpus_lower
        or "authentication_error" in corpus_lower
        or re.search(r"\b401\b", corpus_lower) is not None
    ):
        reason, label, hint = _FAILURE_CATALOG["AUTHENTICATION_ERROR"]
        return "AUTHENTICATION_ERROR", reason, label, hint
    if (
        "wall_timeout" in corpus_lower
    ):
        reason, label, hint = _FAILURE_CATALOG["WALL_TIMEOUT"]
        return "WALL_TIMEOUT", reason, label, hint
    if (
        "execution_timeout" in corpus_lower
        or "apitimeouterror" in corpus_lower
        or "timed out" in corpus_lower
    ):
        reason, label, hint = _FAILURE_CATALOG["EXECUTION_TIMEOUT"]
        return "EXECUTION_TIMEOUT", reason, label, hint

    # 2. Exact catalog match on inner_code, raw_code, or uppercase tokens in corpus
    candidates: list[str] = []
    if inner_code:
        candidates.append(inner_code.upper())
    if raw_code:
        candidates.append(raw_code.split(":", 1)[0].strip().upper())
    candidates.extend(_UPPER_CODE_RE.findall(corpus_upper))
    for code_tok in candidates:
        if code_tok in _FAILURE_CATALOG and code_tok != "NATIVE_PROCESS_FAILED":
            reason, label, hint = _FAILURE_CATALOG[code_tok]
            return code_tok, reason, label, hint

    # 3. Generic NATIVE_PROCESS_FAILED / RUNTIME_ERROR fallback (never collapse to unknown)
    if "NATIVE_PROCESS_FAILED" in candidates or "RUNTIME_ERROR" in candidates:
        code = (
            inner_code.upper()
            if inner_code and inner_code.upper() not in ("RUNTIME_ERROR", "ERROR")
            else "NATIVE_PROCESS_FAILED"
        )
        reason, label, hint = _FAILURE_CATALOG["NATIVE_PROCESS_FAILED"]
        return code, reason, label, hint

    fallback_code = next((c for c in candidates if c), "UNKNOWN_ERROR")
    return fallback_code, "unknown", "执行异常", "请查看完整错误详情与事件日志排查原因后重试"


def _infer_failure_role(failure: dict, event: dict, detail_text: str) -> str | None:
    if failure.get("role") in _VALID_ROLES:
        return failure["role"]
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    if payload.get("role") in _VALID_ROLES:
        return payload["role"]
    lower = detail_text.lower()
    for role in _VALID_ROLES:
        if lower.startswith(role) or f"{role} " in lower or f"{role}调用" in lower:
            return role
    return None


def _failure(final: dict | None, events: list[dict]) -> dict | None:
    if not final or final.get('execution_failed') is not True:
        return None
    failure = final.get('failure') if isinstance(final.get('failure'), dict) else {}
    raw_code = str(failure.get('code') or '').strip()
    raw_detail = str(failure.get('detail') or '').strip()
    raw_error = str(failure.get('error') or '').strip()

    if raw_code == 'RUBRIC_INVALID' and failure.get('native_started') is False:
        reason, label, hint = _FAILURE_CATALOG['RUBRIC_INVALID']
        return {
            'role': None,
            'stage': 'baseline',
            'reason': reason,
            'code': 'RUBRIC_INVALID',
            'detail': raw_detail or raw_error or '评分标准不可读取或格式无效',
            'label': label,
            'recovery_hint': hint,
            'native_started': False,
            'exit_confirmed': False,
        }
    if (raw_code == 'JUDGE_INPUT_PREPARATION_FAILED'
            and failure.get('role') == 'judge' and failure.get('native_started') is False):
        event = next((e for e in reversed(events) if e.get('type') == 'run.failed'
                      and isinstance(e.get('payload'), dict)
                      and e['payload'].get('code') == 'JUDGE_INPUT_PREPARATION_FAILED'), {})
        stage = event.get('stage') if event.get('stage') in _VALID_STAGES else None
        reason, label, hint = _FAILURE_CATALOG['JUDGE_INPUT_PREPARATION_FAILED']
        return {
            'role': 'judge',
            'stage': stage,
            'reason': reason,
            'code': 'JUDGE_INPUT_PREPARATION_FAILED',
            'detail': raw_detail or raw_error or '评审输入准备失败',
            'label': label,
            'recovery_hint': hint,
            'native_started': False,
        }

    call_id = failure.get('call_id')
    event = next(
        (e for e in reversed(events) if e.get('type') == 'run.failed' and call_id and e.get('call_id') == call_id),
        None,
    )
    if event is None:
        event = next((e for e in reversed(events) if e.get('type') == 'run.failed'), {})

    reason_codes = [str(x) for x in (final.get('reason_codes') or []) if isinstance(x, str)]
    inner_code, inner_msg = _extract_embedded_error(raw_code)
    if not inner_code and not inner_msg:
        inner_code, inner_msg = _extract_embedded_error(raw_error or raw_detail)
    if not inner_code and not inner_msg and reason_codes:
        inner_code, inner_msg = _extract_embedded_error(reason_codes[0])

    corpus_parts = [raw_code, raw_detail, raw_error, inner_code or '', inner_msg or '', *reason_codes]
    corpus = ' '.join(p for p in corpus_parts if p)
    code, reason, label, recovery_hint = _classify_failure_code(
        raw_code, inner_code, corpus.lower(), corpus.upper()
    )

    detail_parts: list[str] = []
    if raw_detail:
        detail_parts.append(raw_detail)
    if inner_msg and inner_msg not in detail_parts:
        detail_parts.append(inner_msg)
    elif raw_error and raw_error not in detail_parts:
        detail_parts.append(raw_error)
    elif raw_code and raw_code not in detail_parts and not detail_parts:
        detail_parts.append(raw_code)
    detail = ': '.join(detail_parts)[:500] if detail_parts else code

    role = _infer_failure_role(failure, event, detail)
    stage = event.get('stage') if event.get('stage') in _VALID_STAGES else None
    result: dict[str, Any] = {
        'role': role,
        'stage': stage,
        'reason': reason,
        'code': code,
        'detail': detail,
        'label': label,
        'recovery_hint': recovery_hint,
        'exit_confirmed': failure.get('exit_confirmed') is True,
    }
    if 'native_started' in failure:
        result['native_started'] = failure.get('native_started')
    return result


def _selection(
    events: list[dict],
    final: dict | None,
    *,
    events_complete: bool = False,
    events_bound: bool = False,
    plugin_upgrade: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not final:
        return {"status": "missing", "selected_ref": None, "reason_codes": [],
                "accepted": None, "local_loaded": False, "source_refs": [],
                "export_event_complete": False}
    decided = [event for event in events if event.get("type") == "selection.decided"]
    selected = final.get("selected_ref")
    source_refs = [event.get("seq") for event in decided if event.get("seq") is not None]
    status = "missing"
    if len(decided) > 1 or (selected is None and decided):
        status = "conflict"
    elif len(decided) == 1 and isinstance(selected, str) and selected:
        event = decided[0]
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        final_accepted = final.get("accepted")
        final_reasons = final.get("reason_codes")
        event_accepted = payload.get("accepted")
        event_reasons = payload.get("reason_codes")
        version_ref = event.get("version_ref")
        versions = final.get("versions")
        matches = [v for v in versions if isinstance(v, dict) and v.get("version_ref") == selected] if isinstance(versions, list) else []
        matched = matches[0] if len(matches) == 1 else None
        matched_label = matched.get("label") if isinstance(matched, dict) else None
        label_valid = isinstance(matched_label, str) and bool(matched_label)
        label_matches_acceptance = (
            (matched_label != "baseline" and matched.get("valid") is not False and matched.get("major_error") != "present")
            if final_accepted is True
            else (matched_label == "baseline")
        ) if isinstance(matched, dict) and isinstance(final_accepted, bool) else False
        if (payload.get("selected_ref") is not None and payload.get("selected_ref") != selected
                or version_ref is not None and version_ref != selected
                or isinstance(event_accepted, bool) and isinstance(final_accepted, bool) and event_accepted != final_accepted
                or isinstance(event_reasons, list) and isinstance(final_reasons, list) and event_reasons != final_reasons
                or final_accepted is True and isinstance(final_reasons, list) and bool(final_reasons)
                or final_accepted is True and final.get("outcome") in ("no_improvement", "invalid", "inconclusive")
                or final_accepted is False and final.get("outcome") == "improvement"
                or len(matches) > 1
                or (len(matches) == 1 and isinstance(final_accepted, bool) and label_valid and not label_matches_acceptance)):
            status = "conflict"
        elif (payload.get("selected_ref") == selected and version_ref == selected
              and isinstance(event_accepted, bool) and isinstance(final_accepted, bool)
              and isinstance(event_reasons, list) and isinstance(final_reasons, list)
              and len(matches) == 1 and label_valid and label_matches_acceptance):
            status = "recorded"
    if status == "recorded" and not events_bound:
        status = "missing"
    completed = [event for event in events if event.get("type") == "run.completed"]
    versions = final.get("versions")
    matches = [v for v in versions if isinstance(v, dict) and v.get("version_ref") == selected] if isinstance(versions, list) and isinstance(selected, str) and selected else []
    if not decided and len(matches) > 1:
        status = "conflict"
    if (not decided and events_bound and len(matches) == 1 and matches[0].get("label") == "baseline" and final.get("accepted") is False
            and final.get("outcome") == "invalid" and final.get("reason_codes") == ["PATCH_INVALID"]
            and len(completed) == 1 and completed[0] is events[-1]
            and completed[0].get("version_ref") == selected
            and completed[0]["payload"].get("selected_ref") == selected
            and completed[0]["payload"].get("accepted") is False
            and completed[0]["payload"].get("outcome") == "invalid"):
        status = "final_only"
    export_event_complete = bool(
        events_bound and status == "recorded" and final.get("accepted") is True and final.get("reason_codes") == []
        and len(completed) == 1 and completed[0] is events[-1]
        and isinstance(completed[0].get("seq"), int) and isinstance(decided[0].get("seq"), int)
        and completed[0]["seq"] > decided[0]["seq"]
        and isinstance(completed[0].get("payload"), dict)
        and completed[0]["payload"].get("selected_ref") == selected
        and completed[0]["payload"].get("accepted") is True)
    upgrade_state = plugin_upgrade.get("state") if isinstance(plugin_upgrade, dict) else None
    if isinstance(upgrade_state, str) and upgrade_state:
        local_loaded = upgrade_state == "loaded_in_new_session"
    elif isinstance(final.get("local_loaded"), bool):
        local_loaded = final["local_loaded"]
    else:
        local_loaded = False
    return {
        "status": status,
        "selected_ref": selected,
        "reason_codes": list(final["reason_codes"]) if isinstance(final.get("reason_codes"), list) else [],
        "accepted": final.get("accepted"),
        "local_loaded": local_loaded,
        "source_refs": source_refs,
        "export_event_complete": export_event_complete,
    }


def _state(run_root: Path, final: dict | None) -> str:
    if final:
        if final.get("execution_failed") is True:
            return "failed"
        if "CANCELLED" in (final.get("reason_codes") or []):
            return "terminated"
        return final.get("status") or ("completed" if final.get("outcome") else "incomplete")
    process = _read_json(run_root / "process.json")
    if process:
        recorded = process.get("state")
        if recorded in TERMINAL:
            return recorded
        return "running" if _owned(process, run_root.resolve()) else "incomplete"
    return "created"


def _events(root: Path) -> tuple[list[dict], bool]:
    path = root / "events.jsonl"
    if not path.is_file():
        return [], False
    try:
        data = path.read_bytes()
    except OSError:
        return [], False
    complete = bool(data and data.endswith(b"\n"))
    if data and not data.endswith(b"\n"):
        data = data[: data.rfind(b"\n") + 1]
    events = []
    for line in data.splitlines():
        try:
            event = json.loads(line)
            if not isinstance(event, dict):
                complete = False
                break
            events.append(event)
        except (json.JSONDecodeError, UnicodeDecodeError):
            complete = False
            break
    return events, complete


def _read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _summarize_rounds(events: list[dict]) -> list[dict[str, Any]]:
    by_round: dict[int, dict[str, Any]] = {}
    for event in events:
        etype = event.get("type")
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        if etype == "round.started" and isinstance(payload.get("round"), int):
            r = payload["round"]
            by_round[r] = {
                "round": r,
                "parent_version_ids": list(payload.get("parent_version_ids") or []),
                "candidates_per_round": payload.get("candidates_per_round"),
                "beam_width": payload.get("beam_width"),
                "slots": list(payload.get("slots") or []),
                "accepted_version_ids": [],
                "retained_parents": [],
                "rejected": [],
            }
        elif etype == "round.selected" and isinstance(payload.get("round"), int):
            r = payload["round"]
            entry = by_round.setdefault(r, {"round": r})
            entry["accepted_version_ids"] = list(payload.get("accepted_version_ids") or [])
            entry["retained_parents"] = list(payload.get("retained_parents") or [])
            entry["rejected"] = list(payload.get("rejected") or [])
            entry["rule_summary"] = payload.get("rule_summary")
    return [by_round[k] for k in sorted(by_round)]


def _resolve_plugin_display_name(
    plugin_id: Any, *, plan: dict[str, Any] | None = None, data_root: Path | None = None, services: Any = None
) -> str | None:
    try:
        import flash_lab_plugin_upgrade as plugin_upgrade

        return plugin_upgrade.resolve_plugin_display_name(
            plugin_id, plan=plan, data_root=data_root, services=services
        )
    except Exception:
        pid = plugin_id.strip() if isinstance(plugin_id, str) and plugin_id.strip() else None
        return pid if pid and pid != "任务" else None


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _rubric_scale_to_100_factor(rubric_ir: Any) -> tuple[float, float | int | None]:
    if not isinstance(rubric_ir, dict):
        return 1.0, None
    agg = rubric_ir.get("aggregation")
    if not isinstance(agg, dict):
        return 1.0, None
    kind = agg.get("kind")
    raw_max = agg.get("scale_max")
    if not _is_number(raw_max) and kind == "sum":
        raw_max = agg.get("max_total")
    if not _is_number(raw_max):
        return 1.0, None
    max_f = float(raw_max)
    if max_f <= 0 or math.isclose(max_f, 100.0):
        return 1.0, None
    orig = int(max_f) if max_f.is_integer() else max_f
    return 100.0 / max_f, orig


def _scale_num_100(val: Any, factor: float) -> float | int:
    scaled = round(float(val) * factor, 1)
    if scaled == 0.0:
        return 0
    return int(scaled) if scaled.is_integer() else scaled


def _proportional_100_maxes_proj(raw_values: list[float]) -> list[float | int]:
    total = sum(raw_values)
    if total <= 0:
        return [int(v) if float(v).is_integer() else v for v in raw_values]
    exact = [v * 100.0 / total for v in raw_values]
    if all(abs(v - round(v)) < 1e-6 for v in exact):
        return [int(round(v)) for v in exact]
    tenths = [math.floor(v * 10.0) for v in exact]
    rem = 1000 - sum(tenths)
    order = sorted(range(len(exact)), key=lambda i: (exact[i] * 10.0 - tenths[i]), reverse=True)
    for idx in order[: max(0, rem)]:
        tenths[idx] += 1
    out: list[float | int] = []
    for t in tenths:
        val = round(t / 10.0, 1)
        out.append(int(val) if float(val).is_integer() else val)
    return out


def _normalize_projection_to_100(
    versions: Any,
    comparison: Any,
    rubric_ir: Any,
) -> tuple[list[Any], dict[str, Any], Any]:
    factor, orig_max = _rubric_scale_to_100_factor(rubric_ir)
    agg = rubric_ir.get("aggregation") if isinstance(rubric_ir, dict) else None
    is_weighted = isinstance(agg, dict) and agg.get("kind") == "weighted_avg"
    if factor == 1.0 and not is_weighted:
        return (
            versions if isinstance(versions, list) else [],
            comparison if isinstance(comparison, dict) else {},
            rubric_ir,
        )
    out_versions = copy.deepcopy(versions) if isinstance(versions, list) else []
    rubric_weights_by_id: dict[str, float] = {}
    rubric_weights_by_name: dict[str, float] = {}
    if isinstance(rubric_ir, dict) and isinstance(rubric_ir.get("dimensions"), list):
        for rdim in rubric_ir["dimensions"]:
            if isinstance(rdim, dict) and _is_number(rdim.get("weight")) and float(rdim["weight"]) > 0:
                if rdim.get("id"):
                    rubric_weights_by_id[str(rdim["id"])] = float(rdim["weight"])
                if rdim.get("name"):
                    rubric_weights_by_name[str(rdim["name"])] = float(rdim["weight"])

    active_alloc_by_id: dict[str, float | int] = {}
    active_alloc_by_name: dict[str, float | int] = {}

    for ver in out_versions:
        if not isinstance(ver, dict):
            continue
        if factor != 1.0 and _is_number(ver.get("total")):
            ver["total"] = _scale_num_100(ver["total"], factor)
        dims = ver.get("dimensions")
        if isinstance(dims, list) and dims:
            if is_weighted:
                active_dims = [
                    d for d in dims
                    if isinstance(d, dict)
                    and d.get("state") != "not_applicable"
                    and not (_is_number(d.get("effective_weight")) and float(d["effective_weight"]) == 0.0)
                ]
                if not active_dims:
                    active_dims = [d for d in dims if isinstance(d, dict)]
                active_set = {id(d) for d in active_dims}
                active_weights: list[float] = []
                for d in active_dims:
                    if _is_number(d.get("effective_weight")) and float(d["effective_weight"]) > 0:
                        w = float(d["effective_weight"])
                    elif _is_number(d.get("weight")) and float(d["weight"]) > 0:
                        w = float(d["weight"])
                    elif str(d.get("id") or "") in rubric_weights_by_id:
                        w = rubric_weights_by_id[str(d.get("id"))]
                    elif str(d.get("name") or "") in rubric_weights_by_name:
                        w = rubric_weights_by_name[str(d.get("name"))]
                    else:
                        w = 1.0
                    active_weights.append(w)
                allocs = _proportional_100_maxes_proj(active_weights)
                for d, alloc in zip(active_dims, allocs):
                    if d.get("id") and str(d["id"]) not in active_alloc_by_id:
                        active_alloc_by_id[str(d["id"])] = alloc
                    if d.get("name") and str(d["name"]) not in active_alloc_by_name:
                        active_alloc_by_name[str(d["name"])] = alloc
                    orig_dim_max = (
                        float(d["max_score"])
                        if _is_number(d.get("max_score")) and float(d["max_score"]) > 0
                        else float(orig_max or 100.0)
                    )
                    d["min_score"] = 0
                    d["max_score"] = alloc
                    if _is_number(d.get("score")):
                        d["score"] = _scale_num_100(float(d["score"]) / orig_dim_max * float(alloc), 1.0)
                for d in dims:
                    if isinstance(d, dict) and id(d) not in active_set:
                        d["min_score"] = 0
                        d["max_score"] = 0
            elif factor != 1.0:
                for dim in dims:
                    if not isinstance(dim, dict):
                        continue
                    if _is_number(dim.get("score")):
                        dim["score"] = _scale_num_100(dim["score"], factor)
                    if _is_number(dim.get("max_score")):
                        dim["max_score"] = _scale_num_100(dim["max_score"], factor)
                    if "min_score" in dim and _is_number(dim.get("min_score")):
                        dim["min_score"] = 0

    out_comp = copy.deepcopy(comparison) if isinstance(comparison, dict) else {}
    if factor != 1.0:
        if _is_number(out_comp.get("baseline_total")):
            out_comp["baseline_total"] = _scale_num_100(out_comp["baseline_total"], factor)
        if _is_number(out_comp.get("candidate_total")):
            out_comp["candidate_total"] = _scale_num_100(out_comp["candidate_total"], factor)
        if _is_number(out_comp.get("baseline_total")) and _is_number(out_comp.get("candidate_total")):
            out_comp["delta"] = _scale_num_100(float(out_comp["candidate_total"]) - float(out_comp["baseline_total"]), 1.0)
        elif _is_number(out_comp.get("delta")):
            out_comp["delta"] = _scale_num_100(out_comp["delta"], factor)

    out_rubric = copy.deepcopy(rubric_ir) if isinstance(rubric_ir, dict) else rubric_ir
    if isinstance(out_rubric, dict):
        next_agg = dict(out_rubric.get("aggregation") or {})
        next_agg["scale_min"] = 0
        next_agg["scale_max"] = 100
        if orig_max is not None:
            next_agg["original_scale_max"] = orig_max
        if is_weighted:
            next_agg["original_aggregation_kind"] = "weighted_avg"
            next_agg["kind"] = "sum"
            next_agg["max_total"] = 100
            out_rubric["aggregation"] = next_agg
            rdims = out_rubric.get("dimensions")
            if isinstance(rdims, list) and rdims:
                if active_alloc_by_id or active_alloc_by_name:
                    for rdim in rdims:
                        if not isinstance(rdim, dict):
                            continue
                        did = str(rdim.get("id") or "")
                        dname = str(rdim.get("name") or "")
                        rdim["min_score"] = 0
                        if did in active_alloc_by_id:
                            rdim["max_score"] = active_alloc_by_id[did]
                        elif dname in active_alloc_by_name:
                            rdim["max_score"] = active_alloc_by_name[dname]
                        else:
                            rdim["max_score"] = 0
                else:
                    rweights = [
                        float(rdim["weight"])
                        if isinstance(rdim, dict) and _is_number(rdim.get("weight")) and float(rdim["weight"]) > 0
                        else 1.0
                        for rdim in rdims
                    ]
                    rallocs = _proportional_100_maxes_proj(rweights)
                    for rdim, alloc in zip(rdims, rallocs):
                        if not isinstance(rdim, dict):
                            continue
                        rdim["min_score"] = 0
                        rdim["max_score"] = alloc
        else:
            if next_agg.get("kind") == "sum":
                next_agg["max_total"] = 100
            out_rubric["aggregation"] = next_agg
            rdims = out_rubric.get("dimensions")
            if isinstance(rdims, list) and factor != 1.0:
                for rdim in rdims:
                    if not isinstance(rdim, dict):
                        continue
                    if _is_number(rdim.get("max_score")):
                        rdim["max_score"] = _scale_num_100(rdim["max_score"], factor)
                    if "min_score" in rdim and _is_number(rdim.get("min_score")):
                        rdim["min_score"] = 0
    return out_versions, out_comp, out_rubric


def _score_summary(final: dict[str, Any] | None) -> tuple[float | None, float | None, float | None]:
    if not isinstance(final, dict):
        return None, None, None
    comp = final.get("comparison") if isinstance(final.get("comparison"), dict) else {}
    baseline_total = comp.get("baseline_total") if _is_number(comp.get("baseline_total")) else None
    candidate_total = comp.get("candidate_total") if _is_number(comp.get("candidate_total")) else None
    delta = comp.get("delta") if _is_number(comp.get("delta")) else None
    if baseline_total is None and isinstance(final.get("versions"), list):
        for ver in final["versions"]:
            if isinstance(ver, dict) and (ver.get("label") == "baseline" or ver.get("version_id") == "b0"):
                if _is_number(ver.get("total")):
                    baseline_total = ver["total"]
                break
    if delta is None and baseline_total is not None and candidate_total is not None:
        delta = round(float(candidate_total) - float(baseline_total), 4)
    return baseline_total, candidate_total, delta


def _build_live_summary(run_root: Path, plan: dict[str, Any], events: list[dict]) -> dict[str, Any]:
    eff = plan.get("effective_config") if isinstance(plan.get("effective_config"), dict) else {}
    alg_params = eff.get("algorithm_params") if isinstance(eff.get("algorithm_params"), dict) else {}
    max_rounds = (
        alg_params["max_rounds"]
        if isinstance(alg_params.get("max_rounds"), int) and alg_params["max_rounds"] > 0
        else None
    )
    candidates_per_round = (
        alg_params["candidates_per_round"]
        if isinstance(alg_params.get("candidates_per_round"), int) and alg_params["candidates_per_round"] > 0
        else None
    )
    if max_rounds is not None and candidates_per_round is not None:
        total_versions: int | None = 1 + max_rounds * candidates_per_round
    elif eff.get("algorithm_ref") == "flashrsi_task_patch_v1":
        total_versions = 2
    else:
        total_versions = None

    round_index = 0
    completed_versions: set[str] = set()
    for ev in events:
        etype = ev.get("type")
        payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        if etype == "round.started" and isinstance(payload.get("round"), int):
            round_index = max(round_index, payload["round"])
        elif etype in ("evaluation.completed", "candidate.failed", "arm.failed"):
            vid = payload.get("version_id") or ev.get("version_ref")
            if isinstance(vid, str) and vid:
                completed_versions.add(vid)

    live_activity: list[dict[str, Any]] = []
    live_heartbeat_at: str | None = None
    if _collect_run_live_activity is not None:
        try:
            live_activity, live_heartbeat_at = _collect_run_live_activity(run_root, plan, events)
        except Exception:  # noqa: BLE001
            live_activity = []

    idle_vals = [
        item["idle_seconds"]
        for item in live_activity
        if isinstance(item, dict) and _is_number(item.get("idle_seconds"))
    ]
    idle_seconds = min(idle_vals) if idle_vals else None
    action_label = next(
        (
            item["action_label"]
            for item in live_activity
            if isinstance(item, dict)
            and isinstance(item.get("action_label"), str)
            and item["action_label"].strip()
        ),
        None,
    )
    return {
        "round_index": round_index,
        "current_round": round_index,
        "max_rounds": max_rounds,
        "completed_versions": len(completed_versions),
        "total_versions": total_versions,
        "active_calls": len(live_activity),
        "idle_seconds": idle_seconds,
        "action_label": action_label,
        "heartbeat_at": live_heartbeat_at,
    }


def _read_upgrade_state(
    data_root: Path, run_id: str, *, plan: dict[str, Any] | None = None, services: Any = None
) -> dict[str, Any]:
    try:
        import flash_lab_plugin_upgrade as plugin_upgrade

        return plugin_upgrade.read_upgrade_status(data_root, run_id, plan=plan, services=services)
    except Exception:
        pid = (plan or {}).get("plugin_id")
        return {
            "state": "not_upgraded",
            "plugin_id": pid,
            "plugin_display_name": pid if isinstance(pid, str) and pid and pid != "任务" else None,
            "installed_version": None,
            "target_version": None,
            "backup_id": None,
            "backup_dir": None,
            "applied_at": None,
            "rolled_back_at": None,
            "restored_version": None,
            "candidate_snapshot_sha256": None,
            "loaded_session_receipt": None,
        }


def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None
