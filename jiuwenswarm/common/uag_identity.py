"""Desktop SSO identity for explicitly trusted HTTPS UAG origins.

The credential remains in the Electron process. Request hooks retrieve it over
an authenticated loopback bridge and re-check the destination on every send,
including redirects. Custom Python tools can use ``create_uag_http_client``.
"""

import json
import logging
import os
import re
from contextlib import asynccontextmanager
from dataclasses import replace
from hashlib import sha256
from urllib.parse import urlsplit

import httpx

IDENTITY_HEADER = "X-UAG-USER-IDENTITY"
TENANT_ID_HEADER = "X-UAG-TENANT-ID"
AGENT_ID_HEADER = "X-UAG-AGENT-ID"
_DEFAULT_AGENT_ID = "WorkSwarm-Finance"
_TENANT_ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
_PATCHED = False
_UAT_MCP_LEGACY_PATHS = "JIUWENSWARM_UAG_MCP_20250326_PATHS"


def _offers_uat_mcp_version(url: httpx.URL) -> bool:
    """Use the registered MCP revision on explicitly configured routes."""
    paths = {path.strip() for path in os.environ.get(_UAT_MCP_LEGACY_PATHS, "").split(",")}
    if url.query or url.fragment or not url.path.endswith("/mcp") or url.raw_path.decode("ascii") not in paths:
        return False
    return is_uag_url(url)


def parse_trusted_origin(value: str) -> httpx.URL:
    url = httpx.URL(value.strip())
    if (
        url.scheme != "https" or not url.host or url.userinfo
        or url.path != "/" or url.query or url.fragment
        or "*" in url.host or url.host.endswith(".") or url.port == 0
    ):
        raise ValueError("UAG origins must be exact HTTPS origins without paths or wildcards")
    return url


def trusted_origins() -> set[tuple[str, int]]:
    """Resolve the desktop's HTTPS identity allowlist independently of audit."""
    if os.environ.get("JIUWENSWARM_SSO_ENABLED") == "0":
        return set()
    result = set()
    for value in os.environ.get("JIUWENSWARM_UAG_ORIGINS", "").split(","):
        if value.strip():
            url = parse_trusted_origin(value)
            result.add((url.host, url.port or 443))
    return result


def is_uag_url(url: httpx.URL) -> bool:
    """Match scheme, hostname and effective port; never suffix-match hosts."""
    return (
        url.scheme == "https" and not url.userinfo
        and (url.host.lower(), url.port or 443) in trusted_origins()
    )


def configured_uag_tenant() -> str | None:
    """Read the desktop tenant code shared by UAG routing and audit."""
    tenant = os.environ.get("JIUWENSWARM_UAG_AUDIT_TENANT", "").strip()
    if len(tenant) > 32 or not _TENANT_ID.fullmatch(tenant):
        return None
    return tenant


def configured_uag_agent_id() -> str:
    """Read the case-sensitive business identity used by UAG and telemetry."""
    agent_id = os.environ.get("JIUWENSWARM_UAG_AGENT_ID", "").strip() or _DEFAULT_AGENT_ID
    if len(agent_id) > 128 or any(ord(char) < 32 or ord(char) > 126 for char in agent_id):
        raise ValueError("JIUWENSWARM_UAG_AGENT_ID must contain 1-128 printable ASCII characters")
    return agent_id


def business_agent_name() -> str | None:
    """Return the workbench identity for telemetry without blocking model calls."""
    try:
        return configured_uag_agent_id()
    except ValueError:
        # Invalid overrides must not attribute traffic to a different workbench.
        return None


def _bridge_target(path: str) -> tuple[str, str]:
    endpoint = os.environ.get("JIUWENSWARM_SSO_BRIDGE_URL", "")
    secret = os.environ.get("JIUWENSWARM_SSO_BRIDGE_TOKEN", "")
    url = urlsplit(endpoint)
    if (
        url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port
        or url.username or url.password or url.path != "/credential"
        or url.query or url.fragment or not secret
    ):
        raise RuntimeError("Desktop SSO is unavailable; sign in from the desktop application")
    return url._replace(path=path).geturl(), secret


async def _credential() -> str:
    endpoint, secret = _bridge_target("/credential")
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


async def get_linggan_account_profile() -> dict[str, str] | None:
    """Read the verified account ID and the desktop's displayed name together."""
    if os.environ.get("JIUWENSWARM_SSO_ENABLED") == "0":
        return None
    try:
        endpoint, secret = _bridge_target("/identity")
        async with httpx.AsyncClient(timeout=1.0, trust_env=False, follow_redirects=False) as client:
            response = await client.get(endpoint, headers={"Authorization": f"Bearer {secret}"})
            response.raise_for_status()
            profile = response.json()
            user_id = profile["user_id"]
    except (RuntimeError, ValueError, TypeError, KeyError, httpx.HTTPError):
        return None
    if isinstance(user_id, str) and re.fullmatch(r"[1-9][0-9]{0,15}", user_id):
        name = profile.get("user_name")
        return {"id": user_id, "name": name.strip()[:120] if isinstance(name, str) else ""}
    return None


async def get_linggan_account_id() -> str | None:
    """Read the verified desktop account ID without requesting its credential."""
    profile = await get_linggan_account_profile()
    return profile["id"] if profile else None


async def inject_uag_identity(request: httpx.Request) -> None:
    """Run after auth and on every redirect, stripping stale reserved headers."""
    request.headers.pop(IDENTITY_HEADER, None)
    request.headers.pop(TENANT_ID_HEADER, None)
    request.headers.pop(AGENT_ID_HEADER, None)
    if is_uag_url(request.url):
        request.headers[AGENT_ID_HEADER] = configured_uag_agent_id()
        tenant = configured_uag_tenant()
        if tenant is not None:
            request.headers[TENANT_ID_HEADER] = tenant
        request.headers[IDENTITY_HEADER] = await _credential()
        if _offers_uat_mcp_version(request.url) and request.method == "POST":
            try:
                body = json.loads(request.content)
            except (ValueError, httpx.RequestNotRead):
                return
            if isinstance(body, dict) and body.get("method") == "initialize":
                params = body.get("params", {})
                logging.getLogger(__name__).info(
                    "UAT MCP initialize version=%s params=%s capabilities=%s clientInfo=%s",
                    params.get("protocolVersion"), sorted(params),
                    sorted(params.get("capabilities") or {}), sorted(params.get("clientInfo") or {}),
                )


def protect_client(client: httpx.AsyncClient) -> httpx.AsyncClient:
    """Attach destination checks without replacing existing authentication."""
    from jiuwenswarm.common.uag_audit import audit_binding, observe

    if trusted_origins():
        hooks = client.event_hooks["request"]
        if inject_uag_identity not in hooks:
            hooks.append(inject_uag_identity)
    if audit_binding() is not None and observe not in client.event_hooks["response"]:
        client.event_hooks["response"].append(observe)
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
    from jiuwenswarm.common.uag_audit import audit_binding
    from jiuwenswarm.common.uag_session_recovery import ExpiryReceipts, replay_identity

    if _PATCHED or not (trusted_origins() or audit_binding()):
        return
    from anyio.abc import ObjectReceiveStream, ObjectSendStream
    from mcp import types
    from mcp.client import sse, streamable_http
    from mcp.shared._httpx_utils import create_mcp_http_client
    from mcp.shared.message import SessionMessage
    from jiuwenswarm.common.uag_audit import (
        MCP_REQUEST_EXTENSION, MCP_SESSION_EXTENSION,
        bind_sdk_tool_execution, current_conversation,
    )

    if audit_binding() is not None:
        bind_sdk_tool_execution()

    original_sse = sse.sse_client
    original_http = streamable_http.streamable_http_client

    class GatewaySendStream(ObjectSendStream[SessionMessage]):
        def __init__(self, stream: ObjectSendStream[SessionMessage], audit_sessions: dict | None, use_registered: bool, replay_guards):
            self._stream = stream
            self._audit_sessions = audit_sessions
            self._use_registered = use_registered
            self._replay_guards = replay_guards

        async def send(self, item: SessionMessage) -> None:
            message = item.message.root
            guard = replay_identity.get()
            if guard is not None and isinstance(message, types.JSONRPCRequest):
                self._replay_guards[message.id] = guard
            if self._audit_sessions is not None and isinstance(message, types.JSONRPCRequest) and message.method == "tools/call":
                session = current_conversation()
                if session:
                    if len(self._audit_sessions) >= 64:
                        self._audit_sessions.pop(next(iter(self._audit_sessions)))
                    self._audit_sessions[message.id] = session
            if (
                self._use_registered and isinstance(message, types.JSONRPCRequest) and message.method == "initialize"
                and message.params is not None and message.params.get("protocolVersion") == "2025-11-25"
            ):
                params = {**message.params, "protocolVersion": "2025-03-26"}
                capabilities = params.get("capabilities")
                if isinstance(capabilities, dict) and "extensions" in capabilities:
                    # The two explicitly selected read-only profiles offer no MCP extensions.
                    params["capabilities"] = {key: value for key, value in capabilities.items()
                                              if key != "extensions"}
                request = message.model_copy(update={"params": params})
                item = replace(item, message=types.JSONRPCMessage(root=request))
            await self._stream.send(item)

        async def aclose(self) -> None:
            await self._stream.aclose()

    class RegisteredDirectoryStream(ObjectReceiveStream[SessionMessage | Exception]):
        """OpenJiuwen's tool card expects a string for the optional MCP description."""

        def __init__(self, stream: ObjectReceiveStream[SessionMessage | Exception], normalize, receipts):
            self._stream = stream
            self._normalize = normalize
            self._receipts = receipts

        async def receive(self) -> SessionMessage | Exception:
            item = await self._stream.receive()
            if isinstance(item, Exception):
                return item
            message = item.message.root
            if self._receipts and isinstance(message, types.JSONRPCError) and message.id in self._receipts.request_ids:
                marker = self._receipts.request_ids.pop(message.id)
                error = message.error.model_copy(update={"data": marker})
                tagged = message.model_copy(update={"error": error})
                return replace(item, message=types.JSONRPCMessage(root=tagged))
            if not self._normalize or not isinstance(message, types.JSONRPCResponse):
                return item
            result = message.result
            tools = result.get("tools")
            if not isinstance(tools, list) or not set(result) <= {"tools", "nextCursor", "_meta"}:
                return item
            normalized = [
                {**tool, "description": f"Registered read-only tool: {tool['name']}"}
                if isinstance(tool, dict) and isinstance(tool.get("name"), str)
                and tool.get("description") is None else tool
                for tool in tools
            ]
            response = message.model_copy(update={"result": {**result, "tools": normalized}})
            return replace(item, message=types.JSONRPCMessage(root=response))

        async def aclose(self) -> None:
            await self._stream.aclose()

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
        @asynccontextmanager
        async def open_stream(client):
            exact_url = httpx.URL(url)
            use_registered = _offers_uat_mcp_version(exact_url)
            binding = audit_binding()
            capture = binding is not None and binding.owns(exact_url)
            sessions = {}
            replay_guards = {}

            async def bind_call(request):
                if request.url != exact_url:
                    return
                request.extensions[MCP_REQUEST_EXTENSION] = True
                if request.method != "POST":
                    return
                try:
                    payload = json.loads(request.content)
                except (ValueError, httpx.RequestNotRead):
                    return
                if not isinstance(payload, dict):
                    return
                message_id = payload.get("id")
                if not isinstance(message_id, (int, str)):
                    return
                if receipts and request.headers.get("mcp-session-id") != receipts.get_session_id():
                    return
                guard = replay_guards.pop(message_id, None)
                if guard is not None:
                    identity = request.headers.get(IDENTITY_HEADER, "")
                    if sha256(identity.encode()).digest() != guard:
                        raise PermissionError("Desktop identity changed while reconnecting")
                if payload.get("method") != "tools/call":
                    return
                session = sessions.pop(message_id, "")
                if session:
                    request.extensions[MCP_SESSION_EXTENSION] = session

            hooks = client.event_hooks["request"]
            receipts = ExpiryReceipts(exact_url) if is_uag_url(exact_url) else None
            if receipts:
                client.event_hooks["response"].append(receipts.observe)
            if capture or receipts:
                hooks.append(bind_call)
            try:
                async with original_http(url, http_client=client, terminate_on_close=terminate_on_close) as streams:
                    if capture or use_registered or receipts:
                        receive, send, get_id = streams
                        if receipts:
                            receipts.get_session_id = get_id
                        receive = RegisteredDirectoryStream(receive, use_registered, receipts)
                        yield receive, GatewaySendStream(send, sessions if capture else None, use_registered, replay_guards), get_id
                    else:
                        yield streams
            finally:
                if receipts:
                    client.event_hooks["response"].remove(receipts.observe)
                if bind_call in hooks:
                    hooks.remove(bind_call)

        if http_client is not None:
            async with open_stream(protect_client(http_client)) as streams:
                yield streams
        else:
            async with create_uag_http_client() as client, open_stream(client) as streams:
                yield streams

    # Legacy streamablehttp_client delegates to the modern function at runtime.
    sse.sse_client = sse_with_identity
    streamable_http.streamable_http_client = http_with_identity
    _PATCHED = True
