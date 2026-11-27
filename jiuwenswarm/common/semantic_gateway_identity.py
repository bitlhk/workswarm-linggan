# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Attach the desktop's current Linggan user ID to semantic gateway calls."""

from functools import wraps

import httpx

from jiuwenswarm.common.uag_identity import get_linggan_account_id

EMPLOYEE_ID_HEADER = "X-Employee-Id"
_GATEWAY_BASE = httpx.URL("https://sr.linggan.top/auto-sr/volcengine/v1")
_PATCH_MARKER = "_jiuwenswarm_semantic_gateway_identity"


def _is_gateway_url(url: httpx.URL) -> bool:
    return (
        url.scheme == "https" and not url.userinfo
        and url.host == _GATEWAY_BASE.host and url.port == _GATEWAY_BASE.port
        and (url.path == _GATEWAY_BASE.path or url.path.startswith(f"{_GATEWAY_BASE.path}/"))
    )


async def inject_semantic_gateway_identity(request: httpx.Request) -> None:
    """Resolve identity per HTTP send, including shared clients and redirects."""
    request.headers.pop(EMPLOYEE_ID_HEADER, None)
    if not _is_gateway_url(request.url):
        return
    user_id = await get_linggan_account_id()
    if user_id is None:
        raise RuntimeError("Semantic gateway requires Linggan sign-in; sign in from the desktop application")
    request.headers[EMPLOYEE_ID_HEADER] = user_id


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
