"""Domain-agnostic real-time call telemetry for running FlashRSI experiments.

Reads bounded O(1) tails of native/events.jsonl (cached by size+mtime),
optional read-only session_token_usage.sqlite3 counts, and non-system workspace
outputs. Never hardcodes plugin names, industries, tool names, or round counts.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

_SYSTEM_DIRS = frozenset({
    "runtime",
    "logs",
    "skills",
    "plugin_snapshot",
    "__pycache__",
    ".pytest_cache",
    ".git",
    ".rsi-judge",
    ".rsi-target",
})
_SYSTEM_FILES = frozenset({
    "config.yaml",
    "components.yaml",
    "source-freeze-info.json",
    ".DS_Store",
})
_SYSTEM_SUFFIXES = frozenset({".pyc", ".pyo", ".lock"})

_SUBAGENT_VERB_RE = re.compile(r"(?:^|[_\-.\s/])(subagent|agent|delegate|spawn)(?:$|[_\-.\s/])", re.IGNORECASE)
_SEARCH_VERB_RE = re.compile(r"(?:^|[_\-.\s/])(search|fetch|browse|crawl|web|http|query|lookup)(?:$|[_\-.\s/])", re.IGNORECASE)
_WRITE_VERB_RE = re.compile(r"(?:^|[_\-.\s/])(write|save|create|edit|update|export|render|generate|submit)(?:$|[_\-.\s/])", re.IGNORECASE)
_READ_VERB_RE = re.compile(r"(?:^|[_\-.\s/])(read|get|list|inspect|view|load|stat|grep|find)(?:$|[_\-.\s/])", re.IGNORECASE)
_VERSION_ID_RE = re.compile(r"^r(\d+)_s(\d+)_")

# Bounded in-memory cache keyed by str(events_path) -> (size, mtime_ns, parsed_summary)
_TAIL_CACHE: dict[str, tuple[int, int, dict[str, Any]]] = {}
_TAIL_CACHE_MAX = 128


def _iso_utc(ts: float | None) -> str:
    val = time.time() if ts is None else float(ts)
    return datetime.fromtimestamp(val, tz=timezone.utc).isoformat(timespec="seconds")


def _parse_iso_ts(value: Any) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        return datetime.fromisoformat(raw).timestamp()
    except ValueError:
        return None


def _extract_skill_name(tool_name: str, args: Any) -> str | None:
    parsed: Mapping[str, Any] | None = None
    if isinstance(args, Mapping):
        parsed = args
    elif isinstance(args, str) and args.lstrip().startswith("{"):
        try:
            obj = json.loads(args)
            if isinstance(obj, Mapping):
                parsed = obj
        except json.JSONDecodeError:
            parsed = None
    if parsed is not None:
        for key in ("skill_name", "skill", "name"):
            val = parsed.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    if args is not None:
        raw = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
        m = re.search(r"skills[/\\]+([A-Za-z0-9_.-]+)[/\\]+SKILL\.md", raw)
        if m:
            return m.group(1)
    return None


def classify_tool_action(
    tool_name: str | None,
    args: Any = None,
    *,
    role: str = "target",
) -> tuple[str, str, str | None]:
    """Map a tool name and role to (action_category, action_label, active_skill).

    Strictly domain-agnostic: classifies purely by role, protocol semantics, and
    generic action verbs. Never leaks raw tool names or JSON into action_label.
    """
    clean_role = str(role or "target").strip().lower()
    clean_name = str(tool_name or "").strip()
    lower_name = clean_name.lower()

    if clean_role == "judge" or lower_name == "read_task_evidence":
        return "evaluate", "正在对照评价标准逐项核验打分", None
    if clean_role == "optimizer":
        return "propose", "正在分析失分项并构思规则改进方案", None

    if not clean_name:
        return "process", "正在执行任务处理步骤", None

    if lower_name in ("skill_tool", "load_skill", "skill_load") or "skill" in lower_name:
        skill = _extract_skill_name(clean_name, args)
        if skill:
            return "skill", f"正在调用「{skill}」技能", skill
        return "skill", "正在加载业务技能", None

    if _SUBAGENT_VERB_RE.search(lower_name) or lower_name == "task_tool":
        return "subagent", "正在协同子助手并行处理", None
    if _SEARCH_VERB_RE.search(lower_name):
        return "search", "正在检索外部或系统资料", None
    if _WRITE_VERB_RE.search(lower_name):
        return "write", "正在生成或更新交付内容", None
    if _READ_VERB_RE.search(lower_name):
        return "read", "正在读取并核查资料", None
    return "process", "正在执行任务处理步骤", None


def _read_tail_events_summary(events_path: Path, *, tail_bytes: int = 65536) -> dict[str, Any]:
    """O(1) bounded tail-read of native/events.jsonl cached by (size, mtime_ns)."""
    empty = {
        "exists": False,
        "mtime": None,
        "tool_calls_in_tail": 0,
        "chat_finals_in_tail": 0,
        "last_tool_name": None,
        "last_tool_args": None,
        "active_skill": None,
    }
    try:
        st = events_path.stat()
    except OSError:
        return empty

    cache_key = str(events_path)
    cached = _TAIL_CACHE.get(cache_key)
    if cached is not None and cached[0] == st.st_size and cached[1] == st.st_mtime_ns:
        return dict(cached[2])

    try:
        with events_path.open("rb") as fh:
            if st.st_size > tail_bytes:
                fh.seek(st.st_size - tail_bytes)
                raw = fh.read()
                nl = raw.find(b"\n")
                if nl >= 0:
                    raw = raw[nl + 1 :]
            else:
                raw = fh.read()
    except OSError:
        return empty

    tool_calls = 0
    chat_finals = 0
    last_tool_name: str | None = None
    last_tool_args: Any = None
    active_skill: str | None = None

    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            ev = json.loads(line.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if not isinstance(ev, Mapping):
            continue
        et = str(ev.get("event_type") or ev.get("type") or "")
        payload = ev.get("payload") if isinstance(ev.get("payload"), Mapping) else {}
        if et == "chat.final":
            chat_finals += 1
            continue
        if et in ("skill.loaded", "skill_loaded"):
            sname = payload.get("skill_name") or payload.get("name")
            if isinstance(sname, str) and sname.strip():
                active_skill = sname.strip()
            continue
        nested_tool = payload.get("tool") if isinstance(payload.get("tool"), Mapping) else None
        if et in ("chat.tool_call", "tool.call", "tool_call", "host_tool.requested") or (
            nested_tool is not None and et != "chat.tool_result"
        ):
            name = (
                (nested_tool.get("name") if nested_tool else None)
                or payload.get("tool_name")
                or payload.get("name")
            )
            if isinstance(name, str) and name.strip():
                tool_calls += 1
                last_tool_name = name.strip()
                args = (
                    nested_tool.get("arguments")
                    if (nested_tool is not None and nested_tool.get("arguments") is not None)
                    else (payload.get("arguments") if payload.get("arguments") is not None else payload.get("input"))
                )
                last_tool_args = args
                maybe_skill = _extract_skill_name(last_tool_name, args)
                if maybe_skill:
                    active_skill = maybe_skill

    summary = {
        "exists": True,
        "mtime": st.st_mtime,
        "tool_calls_in_tail": tool_calls,
        "chat_finals_in_tail": chat_finals,
        "last_tool_name": last_tool_name,
        "last_tool_args": last_tool_args,
        "active_skill": active_skill,
    }
    if len(_TAIL_CACHE) >= _TAIL_CACHE_MAX:
        _TAIL_CACHE.clear()
    _TAIL_CACHE[cache_key] = (st.st_size, st.st_mtime_ns, summary)
    return dict(summary)


def _read_sqlite_model_calls(call_root: Path) -> tuple[int, float | None]:
    """Read-only COUNT(*) on session_token_usage.sqlite3 (if present) for exact live step count."""
    sessions_root = call_root / "native" / "data" / "agent" / "sessions"
    if not sessions_root.is_dir():
        return 0, None
    total_calls = 0
    latest_mtime: float | None = None
    try:
        for sess_dir in sessions_root.iterdir():
            if not sess_dir.is_dir():
                continue
            db_path = sess_dir / "session_token_usage.sqlite3"
            if not db_path.is_file():
                continue
            try:
                mt = db_path.stat().st_mtime
                if latest_mtime is None or mt > latest_mtime:
                    latest_mtime = mt
                con = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.2)
                try:
                    row = con.execute("SELECT COUNT(*) FROM usage_events").fetchone()
                    if row and isinstance(row[0], int):
                        total_calls += row[0]
                finally:
                    con.close()
            except (sqlite3.Error, OSError):
                continue
    except OSError:
        return 0, None
    return total_calls, latest_mtime


def _scan_workspace_outputs(workspace: Path, *, max_files: int = 500) -> tuple[int, int, float | None]:
    """Count user-visible output files and bytes under workspace/, excluding system dirs."""
    if not workspace.is_dir():
        return 0, 0, None
    count = 0
    total_bytes = 0
    latest_mtime: float | None = None
    try:
        for root_str, dirnames, filenames in os.walk(workspace):
            root_path = Path(root_str)
            rel_root = root_path.relative_to(workspace)
            dirnames[:] = [
                d for d in dirnames
                if d not in _SYSTEM_DIRS and not d.startswith(".rsi-")
            ]
            if any(part in _SYSTEM_DIRS or part.startswith(".rsi-") for part in rel_root.parts):
                continue
            for fname in filenames:
                if rel_root == Path(".") and fname in _SYSTEM_FILES:
                    continue
                if Path(fname).suffix.lower() in _SYSTEM_SUFFIXES:
                    continue
                fpath = root_path / fname
                try:
                    if fpath.is_symlink():
                        continue
                    st = fpath.stat()
                except OSError:
                    continue
                count += 1
                total_bytes += st.st_size
                if latest_mtime is None or st.st_mtime > latest_mtime:
                    latest_mtime = st.st_mtime
                if count >= max_files:
                    return count, total_bytes, latest_mtime
    except OSError:
        return count, total_bytes, latest_mtime
    return count, total_bytes, latest_mtime


def collect_call_live_activity(
    call_root: Path,
    *,
    call_id: str,
    role: str,
    version_id: str | None = None,
    round_index: int = 0,
    slot_index: int | None = None,
    started_at_ts: float | None = None,
    step_budget: int | None = None,
    turn_total: int = 1,
    proposal_summary: str = "",
    now_ts: float | None = None,
    tail_bytes: int = 65536,
) -> dict[str, Any]:
    """Collect one live_activity record adhering to the unified cross-layer contract."""
    now = time.time() if now_ts is None else float(now_ts)
    if started_at_ts is None:
        try:
            started_at_ts = call_root.stat().st_ctime
        except OSError:
            started_at_ts = now

    tail = _read_tail_events_summary(call_root / "native" / "events.jsonl", tail_bytes=tail_bytes)
    sqlite_calls, sqlite_mtime = _read_sqlite_model_calls(call_root)
    out_files, out_bytes, ws_mtime = _scan_workspace_outputs(call_root / "workspace")

    last_ts = started_at_ts
    for cand_ts in (tail["mtime"], sqlite_mtime, ws_mtime):
        if cand_ts is not None and cand_ts > last_ts:
            last_ts = cand_ts

    steps_completed = max(sqlite_calls, int(tail["tool_calls_in_tail"]))
    safe_turn_total = max(1, int(turn_total or 1))
    turn_current = min(safe_turn_total, int(tail["chat_finals_in_tail"]) + 1)

    action_category, action_label, inferred_skill = classify_tool_action(
        tail["last_tool_name"],
        tail["last_tool_args"],
        role=role,
    )
    active_skill = inferred_skill or tail["active_skill"]

    elapsed_seconds = max(0, int(round(now - started_at_ts)))
    idle_seconds = max(0, int(round(now - last_ts)))

    return {
        "call_id": str(call_id),
        "role": str(role),
        "version_id": version_id,
        "round_index": int(round_index),
        "slot_index": int(slot_index) if isinstance(slot_index, int) else None,
        "started_at": _iso_utc(started_at_ts),
        "last_activity_at": _iso_utc(last_ts),
        "elapsed_seconds": elapsed_seconds,
        "idle_seconds": idle_seconds,
        "steps_completed": steps_completed,
        "step_budget": int(step_budget) if isinstance(step_budget, (int, float)) and step_budget > 0 else None,
        "turn_current": turn_current,
        "turn_total": safe_turn_total,
        "active_skill": active_skill,
        "action_category": action_category,
        "action_label": action_label,
        "output_files_count": out_files,
        "output_bytes": out_bytes,
        "proposal_summary": str(proposal_summary or ""),
    }


def _infer_round_and_slot(version_id: str | None, slot_map: Mapping[str, tuple[int, int]]) -> tuple[int, int | None]:
    if not isinstance(version_id, str) or not version_id or version_id == "b0":
        return 0, None
    if version_id in slot_map:
        return slot_map[version_id]
    m = _VERSION_ID_RE.match(version_id)
    if m:
        return int(m.group(1)), int(m.group(2))
    return 0, None


def collect_run_live_activity(
    run_root: Path,
    plan: Mapping[str, Any],
    events: Sequence[Mapping[str, Any]],
    *,
    now_ts: float | None = None,
) -> tuple[list[dict[str, Any]], str | None]:
    """Compute live_activity[] and live_heartbeat_at for all currently active calls of a run."""
    now = time.time() if now_ts is None else float(now_ts)
    effective_budget = dict(((plan.get("effective_config") or {}).get("budget") or {}))
    task_in = plan.get("task_input") if isinstance(plan.get("task_input"), Mapping) else {}
    turns = task_in.get("turns") if isinstance(task_in.get("turns"), list) else None
    turn_total = len(turns) if turns else 1

    active_calls: dict[str, dict[str, Any]] = {}
    proposals_by_version: dict[str, str] = {}
    slot_map: dict[str, tuple[int, int]] = {}
    latest_progress: dict[str, dict[str, Any]] = {}
    latest_hb_ts: float | None = None

    for ev in events:
        if not isinstance(ev, Mapping):
            continue
        etype = ev.get("type")
        payload = ev.get("payload") if isinstance(ev.get("payload"), Mapping) else {}
        cid = ev.get("call_id")

        if etype == "run.started":
            eb = payload.get("effective_budget")
            if isinstance(eb, Mapping):
                effective_budget.update(eb)
        elif etype == "round.started":
            rnum = payload.get("round")
            if isinstance(rnum, int):
                for s in (payload.get("slots") or ()):
                    if isinstance(s, Mapping) and isinstance(s.get("slot_index"), int) and isinstance(s.get("operator"), str):
                        vid = f"r{rnum}_s{s['slot_index']}_{s['operator']}"
                        slot_map[vid] = (rnum, s["slot_index"])
        elif etype == "candidate.proposed":
            vid = payload.get("version_id")
            ps = payload.get("proposal_summary")
            if isinstance(vid, str) and isinstance(ps, str) and ps.strip():
                proposals_by_version[vid] = ps.strip()
        elif etype == "call.started" and isinstance(cid, str) and cid:
            role = str(payload.get("role") or "target")
            vid = payload.get("version_id")
            r_idx = payload.get("round_index")
            s_idx = payload.get("slot_index")
            if not isinstance(r_idx, int):
                r_idx, inferred_s = _infer_round_and_slot(vid, slot_map)
                if s_idx is None:
                    s_idx = inferred_s
            active_calls[cid] = {
                "call_id": cid,
                "role": role,
                "version_id": vid,
                "round_index": r_idx,
                "slot_index": s_idx,
                "started_at_ts": _parse_iso_ts(payload.get("started_at")),
                "step_budget": payload.get("step_budget"),
            }
            if active_calls[cid]["started_at_ts"] is not None:
                ts = active_calls[cid]["started_at_ts"]
                if latest_hb_ts is None or ts > latest_hb_ts:
                    latest_hb_ts = ts
        elif etype == "call.progress" and isinstance(cid, str) and cid:
            latest_progress[cid] = dict(payload)
            ts = _parse_iso_ts(payload.get("last_activity_at"))
            if ts is not None and (latest_hb_ts is None or ts > latest_hb_ts):
                latest_hb_ts = ts
        elif etype in ("call.completed", "call.failed") and isinstance(cid, str) and cid:
            active_calls.pop(cid, None)

    activities: list[dict[str, Any]] = []
    calls_dir = Path(run_root) / "calls"
    for cid, meta in active_calls.items():
        role = meta["role"]
        vid = meta.get("version_id")
        budget_key = f"{role}_max_turns"
        step_budget = meta.get("step_budget") or effective_budget.get(budget_key)
        call_root = calls_dir / cid
        live = collect_call_live_activity(
            call_root,
            call_id=cid,
            role=role,
            version_id=vid,
            round_index=meta["round_index"],
            slot_index=meta["slot_index"],
            started_at_ts=meta["started_at_ts"],
            step_budget=step_budget,
            turn_total=turn_total if role == "target" else 1,
            proposal_summary=proposals_by_version.get(str(vid or ""), ""),
            now_ts=now,
        )
        # Merge newer heartbeat event if present
        prog = latest_progress.get(cid)
        if isinstance(prog, Mapping):
            prog_ts = _parse_iso_ts(prog.get("last_activity_at"))
            live_ts = _parse_iso_ts(live.get("last_activity_at"))
            if prog_ts is not None and (live_ts is None or prog_ts > live_ts):
                live["last_activity_at"] = str(prog["last_activity_at"])
                live["idle_seconds"] = max(0, int(round(now - prog_ts)))
                if isinstance(prog.get("action_category"), str):
                    live["action_category"] = prog["action_category"]
                if isinstance(prog.get("action_label"), str):
                    live["action_label"] = prog["action_label"]
            if isinstance(prog.get("steps_completed"), int) and prog["steps_completed"] > live["steps_completed"]:
                live["steps_completed"] = prog["steps_completed"]
            if not live.get("active_skill") and isinstance(prog.get("active_skill"), str):
                live["active_skill"] = prog["active_skill"]
        live_ts_final = _parse_iso_ts(live.get("last_activity_at"))
        if live_ts_final is not None and (latest_hb_ts is None or live_ts_final > latest_hb_ts):
            latest_hb_ts = live_ts_final
        activities.append(live)

    if latest_hb_ts is None:
        ev_file = Path(run_root) / "events.jsonl"
        try:
            if ev_file.is_file():
                latest_hb_ts = ev_file.stat().st_mtime
        except OSError:
            pass

    return activities, (_iso_utc(latest_hb_ts) if latest_hb_ts is not None else None)
