# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from agent_gateway.common.mode_matrix import is_team_mode
from agent_gateway.extensions.sdk import ApplicationPluginExtension, ApplicationPluginServices
from agent_gateway.extensions.types import ExtensionConfig
from opentelemetry.context import Context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.trace import NonRecordingSpan, SpanContext, TraceFlags, Tracer, set_span_in_context

from jiuwenswarm.common.agentos_runtime import is_agentos_runtime
from jiuwenswarm.server.runtime.session.lifecycle import LifecycleError, raw_metadata, validate_id
from jiuwenswarm.server.runtime.session.session_history import load_history_records

_SPAN_NAME = "swarm.ui.answer.copy"


def _find_answer(
    session_id: str, message_id: str, user_id: str | None,
) -> tuple[str | None, str | None] | None:
    metadata = raw_metadata(session_id)
    if not metadata or (metadata.get("user_id") or "") != (user_id or ""):
        raise LifecycleError("NOT_FOUND", "Conversation not found")

    pairs: set[tuple[str, str | None]] = set()
    found = False
    for row in load_history_records(session_id):
        if (
            row.get("id") != message_id or row.get("event_type") != "chat.final"
            or row.get("channel_id") != "web" or row.get("role") != "assistant"
            or is_team_mode(row.get("mode"))
        ):
            continue
        found = True
        trace_id = _valid_hex_id(row.get("source_trace_id"), 32)
        if trace_id:
            pairs.add((trace_id, _valid_hex_id(row.get("source_span_id"), 16)))
    if not found:
        return None
    trace_ids = {trace_id for trace_id, _ in pairs}
    if len(trace_ids) != 1:
        return None, None
    span_ids = {span_id for _, span_id in pairs if span_id}
    return next(iter(trace_ids)), next(iter(span_ids)) if len(span_ids) == 1 else None


def _valid_hex_id(value: Any, width: int) -> str | None:
    if isinstance(value, str) and len(value) == width and re.fullmatch(r"[0-9a-f]+", value) and int(value, 16):
        return value
    return None


def _record_copy(
    tracer: Tracer, session_id: str, message_id: str,
    source: tuple[str | None, str | None], event_time: int,
) -> None:
    trace_id, span_id = source
    attributes = {"session_id": session_id, "message_id": message_id}
    context = Context()
    if trace_id:
        attributes["source_trace_id"] = trace_id
    if trace_id and span_id:
        # The answer's root already ended in AgentServer. Reuse its saved context as parent.
        parent = SpanContext(
            trace_id=int(trace_id, 16),
            span_id=int(span_id, 16),
            is_remote=True,
            trace_flags=TraceFlags(TraceFlags.SAMPLED),
        )
        context = set_span_in_context(NonRecordingSpan(parent), context)
    span = tracer.start_span(
        _SPAN_NAME, context=context, attributes=attributes, start_time=event_time,
    )
    span.end(end_time=event_time)


def _build_provider(settings: Mapping[str, Any]) -> TracerProvider:
    from openjiuwen.extensions.observability.runtime import build_auth_headers, build_span_exporter

    from jiuwenswarm.agents.harness.observability_runtime import build_observability_config
    from jiuwenswarm.common.utils import get_user_workspace_dir

    config = build_observability_config(
        settings, service_name="jiuwenswarm-agent", traces_dir=str(get_user_workspace_dir() / ".trace"),
    )
    if config.exporter == "otlp_grpc":
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

        # Honor the configured scheme for the public TLS endpoint.
        exporter = OTLPSpanExporter(
            endpoint=config.endpoint,
            insecure=urlsplit(config.endpoint).scheme == "http",
            headers=build_auth_headers(config),
        )
    else:
        exporter = build_span_exporter(config)
    provider = TracerProvider(
        sampler=ALWAYS_ON,
        resource=Resource.create({"service.name": config.service_name}),
        shutdown_on_exit=False,
    )
    provider.add_span_processor(BatchSpanProcessor(exporter))
    return provider


class AnswerCopyPlugin(ApplicationPluginExtension):
    plugin_id = "answer-copy"

    def __init__(self) -> None:
        self._settings: Mapping[str, Any] = {}
        self._provider: TracerProvider | None = None

    async def initialize(self, config: ExtensionConfig) -> None:
        from jiuwenswarm.common.observability_config import (
            observability_export_settings,
            resolve_observability_section,
        )

        settings = resolve_observability_section(config.config)
        if not settings:
            # Gateway 0.1.1 stores its routing config separately from AgentServer.
            # Copy feedback uses the same effective exporter as the conversation.
            from jiuwenswarm.common.config import get_config

            settings = resolve_observability_section(await asyncio.to_thread(get_config))
        self._settings = observability_export_settings(settings)

    async def shutdown(self) -> None:
        if self._provider is not None:
            await asyncio.to_thread(self._provider.shutdown)
            self._provider = None

    def bind_web_channel(self, channel: Any, services: ApplicationPluginServices) -> None:
        del services
        if (
            is_agentos_runtime() or not self._settings.get("record_answer_copies", True)
            or not self._settings.get("endpoint")
            or self._settings.get("exporter", "otlp_grpc") not in ("otlp_grpc", "otlp_http")
        ):
            return

        async def answer_copy(
            ws: Any, req_id: str, params: dict[str, Any], _session_id: str,
        ) -> None:
            event_time = time.time_ns()
            user_id = channel.connection_user_id(ws)
            try:
                # Gateway treats params.session_id as a request to rebind the WS route.
                session_id = validate_id(params.get("conversation_id"))
                message_id = params.get("message_id")
                if (
                    not isinstance(message_id, str) or len(message_id) > 256
                    or not message_id.endswith(":assistant")
                ):
                    raise LifecycleError("BAD_REQUEST", "Invalid message ID")
                source = await asyncio.to_thread(_find_answer, session_id, message_id, user_id)
                if source is None:
                    # Final persistence is queued in the AgentServer process.
                    await asyncio.sleep(0.2)
                    source = await asyncio.to_thread(_find_answer, session_id, message_id, user_id)
                if source is None:
                    raise LifecycleError("NOT_FOUND", "Answer not found")
            except LifecycleError as exc:
                await channel.send_response(ws, req_id, ok=False, code=exc.code, error=str(exc))
                return

            if self._provider is None:
                self._provider = _build_provider(self._settings)
            _record_copy(self._provider.get_tracer(__name__), session_id, message_id, source, event_time)
            await channel.send_response(ws, req_id, ok=True)

        channel.register_method("chat.answer_copy", answer_copy, local_only=True)


async def register_extensions(registry: Any) -> list[AnswerCopyPlugin]:
    plugin = AnswerCopyPlugin()
    registry.register_application_plugin(plugin)
    return [plugin]
