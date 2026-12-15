# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Swarm producer identity on real exported OpenTelemetry spans."""

from collections.abc import Iterator
from unittest.mock import Mock

import pytest
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, set_span_in_context

from jiuwenswarm.common.version import get_runtime_version
from jiuwenswarm.observability import linggan_trace


@pytest.fixture
def exported_spans(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TracerProvider, InMemorySpanExporter, Mock]]:
    from openjiuwen.extensions.observability import setup
    from openjiuwen.extensions.observability.runtime import ObservabilityRuntime

    monkeypatch.delenv("JIUWENSWARM_UAG_AGENT_ID", raising=False)
    provider = TracerProvider(shutdown_on_exit=False)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    runtime = ObservabilityRuntime()
    monkeypatch.setattr(runtime, "_provider", provider)
    monkeypatch.setattr(setup, "_runtime", runtime)
    observer = Mock(wraps=linggan_trace._ROOT_PROCESSOR.on_start)
    monkeypatch.setattr(linggan_trace._ROOT_PROCESSOR, "on_start", observer)
    linggan_trace.install_linggan_root_processor()
    linggan_trace.install_linggan_root_processor()
    try:
        yield provider, exporter, observer
    finally:
        provider.shutdown()


@pytest.mark.parametrize("scope", ["openjiuwen.harness.observability", "openjiuwen.agent_teams.observability"])
def test_request_and_member_identity_survive_otlp_encoding(exported_spans, scope: str) -> None:
    provider, exporter, observer = exported_spans
    tracer = provider.get_tracer(scope)
    with tracer.start_as_current_span(
        "request", context=Context(), kind=SpanKind.SERVER,
        attributes={"gen_ai.agent.name": "old-root-name"},
    ):
        with tracer.start_as_current_span("leader", attributes={"gen_ai.agent.name": "team-leader"}):
            pass
        with tracer.start_as_current_span("expert", attributes={"gen_ai.agent.name": "finance-expert"}):
            pass

    spans = exporter.get_finished_spans()
    assert observer.call_count == 3
    request = encode_spans(spans)
    wire_spans = [span for resource in request.resource_spans for scoped in resource.scope_spans for span in scoped.spans]
    names = {}
    for span in wire_spans:
        attrs = {attribute.key: attribute.value.string_value for attribute in span.attributes}
        assert attrs["agentops.source.name"] == "workswarm"
        assert attrs["agentops.source.schema_version"] == "1"
        assert attrs["service.version"] == get_runtime_version()
        names[span.name] = attrs["gen_ai.agent.name"]
        assert "user.id" not in attrs
    assert names == {"request": "WorkSwarm-Finance", "leader": "team-leader", "expert": "finance-expert"}


@pytest.mark.parametrize("override,expected", [(" Desk-B ", "Desk-B"), ("bad\nvalue", None)])
def test_business_override_only_labels_roots(exported_spans, monkeypatch, override, expected) -> None:
    monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ID", override)
    provider, exporter, _observer = exported_spans
    tracer = provider.get_tracer("openjiuwen.harness.observability")
    with tracer.start_as_current_span("request", context=Context(), kind=SpanKind.SERVER):
        with tracer.start_as_current_span("child", attributes={"gen_ai.agent.name": "main_agent"}):
            pass
    names = {span.name: span.attributes.get("gen_ai.agent.name") for span in exporter.get_finished_spans()}
    assert names == {"request": expected, "child": "main_agent"}


def test_only_application_request_roots_get_the_business_agent_name(exported_spans) -> None:
    provider, exporter, _observer = exported_spans
    tracer = provider.get_tracer("openjiuwen.harness.observability")
    root = tracer.start_span("request", context=Context(), kind=SpanKind.SERVER)
    with tracer.start_as_current_span(
        "nested-server", context=set_span_in_context(root), kind=SpanKind.SERVER,
        attributes={"gen_ai.agent.name": "expert"},
    ):
        pass
    with provider.get_tracer("third-party").start_as_current_span(
        "foreign-server", context=Context(), kind=SpanKind.SERVER,
        attributes={"gen_ai.agent.name": "foreign-agent"},
    ):
        pass
    with tracer.start_as_current_span(
        "background", context=Context(), attributes={"gen_ai.agent.name": "background-agent"},
    ):
        pass
    root.end()
    names = {span.name: span.attributes.get("gen_ai.agent.name") for span in exporter.get_finished_spans()}
    assert names == {
        "request": "WorkSwarm-Finance", "nested-server": "expert",
        "foreign-server": "foreign-agent", "background": "background-agent",
    }


def test_explicit_application_root_keeps_identity_with_an_incoming_parent(exported_spans) -> None:
    provider, exporter, _observer = exported_spans
    incoming = provider.get_tracer("gateway").start_span("gateway", context=Context())
    tracer = provider.get_tracer("openjiuwen.harness.observability")
    with tracer.start_as_current_span(
        "request", context=set_span_in_context(incoming), kind=SpanKind.SERVER,
        attributes={"openjiuwen.trace.root": True, "gen_ai.agent.name": "main_agent"},
    ):
        pass
    incoming.end()
    root = next(span for span in exporter.get_finished_spans() if span.name == "request")
    assert root.parent.span_id == incoming.context.span_id
    assert root.attributes["gen_ai.agent.name"] == "WorkSwarm-Finance"
