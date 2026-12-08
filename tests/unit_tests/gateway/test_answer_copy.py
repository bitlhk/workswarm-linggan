# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

import asyncio
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import grpc
import pytest
from agent_gateway.channel_manager.web.web_connect import WebChannel, WebChannelConfig
from agent_gateway.extensions.loader import ExtensionLoader
from agent_gateway.extensions.registry import ExtensionRegistry
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceResponse
from opentelemetry.proto.collector.trace.v1.trace_service_pb2_grpc import (
    TraceServiceServicer,
    add_TraceServiceServicer_to_server,
)

from jiuwenswarm.common.utils import get_agent_sessions_dir
from jiuwenswarm.extensions.answer_copy import extension


@pytest.mark.asyncio
async def test_answer_copy_uses_unified_exporter_configuration():
    plugin = extension.AnswerCopyPlugin()
    await plugin.initialize(SimpleNamespace(config={"observability": {
        "agent": {"enabled": False}, "team": {"enabled": True},
        "exporter": "otlp_grpc", "endpoint": "https://trace.example.test:443",
        "record_answer_copies": False,
    }}))
    assert plugin._settings == {
        "exporter": "otlp_grpc", "endpoint": "https://trace.example.test:443", "record_answer_copies": False,
    }


@pytest.mark.asyncio
async def test_split_gateway_configuration_respects_saved_copy_opt_out(monkeypatch):
    from jiuwenswarm.common import config

    monkeypatch.setattr(config, "get_config", lambda: {"observability": {
        "exporter": "otlp_grpc", "endpoint": "https://operator.test:443",
        "record_answer_copies": False,
    }})
    plugin = extension.AnswerCopyPlugin()
    await plugin.initialize(SimpleNamespace(config={"extensions": {}}))
    channel = Mock()
    plugin.bind_web_channel(channel, Mock())
    channel.register_method.assert_not_called()
    assert plugin._settings["record_answer_copies"] is False


@pytest.mark.asyncio
async def test_answer_copy_gateway_exports_only_ids_to_local_collector(tmp_path, monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("JIUWENSWARM_RUNTIME_PROFILE", raising=False)
    session_id = "copy-session"
    current_id = "request-current:assistant"
    trace_only_id = "request-trace-only:assistant"
    legacy_id = "request-legacy:assistant"
    trace_id, span_id = "1" * 32, "2" * 16
    session_dir = get_agent_sessions_dir() / session_id
    session_dir.mkdir(parents=True)
    (session_dir / "metadata.json").write_text('{"user_id":"owner"}', encoding="utf-8")
    final = {"event_type": "chat.final", "role": "assistant", "channel_id": "web", "content": "private reply"}
    history = [
        {**final, "id": current_id, "source_trace_id": trace_id, "source_span_id": span_id},
        {**final, "id": trace_only_id, "source_trace_id": trace_id},
        {**final, "id": legacy_id},
        {**final, "id": "team-request:assistant", "mode": "team"},
    ]
    (session_dir / "history.jsonl").write_text(
        "".join(f"{json.dumps(row)}\n" for row in history), encoding="utf-8",
    )

    requests = []

    class Collector(TraceServiceServicer):
        def Export(self, request, context):
            del context
            requests.append(request)
            return ExportTraceServiceResponse()

    server = grpc.server(ThreadPoolExecutor(max_workers=1))
    add_TraceServiceServicer_to_server(Collector(), server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    from jiuwenswarm.common import config
    from jiuwenswarm.common.linggan_config import initialize_edition_config

    config_path = tmp_path / "config.yaml"
    template = Path(__file__).resolve().parents[3] / "jiuwenswarm/resources/config.yaml"
    initialize_edition_config(template, config_path)
    settings = config.load_yaml_round_trip(config_path)
    settings["observability"]["endpoint"] = f"http://127.0.0.1:{port}"
    settings["observability"]["exporter"] = "otlp_grpc"
    config.dump_yaml_round_trip(config_path, settings)
    monkeypatch.setattr(config, "get_config_file", lambda: config_path)
    registry = ExtensionRegistry(
        Mock(), {},
        logging.getLogger(__name__),
    )
    channel = WebChannel(WebChannelConfig(), Mock())
    responses = []
    monkeypatch.setattr(channel, "_enqueue_send", lambda ws, frame: responses.append(frame))
    loader = ExtensionLoader(registry)
    (plugin,) = await loader.load_extension(Path(extension.__file__).parent)
    registry.bind_application_plugins(channel)

    async def click(message_id, user_id="owner"):
        ws = SimpleNamespace(_web_connection_user_id=user_id)
        params = {"conversation_id": session_id, "message_id": message_id, "body": "unexpected client text"}
        req_id = f"copy-{len(responses)}"
        await channel._handle_request_message(ws, {}, {}, req_id, "chat.answer_copy", params)
        return responses[-1]

    try:
        assert (await click(current_id))["ok"]
        assert (await click(current_id))["ok"]
        assert (await click(trace_only_id))["ok"]
        assert (await click(legacy_id))["ok"]
        assert (await click(current_id, user_id="different-user"))["code"] == "NOT_FOUND"
        assert (await click("team-request:assistant"))["code"] == "NOT_FOUND"
        assert (await click("request-current:user"))["code"] == "BAD_REQUEST"
    finally:
        try:
            await asyncio.wait_for(channel.stop(), timeout=10)
        finally:
            await asyncio.wait_for(plugin.shutdown(), timeout=10)
            server.stop(0).wait(5)

    spans = [
        span for request in requests for resource in request.resource_spans
        for scope in resource.scope_spans for span in scope.spans
    ]
    assert len(spans) == 4
    assert len({span.trace_id for span in spans}) == 3
    assert len({(span.trace_id, span.span_id) for span in spans}) == 4
    for span, message_id in zip(spans, (current_id, current_id, trace_only_id, legacy_id)):
        assert span.name == "swarm.ui.answer.copy"
        assert 0 < span.start_time_unix_nano == span.end_time_unix_nano <= time.time_ns()
        attributes = {attribute.key: attribute.value.string_value for attribute in span.attributes}
        assert attributes.pop("session_id") == session_id
        assert attributes.pop("message_id") == message_id
        if message_id != legacy_id:
            assert attributes == {"source_trace_id": trace_id}
        else:
            assert attributes == {}
        if message_id == current_id:
            assert span.trace_id.hex() == trace_id
            assert span.parent_span_id.hex() == span_id
            assert span.span_id.hex() != span_id
        else:
            assert span.trace_id.hex() != trace_id
            assert span.parent_span_id == b""


def test_public_grpc_endpoint_uses_tls(monkeypatch):
    exporter = Mock()
    monkeypatch.setattr(
        "opentelemetry.exporter.otlp.proto.grpc.trace_exporter.OTLPSpanExporter", exporter,
    )
    endpoint = "https://trace.invalid:443"
    provider = extension._build_provider({"endpoint": endpoint})
    try:
        exporter.assert_called_once_with(endpoint=endpoint, insecure=False, headers={})
    finally:
        provider.shutdown()
