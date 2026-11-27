# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Attach the desktop's verified Linggan identity to user-request trace roots."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar

from opentelemetry.context import Context
from opentelemetry.sdk.trace import Span, SpanProcessor
from opentelemetry.trace import SpanKind

from jiuwenswarm.common.uag_identity import get_linggan_account_id

_trace_user: ContextVar[str | None] = ContextVar("linggan_trace_user", default=None)
_RUN_TRACE_SCOPES = frozenset({"openjiuwen.harness.observability", "openjiuwen.agent_teams.observability"})


class _LingganRootProcessor(SpanProcessor):
    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        user_id = _trace_user.get()
        scope = span.instrumentation_scope
        if (
            user_id and span.parent is None and span.kind is SpanKind.SERVER
            and scope is not None and scope.name in _RUN_TRACE_SCOPES
        ):
            span.set_attribute("user.id", user_id)


_ROOT_PROCESSOR = _LingganRootProcessor()


def install_linggan_root_processor() -> None:
    """Register once per shared SDK provider, including after a reinitialization."""
    from openjiuwen.extensions.observability.setup import get_observability_runtime

    runtime = get_observability_runtime()
    if runtime.is_initialized():
        runtime.add_span_processors((_ROOT_PROCESSOR,))


@asynccontextmanager
async def bind_linggan_trace_user(enabled: bool) -> AsyncIterator[None]:
    user_id = await get_linggan_account_id() if enabled else None
    token = _trace_user.set(user_id)
    try:
        yield
    finally:
        _trace_user.reset(token)
