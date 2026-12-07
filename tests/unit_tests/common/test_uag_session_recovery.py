"""Use the shipping MCP SDK and native client against an in-process UAG endpoint."""
import asyncio
import json
from collections import Counter
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from mcp.client import sse, streamable_http
from openjiuwen.core.foundation.tool.mcp.client.streamable_http_client import StreamableHttpClient
from openjiuwen.core.foundation.tool.mcp.client.sse_client import SseClient
from openjiuwen.core.runner.resources_manager.tool_manager import ToolMgr

from jiuwenswarm.common import uag_audit, uag_identity
from jiuwenswarm.common.uag_session_recovery import ExpiryReceipts
from jiuwenswarm.server.runtime.mcp import apps, call_timeout_patch

pytestmark = pytest.mark.asyncio

URL = "https://gateway.example.test/mcp/new-service"
TOOL = "sample_action"


@pytest_asyncio.fixture
async def desk(monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://gateway.example.test")
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "1")
    monkeypatch.setattr(uag_audit, "audit_binding", lambda: None)
    monkeypatch.setattr(uag_identity, "_PATCHED", False)
    monkeypatch.setattr(streamable_http, "streamable_http_client", streamable_http.streamable_http_client)
    monkeypatch.setattr(sse, "sse_client", sse.sse_client)
    state = {"id": 0, "expire": set(), "deny": False, "identity": "test-account"}
    counts = Counter()

    async def credential():
        return state["identity"]

    async def serve(request):
        assert request.url == httpx.URL(URL)
        if request.method == "GET":
            return httpx.Response(405)
        if request.method == "DELETE":
            return httpx.Response(204)
        data = json.loads(request.content)
        method = data["method"]
        session = request.headers.get("mcp-session-id")
        counts[(session, method)] += 1
        if method == "initialize":
            state["id"] += 1
            session = str(state["id"])
            if session == "2" and state.get("switch_account"):
                state["identity"] = "different-test-account"
            result = {"protocolVersion": data["params"]["protocolVersion"], "capabilities": {"tools": {}},
                      "serverInfo": {"name": "fixture", "version": "1"}}
        elif method.startswith("notifications/"):
            return httpx.Response(202)
        elif data.get("params", {}).get("arguments", {}).get("slow"):
            state["accepted"].set()
            await state["release"].wait()
            result = {"content": [{"type": "text", "text": "accepted on first session"}]}
        elif session in state["expire"] or state.get("expire_once") == method:
            state.pop("expire_once", None)
            await asyncio.sleep(0.005)
            call_id = str(uuid4())
            return httpx.Response(404, headers={"x-uag-call-id": call_id}, json={
                "source": "unified-access-gateway", "code": "MCP_SESSION_EXPIRED", "forwarded": state.get("forwarded", False), "callId": call_id,
            })
        elif method == "tools/list":
            result = {"tools": [{"name": t, "description": t, "inputSchema": {"type": "object"}}
                                for t in (TOOL, "update_product")]}
            if state.get("revoke_app") and session == "2":
                result["tools"][0]["_meta"] = {"ui": {"visibility": ["model"]}}
        elif method == "resources/read":
            result = {"contents": [{"uri": "ui://test/card", "mimeType": "text/html", "text": "<p>ok</p>"}]}
        elif method == "resources/list":
            result = {"resources": [{"uri": "ui://test/card", "name": "card",
                                     "_meta": {"ui": {"prefersBorder": True}}}]}
        elif state["deny"]:
            return httpx.Response(state["deny"], json={"code": "RESOURCE_ACCESS_DENIED"})
        else:
            result = {"content": [{"type": "text", "text": "result-ok"}]}
        return httpx.Response(200, headers={"mcp-session-id": session},
                              json={"jsonrpc": "2.0", "id": data["id"], "result": result})

    transport = httpx.MockTransport(serve)
    original = httpx.AsyncClient._transport_for_url
    monkeypatch.setattr(httpx.AsyncClient, "_transport_for_url",
                        lambda self, url: transport if url.host == "gateway.example.test" else original(self, url))
    monkeypatch.setattr(uag_identity, "_credential", credential)
    uag_identity.apply_uag_mcp_patch()
    # Restore process-wide startup patches when this fixture ends.
    monkeypatch.setattr(call_timeout_patch, "_PATCHED", call_timeout_patch._PATCHED)
    monkeypatch.setattr(call_timeout_patch, "_wrapped_methods", set(call_timeout_patch._wrapped_methods))
    for cls in (StreamableHttpClient, SseClient):
        for name in ("list_tools", "call_tool", "connect", "disconnect", "read_resource", "list_resources"):
            if not hasattr(cls, name):
                continue
            monkeypatch.setattr(cls, name, getattr(cls, name))
    monkeypatch.setattr(ToolMgr, "release", ToolMgr.release)
    transport_cls = streamable_http.StreamableHTTPTransport
    monkeypatch.setattr(transport_cls, "terminate_session", transport_cls.terminate_session)
    monkeypatch.setattr(ToolMgr, "_create_client", staticmethod(ToolMgr._create_client))
    call_timeout_patch.apply_mcp_call_timeout_patch()
    client = StreamableHttpClient(URL, name="test")
    assert await client.connect(timeout=3)
    monkeypatch.setattr(apps, "_client_for", lambda name: _value(client))
    try:
        yield client, state, counts
    finally:
        await client.disconnect(timeout=3)


async def _value(value):
    return value


async def test_shared_http_client_correlates_overlapping_request_ids_to_own_session():
    first = ExpiryReceipts(httpx.URL(URL))
    first.get_session_id = lambda: "one"
    second = ExpiryReceipts(httpx.URL(URL))
    second.get_session_id = lambda: "two"
    request = httpx.Request("POST", URL, headers={"mcp-session-id": "two", "X-UAG-USER-IDENTITY": "test"},
                            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": TOOL}})
    response = httpx.Response(404, request=request, headers={"x-uag-call-id": "test-call"},
                              json={"source": "unified-access-gateway", "callId": "test-call",
                                    "code": "MCP_SESSION_EXPIRED", "forwarded": False})
    await first.observe(response)
    await second.observe(response)
    assert not first.request_ids and second.request_ids[1].tool_name == TOOL


async def test_expired_model_and_tool_card_share_one_reconnect(desk):
    client, state, counts = desk
    state["expire"].add("1")
    queries = [client.call_tool(TOOL, {}, timeout=5) for _ in range(10)]
    queries.extend(apps.call_app_tool("test", TOOL, {}) for _ in range(10))
    results = await asyncio.gather(*queries)
    assert len(results) == 20 and all("result-ok" in str(r) for r in results)
    assert state["id"] == 2
    assert counts["2", "tools/call"] == 20


async def test_only_unforwarded_action_can_be_replayed(desk):
    client, state, counts = desk
    state["expire"].add("1")
    await client.call_tool("update_product", {}, timeout=5)
    assert state["id"] == 2 and counts["2", "tools/call"] == 1


@pytest.mark.parametrize("forwarded", [True, None, 0])
async def test_uncertain_execution_never_replays(desk, forwarded):
    client, state, counts = desk
    state.update(expire={"1"}, forwarded=forwarded)
    with pytest.raises(Exception):
        await client.call_tool("update_product", {}, timeout=1)
    assert state["id"] == 1 and counts["1", "tools/call"] == 1


@pytest.mark.parametrize("method", ["tools/list", "resources/read", "resources/list"])
async def test_card_cache_miss_renews_html_and_metadata(desk, method):
    client, state, counts = desk
    state["expire_once"] = method
    assert (await apps.list_app_tools("test"))[0]["name"] == TOOL
    content = (await apps.read_app_resource("test", "ui://test/card"))["contents"][0]
    assert content["text"] == "<p>ok</p>"
    assert content["_meta"]["ui"]["prefersBorder"] is True
    assert state["id"] == 2 and counts["2", method] == 1
    assert counts["2", "resources/list"] == 1


async def test_slow_handshake_uses_remaining_deadline_on_sdk_owner(desk, monkeypatch):
    client, state, counts = desk
    state["expire"].add("1")
    budgets = []

    async def slow_connect(*, timeout):
        assert asyncio.current_task() is client._owner_task
        budgets.append(timeout)
        await asyncio.sleep(.4)
        return False

    monkeypatch.setattr(client, "_do_connect", slow_connect)
    start = asyncio.get_running_loop().time()
    with pytest.raises(TimeoutError):
        await client.call_tool(TOOL, {}, timeout=.05)
    assert asyncio.get_running_loop().time() - start < .25
    assert len(budgets) == 1 and 0 < budgets[0] < .05
    assert counts["2", "tools/call"] == 0


async def test_late_joiner_can_finish_after_first_handshake_budget_expires(desk, monkeypatch):
    client, state, counts = desk
    state["expire"].add("1")
    started = asyncio.Event()
    connect = client._do_connect

    async def delayed_once(*, timeout):
        if not started.is_set():
            started.set()
            await asyncio.sleep(timeout + .02)
            return False
        return await connect(timeout=timeout)

    monkeypatch.setattr(client, "_do_connect", delayed_once)
    short = asyncio.create_task(client.call_tool(TOOL, {}, timeout=.25))
    await asyncio.wait_for(started.wait(), 1)
    long = asyncio.create_task(client.call_tool(TOOL, {}, timeout=3))
    results = await asyncio.gather(short, long, return_exceptions=True)
    assert isinstance(results[0], TimeoutError)
    assert "result-ok" in str(results[1])
    assert counts["1", "tools/call"] == counts["2", "tools/call"] == 1


async def test_second_expiry_returns_error(desk):
    client, state, counts = desk
    state["expire"].update({"1", "2"})
    with pytest.raises(Exception):
        await client.call_tool(TOOL, {}, timeout=5)
    assert state["id"] == 2 and counts["2", "tools/call"] == 1


@pytest.mark.parametrize("status", [401, 403, 404, 429])
async def test_other_http_errors_are_not_replayed(desk, status):
    client, state, counts = desk
    state["deny"] = status
    with pytest.raises(Exception):
        await client.call_tool(TOOL, {}, timeout=1)
    assert state["id"] == 1 and counts["1", "tools/call"] == 1


async def test_account_switch_stops_replay(desk):
    client, state, counts = desk
    state["expire"].add("1")
    state["switch_account"] = True
    with pytest.raises(Exception):
        await client.call_tool(TOOL, {}, timeout=1)
    assert state["id"] == 2 and counts["2", "tools/call"] == 0


async def test_reconnect_preserves_accepted_call_and_survives_cancelled_waiter(desk):
    client, state, counts = desk
    await client.list_tools(timeout=2)
    state.update(accepted=asyncio.Event(), release=asyncio.Event())
    running = asyncio.create_task(client.call_tool(TOOL, {"slow": True}, timeout=4))
    await asyncio.wait_for(state["accepted"].wait(), 1)
    state["expire"].add("1")
    first = asyncio.create_task(client.call_tool(TOOL, {}, timeout=4))
    for _ in range(100):
        if client._jws_uag_generation.renewal:
            break
        await asyncio.sleep(.01)
    assert client._jws_uag_generation.renewal
    next_caller = asyncio.create_task(client.call_tool(TOOL, {}, timeout=4))
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    await asyncio.sleep(.6)
    assert state["id"] == 1
    state["release"].set()
    assert "accepted on first session" in str(await running)
    assert "result-ok" in str(await next_caller)
    assert state["id"] == 2 and counts["2", "tools/call"] == 1


@pytest.mark.parametrize("join_running_refresh", [False, True], ids=["after-timeout", "during-refresh"])
async def test_short_waiter_does_not_interrupt_accepted_write_or_long_waiter(desk, join_running_refresh):
    client, state, counts = desk
    await client.list_tools(timeout=2)
    state.update(accepted=asyncio.Event(), release=asyncio.Event())
    write = asyncio.create_task(client.call_tool("update_product", {"slow": True}, timeout=5))
    await asyncio.wait_for(state["accepted"].wait(), 1)
    state["expire"].add("1")
    short = asyncio.create_task(client.call_tool(TOOL, {}, timeout=.25))
    generation = client._jws_uag_generation
    long = None
    try:
        async with asyncio.timeout(1):
            while generation.renewal is None:
                await asyncio.sleep(.005)
        if join_running_refresh:
            long = asyncio.create_task(client.call_tool(TOOL, {}, timeout=3))
        with pytest.raises(TimeoutError):
            await short
        if long is None:
            long = asyncio.create_task(client.call_tool(TOOL, {}, timeout=3))
        await asyncio.wait({long}, timeout=.15)
        assert not long.done()
        assert state["id"] == 1
        assert client._jws_uag_generation is generation
        assert generation.active == 1
    finally:
        state["release"].set()
        pending = [write, short]
        if long is not None:
            pending.append(long)
        await asyncio.gather(*pending, return_exceptions=True)
    assert "accepted on first session" in str(write.result())
    assert "result-ok" in str(long.result())
    assert state["id"] == 2 and counts["2", "tools/call"] == 1


async def test_expired_post_call_schema_lookup_cannot_repeat_successful_query(desk):
    client, state, counts = desk
    state.update(accepted=asyncio.Event(), release=asyncio.Event())
    running = asyncio.create_task(client.call_tool(TOOL, {"slow": True}, timeout=4))
    await asyncio.wait_for(state["accepted"].wait(), 1)
    state["expire"].add("1")
    state["release"].set()
    with pytest.raises(RuntimeError, match="metadata request expired"):
        await running
    assert state["id"] == 2 and counts["1", "tools/call"] == 1 and counts["2", "tools/call"] == 0

async def test_recovery_can_be_disabled_per_connector(desk):
    client, state, counts = desk
    from jiuwenswarm.common.mcp_config import build_mcp_server_config

    config = build_mcp_server_config({"name": "test", "url": URL, "transport": "streamable_http",
                                      "recover_expired_session": False})
    configured = ToolMgr._create_client(config)
    assert configured._jws_expiry_recovery is False
    client._jws_expiry_recovery = configured._jws_expiry_recovery
    state["expire"].add("1")
    with pytest.raises(Exception):
        await client.call_tool(TOOL, {}, timeout=1)
    assert state["id"] == 1 and counts["1", "tools/call"] == 1


async def test_native_resource_methods_share_recovered_session(desk):
    client, state, counts = desk
    state["expire"].add("1")
    assert (await client.read_resource("ui://test/card", timeout=2))[0].text == "<p>ok</p>"
    assert (await client.list_resources(timeout=2))[0].name == "card"
    assert state["id"] == 2 and counts["2", "resources/list"] == 1

async def test_app_visibility_is_rechecked_before_resubmission(desk):
    client, state, counts = desk
    state.update(expire_once="tools/call", revoke_app=True)
    with pytest.raises(PermissionError):
        await apps.call_app_tool("test", TOOL, {})
    assert state["id"] == 2 and counts["2", "tools/call"] == 0


async def test_lost_response_is_never_replayed(desk):
    client, state, counts = desk
    state.update(accepted=asyncio.Event(), release=asyncio.Event())
    try:
        with pytest.raises(TimeoutError):
            await client.call_tool("update_product", {"slow": True}, timeout=.1)
        assert state["accepted"].is_set()
        assert state["id"] == 1 and counts["1", "tools/call"] == 1
    finally:
        state["release"].set()
