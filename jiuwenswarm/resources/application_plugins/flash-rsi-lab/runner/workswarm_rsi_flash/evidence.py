"""Evidence facts derived from native tool events (T07)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

_LIVE_TOOLS = frozenset({"fetch_webpage", "web_fetch", "fetch", "http_get"})
_SKILL_TOOLS = frozenset({"skill_tool", "load_skill", "skill_load", "skill"})
_STATUS_RE = re.compile(r"status\s*:\s*(\d{3})", re.IGNORECASE)


def read_native_events(event_refs, *, call_root: Path, run_root: Path,
                       session_ref: str | None = None) -> tuple[list[dict], dict]:
    """Read only complete native JSONL files owned by this run and call."""
    events: list[dict] = []
    references: list[str] = []
    try:
        root = Path(call_root).resolve(strict=True)
        if root.parent != (Path(run_root) / "calls").resolve(strict=True):
            raise ValueError("native call directory is outside this run")
        for reference in event_refs or ():
            if not isinstance(reference, str) or not reference:
                raise ValueError("invalid native event reference")
            path = Path(reference)
            path = (path if path.is_absolute() else root / path).resolve(strict=True)
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError("native event reference is outside this call")
            if str(path) in references:
                continue
            data = path.read_bytes()
            if not data or not data.endswith(b"\n"):
                raise ValueError("native event file is empty or incomplete")
            file_events = []
            for line in data.splitlines():
                if not line.strip():
                    continue
                event = json.loads(line)
                if (isinstance(event, dict) and event.get('event_type') == 'runtime.event'
                        and event.get('payload') is None):
                    event['payload'] = {}
                if (not isinstance(event, dict) or event.get("type") != "event"
                        or not isinstance(event.get("event_type"), str)
                        or not event["event_type"]
                        or not isinstance(event.get("payload"), dict)):
                    raise ValueError("invalid native event envelope")
                if session_ref and event.get("session_id") not in (None, session_ref):
                    raise ValueError("native event belongs to a different session")
                file_events.append(event)
            if not file_events:
                raise ValueError("native event file contains no events")
            references.append(str(path))
            events.extend(file_events)
        if session_ref and not any(event.get("session_id") == session_ref for event in events):
            raise ValueError("native trace has no event bound to this session")
    except (OSError, ValueError, UnicodeError, RuntimeError):
        return [], {"complete": False, "event_count": 0, "event_refs": [],
                    "errors": ["NATIVE_TRACE_INVALID"]}
    return events, {"complete": bool(events), "event_count": len(events),
                    "event_refs": references,
                    "errors": [] if events else ["NATIVE_TRACE_MISSING"]}


def collect_evidence(
    events: Iterable[Mapping[str, Any]],
    *,
    requirements: Iterable[str],
    call_id: str | None = None,
    artifact_refs: Iterable[str] = (),
    call_records: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    calls: dict[str, dict[str, Any]] = {}
    results: dict[str, dict[str, Any]] = {}

    for event in events or ():
        payload = event.get("payload") or {}
        tool = payload.get("tool") if isinstance(payload, Mapping) else None
        if not isinstance(tool, Mapping):
            continue
        tool_call = tool.get("call_id") or payload.get("tool_call_id")
        if not isinstance(tool_call, str):
            continue
        arguments = tool.get("arguments")
        name = tool.get("name") or payload.get("tool_name")
        if isinstance(arguments, Mapping):
            calls[tool_call] = {
                "name": name,
                "url": arguments.get("url") or arguments.get("uri"),
                "sequence": event.get("sequence"),
            }
        if tool.get("result") is not None or payload.get("success") is not None:
            results[tool_call] = {
                "name": name,
                "success": payload.get("success", tool.get("status") == "completed"),
                "result": tool.get("result") if tool.get("result") is not None
                else payload.get("rendered_result"),
                "sequence": event.get("sequence"),
            }

    records = list(call_records or ())
    facts: list[dict[str, Any]] = []
    missing: list[str] = []

    for kind in requirements:
        fact = _fact(kind, calls, results, call_id, artifact_refs, records)
        facts.append(fact)
        if fact["status"] != "satisfied":
            missing.append(kind)

    return {
        "complete": not missing,
        "facts": facts,
        "missing": missing,
    }


def _fact(kind, calls, results, call_id, artifact_refs, call_records):
    base = {
        "kind": kind,
        "call_id": call_id,
        "source_event_refs": [],
        "artifact_refs": list(artifact_refs),
        "status": "missing",
    }
    if kind == "artifact_binding":
        if list(artifact_refs):
            base["status"] = "satisfied"
        return base
    if kind == "native_trace":
        if call_records and all(
            record.get("status") == "completed" for record in call_records
        ) and all(
            (record.get("result") or {}).get("exit_confirmed") is True
            and (record.get("native_trace") or {}).get("complete") is True
            and (record.get("native_trace") or {}).get("event_count", 0) > 0
            and (record.get("native_trace") or {}).get("event_refs")
            for record in call_records
        ):
            base["status"] = "satisfied"
            base["call_id"] = call_id
            base["source_event_refs"] = [
                reference for record in call_records
                for reference in record["native_trace"]["event_refs"]
            ]
        return base
    if kind == "live_fetch":
        for tool_call, result in results.items():
            call = calls.get(tool_call)
            if not call or call.get("name") not in _LIVE_TOOLS:
                continue
            if result.get("success") is not True or not result.get("result"):
                continue
            match = _STATUS_RE.search(str(result["result"]))
            if match and not 200 <= int(match.group(1)) < 400:
                continue
            base["status"] = "satisfied"
            base["call_id"] = tool_call
            base["source_event_refs"] = [call.get("sequence"), result.get("sequence")]
            base["url"] = call.get("url")
            if match:
                base["http_status"] = int(match.group(1))
            return base
        return base
    if kind == "skill_loaded":
        for tool_call, result in results.items():
            call = calls.get(tool_call)
            if not call or call.get("name") not in _SKILL_TOOLS:
                continue
            if result.get("success") is not True or not result.get("result"):
                continue
            base["status"] = "satisfied"
            base["call_id"] = tool_call
            base["source_event_refs"] = [call.get("sequence"), result.get("sequence")]
            return base
        return base
    base["status"] = "unknown"
    return base
