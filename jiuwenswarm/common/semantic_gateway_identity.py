# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Attach per-send Linggan identity and Swarm caller context to gateway calls."""

import re
from functools import wraps
from urllib.parse import quote

import httpx

from jiuwenswarm.common.uag_identity import business_agent_name, get_linggan_account_id

EMPLOYEE_ID_HEADER = "X-Employee-Id"
_CONTEXT_HEADERS = ("X-SR-Client-Type", "X-SR-Agent-Name", "X-SR-Agent-Id", "X-SR-Turn-Id", "traceparent")
_GATEWAY_BASE = httpx.URL("https://sr.linggan.top/auto-sr/volcengine/v1")
_PATCH_MARKER = "_jiuwenswarm_semantic_gateway_identity"


def _is_gateway_url(url: httpx.URL) -> bool:
    return (
        url.scheme == "https" and not url.userinfo
        and url.host == _GATEWAY_BASE.host and url.port == _GATEWAY_BASE.port
        and (url.path == _GATEWAY_BASE.path or url.path.startswith(f"{_GATEWAY_BASE.path}/"))
    )


def _add_caller(headers: httpx.Headers, attrs: dict) -> None:
    """Keep execution and Turn IDs separate from the business name."""
    agent_id = attrs.get("gen_ai.agent.id")
    if isinstance(agent_id, str) and agent_id.strip() and agent_id.isprintable() and len(agent_id.encode()) <= 128:
        headers.setdefault("X-SR-Agent-Id", quote(agent_id.strip(), safe=""))
    turn = attrs.get("openjiuwen.turn.id")
    if isinstance(turn, str) and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", turn):
        headers.setdefault("X-SR-Turn-Id", turn)


def _attach_context(headers: httpx.Headers) -> None:
    """Send agent identity independently of optional model call correlation."""
    from openjiuwen.extensions.observability.span_context import get_current_agent_span

    agent = get_current_agent_span()
    if agent is not None and agent.is_recording():
        _add_caller(headers, agent.attributes)

    from openjiuwen.core.foundation.llm.call_scope import get_current_llm_call_id
    from openjiuwen.extensions.observability.span_context import get_current_llm_span

    if not get_current_llm_call_id():
        return
    llm = get_current_llm_span()
    if llm is None or not llm.is_recording():
        return
    # The SDK copies agent metadata to the call for detached streaming tasks.
    _add_caller(headers, llm.attributes)
    context = llm.get_span_context()
    if context.is_valid:
        headers["traceparent"] = (
            f"00-{context.trace_id:032x}-{context.span_id:016x}-{int(context.trace_flags):02x}"
        )


async def inject_semantic_gateway_identity(request: httpx.Request) -> None:
    """Resolve identity per HTTP send, including shared clients and redirects."""
    request.headers.pop(EMPLOYEE_ID_HEADER, None)
    for key in _CONTEXT_HEADERS:
        request.headers.pop(key, None)
    if not _is_gateway_url(request.url):
        return
    user_id = await get_linggan_account_id()
    if user_id is None:
        raise RuntimeError("Semantic gateway requires Linggan sign-in; sign in from the desktop application")
    request.headers[EMPLOYEE_ID_HEADER] = user_id
    request.headers["X-SR-Client-Type"] = "swarm"
    name = business_agent_name()
    if name is not None:
        request.headers["X-SR-Agent-Name"] = quote(name, safe="")
    try:
        _attach_context(request.headers)
    except (ImportError, AttributeError, TypeError, ValueError, RuntimeError):
        # Optional observability must not break an authenticated model call.
        return


def patch_semantic_gateway_transport(client_class: type) -> None:
    """Extend the native OpenAI HTTP factory without changing model configs."""
    original = client_class._build_async_openai_client
    if getattr(original, _PATCH_MARKER, False):
        return

    @wraps(original)
    def build_client(self, timeout: float | None = None):
        client = original(self, timeout=timeout)
        if _is_gateway_url(httpx.URL(self.model_client_config.api_base)):
            # OpenAI owns this httpx client; retain its authentication, pool,
            # retry and close lifecycle. The hook also runs on redirected sends.
            hooks = client._client.event_hooks["request"]
            if inject_semantic_gateway_identity not in hooks:
                hooks.append(inject_semantic_gateway_identity)
        return client

    setattr(build_client, _PATCH_MARKER, True)
    client_class._build_async_openai_client = build_client
