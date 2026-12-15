# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Isolate native Swarmflow runs until Agent Core owns their trace lifecycle."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import threading
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from typing import Any

from opentelemetry.context import Context
from opentelemetry.trace import Link, Span, SpanContext, StatusCode, TraceFlags, use_span

logger = logging.getLogger(__name__)
WORKFLOW_SCOPE = "jiuwenswarm.observability.swarmflow"
_active: ContextVar[Span | None] = ContextVar("swarmflow_trace_root", default=None)
_install_lock = threading.Lock()
_TURN = "openjiuwen.turn.id"
_NUMBER = "openjiuwen.turn.number"
_RUN = "openjiuwen.run.id"
_TRACE = "openjiuwen.origin.trace.id"
_SPAN = "openjiuwen.origin.span.id"
_ORIGIN_RUN = "openjiuwen.origin.run.id"


def _launch_origin(session_id: str) -> dict:
    """Use only the context copied at launch. Never consult the live session registry."""
    from openjiuwen.extensions.observability import span_context as spans

    # The initiating tool and its parent can both have ended before the job
    # is scheduled. Core's public getters intentionally hide closed spans.
    root = spans._root_span_ctx.get()
    if root is None or spans._root_session_ctx.get() != session_id:
        return {}
    context = root.get_span_context()
    if not context.is_valid:
        return {}
    tools = [item for group in spans._tool_span_map.get().values() for item in group]
    tools.sort(key=lambda item: item.start_time or 0, reverse=True)
    for item in [*tools, spans.get_current_agent_span()]:
        if item is not None and item.get_span_context().trace_id == context.trace_id:
            context = item.get_span_context()
            break
    origin = {_TRACE: f"{context.trace_id:032x}", _SPAN: f"{context.span_id:016x}", "flags": int(context.trace_flags)}
    for key in (_TURN, _NUMBER, _RUN):
        value = root.attributes.get(key)
        if value is not None:
            origin[_ORIGIN_RUN if key == _RUN else key] = value
    return origin


def _origin(session_id: str, run_id: str, journal: str, wal: str | None) -> dict:
    """Keep only correlation fields alongside the run-specific resume journal."""
    path = Path(journal).with_suffix(".trace.json")
    key = hashlib.sha256(json.dumps([session_id, run_id]).encode()).hexdigest()
    if path.is_symlink():
        raise ValueError("Invalid workflow origin file")
    try:
        with path.open(encoding="utf-8") as stream:
            saved = json.loads(stream.read(4096))
    except FileNotFoundError:
        # A pre-patch run has no trustworthy launch Turn. Its resume command
        # must never become the origin, even if the journal only has a WAL.
        if Path(journal).exists() or Path(wal or f"{journal}.wal").exists():
            return {}
        origin = _launch_origin(session_id)
        with path.open("x", encoding="utf-8") as stream:
            json.dump({"key": key, "origin": origin}, stream)
        return origin
    if not isinstance(saved, dict) or saved.get("key") != key or not isinstance(saved.get("origin"), dict):
        raise ValueError("Invalid workflow origin")
    origin = saved["origin"]
    return {k: origin[k] for k in (_TRACE, _SPAN, "flags", _TURN, _NUMBER, _ORIGIN_RUN) if k in origin}


def _link(origin: dict) -> Link:
    if not re.fullmatch("[0-9a-f]{32}", origin[_TRACE]) or not re.fullmatch("[0-9a-f]{16}", origin[_SPAN]):
        raise ValueError("Invalid workflow link identifiers")
    if _TURN in origin and not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", origin[_TURN]):
        raise ValueError("Invalid workflow Turn ID")
    if _ORIGIN_RUN in origin and not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", origin[_ORIGIN_RUN]):
        raise ValueError("Invalid workflow run ID")
    if _NUMBER in origin and (type(origin[_NUMBER]) is not int or not 0 <= origin[_NUMBER] < 2**63):
        raise ValueError("Invalid workflow Turn number")
    flags = origin.get("flags", 0)
    if type(flags) is not int or not 0 <= flags <= 255:
        raise ValueError("Invalid workflow trace flags")
    context = SpanContext(
        trace_id=int(origin[_TRACE], 16),
        span_id=int(origin[_SPAN], 16),
        trace_flags=TraceFlags(flags),
        is_remote=False,
    )
    if not context.is_valid:
        raise ValueError("Invalid workflow link")
    return Link(context)


async def _start(session_id: str, run_id: str, name: str, journal: str | None, wal: str | None) -> Span | None:
    from openjiuwen.extensions.observability import setup

    if not setup.is_initialized():
        return None
    try:
        if journal and run_id:
            attrs = await asyncio.to_thread(_origin, session_id, run_id, journal, wal)
        else:
            attrs = _launch_origin(session_id)
        links = [_link(attrs)] if attrs else []
        attrs.pop("flags", None)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        logger.warning("Workflow origin unavailable, leaving this attempt unlinked")
        attrs, links = {}, []
    attempt = uuid.uuid4().hex
    attrs.update({
        "openjiuwen.trace.root": True,
        "openjiuwen.trace.type": "workflow",
        "gen_ai.operation.name": "invoke_workflow",
        "gen_ai.conversation.id": session_id,
        "gen_ai.workflow.name": name,
        "openjiuwen.workflow.run.id": run_id or attempt,
        _RUN: attempt,
    })
    return setup.get_tracer(WORKFLOW_SCOPE).start_span(
        f"swarmflow.{name}", context=Context(), attributes=attrs, links=links,
    )


@asynccontextmanager
async def _workflow_scope(
    session_id: str, run_id: str, name: str, journal: str | None, abort: Any, wal: str | None = None,
) -> AsyncIterator[None]:
    from openjiuwen.agent_teams.workflow.engine.errors import BudgetExhausted, WorkflowAborted
    from openjiuwen.extensions.observability import span_context as spans

    try:
        root = await _start(session_id, run_id, name, journal, wal)
    except Exception:
        logger.warning("Cannot start workflow trace", exc_info=True)
        root = None
    if root is None:
        yield
        return

    # Reset only observation state. Plugin model, permissions and workspace
    # ContextVars must stay in the original task, including across cancellation.
    tokens = (
        (_active, _active.set(root)),
        (spans._current_session_ctx, spans._current_session_ctx.set(session_id)),
        (spans._current_agent_span, spans._current_agent_span.set(None)),
        (spans._tool_span_map, spans._tool_span_map.set({})),
    )
    status = "completed"
    try:
        with spans.bind_root_span_context(root, session_id=session_id), use_span(
            root, record_exception=False, set_status_on_exception=False,
        ):
            try:
                yield
            except WorkflowAborted as exc:
                status = "paused" if exc.reason in ("early_return", "pause") else "stopped"
                raise
            except BudgetExhausted as exc:
                status = "stopped" if exc.scope == "session" else "failed"
                raise
            except asyncio.CancelledError:
                reason = getattr(abort, "reason", None) if abort and abort.is_set() else None
                status = {"pause": "paused", "early_return": "paused", "stop": "stopped"}.get(reason, "cancelled")
                raise
            except BaseException:
                status = "failed"
                raise
            finally:
                try:
                    if status == "failed":
                        root.set_status(StatusCode.ERROR)
                    root.set_attribute("openjiuwen.workflow.status", status)
                    # Core excludes the root by looking it up in the current
                    # session, which a sandbox may have changed before exit.
                    spans.set_current_session_id(session_id)
                    with spans.bind_root_span_context(root, session_id=session_id):
                        spans.flush_child_spans(trace_id=root.get_span_context().trace_id)
                except Exception:
                    logger.warning("Cannot finalize workflow trace", exc_info=True)
    finally:
        for variable, token in reversed(tokens):
            variable.reset(token)
        try:
            root.end()
        except Exception:
            logger.warning("Cannot export workflow trace", exc_info=True)


def install_swarmflow_trace_patch() -> None:
    """Patch the runner's engine reference, including runners imported before installation."""
    try:
        from openjiuwen.agent_teams.workflow import runner
        from openjiuwen.extensions.observability import callback_handler, span_context
    except ImportError:
        logger.warning("Swarmflow trace integration unavailable")
        return

    with _install_lock:
        original = getattr(runner, "run_workflow", None)
        if getattr(original, "_workswarm_trace", False):
            return
        fields = (
            "_root_span_ctx", "_root_session_ctx", "_current_session_ctx", "_current_agent_span",
            "_tool_span_map", "bind_root_span_context", "set_current_session_id",
        )
        if (
            not callable(original)
            or not hasattr(runner, "TeamWorkerBackend")
            or not hasattr(callback_handler, "get_root_span")
            or not all(hasattr(span_context, key) for key in fields)
        ):
            logger.warning("Incompatible Agent Core context, skipping Swarmflow trace integration")
            return

        original_lookup = callback_handler.get_root_span

        @wraps(original_lookup)
        def callback_root(*, session_id: str | None = None) -> Span | None:
            # A sandbox can switch its callback session. Its model calls still
            # belong to this workflow. Do not steal another root after shutdown.
            root = _active.get()
            if root is None:
                return original_lookup(session_id=session_id)
            if not root.is_recording():
                return None
            if session_id and span_context._root_session_ctx.get() != session_id:
                return None
            return root

        @wraps(original)
        async def run(*args: Any, **kwargs: Any) -> Any:
            backend = kwargs.get("backend")
            session_id = getattr(backend, "_session_id", None)
            if not isinstance(backend, runner.TeamWorkerBackend) or not session_id or _active.get() is not None:
                return await original(*args, **kwargs)
            async with _workflow_scope(
                session_id, kwargs.get("run_id") or "", getattr(backend, "_workflow_name", None) or "unnamed",
                kwargs.get("journal_path"), kwargs.get("abort_event"), kwargs.get("wal_path"),
            ):
                return await original(*args, **kwargs)

        run._workswarm_trace = True
        callback_handler.get_root_span = callback_root
        runner.run_workflow = run
