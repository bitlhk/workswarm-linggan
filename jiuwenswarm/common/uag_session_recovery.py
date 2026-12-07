"""Request-correlated renewal for the desktop UAG Streamable HTTP connector."""
from __future__ import annotations

import asyncio
import json
from contextvars import ContextVar
from hashlib import sha256
from typing import Any, Awaitable, Callable, TypeVar

import httpx
from anyio import BrokenResourceError, ClosedResourceError, EndOfStream, fail_after
from mcp.shared.exceptions import McpError

from jiuwenswarm.common.uag_identity import is_uag_url

T = TypeVar("T")


# Private to this process. A remote JSON-RPC error cannot manufacture this object.
class ExpiredRequest:
    def __init__(self, identity: str, method: str, tool_name: str | None):
        self.identity_digest = sha256(identity.encode()).digest()
        self.method = method
        self.tool_name = tool_name


replay_identity = ContextVar("uag_replay_identity", default=None)


def governed(client: Any) -> bool:
    from openjiuwen.core.foundation.tool.mcp.client.streamable_http_client import StreamableHttpClient

    if not isinstance(client, StreamableHttpClient):
        return False
    path = getattr(client, "_server_path", None)
    if not isinstance(path, (str, httpx.URL)):
        return False
    try:
        return is_uag_url(httpx.URL(path))
    except httpx.InvalidURL:
        return False


class ExpiryReceipts:
    """Associate UAG's refusal with the SDK error for exactly one HTTP POST."""

    def __init__(self, url: httpx.URL):
        self.url = url
        self.request_ids = {}
        self.get_session_id = lambda: None

    async def observe(self, response: httpx.Response) -> None:
        request = response.request
        if (response.status_code != 404 or request.method != "POST" or request.url != self.url
                or not response.headers.get("x-uag-call-id")
                or not request.headers.get("mcp-session-id")
                or request.headers["mcp-session-id"] != self.get_session_id()
                or response.headers.get("content-type", "").split(";")[0].strip() != "application/json"):
            return
        try:
            body = json.loads(await response.aread())
            outgoing = json.loads(request.content)
        except (ValueError, httpx.RequestNotRead):
            return
        if not isinstance(body, dict) or not isinstance(outgoing, dict):
            return
        call = response.headers.get("x-uag-call-id")
        if (call and body.get("source") == "unified-access-gateway"
                and body.get("forwarded") is False
                and body.get("code") == "MCP_SESSION_EXPIRED" and body.get("callId") == call
                and type(outgoing.get("id")) in (str, int)):
            identity = request.headers.get("X-UAG-USER-IDENTITY")
            if identity:
                params = outgoing.get("params")
                self.request_ids[outgoing["id"]] = ExpiredRequest(
                    identity, outgoing.get("method"), params.get("name") if isinstance(params, dict) else None,
                )


class _Generation:
    """Drain calls already accepted on this session before the SDK tears it down."""

    def __init__(self, session: Any):
        self.session = session
        self.active = 0
        self.drained = asyncio.Event()
        self.drained.set()
        self.renewal: asyncio.Task | None = None
        self.needs_refresh = False
        self._waiters: dict[object, float] = {}

    async def renew(self, client: Any) -> bool:
        # Each active call and each waiter has its own fail_after scope.
        # A waiter timing out must not cancel the drain or reset its counter.
        await self.drained.wait()
        loop = asyncio.get_running_loop()
        while self._waiters and not client._stopping:
            if client._session is not self.session and client._session is not None:
                return True
            deadline = max(self._waiters.values())
            remaining = deadline - loop.time()
            if remaining <= 0:
                return False
            # The SDK owner bounds teardown and handshake with this budget.
            # A later joiner can outlive a handshake already in progress.
            try:
                if await client.reconnect(timeout=remaining):
                    return True
            except TimeoutError:
                if loop.time() < deadline:
                    raise
            # A fast failure is not a budget expiry. Never retry it here.
            if loop.time() < deadline:
                return False
        return False

    async def refresh(self, client: Any, deadline: float) -> None:
        self.needs_refresh = True
        waiter = object()
        self._waiters[waiter] = deadline
        try:
            if self.renewal is None or self.renewal.done():
                self.renewal = asyncio.create_task(self.renew(client))
                # A cancelled caller may leave no waiter to retrieve the exception.
                self.renewal.add_done_callback(lambda task: None if task.cancelled() else task.exception())
            if not await asyncio.shield(self.renewal):
                if asyncio.get_running_loop().time() >= deadline:
                    raise TimeoutError
                raise RuntimeError("MCP connector could not reconnect")
        finally:
            del self._waiters[waiter]


def renewal_pending(client: Any) -> bool:
    state = getattr(client, "_jws_uag_generation", None)
    return isinstance(state, _Generation) and state.renewal is not None and not state.renewal.done()


async def run_on_session(client: Any, operation: Callable[[Any], Awaitable[T]], *,
                         method: str, timeout: float, tool_name: str | None = None) -> T:
    """Retry one explicitly unforwarded request, never a whole sequence of calls."""
    deadline = asyncio.get_running_loop().time() + timeout
    guard = None
    with fail_after(timeout):
        for attempt in range(2):
            if renewal_pending(client):
                await client._jws_uag_generation.refresh(client, deadline)
            previous = getattr(client, "_jws_uag_generation", None)
            if isinstance(previous, _Generation) and previous.needs_refresh and previous.session is client._session:
                await previous.refresh(client, deadline)
            session = client._session
            if session is None and client._lazy_reconnect and not client._stopping:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining > 0 and await client.reconnect(timeout=remaining):
                    session = client._session
            if session is None or client._stopping:
                raise RuntimeError("MCP connector is disconnected")
            state = getattr(client, "_jws_uag_generation", None)
            if state is None or state.session is not session:
                state = client._jws_uag_generation = _Generation(session)
            state.active += 1
            state.drained.clear()
            token = replay_identity.set(guard)
            try:
                return await operation(session)
            except McpError as error:
                receipt = error.error.data
                if (attempt or not isinstance(receipt, ExpiredRequest)
                        or not getattr(client, "_jws_expiry_recovery", True)):
                    raise
            except (httpx.TransportError, ConnectionError, EOFError, BrokenResourceError, ClosedResourceError, EndOfStream):
                # Never resend a request with unknown outcome. Repair on the next call.
                state.needs_refresh = True
                raise
            finally:
                replay_identity.reset(token)
                state.active -= 1
                if not state.active:
                    state.drained.set()
            await state.refresh(client, deadline)
            if receipt.method != method or receipt.tool_name != tool_name:
                # The SDK can fetch output schemas after a successful tools/call.
                raise RuntimeError("MCP metadata request expired; the tool call was not repeated")
            if client._session is session or client._session is None:
                raise RuntimeError("MCP connector did not establish a new session")
            guard = receipt.identity_digest
    raise RuntimeError("MCP recovery exhausted")
