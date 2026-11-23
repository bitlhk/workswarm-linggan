"""Desktop SSO identity for explicitly trusted HTTPS UAG origins.

The credential remains in the Electron process. Request hooks retrieve it over
an authenticated loopback bridge and re-check the destination on every send,
including redirects. Custom Python tools can use ``create_uag_http_client``.
"""

import os
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx

IDENTITY_HEADER = "X-UAG-USER-IDENTITY"
_PATCHED = False


def trusted_origins() -> set[tuple[str, int]]:
    """Read the desktop administrator's exact HTTPS origin allowlist."""
    result = set()
    for value in os.environ.get("JIUWENSWARM_UAG_ORIGINS", "").split(","):
        value = value.strip()
        if not value:
            continue
        url = httpx.URL(value)
        if (
            url.scheme != "https" or not url.host or url.userinfo
            or url.path != "/" or url.query or url.fragment
            or "*" in url.host or url.host.endswith(".")
        ):
            raise ValueError("UAG origins must be exact HTTPS origins without paths or wildcards")
        result.add((url.host.lower(), url.port or 443))
    return result


def is_uag_url(url: httpx.URL) -> bool:
    """Match scheme, hostname and effective port; never suffix-match hosts."""
    return (
        url.scheme == "https" and not url.userinfo
        and (url.host.lower(), url.port or 443) in trusted_origins()
    )


async def _credential() -> str:
    endpoint = os.environ.get("JIUWENSWARM_SSO_BRIDGE_URL", "")
    secret = os.environ.get("JIUWENSWARM_SSO_BRIDGE_TOKEN", "")
    url = urlsplit(endpoint)
    if (
        url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port
        or url.username or url.password or url.path != "/credential"
        or url.query or url.fragment or not secret
    ):
        raise RuntimeError("Desktop SSO is unavailable; sign in from the desktop application")
    try:
        async with httpx.AsyncClient(timeout=12, trust_env=False, follow_redirects=False) as client:
            response = await client.get(endpoint, headers={"Authorization": f"Bearer {secret}"})
            response.raise_for_status()
            value = response.json()["credential"]
        if (
            not isinstance(value, str) or not 1 <= len(value) <= 8192
            or any(ord(char) < 33 or ord(char) > 126 or char in ';,"\\' for char in value)
        ):
            raise ValueError("Invalid credential")
        return value
    except Exception:
        # Never propagate response bodies or a bridge authorization header.
        raise RuntimeError("Desktop SSO credential unavailable; sign in again") from None


async def inject_uag_identity(request: httpx.Request) -> None:
    """Run after auth and on every redirect, stripping stale reserved headers."""
    request.headers.pop(IDENTITY_HEADER, None)
    if is_uag_url(request.url):
        request.headers[IDENTITY_HEADER] = await _credential()


def protect_client(client: httpx.AsyncClient) -> httpx.AsyncClient:
    """Attach destination checks without replacing existing authentication."""
    if os.environ.get("JIUWENSWARM_UAG_ORIGINS", "").strip():
        trusted_origins()  # Fail closed on malformed configuration.
        hooks = client.event_hooks["request"]
        if inject_uag_identity not in hooks:
            hooks.append(inject_uag_identity)
    return client


def create_uag_http_client(
    headers: dict[str, str] | None = None,
    timeout: httpx.Timeout | None = None,
    auth: httpx.Auth | None = None,
) -> httpx.AsyncClient:
    """Create a client for MCP or trusted in-process custom tools.

    No credential is returned to tool arguments or the model. Redirects are
    disabled by default; even explicit redirects undergo destination checks.
    """
    return protect_client(httpx.AsyncClient(
        headers=headers, timeout=timeout or httpx.Timeout(30, read=300), auth=auth,
        follow_redirects=False,
    ))


def apply_uag_mcp_patch() -> None:
    """Install transport-local hooks for SSE and both Streamable HTTP APIs."""
    global _PATCHED
    if _PATCHED or not os.environ.get("JIUWENSWARM_UAG_ORIGINS", "").strip():
        return
    trusted_origins()
    from mcp.client import sse, streamable_http
    from mcp.shared._httpx_utils import create_mcp_http_client

    original_sse = sse.sse_client
    original_http = streamable_http.streamable_http_client

    @asynccontextmanager
    async def sse_with_identity(
        url: str,
        headers: dict | None = None,
        timeout: float = 5,
        sse_read_timeout: float = 300,
        httpx_client_factory=create_mcp_http_client,
        auth: httpx.Auth | None = None,
        on_session_created=None,
    ):
        def factory(headers=None, timeout=None, auth=None):
            return protect_client(httpx_client_factory(headers=headers, timeout=timeout, auth=auth))

        # Keep compatibility with SDK versions without on_session_created.
        context = original_sse(
            url, headers=headers, timeout=timeout, sse_read_timeout=sse_read_timeout,
            httpx_client_factory=factory, auth=auth,
        ) if on_session_created is None else original_sse(
            url, headers=headers, timeout=timeout, sse_read_timeout=sse_read_timeout,
            httpx_client_factory=factory, auth=auth, on_session_created=on_session_created,
        )
        async with context as streams:
            yield streams

    @asynccontextmanager
    async def http_with_identity(
        url: str,
        *,
        http_client: httpx.AsyncClient | None = None,
        terminate_on_close: bool = True,
    ):
        if http_client is not None:
            protect_client(http_client)
            async with original_http(url, http_client=http_client, terminate_on_close=terminate_on_close) as streams:
                yield streams
        else:
            async with create_uag_http_client() as client:
                async with original_http(url, http_client=client, terminate_on_close=terminate_on_close) as streams:
                    yield streams

    # Legacy streamablehttp_client delegates to the modern function at runtime.
    sse.sse_client = sse_with_identity
    streamable_http.streamable_http_client = http_with_identity
    _PATCHED = True
