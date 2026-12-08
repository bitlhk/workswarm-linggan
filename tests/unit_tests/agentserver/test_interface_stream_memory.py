# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Regression tests for bounded stream buffering."""

from __future__ import annotations

import asyncio

import pytest

from jiuwenswarm.common.schema.agent import AgentRequest, AgentResponseChunk
from jiuwenswarm.server.runtime.agent_adapter import interface as interface_module
from jiuwenswarm.server.runtime.session import session_history


@pytest.mark.asyncio
@pytest.mark.parametrize("jiuwen", [False, True])
async def test_auto_memory_uses_live_session_adapter(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    jiuwen,
) -> None:
    child_adapter = object()
    extraction_started = asyncio.Event()
    captured: dict[str, object] = {}

    class RootAdapter:
        @staticmethod
        def uses_jiuwen_coding_memory():
            return jiuwen

        @staticmethod
        def _get_cached_session_adapter(session_id: str):
            assert session_id == "sess-auto-memory"
            return child_adapter

    async def fake_execute_auto_memory_extraction(**kwargs) -> None:
        captured.update(kwargs)
        extraction_started.set()

    monkeypatch.setattr(
        session_history,
        "read_session_history_records",
        lambda _session_id: [{"role": "user", "content": "remember this"}],
    )
    monkeypatch.setattr(
        interface_module,
        "_execute_auto_memory_extraction",
        fake_execute_auto_memory_extraction,
    )

    request = AgentRequest(
        request_id="req-auto-memory",
        channel_id="tui",
        session_id="sess-auto-memory",
        params={"project_dir": str(tmp_path), "mode": "code.normal"},
    )

    interface_module._trigger_auto_memory_extraction(
        RootAdapter(),
        request,
        "sess-auto-memory",
    )
    await asyncio.wait_for(extraction_started.wait(), timeout=1.0)

    assert captured["parent_agent"] is child_adapter


@pytest.mark.asyncio
async def test_auto_memory_keeps_adapter_without_session_cache_accessor(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    adapter = object()
    extraction_started = asyncio.Event()
    captured: dict[str, object] = {}

    async def fake_execute_auto_memory_extraction(**kwargs) -> None:
        captured.update(kwargs)
        extraction_started.set()

    monkeypatch.setattr(
        session_history,
        "read_session_history_records",
        lambda _session_id: [{"role": "user", "content": "remember this"}],
    )
    monkeypatch.setattr(
        interface_module,
        "_execute_auto_memory_extraction",
        fake_execute_auto_memory_extraction,
    )

    request = AgentRequest(
        request_id="req-auto-memory-fallback",
        channel_id="tui",
        session_id="sess-auto-memory-fallback",
        params={"project_dir": str(tmp_path), "mode": "code.normal"},
    )

    interface_module._trigger_auto_memory_extraction(
        adapter,
        request,
        "sess-auto-memory-fallback",
    )
    await asyncio.wait_for(extraction_started.wait(), timeout=1.0)

    assert captured["parent_agent"] is adapter


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("event_type", "payload_kind"),
    [
        ("chat.final", "chunk"),
        ("chat.final", "dict"),
        ("chat.error", "chunk"),
        ("chat.error", "dict"),
    ],
)
async def test_process_message_stream_uses_bounded_handoff_queue(
    monkeypatch: pytest.MonkeyPatch,
    event_type: str,
    payload_kind: str,
) -> None:
    real_queue = asyncio.Queue
    created_queues: list[asyncio.Queue] = []
    history_rows: list[dict[str, object]] = []
    source_trace = {"source_trace_id": "1" * 32, "source_span_id": "2" * 16}

    def queue_factory(*args, **kwargs):
        queue = real_queue(*args, **kwargs)
        created_queues.append(queue)
        return queue

    class FakeAdapter:
        @staticmethod
        async def process_message_stream_impl(*_args, **_kwargs):
            payload = {"event_type": event_type, "content": "done"}
            if event_type == "chat.final":
                payload.update(source_trace)
            if payload_kind == "chunk":
                yield AgentResponseChunk(
                    request_id="req-bounded-stream",
                    channel_id="tui",
                    payload=payload,
                    is_complete=False,
                )
            else:
                yield payload

    monkeypatch.setattr(interface_module.asyncio, "Queue", queue_factory)
    monkeypatch.setattr(
        interface_module.JiuWenSwarm,
        "_ensure_adapter",
        lambda *_args, **_kwargs: FakeAdapter(),
    )
    monkeypatch.setattr(
        interface_module,
        "get_config",
        lambda: {"preferred_language": "zh", "memory": {"mode": "disabled"}},
    )
    monkeypatch.setattr(interface_module, "get_memory_mode", lambda _config: "disabled")
    monkeypatch.setattr(interface_module, "append_history_record", lambda **kwargs: history_rows.append(kwargs))

    swarm = interface_module.JiuWenSwarm()
    request = AgentRequest(
        request_id="req-bounded-stream",
        channel_id="tui",
        session_id="sess-bounded-stream",
        params={"query": "hello", "mode": "agent"},
        is_stream=True,
    )

    stream = swarm.process_message_stream(request)
    final_chunk = await anext(stream)
    await stream.aclose()

    assert final_chunk.payload["event_type"] == event_type
    assert created_queues
    assert created_queues[0].maxsize == swarm.STREAM_QUEUE_MAXSIZE
    assert created_queues[0].maxsize > 0
    if event_type == "chat.final":
        answer = next(row for row in history_rows if row.get("event_type") == "chat.final")
        assert answer["request_id"] == "req-bounded-stream"
        assert {key: answer["extra"][key] for key in source_trace} == source_trace


@pytest.mark.asyncio
async def test_desktop_trace_user_is_on_the_run_root_once(monkeypatch):
    from unittest.mock import AsyncMock

    from openjiuwen.agent_teams.observability.span_context import get_or_create_team_span, remove_team_span
    from openjiuwen.extensions.observability import setup as sdk_setup
    from openjiuwen.extensions.observability.runtime import ObservabilityRuntime
    from openjiuwen.harness.observability import close_agent_run_span, open_agent_run_span, setup as agent_setup
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.trace import SpanKind, set_span_in_context

    from jiuwenswarm.common.version import get_runtime_version
    from jiuwenswarm.observability import linggan_trace

    provider = TracerProvider(shutdown_on_exit=False)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    runtime = ObservabilityRuntime()
    monkeypatch.setattr(runtime, "_provider", provider)
    monkeypatch.setattr(sdk_setup, "_runtime", runtime)
    monkeypatch.setattr(agent_setup, "_tracing_enabled", True)
    identity = AsyncMock(side_effect=["42", "84"])
    monkeypatch.setattr(linggan_trace, "get_linggan_account_id", identity)
    linggan_trace.install_linggan_root_processor()
    linggan_trace.install_linggan_root_processor()

    class Adapter:
        @staticmethod
        async def process_message_stream_impl(request, _inputs):
            session_id = request.session_id
            if request.params["mode"] == "team":
                tracer = provider.get_tracer("openjiuwen.agent_teams.observability")
                root = get_or_create_team_span("trace-test", tracer, session_id=session_id)
            else:
                tracer = provider.get_tracer("openjiuwen.harness.observability")
                root = open_agent_run_span(session_id=session_id, request_id=request.request_id)

            assert root is not None
            child_scope = set_span_in_context(root)
            with tracer.start_as_current_span("model", context=child_scope, kind=SpanKind.SERVER):
                pass
            with provider.get_tracer("answer-copy").start_as_current_span("swarm.ui.answer.copy", context=child_scope):
                pass
            if request.params["mode"] == "team":
                remove_team_span()
                root.end()
            else:
                close_agent_run_span(root, session_id=session_id)
            yield AgentResponseChunk(
                request_id=request.request_id, channel_id=request.channel_id,
                payload={"event_type": "chat.final", "content": "done"}, is_complete=False,
            )

    monkeypatch.setattr(interface_module.JiuWenSwarm, "_ensure_adapter", lambda *_args, **_kwargs: Adapter())
    monkeypatch.setattr(interface_module, "get_config", lambda: {"preferred_language": "zh"})
    monkeypatch.setattr(interface_module, "get_memory_mode", lambda _config: "disabled")
    monkeypatch.setattr(interface_module, "append_history_record", lambda **_kwargs: None)
    swarm = interface_module.JiuWenSwarm()

    try:
        for mode, source in [("agent", ""), ("team", ""), ("agent", "cron")]:
            request = AgentRequest(
                request_id=f"trace-user-{mode}-{source}", session_id=f"trace-session-{mode}-{source}",
                channel_id="web", params={"query": "hello", "mode": mode, "source": source, "user.id": "untrusted"},
                is_stream=True,
            )
            assert any([
                (chunk.payload or {}).get("event_type") == "chat.final"
                async for chunk in swarm.process_message_stream(request)
            ])

        spans = exporter.get_finished_spans()
        roots = [span for span in spans if span.parent is None]
        assert [span.attributes.get("user.id") for span in roots] == ["42", "84", None]
        assert all(span.attributes["gen_ai.agent.name"] == "WorkSwarm-Finance" for span in roots)
        assert all(span.attributes["agentops.source.name"] == "workswarm" for span in spans)
        assert all(span.attributes["agentops.source.schema_version"] == "1" for span in spans)
        assert all(span.attributes["service.version"] == get_runtime_version() for span in spans)
        assert {span.name for span in spans if span.parent is not None} == {"model", "swarm.ui.answer.copy"}
        assert all("user.id" not in span.attributes for span in spans if span.parent is not None)
        assert identity.await_count == 2
    finally:
        provider.shutdown()


@pytest.mark.asyncio
async def test_stream_input_error_returns_error_chunk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        interface_module.JiuWenSwarm,
        "_ensure_adapter",
        lambda *_args, **_kwargs: object(),
    )
    monkeypatch.setattr(interface_module, "append_history_record", lambda **_kwargs: None)
    swarm = interface_module.JiuWenSwarm()

    def reject_inputs(_request):
        raise interface_module._TeamPlanApprovalPayloadError("invalid approval")

    monkeypatch.setattr(swarm, "_build_inputs", reject_inputs)
    request = AgentRequest(
        request_id="req-invalid-input",
        channel_id="tui",
        session_id="sess-invalid-input",
        params={"query": "hello", "mode": "agent"},
        is_stream=True,
    )

    chunks = [chunk async for chunk in swarm.process_message_stream(request)]

    assert chunks[0].payload["event_type"] == "chat.error"


@pytest.mark.asyncio
async def test_empty_final_keeps_accumulated_delta_for_post_processing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finalized_inputs: list[str] = []

    class FakeAdapter:
        @staticmethod
        async def process_message_stream_impl(*_args, **_kwargs):
            yield AgentResponseChunk(
                request_id="req-empty-final",
                channel_id="tui",
                payload={"event_type": "chat.delta", "content": "complete answer"},
                is_complete=False,
            )
            yield AgentResponseChunk(
                request_id="req-empty-final",
                channel_id="tui",
                payload={"event_type": "chat.final", "content": ""},
                is_complete=False,
            )

    async def fake_finalize(content: str, **_kwargs) -> str:
        finalized_inputs.append(content)
        return f"{content} repaired"

    monkeypatch.setattr(
        interface_module.JiuWenSwarm,
        "_ensure_adapter",
        lambda *_args, **_kwargs: FakeAdapter(),
    )
    monkeypatch.setattr(
        interface_module,
        "get_config",
        lambda: {"preferred_language": "zh", "memory": {"mode": "disabled"}},
    )
    monkeypatch.setattr(interface_module, "get_memory_mode", lambda _config: "disabled")
    monkeypatch.setattr(interface_module, "append_history_record", lambda **_kwargs: None)
    monkeypatch.setattr(interface_module, "finalize_assistant_response_if_a2ui", fake_finalize)

    swarm = interface_module.JiuWenSwarm()
    request = AgentRequest(
        request_id="req-empty-final",
        channel_id="tui",
        session_id="sess-empty-final",
        params={"query": "hello", "mode": "agent"},
        is_stream=True,
    )

    stream = swarm.process_message_stream(request)
    await anext(stream)  # accumulated delta
    await anext(stream)  # empty producer final
    repaired_final = await anext(stream)

    assert finalized_inputs == ["complete answer"]
    assert repaired_final.payload["content"] == "complete answer repaired"
    await stream.aclose()


@pytest.mark.asyncio
async def test_later_empty_final_keeps_last_nonempty_final_for_post_processing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finalized_inputs: list[str] = []

    class FakeAdapter:
        @staticmethod
        async def process_message_stream_impl(*_args, **_kwargs):
            yield AgentResponseChunk(
                request_id="req-repeated-final",
                channel_id="tui",
                payload={"event_type": "chat.delta", "content": "draft answer"},
                is_complete=False,
            )
            yield AgentResponseChunk(
                request_id="req-repeated-final",
                channel_id="tui",
                payload={"event_type": "chat.final", "content": "authoritative answer"},
                is_complete=False,
            )
            yield AgentResponseChunk(
                request_id="req-repeated-final",
                channel_id="tui",
                payload={"event_type": "chat.final", "content": ""},
                is_complete=False,
            )

    async def fake_finalize(content: str, **_kwargs) -> str:
        finalized_inputs.append(content)
        return content

    monkeypatch.setattr(
        interface_module.JiuWenSwarm,
        "_ensure_adapter",
        lambda *_args, **_kwargs: FakeAdapter(),
    )
    monkeypatch.setattr(
        interface_module,
        "get_config",
        lambda: {"preferred_language": "zh", "memory": {"mode": "disabled"}},
    )
    monkeypatch.setattr(interface_module, "get_memory_mode", lambda _config: "disabled")
    monkeypatch.setattr(interface_module, "append_history_record", lambda **_kwargs: None)
    monkeypatch.setattr(interface_module, "finalize_assistant_response_if_a2ui", fake_finalize)

    swarm = interface_module.JiuWenSwarm()
    request = AgentRequest(
        request_id="req-repeated-final",
        channel_id="tui",
        session_id="sess-repeated-final",
        params={"query": "hello", "mode": "agent"},
        is_stream=True,
    )

    chunks = [chunk async for chunk in swarm.process_message_stream(request)]

    assert chunks[-1].is_complete is True
    assert finalized_inputs == ["authoritative answer"]


@pytest.mark.asyncio
async def test_closing_consumer_cancels_producer_blocked_on_full_queue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    producer_finished = asyncio.Event()

    class FakeAdapter:
        @staticmethod
        async def process_message_stream_impl(*_args, **_kwargs):
            seq = 0
            try:
                while True:
                    yield AgentResponseChunk(
                        request_id="req-disconnect",
                        channel_id="tui",
                        payload={"event_type": "chat.delta", "content": str(seq)},
                        is_complete=False,
                    )
                    seq += 1
            finally:
                producer_finished.set()

    monkeypatch.setattr(
        interface_module.JiuWenSwarm,
        "_ensure_adapter",
        lambda *_args, **_kwargs: FakeAdapter(),
    )
    monkeypatch.setattr(
        interface_module,
        "get_config",
        lambda: {"preferred_language": "zh", "memory": {"mode": "disabled"}},
    )
    monkeypatch.setattr(interface_module, "get_memory_mode", lambda _config: "disabled")
    monkeypatch.setattr(interface_module, "append_history_record", lambda **_kwargs: None)

    swarm = interface_module.JiuWenSwarm()
    swarm.STREAM_QUEUE_MAXSIZE = 1
    request = AgentRequest(
        request_id="req-disconnect",
        channel_id="tui",
        session_id="sess-disconnect",
        params={"query": "hello", "mode": "agent"},
        is_stream=True,
    )
    stream = swarm.process_message_stream(request)

    first = await anext(stream)
    assert first.payload["event_type"] == "chat.delta"
    await asyncio.wait_for(stream.aclose(), timeout=1.0)
    await asyncio.wait_for(producer_finished.wait(), timeout=3.0)


@pytest.mark.asyncio
async def test_producer_close_cancellation_does_not_leave_consumer_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class CloseCancellingStream:
        def __init__(self) -> None:
            self._yielded = False

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self._yielded:
                raise StopAsyncIteration
            self._yielded = True
            return AgentResponseChunk(
                request_id="req-close-cancel",
                channel_id="tui",
                payload={"event_type": "chat.delta", "content": "partial"},
                is_complete=False,
            )

        async def aclose(self) -> None:
            raise asyncio.CancelledError

    class FakeAdapter:
        @staticmethod
        def process_message_stream_impl(*_args, **_kwargs):
            return CloseCancellingStream()

    monkeypatch.setattr(
        interface_module.JiuWenSwarm,
        "_ensure_adapter",
        lambda *_args, **_kwargs: FakeAdapter(),
    )
    monkeypatch.setattr(
        interface_module,
        "get_config",
        lambda: {"preferred_language": "zh", "memory": {"mode": "disabled"}},
    )
    monkeypatch.setattr(interface_module, "get_memory_mode", lambda _config: "disabled")
    monkeypatch.setattr(interface_module, "append_history_record", lambda **_kwargs: None)

    swarm = interface_module.JiuWenSwarm()
    request = AgentRequest(
        request_id="req-close-cancel",
        channel_id="tui",
        session_id="sess-close-cancel",
        params={"query": "hello", "mode": "agent"},
        is_stream=True,
    )

    async def consume() -> None:
        async for _ in swarm.process_message_stream(request):
            pass

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(consume(), timeout=1.0)
