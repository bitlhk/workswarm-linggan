"""Exercise MCP shutdown bounds and cancellation with the shipping SDK."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from mcp.client import streamable_http
from openjiuwen.core.foundation.tool.mcp.client.sse_client import SseClient
from openjiuwen.core.foundation.tool.mcp.client.streamable_http_client import StreamableHttpClient
from openjiuwen.core.runner.resources_manager.tool_manager import ToolMgr

from jiuwenswarm.server.runtime.mcp import call_timeout_patch


@pytest.fixture
def shutdown_patch(monkeypatch):
    monkeypatch.setattr(call_timeout_patch, "_PATCHED", False)
    monkeypatch.setattr(call_timeout_patch, "_wrapped_methods", set())
    for cls in (StreamableHttpClient, SseClient):
        for name in ("connect", "disconnect", "call_tool", "list_tools", "list_resources", "read_resource"):
            if hasattr(cls, name):
                monkeypatch.setattr(cls, name, getattr(cls, name))
    monkeypatch.setattr(ToolMgr, "release", ToolMgr.release)
    monkeypatch.setattr(ToolMgr, "_create_client", staticmethod(ToolMgr._create_client))
    transport_cls = streamable_http.StreamableHTTPTransport
    monkeypatch.setattr(transport_cls, "terminate_session", transport_cls.terminate_session)
    monkeypatch.setattr(call_timeout_patch, "DEFAULT_DISCONNECT_TIMEOUT", .2, raising=False)
    monkeypatch.setattr(call_timeout_patch, "DEFAULT_TERMINATE_SESSION_TIMEOUT", .04, raising=False)
    call_timeout_patch.apply_mcp_call_timeout_patch()


@pytest_asyncio.fixture
async def client_with_slow_shutdown(monkeypatch, shutdown_patch):
    state = SimpleNamespace(
        delete_started=asyncio.Event(),
        initialize_started=asyncio.Event(),
        release=asyncio.Event(),
        slow_initialize=False,
        slow_delete=True,
    )

    async def serve(request):
        if request.method == "GET":
            return httpx.Response(405)
        if request.method == "DELETE":
            state.delete_started.set()
            if state.slow_delete:
                await state.release.wait()
            return httpx.Response(204)
        message = json.loads(request.content)
        if message["method"].startswith("notifications/"):
            return httpx.Response(202)
        if state.slow_initialize:
            state.initialize_started.set()
            await state.release.wait()
        return httpx.Response(200, headers={"mcp-session-id": "shutdown-test"}, json={
            "jsonrpc": "2.0", "id": message["id"], "result": {
                "protocolVersion": message["params"]["protocolVersion"],
                "capabilities": {}, "serverInfo": {"name": "shutdown-test", "version": "1"},
            },
        })

    transport = httpx.MockTransport(serve)
    original = httpx.AsyncClient._transport_for_url
    monkeypatch.setattr(httpx.AsyncClient, "_transport_for_url",
                        lambda self, url: transport if url.host == "shutdown.example.test" else original(self, url))
    client = StreamableHttpClient("https://shutdown.example.test/mcp", name="shutdown-test")
    assert await client.connect(timeout=1)
    try:
        yield client, state
    finally:
        state.release.set()
        await client.disconnect(timeout=1)


@pytest.mark.asyncio
async def test_slow_session_delete_does_not_hold_open_client_owner(client_with_slow_shutdown):
    client, state = client_with_slow_shutdown
    owner = client._owner_task
    await asyncio.wait_for(client.disconnect(), timeout=.6)
    assert state.delete_started.is_set()
    assert not state.release.is_set()
    assert owner.done()
    assert client._session is None


@pytest.mark.asyncio
async def test_cancelling_disconnect_stops_owner_during_pending_handshake(client_with_slow_shutdown):
    client, state = client_with_slow_shutdown
    state.slow_delete = False
    state.slow_initialize = True
    reconnect = asyncio.create_task(client.reconnect(timeout=2))
    disconnect = None
    owner = client._owner_task
    try:
        await asyncio.wait_for(state.initialize_started.wait(), timeout=1)
        disconnect = asyncio.create_task(client.disconnect())
        await asyncio.sleep(0)
        disconnect.cancel()
        with pytest.raises(asyncio.CancelledError):
            await disconnect
        await asyncio.wait_for(asyncio.gather(owner, return_exceptions=True), timeout=.5)
        assert owner.done()
        assert not client._lazy_reconnect
        assert client._stopping
    finally:
        state.release.set()
        await asyncio.gather(reconnect, *([disconnect] if disconnect is not None else []), return_exceptions=True)


@pytest.mark.asyncio
async def test_manager_closes_clients_concurrently_even_if_one_fails(shutdown_patch):
    entered = set()
    finished = set()
    all_started = asyncio.Event()
    release = asyncio.Event()

    class Client:
        def __init__(self, index):
            self.index = index

        async def disconnect(self):
            entered.add(self.index)
            if len(entered) == 3:
                all_started.set()
            await release.wait()
            finished.add(self.index)
            if self.index == 0:
                raise ConnectionError("already closed")

    manager = ToolMgr()
    manager._mcp_server_resources = {
        str(index): SimpleNamespace(client=Client(index), config=SimpleNamespace(server_name=str(index)))
        for index in range(3)
    }
    closing = asyncio.create_task(manager.release())
    try:
        await asyncio.wait_for(all_started.wait(), timeout=.5)
    finally:
        release.set()
        await closing
    assert finished == {0, 1, 2}


@pytest.mark.asyncio
@pytest.mark.parametrize("client_class", [StreamableHttpClient, SseClient])
async def test_disconnect_preserves_explicit_timeout(monkeypatch, client_class):
    received = []

    async def disconnect(self, *, timeout):
        received.append(timeout)
        return True

    monkeypatch.setattr(client_class, "disconnect", disconnect)
    monkeypatch.setattr(call_timeout_patch, "_PATCHED", False)
    monkeypatch.setattr(call_timeout_patch, "_wrapped_methods", set())
    for cls in (StreamableHttpClient, SseClient):
        for name in ("connect", "disconnect", "call_tool", "list_tools", "list_resources", "read_resource"):
            if hasattr(cls, name):
                monkeypatch.setattr(cls, name, getattr(cls, name))
    monkeypatch.setattr(ToolMgr, "release", ToolMgr.release)
    monkeypatch.setattr(ToolMgr, "_create_client", staticmethod(ToolMgr._create_client))
    transport_cls = streamable_http.StreamableHTTPTransport
    monkeypatch.setattr(transport_cls, "terminate_session", transport_cls.terminate_session)
    call_timeout_patch.apply_mcp_call_timeout_patch()
    client = client_class.__new__(client_class)
    assert await client.disconnect(timeout=7)
    assert received == [7]
