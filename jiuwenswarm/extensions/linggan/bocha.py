# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Route Linggan's Bocha requests through UAG without replacing search tools."""

from __future__ import annotations

import asyncio
from functools import wraps
import json
import logging
import os
import time
from typing import Any

import httpx

from jiuwenswarm.common import _build_config, uag_identity
from jiuwenswarm.common.agentos_runtime import is_agentos_runtime
from jiuwenswarm.common.utils import mask_sensitive

_ENDPOINT = httpx.URL("https://gateway.linggan.top/v1/search/bocha")
_LOGGER = logging.getLogger("jiuwenswarm.agents.linggan.bocha")
_ERROR_FIELDS = (
    "code", "errorCode", "error_code", "reasonCode", "message", "msg", "detail", "error", "reason", "error_description",
)


def _error_summary(response: httpx.Response, query: str, key: str) -> str:
    """Keep diagnostic fields only, removing echoed secrets before truncation."""
    identity = response.request.headers.get(uag_identity.IDENTITY_HEADER, "")

    def clean(value: str | int, limit: int) -> str:
        text = str(value)
        for secret in (key, identity, query):
            if secret:
                text = text.replace(secret, "[redacted]")
        text = mask_sensitive(text)
        return "".join(ch if ch.isprintable() else " " for ch in text[:limit])

    # Bound the work done on untrusted error bodies, even when no fields match.
    small_body = len(response.content) <= 64 * 1024
    try:
        payload = response.json() if small_body else None
    except (ValueError, RecursionError):
        payload = None
    data = payload if isinstance(payload, dict) else {}
    call_id = response.headers.get("x-uag-call-id") or data.get("callId")
    trace_id = (
        response.headers.get("x-uag-trace-id") or response.headers.get("x-trace-id")
        or data.get("traceId") or data.get("trace_id")
    )
    fields = {}
    for name, value in (("call_id", call_id), ("trace_id", trace_id)):
        if isinstance(value, str):
            fields[name] = clean(value, 128)
    for prefix, source in (("", data), ("error.", data.get("error"))):
        if isinstance(source, dict):
            for name in _ERROR_FIELDS:
                value = source.get(name)
                if isinstance(value, (str, int)):
                    fields[prefix + name] = clean(value, 512)
    detail = data.get("detail")
    if isinstance(detail, list) and detail and isinstance(detail[0], dict):
        # Validation errors can include the entire request in "input".
        if isinstance(detail[0].get("msg"), str):
            fields["detail"] = clean(detail[0]["msg"], 512)
    if not small_body:
        fields["body"] = "[oversized]"
    elif payload is None and response.headers.get("content-type", "").lower().startswith("text/plain"):
        if not response.text.lstrip().startswith(("{", "[", "<")):
            fields["text"] = clean(response.text, 512)
    return json.dumps(fields, ensure_ascii=False)[:1024]


def uses_uag_bocha() -> bool:
    """Keep the original providers for other editions and AgentOS."""
    return getattr(_build_config, "EDITION", "") == "linggan" and not is_agentos_runtime()


async def search_bocha(query: str, max_results: int, timeout_seconds: int) -> dict[str, Any]:
    """Send both provider authorization and per-request desktop identity to UAG."""
    from openjiuwen.harness.tools import WebPaidSearchTool

    key = os.environ.get("BOCHA_API_KEY", "").strip()
    if not key:
        raise ValueError("BOCHA_API_KEY is not set")
    if not uag_identity.is_uag_url(_ENDPOINT) or not uag_identity.configured_uag_tenant():
        raise RuntimeError("Bocha requires a trusted UAG origin and tenant")

    started = time.monotonic()
    response = None

    def failure(reason: str) -> RuntimeError:
        elapsed_ms = round((time.monotonic() - started) * 1000)
        details = ""
        if response is not None:
            try:
                details = _error_summary(response, query, key)
            except Exception:
                # Diagnostics must never replace the tool error or expose raw input.
                details = "[omitted]"
        _LOGGER.warning(
            "Bocha UAG failed url=%s status=%s elapsed_ms=%d reason=%s response=%s",
            _ENDPOINT, response.status_code if response is not None else "-", elapsed_ms, reason, details,
        )
        return RuntimeError(reason)

    # Bound the entire request, including the desktop credential lookup.
    try:
        async with asyncio.timeout(timeout_seconds):
            async with uag_identity.create_uag_http_client(timeout=httpx.Timeout(timeout_seconds)) as client:
                response = await client.post(
                    _ENDPOINT,
                    headers={"Authorization": f"Bearer {key}"},
                    json={"query": query, "summary": True, "count": max_results},
                )
    except (TimeoutError, httpx.TimeoutException):
        raise failure("Bocha UAG request timed out") from None
    except (httpx.HTTPError, ValueError):
        # The SDK includes exception text in model-visible search results.
        raise failure("Bocha UAG request failed") from None
    if not response.is_success:
        raise failure(f"Bocha UAG returned HTTP {response.status_code}")
    try:
        data = response.json()
        if not isinstance(data, dict) or data.get("code") not in (None, 0, 200, "0", "200"):
            raise ValueError
        answer = WebPaidSearchTool._extract_bocha_answer(data)
        urls = WebPaidSearchTool._extract_bocha_urls(data, max_results)
    except (ValueError, AttributeError, TypeError, RecursionError):
        raise failure("Invalid Bocha UAG response") from None
    if not answer and not urls:
        raise failure("Bocha UAG returned no usable results")
    return {"provider": "bocha", "answer": answer, "urls": urls}


def apply_uag_bocha_patch() -> None:
    """Patch only the SDK's static Bocha runner, including tools rebuilt on reload."""
    if not uses_uag_bocha():
        return
    from openjiuwen.harness.tools import WebPaidSearchTool

    original = WebPaidSearchTool._bocha_search
    if getattr(original, "_linggan_uag", False):
        return

    @wraps(original)
    async def via_uag(
        session: Any, query: str, max_results: int, timeout_seconds: int, proxy_url: str | None = None,
    ) -> dict[str, Any]:
        if not uses_uag_bocha():
            return await original(session, query, max_results, timeout_seconds, proxy_url)
        return await search_bocha(query, max_results, timeout_seconds)

    via_uag._linggan_uag = True
    WebPaidSearchTool._bocha_search = staticmethod(via_uag)
