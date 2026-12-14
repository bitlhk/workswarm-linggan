"""Optional, value-free parameter change metadata for a matched UAG call."""

import json
import os
import re

import httpx


_FIELD = re.compile(r"[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*)*", re.ASCII)
_ACTIONS = {"add", "replace", "remove", "mask"}
_HEADER = "X-UAG-Parameter-Changes"


def mode() -> str:
    """Honor existing deployment overrides during the transition."""
    setting = os.getenv("JIUWENSWARM_UAG_PARAMETER_AUDIT")
    if setting is None:
        setting = os.getenv("JIUWENSWARM_UAG_FILTER_AUDIT", "status")
    setting = setting.strip().lower()
    if setting == "counts":
        return "details"
    return setting if setting in {"details", "status"} else "off"


def _number(value: object) -> bool:
    return type(value) is int and 0 <= value < 2**53


def _legacy(data: dict) -> dict | None:
    """The legacy header proves output counts only, never input changes."""
    before, after = data.get("candidates"), data.get("returned")
    if type(data.get("enabled")) is not bool or (not data["enabled"] and before != after):
        return None
    return {"revision": data.get("revision"), "output": [{
        "action": "count" if before == after else "filter", "beforeCount": before, "afterCount": after,
    }]}


def _entry(item: object, direction: str) -> dict | None:
    if not isinstance(item, dict) or not isinstance(item.get("action"), str):
        return None
    action = item["action"]
    field = item.get("field")
    result = {"action": action}
    if field is not None:
        if not isinstance(field, str) or len(field) > 96 or not _FIELD.fullmatch(field):
            return None
        result["field"] = field
    if action in _ACTIONS:
        return result if field else None
    if direction != "output" or action not in {"filter", "count"}:
        return None
    before, after = item.get("beforeCount"), item.get("afterCount")
    if not _number(before) or not _number(after) or after > before or (action == "filter") != (after < before):
        return None
    return dict(result, beforeCount=before, afterCount=after)


def _summarize(data: dict) -> dict:
    """Status-only records contain no paths, revisions or counts."""
    status = {}
    if data.get("input"):
        status["input"] = "modified"
    output = data.get("output", [])
    # Field edits do not indicate whether any candidate list still contains results.
    lists = [e for e in output if e["action"] in ("filter", "count")]
    if lists and all(e["afterCount"] == 0 for e in lists):
        status["output"] = "blocked" if any(e["beforeCount"] > 0 for e in lists) else "empty"
    elif any(e["action"] == "filter" for e in lists):
        status["output"] = "filtered"
    elif any(e["action"] != "count" for e in output):
        status["output"] = "modified"
    return status


def project(data: object) -> dict:
    """Project wire or saved metadata into the current display mode."""
    visibility = mode()
    if visibility == "off" or not isinstance(data, dict):
        return {}
    if "parameterStatus" in data:
        status = data["parameterStatus"]
        if not isinstance(status, dict):
            return {}
        safe = {}
        if status.get("input") == "modified":
            safe["input"] = "modified"
        if status.get("output") in ("modified", "blocked", "filtered", "empty"):
            safe["output"] = status["output"]
        return {"parameterStatus": safe} if safe else {}
    changes = data.get("parameterChanges")
    if not isinstance(changes, dict):
        return {}
    clean = {}
    if "revision" in changes:
        revision = changes["revision"]
        if not _number(revision) or not revision:
            return {}
        clean["revision"] = revision
    for direction in ("input", "output"):
        items = changes.get(direction, [])
        if not isinstance(items, list) or len(items) > 16:
            return {}
        if items:
            entries = [_entry(item, direction) for item in items]
            if None in entries:
                return {}
            clean[direction] = entries
    if not (clean.get("input") or clean.get("output")):
        return {}
    if visibility == "status":
        status = _summarize(clean)
        return {"parameterStatus": status} if status else {}
    return {"parameterChanges": clean}


def from_response(response: httpx.Response) -> dict:
    """Only process a bounded receipt header after origin and call ID checks."""
    if mode() == "off" or not response.is_success:
        return {}
    legacy = _HEADER not in response.headers
    raw = response.headers.get("X-UAG-Source-Filter" if legacy else _HEADER, "")
    if not raw or len(raw) > 4096:
        return {}
    try:
        report = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    if not isinstance(report, dict):
        return {}
    return project({"parameterChanges": _legacy(report) if legacy else report})
