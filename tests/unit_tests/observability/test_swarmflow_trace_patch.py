# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Regression coverage for Swarmflow's process-local Agent Core patch."""

import asyncio
from collections.abc import Iterator
from contextvars import ContextVar
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode, Tracer, get_current_span, set_span_in_context

from openjiuwen.agent_teams import paths
from openjiuwen.agent_teams.workflow import engine, runner
from openjiuwen.agent_teams.workflow.engine.errors import WorkflowAborted
from openjiuwen.agent_teams.workflow.engine.runtime import AbortSignal
from openjiuwen.agent_teams.workflow.runner import run_swarmflow
from openjiuwen.core.foundation.llm.call_scope import LlmCallScope
from openjiuwen.extensions.observability import callback_handler, setup, span_context as spans
from openjiuwen.extensions.observability.callback_handler import OtelCallbackHandler
from openjiuwen.extensions.observability.runtime import ObservabilityRuntime

from jiuwenswarm.common import semantic_gateway_identity as gateway
from jiuwenswarm.observability import linggan_trace, swarmflow_trace_patch as patch

TURN = "openjiuwen.turn.id"
STATUS = "openjiuwen.workflow.status"


@pytest.fixture
def tracing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[tuple[Tracer, InMemorySpanExporter]]:
    provider = TracerProvider(shutdown_on_exit=False)
    exporter = InMemorySpanExporter()
    tracker = spans.ActiveSpanTracker()
    provider.add_span_processor(tracker)
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    runtime = ObservabilityRuntime()
    monkeypatch.setattr(runtime, "_provider", provider)
    monkeypatch.setattr(setup, "_runtime", runtime)
    monkeypatch.setattr(spans, "_active_span_tracker", tracker)
    monkeypatch.setattr(spans, "_root_registry", {})
    monkeypatch.setattr(runner, "run_workflow", engine.run_workflow)
    monkeypatch.setattr(callback_handler, "get_root_span", spans.get_root_span)
    monkeypatch.setattr(paths, "_configured_openjiuwen_home", tmp_path)
    monkeypatch.delenv("JIUWENSWARM_UAG_AGENT_ID", raising=False)
    for key, default in (
        ("_root_span_ctx", None), ("_root_session_ctx", ""), ("_current_session_ctx", ""),
        ("_current_agent_span", None), ("_tool_span_map", {}),
    ):
        monkeypatch.setattr(spans, key, ContextVar(key, default=default))
    linggan_trace.install_linggan_root_processor()
    installed = runner.run_workflow, callback_handler.get_root_span
    linggan_trace.install_linggan_root_processor()
    assert installed == (runner.run_workflow, callback_handler.get_root_span)
    try:
        yield provider.get_tracer("test"), exporter
    finally:
        provider.shutdown()


@pytest.mark.asyncio
async def test_preimported_runner_and_preview(tracing, tmp_path):
    tracer, exporter = tracing
    script = tmp_path / "example.py"
    script.write_text(
        'META = {"name": "example", "description": "example"}\nasync def run(args):\n    return 42\n',
        encoding="utf-8",
    )
    parent = tracer.start_span("user", attributes={TURN: "first"})
    with spans.bind_root_span_context(parent, session_id="session"):
        await runner.preprocess_swarmflow(str(script))
        assert not exporter.get_finished_spans()
        result = await run_swarmflow(
            str(script), model=None, observer=runner.WorkflowObserver(), session_id="session", run_id="run",
        )
        assert result == 42
        assert callback_handler.get_root_span() is parent
    parent.end()
    roots = [s for s in exporter.get_finished_spans() if s.instrumentation_scope.name == patch.WORKFLOW_SCOPE]
    assert len(roots) == 1
    root = roots[0]
    assert root.parent is None and root.links[0].context == parent.context
    assert root.attributes["gen_ai.agent.name"] == "WorkSwarm-Finance"
    assert root.attributes["openjiuwen.workflow.run.id"] == "run"
    assert root.attributes[TURN] == "first"
    assert root.attributes[STATUS] == "completed"


@pytest.mark.asyncio
async def test_ended_launch_tool_and_resume_from_another_turn(tracing, tmp_path):
    tracer, _ = tracing
    journal = str(tmp_path / "journal-run.jsonl")
    caller = tracer.start_span("launch", attributes={TURN: "first", "openjiuwen.run.id": "orig"})
    spans.set_root_span(caller, session_id="session")
    spans.set_current_session_id("session")
    tool = tracer.start_span("tool", context=set_span_in_context(caller))
    spans.push_tool_span("tool", tool)
    business = ContextVar("business")
    business.set("preserved")

    async def job():
        with pytest.raises(WorkflowAborted):
            async with patch._workflow_scope("session", "run", "test", journal, None):
                first = spans.get_bound_root_span()
                assert get_current_span() is first
                assert business.get() == "preserved"
                assert spans.get_current_tool_span() is None
                assert first.links[0].context == tool.context
                spans.set_current_session_id("sandbox")
                assert callback_handler.get_root_span(session_id="other") is None
                ctx = OtelCallbackHandler._get_parent_context_for_llm_tool()
                model = tracer.start_span("llm.call", context=ctx)
                OtelCallbackHandler._propagate_session_context(model)
                assert model.parent == first.context
                assert model.attributes[TURN] == "first"
                model.end()
                raise WorkflowAborted(reason="pause")
        return first

    task = asyncio.create_task(job())
    tool.end()
    caller.end()
    other = tracer.start_span("control", attributes={TURN: "other"})
    spans.set_root_span(other, session_id="session")
    first = await task
    assert first.attributes[STATUS] == "paused"
    assert not first.attributes.get("openjiuwen.span.forced_close")
    async with patch._workflow_scope("session", "run", "test", journal, None):
        resumed = spans.get_bound_root_span()
        assert resumed.attributes[TURN] == "first"
        assert resumed.attributes["openjiuwen.origin.run.id"] == "orig"
        assert resumed.links[0].context == tool.context
        assert resumed.attributes["openjiuwen.run.id"] != first.attributes["openjiuwen.run.id"]
        assert len({s.context.trace_id for s in (resumed, first, caller, other)}) == 4
    assert callback_handler.get_root_span() is other
    other.end()


@pytest.mark.asyncio
async def test_gateway_headers_follow_the_resumed_model(tracing, tmp_path, monkeypatch):
    tracer, _ = tracing
    monkeypatch.setattr(gateway, "get_linggan_account_id", AsyncMock(return_value="42"))
    journal = str(tmp_path / "run.jsonl")
    first = tracer.start_span("launch", attributes={TURN: "launch-turn"})
    with spans.bind_root_span_context(first, session_id="session"):
        with pytest.raises(WorkflowAborted):
            async with patch._workflow_scope("session", "run", "test", journal, None):
                raise WorkflowAborted(reason="pause")
    first.end()
    control = tracer.start_span("resume", attributes={TURN: "control-turn"})
    spans.set_root_span(control, session_id="session")
    spans.set_current_agent_span(control)
    async with patch._workflow_scope("session", "run", "test", journal, None):
        root = spans.get_bound_root_span()
        with LlmCallScope() as scope:
            model = tracer.start_span("llm.call", context=OtelCallbackHandler._get_parent_context_for_llm_tool())
            OtelCallbackHandler._propagate_session_context(model)
            spans.get_active_span_tracker().register_llm_span(scope.call_id, model)
            request = httpx.Request("POST", str(gateway._GATEWAY_BASE) + "/chat/completions")
            await gateway.inject_semantic_gateway_identity(request)
            assert request.headers["X-SR-Turn-Id"] == "launch-turn"
            assert request.headers["X-SR-Agent-Name"] == "WorkSwarm-Finance"
            assert request.headers["traceparent"] == (
                f"00-{root.context.trace_id:032x}-{model.context.span_id:016x}-{int(model.context.trace_flags):02x}"
            )
            model.end()
    control.end()


@pytest.mark.asyncio
async def test_concurrent_jobs_survive_foreground_flush(tracing):
    tracer, _ = tracing
    foreground = tracer.start_span("user")
    spans.set_root_span(foreground, session_id="session")
    ready = [asyncio.Event(), asyncio.Event()]
    finish = asyncio.Event()

    async def job(index):
        async with patch._workflow_scope("session", str(index), "test", None, None):
            root = spans.get_bound_root_span()
            model = tracer.start_span("llm.call")
            ready[index].set()
            await finish.wait()
            assert callback_handler.get_root_span() is root
            assert model.is_recording() and root.is_recording()
            assert model.parent == root.context
            model.end()
            return root

    tasks = [asyncio.create_task(job(i)) for i in range(2)]
    try:
        await asyncio.wait_for(asyncio.gather(*(event.wait() for event in ready)), 5)
        assert spans.get_session_root_span("session") is foreground
        spans.flush_child_spans(trace_id=foreground.context.trace_id)
        foreground.end()
    finally:
        finish.set()
        first, second = await asyncio.gather(*tasks)
    assert first.context.trace_id != second.context.trace_id
    assert not first.is_recording() and not second.is_recording()


@pytest.mark.asyncio
@pytest.mark.parametrize("error,reason,expected", [
    (WorkflowAborted(reason="stop"), None, "stopped"),
    (asyncio.CancelledError(), None, "cancelled"),
    (asyncio.CancelledError(), "pause", "paused"),
    (asyncio.CancelledError(), "stop", "stopped"),
    (RuntimeError("failed"), None, "failed"),
])
async def test_cleanup_and_late_callback(tracing, error, reason, expected):
    tracer, _ = tracing
    parent = tracer.start_span("caller")
    spans.set_root_span(parent, session_id="session")
    spans.set_current_agent_span(parent)
    signal = AbortSignal()

    async def late():
        return callback_handler.get_root_span()

    with pytest.raises(type(error)) as caught:
        async with patch._workflow_scope("session", "run", "test", None, signal):
            root = spans.get_bound_root_span()
            assert spans.get_current_agent_span() is None
            task = asyncio.create_task(late())
            if reason:
                signal.set(reason=reason)
            raise error
    assert caught.value is error
    assert await task is None
    assert not root.is_recording()
    assert root.attributes[STATUS] == expected
    assert (root.status.status_code == StatusCode.ERROR) == (expected == "failed")
    assert spans.get_current_agent_span() is parent
    assert callback_handler.get_root_span() is parent
    parent.end()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["journal", "wal", "corrupt", "other_session", "other_run"])
async def test_untrusted_resume_never_borrows_control_turn(tracing, tmp_path, case):
    tracer, _ = tracing
    journal = tmp_path / "run.jsonl"
    wal = tmp_path / "run.wal"
    control = tracer.start_span("control", attributes={TURN: "resume"})
    spans.set_root_span(control, session_id="session")
    if case == "journal":
        journal.touch()
    elif case == "wal":
        wal.touch()
    elif case == "corrupt":
        journal.with_suffix(".trace.json").write_text("{", encoding="utf-8")
    else:
        sid = "other" if case == "other_session" else "session"
        run = "other" if case == "other_run" else "run"
        with spans.bind_root_span_context(control, session_id=sid):
            async with patch._workflow_scope(sid, run, "test", str(journal), None):
                assert spans.get_bound_root_span().attributes[TURN] == "resume"
    async with patch._workflow_scope("session", "run", "test", str(journal), None, str(wal)):
        root = spans.get_bound_root_span()
        assert root is not control and root.parent is None
        assert TURN not in root.attributes and not root.links
    control.end()


@pytest.mark.asyncio
async def test_disabled_observation_skips_storage(tracing, tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "is_initialized", lambda: False)
    async with patch._workflow_scope("session", "run", "test", str(tmp_path / "run.jsonl"), None):
        assert spans.get_bound_root_span() is None
    assert not list(tmp_path.glob("*.trace.json"))
