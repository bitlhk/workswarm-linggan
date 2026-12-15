# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Stamp Swarm source metadata and verified Linggan identity on exported spans."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar

from opentelemetry.context import Context
from opentelemetry.sdk.trace import Span, SpanProcessor
from opentelemetry.trace import SpanKind

from jiuwenswarm.common.uag_identity import business_agent_name, get_linggan_account_id
from jiuwenswarm.common.version import get_runtime_version
from jiuwenswarm.observability.swarmflow_trace_patch import WORKFLOW_SCOPE, install_swarmflow_trace_patch

_trace_user: ContextVar[str | None] = ContextVar("linggan_trace_user", default=None)
_RUN_TRACE_SCOPES = frozenset({"openjiuwen.harness.observability", "openjiuwen.agent_teams.observability"})
_SOURCE_NAME = "workswarm"
_SOURCE_SCHEMA_VERSION = "1"


class _LingganRootProcessor(SpanProcessor):
    def __init__(self) -> None:
        # Resolve package metadata once, rather than on every model/tool span.
        self._service_version = get_runtime_version()

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        # The SDK does not expose custom Resource attributes. These span
        # attributes travel through the existing OTLP and source-mapping paths.
        span.set_attribute("agentops.source.name", _SOURCE_NAME)
        span.set_attribute("agentops.source.schema_version", _SOURCE_SCHEMA_VERSION)
        span.set_attribute("service.version", self._service_version)
        scope = span.instrumentation_scope
        if scope is None:
            return
        workflow_root = (
            scope.name == WORKFLOW_SCOPE
            and span.parent is None
            and span.attributes.get("openjiuwen.trace.type") == "workflow"
            and span.attributes.get("openjiuwen.trace.root") is True
        )
        if workflow_root or (
            span.kind is SpanKind.SERVER
            and scope.name in _RUN_TRACE_SCOPES
            and (span.parent is None or span.attributes.get("openjiuwen.trace.root") is True)
        ):
            name = business_agent_name()
            if name is not None:
                span.set_attribute("gen_ai.agent.name", name)
            user_id = _trace_user.get()
            if user_id:
                span.set_attribute("user.id", user_id)


_ROOT_PROCESSOR = _LingganRootProcessor()


def install_linggan_root_processor() -> None:
    """Register Swarm metadata once per provider, including after reinitialization."""
    from openjiuwen.extensions.observability.setup import get_observability_runtime

    runtime = get_observability_runtime()
    if runtime.is_initialized():
        runtime.add_span_processors((_ROOT_PROCESSOR,))
        install_swarmflow_trace_patch()


@asynccontextmanager
async def bind_linggan_trace_user(enabled: bool) -> AsyncIterator[None]:
    user_id = await get_linggan_account_id() if enabled else None
    token = _trace_user.set(user_id)
    try:
        yield
    finally:
        _trace_user.reset(token)
