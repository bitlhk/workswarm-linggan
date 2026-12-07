"""Lab HTTP route dispatch for the flash-rsi-lab plugin (T09)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from flash_lab_artifacts import export_candidate, read_artifact
from flash_lab_models import LabError
from flash_lab_preparation import create as create_experiment
from flash_lab_preparation import preview as preview_experiment
from flash_lab_process import start_run, stop_run, _run_root as supervised_run_root
from flash_lab_projector import list_runs, project_run
from flash_lab_tasks import get_turns, list_sessions
from flash_lab_materials import inspect as inspect_materials, freeze as freeze_materials
from flash_lab_benchmark_job import start_job as start_benchmark_job, get_job_status as benchmark_job_status
from flash_lab_benchmark_job import get_research_status as research_job_status
from flash_lab_rubric_parse import parse_rubric as parse_rubric_ir
import flash_lab_plugin_upgrade as plugin_upgrade

SCHEMA_VERSION = 1


def dispatch(method: str, path: str, query: dict, body: dict, *, services: Any) -> dict[str, Any]:
    handler = _ROUTES.get((str(method).upper(), str(path)))
    if handler is None:
        return _failure("ROUTE_NOT_FOUND", f"未知路由: {method} {path}")
    try:
        result = handler(query or {}, body or {}, services)
    except LabError as error:
        return _failure(error.code, error.message)
    except Exception as error:  # noqa: BLE001 - API must return a payload
        return _failure("LAB_ERROR", str(error) or error.__class__.__name__)
    return {"success": True, "schema_version": SCHEMA_VERSION, **result}


def _bootstrap(query, body, services) -> dict:
    del query, body
    upgrade_ready, handler_version = plugin_upgrade.probe_capability(services)
    return {
        "catalog": services.catalog(),
        "defaults": {},
        "capabilities": {
            "local_only": True,
            "docker": False,
            "pause": False,
            "resume": False,
            "terminate": True,
            "plugin_upgrade": upgrade_ready,
            "plugin_upgrade_handler_version": handler_version,
        },
        "readiness": services.readiness(),
    }


def _experiment(query, body, services) -> dict:
    del query
    action = body.get("action")
    if action == "preview":
        return {"preview": preview_experiment(body, services=services)}
    if action == "create":
        return {"created": create_experiment(body, services=services)}
    raise LabError("ACTION_INVALID", "action 必须是 preview 或 create")


def _task_sources(query, body, services) -> dict:
    del query, body, services
    return {"sessions": list_sessions()}


def _task_turns(query, body, services) -> dict:
    del body, services
    return {"turns": get_turns(query.get("session_id"))}


def _materials_check(query, body, services) -> dict:
    del query, services
    return {"inspection": inspect_materials(body.get("session_id"), body.get("request_ids"), body.get("supplements"))}


def _materials_freeze(query, body, services) -> dict:
    del query
    root=_data_root(services)
    submission=freeze_materials(root,body.get("session_id"),body.get("request_ids"),body.get("expected_digest"),body.get("supplements"))
    try:status=(start_benchmark_job(services,root,submission['submission_id']) if getattr(services,'benchmark_auto_collection_enabled',True)
                else {'material_submission_id':submission['submission_id'],'status':'not_started','official_ready':False})
    except Exception:status={'material_submission_id':submission['submission_id'],'status':'failed','official_ready':False}
    return {"submission":{**submission,'benchmark_job':status}}


def _benchmark_status(query,body,services):
    del body
    return {'benchmark_job':benchmark_job_status(_data_root(services),query.get('submission_id'))}


def _research_status(query,body,services):
    del body
    return {'research_job':research_job_status(_data_root(services),query.get('submission_id'),query.get('model_ref'))}


def _start(query, body, services) -> dict:
    del query
    return start_run(
        body.get("run_id"), expected_plan_digest=body.get("expected_plan_digest"),
        services=services,
    )


def _runs(query, body, services) -> dict:
    del body
    return list_runs(
        _data_root(services),
        cursor=int(query.get("cursor") or 0),
        limit=int(query.get("limit") or 20),
        status=query.get("status"),
        services=services,
    )


def _run(query, body, services) -> dict:
    del body
    root = _run_root(services, query.get("run_id"))
    return project_run(root,services=services)


def _events(query, body, services) -> dict:
    del body
    root = _run_root(services, query.get("run_id"))
    return _read_events(root / "events.jsonl",
                        after_seq=int(query.get("after_seq") or 0),
                        limit=query.get("limit"))


def _call_record(query, body, services) -> dict:
    del body
    root = _run_root(services, query.get("run_id"))
    call_id = query.get("call_id")
    if (not isinstance(call_id, str) or not call_id
            or "/" in call_id or "\\" in call_id or ".." in call_id):
        raise LabError("REFERENCE_MISMATCH", "call_id 无效")
    call_root = root / "calls" / call_id
    path = call_root / "result.json"
    # Resolve ownership before reading either the receipt or its registered refs.
    # A sibling call or a symlinked calls directory is not this call's record.
    try:
        if (call_root.resolve(strict=True) != call_root
                or path.resolve(strict=True) != path or not path.is_file()):
            raise ValueError("call path is not owned")
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict) or record.get("call_id", call_id) != call_id:
            raise ValueError("call receipt is not bound")
    except (OSError, ValueError, RuntimeError):
        raise LabError("REFERENCE_MISMATCH", "调用不属于该运行或记录无效") from None

    result = record.get("result")
    result = result if isinstance(result, dict) else {}
    refs = result.get("event_refs") or []
    if not isinstance(refs, list):
        raise LabError("REFERENCE_MISMATCH", "原生轨迹引用无效")
    paths = []
    for reference in refs:
        try:
            if not isinstance(reference, str) or not reference:
                raise ValueError("empty reference")
            candidate = Path(reference)
            candidate = (candidate if candidate.is_absolute() else call_root / candidate).resolve()
            if (not candidate.is_relative_to(call_root)
                    or (candidate.exists() and not candidate.is_file())):
                raise ValueError("reference is not a call-owned file")
        except (OSError, ValueError, RuntimeError):
            raise LabError("REFERENCE_MISMATCH", "原生轨迹引用不属于该调用") from None
        if candidate not in paths:
            paths.append(candidate)
    return {"record": record, **_native_event_page(
        paths, cursor=query.get("cursor"), limit=query.get("limit"),
        session_ref=result.get("session_ref"),
    )}


def _native_event_page(paths, *, cursor, limit, session_ref) -> dict:
    """Page only registered call-owned JSONL, preserving the last full-line offset.

    Cursors contain an index and byte offset, never a filename. Native event
    arrays are bounded by 100 records and 64 KiB; an oversized or invalid line
    stops the prefix rather than manufacturing a partial event.
    """
    try:
        count = 100 if limit is None else int(str(limit))
        if count < 1:
            raise ValueError("limit")
        count = min(count, 100)
        if cursor in (None, "", 0, "0"):
            index, offset = 0, 0
        else:
            parts = str(cursor).split(":")
            if len(parts) != 2 or not all(part.isdecimal() for part in parts):
                raise ValueError("cursor")
            index, offset = map(int, parts)
        if index < 0 or offset < 0 or index >= max(len(paths), 1):
            raise ValueError("cursor range")
    except (TypeError, ValueError):
        raise LabError("PAGINATION_INVALID", "cursor 或 limit 无效") from None

    events, missing = [], []
    incomplete, used = False, 2

    def page(has_more=False):
        return {"native_events": events, "next_cursor": f"{index}:{offset}",
                "has_more": has_more, "missing": missing,
                "incomplete_tail": incomplete}

    if not paths:
        missing.append("native_events")
        return page()
    while index < len(paths):
        try:
            stream = paths[index].open("rb")
        except OSError:
            missing.append("native_events")
            return page()
        with stream:
            stream.seek(0, 2)
            size = stream.tell()
            if offset > size:
                raise LabError("PAGINATION_INVALID", "轨迹游标超出文件范围")
            if offset:
                stream.seek(offset - 1)
                if stream.read(1) != b"\n":
                    raise LabError("PAGINATION_INVALID", "轨迹游标不在完整行边界")
            stream.seek(offset)
            while True:
                line = stream.readline(65537)
                if not line:
                    break
                if len(line) > 65536:
                    missing.append("native_events_oversized")
                    return page()
                if not line.endswith(b"\n"):
                    incomplete = True
                    missing.append("native_events_incomplete")
                    return page()
                if not line.strip():
                    offset = stream.tell()
                    used += len(line)
                    if used >= 65536:
                        return page(offset < size or index < len(paths) - 1)
                    continue
                try:
                    event = json.loads(line)
                    if (not isinstance(event, dict) or event.get("type") != "event"
                            or not isinstance(event.get("event_type"), str)
                            or not event["event_type"] or not isinstance(event.get("payload"), dict)
                            or (session_ref and event.get("session_id") not in (None, session_ref))):
                        raise ValueError("native envelope")
                    encoded_size = len(json.dumps(event, allow_nan=False).encode("utf-8")) + 2
                except (ValueError, UnicodeError):
                    missing.append("native_events_invalid")
                    return page()
                if encoded_size + 2 > 65536:
                    missing.append("native_events_oversized")
                    return page()
                if used + encoded_size > 65536:
                    return page(True)
                events.append(event)
                used += max(encoded_size, len(line))
                offset = stream.tell()
                if len(events) >= count:
                    return page(offset < size or index < len(paths) - 1)
        if index == len(paths) - 1:
            if size == 0 and not events:
                missing.append("native_events")
            return page()
        index += 1
        offset = 0
    return page()


def _stop(query, body, services) -> dict:
    del query
    return stop_run(body.get("run_id"), services=services)


def _artifact(query, body, services) -> dict:
    del body
    root = _run_root(services, query.get("run_id"))
    return read_artifact(
        root, query.get("artifact_id"),
        offset=int(query.get("offset") or 0),
        limit=int(query["limit"]) if query.get("limit") else None,
    )


def _artifact_export(query, body, services) -> dict:
    del query
    root = _run_root(services, body.get("run_id"))
    return export_candidate(
        root, version_ref=body.get("version_ref"),
        idempotency_key=body.get("idempotency_key") or "",
        services=services,
    )


def _rubric_parse(query, body, services) -> dict:
    del query
    content = body.get("content")
    if content is None:
        content = body.get("rubric_input")
    llm_parser = getattr(services, "rubric_llm_parser", None)
    return parse_rubric_ir(
        content,
        format=str(body.get("format") or "auto"),
        model_ref=body.get("model_ref"),
        plugin_skills=body.get("plugin_skills") if isinstance(body.get("plugin_skills"), list) else None,
        llm_parser=llm_parser if callable(llm_parser) else None,
        revision_prompt=body.get("revision_prompt"),
        current_rubric_ir=body.get("current_rubric_ir") if isinstance(body.get("current_rubric_ir"), dict) else None,
    )


def _plugin_upgrade_preflight(query, body, services) -> dict:
    del query
    root = _run_root(services, body.get("run_id"))
    return plugin_upgrade.preflight(_data_root(services), root, services=services)


def _plugin_upgrade_apply(query, body, services) -> dict:
    del query
    root = _run_root(services, body.get("run_id"))
    return plugin_upgrade.apply(
        _data_root(services),
        root,
        idempotency_key=body.get("idempotency_key") or "",
        services=services,
    )


def _plugin_upgrade_rollback(query, body, services) -> dict:
    del query
    root = _run_root(services, body.get("run_id"))
    return plugin_upgrade.rollback(
        _data_root(services),
        root,
        backup_id=body.get("backup_id"),
        services=services,
    )


def _plugin_upgrade_status(query, body, services) -> dict:
    del body
    run_id = query.get("run_id")
    root = _run_root(services, run_id)
    plan = json.loads((root / "plan.json").read_text(encoding="utf-8")) if (root / "plan.json").is_file() else {}
    return {
        "plugin_upgrade": plugin_upgrade.read_upgrade_status(
            _data_root(services),
            str(plan.get("run_id") or root.name),
            plan=plan,
            services=services,
        )
    }


_ROUTES: dict[tuple[str, str], Callable] = {
    ("GET", "/api/bootstrap"): _bootstrap,
    ("GET", "/api/task-sources"): _task_sources,
    ("GET", "/api/task-turns"): _task_turns,
    ("POST", "/api/materials/check"): _materials_check,
    ("POST", "/api/materials/freeze"): _materials_freeze,
    ("POST", "/api/rubric/parse"): _rubric_parse,
    ("GET", "/api/benchmark/status"): _benchmark_status,
    ("GET", "/api/research/status"): _research_status,
    ("POST", "/api/experiment"): _experiment,
    ("POST", "/api/start"): _start,
    ("GET", "/api/runs"): _runs,
    ("GET", "/api/run"): _run,
    ("GET", "/api/events"): _events,
    ("GET", "/api/call-record"): _call_record,
    ("POST", "/api/stop"): _stop,
    ("GET", "/api/artifact"): _artifact,
    ("POST", "/api/artifact/export"): _artifact_export,
    ("POST", "/api/plugin-upgrade/preflight"): _plugin_upgrade_preflight,
    ("POST", "/api/plugin-upgrade/apply"): _plugin_upgrade_apply,
    ("POST", "/api/plugin-upgrade/rollback"): _plugin_upgrade_rollback,
    ("GET", "/api/plugin-upgrade/status"): _plugin_upgrade_status,
}


def _failure(code: str, error: str) -> dict[str, Any]:
    return {"success": False, "code": code, "error": error or code}


def _data_root(services) -> Path:
    root = getattr(services, "data_root", None)
    if root is None:
        raise LabError("RUNTIME_NOT_READY", "未配置 lab_data_root")
    return Path(root)


def _run_root(services, run_id) -> Path:
    return supervised_run_root(run_id, services)


def _read_events(path: Path, *, after_seq: int, limit: Any) -> dict:
    if not path.is_file():
        return {"events": [], "next_seq": after_seq, "has_more": False,
                "incomplete_tail": False}
    data = path.read_bytes()
    incomplete = bool(data) and not data.endswith(b"\n")
    if incomplete:
        data = data[: data.rfind(b"\n") + 1]
    events = []
    for line in data.splitlines():
        if not line.strip():
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            incomplete = True
            break
    selected = [event for event in events if event.get("seq", 0) > after_seq]
    if limit:
        selected = selected[: int(limit)]
    next_seq = selected[-1]["seq"] if selected else after_seq
    last = events[-1]["seq"] if events else 0
    return {"events": selected, "next_seq": next_seq,
            "has_more": next_seq < last, "incomplete_tail": incomplete}
