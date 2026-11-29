import asyncio
import json
import sqlite3
import time
from types import SimpleNamespace
from urllib.parse import urlparse

import httpx
import pytest

from jiuwenswarm.common import uag_audit, uag_identity
from jiuwenswarm.common.uag_audit import audit_binding
from jiuwenswarm.common.uag_identity import _offers_uat_mcp_version


TENANT = "finance-lab"


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.delenv("JIUWENSWARM_WORKSWARM_UAT_AUDIT", raising=False)
    monkeypatch.delenv("JIUWENSWARM_SSO_ENABLED", raising=False)
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://gateway.example.test")
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_ORIGIN", "https://gateway.example.test")
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_TENANT", TENANT)
    monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ID", "workswarm_linggan")



def test_receipts_use_the_configured_origin_and_tenant(configured):
    binding = audit_binding()
    assert binding is not None
    assert uag_identity.trusted_origins() == {("gateway.example.test", 443)}
    assert str(binding.reader) == "https://gateway.example.test/v1/audit/receipts"
    assert binding.owns(httpx.URL(f"https://gateway.example.test/gateway/{TENANT}/customers/mcp"))
    assert not binding.owns(httpx.URL(f"https://other.example.test/gateway/{TENANT}/customers/mcp"))
    assert binding.owns(httpx.URL(f"https://gateway.example.test/gateway/{TENANT}0/customers/mcp"))
    assert binding.owns(httpx.URL("https://gateway.example.test/gateway/linggan/customers/mcp"))
    assert not binding.owns(httpx.URL(f"https://gateway.example.test:8443/gateway/{TENANT}/customers/mcp"))


@pytest.mark.parametrize("origin", [
    "", "http://gateway.example.test", "https://*.example.test",
    "https://user@gateway.example.test",
    "https://gateway.example.test/other", "https://gateway.example.test/?x=1",
])
def test_bad_reader_origin_does_not_enable_audit(configured, monkeypatch, origin):
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_ORIGIN", origin)
    assert audit_binding() is None
    assert uag_identity.trusted_origins() == {("gateway.example.test", 443)}


@pytest.mark.parametrize("tenant", ["", "bad/code", "Finance", "de68909f-a11a-472d-9a88-d7ea5293d216"])
def test_missing_or_invalid_tenant_does_not_change_trusted_origins(configured, monkeypatch, tenant):
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_TENANT", tenant)
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://another.example.test")
    assert audit_binding() is None
    assert uag_identity.trusted_origins() == {("another.example.test", 443)}


def test_mcp_revision_override_requires_explicit_path_and_gateway(configured, monkeypatch):
    path = f"/gateway/{TENANT}/customers/mcp"
    url = httpx.URL(f"https://gateway.example.test{path}")
    monkeypatch.delenv("JIUWENSWARM_UAG_MCP_20250326_PATHS", raising=False)
    assert not _offers_uat_mcp_version(url)
    monkeypatch.setenv("JIUWENSWARM_UAG_MCP_20250326_PATHS", path)
    assert _offers_uat_mcp_version(url)
    assert not _offers_uat_mcp_version(httpx.URL(f"https://other.example.test{path}"))


def test_app_header_is_forwarded_without_using_audit_scope_as_a_request_filter(configured, monkeypatch):
    sent = []

    async def credential():
        return "isolated-session"

    def receive(request):
        sent.append(request)
        return httpx.Response(200)

    monkeypatch.setattr(uag_identity, "_credential", credential)

    async def exercise():
        async with uag_identity.protect_client(httpx.AsyncClient(transport=httpx.MockTransport(receive))) as client:
            headers = {"X-UAG-APP-ID": "test-app", uag_identity.IDENTITY_HEADER: "must-be-replaced"}
            await client.post("https://gateway.example.test/gateway/another-team/lookup", headers=headers, json={})
            await client.post("https://other.example.test/mcp", headers=headers, json={})

    asyncio.run(exercise())
    assert [request.headers["X-UAG-APP-ID"] for request in sent] == ["test-app", "test-app"]
    assert sent[0].headers[uag_identity.IDENTITY_HEADER] == "isolated-session"
    assert uag_identity.IDENTITY_HEADER not in sent[1].headers


def test_disabled_sso_does_not_send_receipts_to_the_audit_origin(configured, monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "0")
    assert uag_audit.audit_binding() is None
    assert not uag_identity.trusted_origins()
    with pytest.raises(ValueError, match="Audit unavailable"):
        asyncio.run(uag_audit.read_conversation("web_session_A"))


@pytest.mark.parametrize(("sso", "allowed_origin", "enabled"), [
    ("1", "https://gateway.example.test", True),
    ("0", "https://gateway.example.test", False),
    ("1", "https://gateway.example.test:8443", False),
    ("1", "https://other.example.test", False),
    ("1", "", False),
    ("1", "https://gateway.example.test/invalid", False),
])
def test_audit_endpoint_config_matches_read_availability(
    configured, monkeypatch, tmp_path, sso, allowed_origin, enabled,
):
    from jiuwenswarm.channels.web.app_web import _SpaStaticHandler

    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", sso)
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", allowed_origin)
    monkeypatch.setattr(uag_audit, "_database", lambda binding: sqlite3.connect(tmp_path / "receipts.sqlite3"))
    replies = []
    handler = SimpleNamespace(
        desktop_token="local-test",
        headers={"Sec-Fetch-Site": "same-origin"},
        _check_desktop_access=lambda: False,
        _write_json=lambda status, payload, *, no_store: replies.append((status, payload, no_store)),
    )
    _SpaStaticHandler._handle_uag_audit(handler, urlparse("/api/uag/audit/config"))
    _SpaStaticHandler._handle_uag_audit(handler, urlparse("/api/uag/audit/receipts?session=web_session_a"))
    assert replies == [
        (200, {"enabled": enabled}, True),
        (200, {"rows": []}, True) if enabled else (503, {"code": "AUDIT_NOT_CONFIGURED"}, True),
    ]


def test_audit_uses_the_same_default_workbench_as_business_calls(configured, monkeypatch):
    monkeypatch.delenv("JIUWENSWARM_UAG_AGENT_ID")
    from jiuwenswarm.common.uag_identity import configured_uag_agent_id
    assert uag_audit.audit_binding().agent_id == configured_uag_agent_id() == "WorkSwarm-Finance"


@pytest.mark.parametrize("path", ["/new-tool", "/mcp", "/arbitrary/api?limit=10"])
def test_receipt_collection_does_not_require_route_registration(configured, path):
    assert audit_binding().owns(httpx.URL("https://gateway.example.test" + path))


def test_separate_trusted_tool_origin(configured, monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://gateway.example.test,https://tools.example.test")
    binding = audit_binding()
    assert binding.owns(httpx.URL("https://tools.example.test/arbitrary"))
    assert not binding.owns(httpx.URL("https://tools.example.test.evil.test/arbitrary"))
    assert not binding.owns(httpx.URL("http://tools.example.test/arbitrary"))
    assert not binding.owns(httpx.URL("https://user@tools.example.test/arbitrary"))


def test_receipts_are_read_by_conversation_and_workbench(configured, monkeypatch, tmp_path):
    asyncio.run(check_conversation_receipts(monkeypatch, tmp_path))


def test_old_conversation_receipt_survives_new_calls(configured, monkeypatch, tmp_path):
    database = tmp_path / "receipts.sqlite3"
    monkeypatch.setattr(uag_audit, "_database", lambda binding: sqlite3.connect(database))
    old_call = "037ac42e-0ac1-4048-9a81-000000000010"
    new_call = "037ac42e-0ac1-4048-9a81-000000000011"

    async def record(session, call):
        request = httpx.Request("POST", "https://gateway.example.test/mcp/customers", extensions={
            uag_audit.MCP_REQUEST_EXTENSION: True,
            uag_audit.MCP_SESSION_EXTENSION: session,
        })
        await uag_audit.observe(httpx.Response(200, request=request, headers={"x-uag-call-id": call}))

    asyncio.run(record("web_old_session", old_call))
    with sqlite3.connect(database) as db:
        db.execute("UPDATE receipts SET seen=? WHERE call=?", (int(time.time()) - 86400, old_call))
    asyncio.run(record("web_new_session", new_call))

    def respond(request):
        assert request.url.path == "/v1/audit/receipts"
        assert json.loads(request.content)["callIds"] == [old_call]
        return httpx.Response(200, json={"rows": [{"callId": old_call}]})

    async_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: async_client(
        transport=httpx.MockTransport(respond), **options))

    async def credential():
        return "audit-session"

    monkeypatch.setattr(uag_identity, "_credential", credential)
    assert asyncio.run(uag_audit.read_conversation("web_old_session")) == [{"callId": old_call}]
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 2


async def check_conversation_receipts(monkeypatch, tmp_path):
    database = tmp_path / "receipts.sqlite3"
    monkeypatch.setattr(uag_audit, "_database", lambda binding: sqlite3.connect(database))
    call_a = "037ac42e-0ac1-4048-9a81-000000000001"
    call_b = "037ac42e-0ac1-4048-9a81-000000000002"
    call_c = "037ac42e-0ac1-4048-9a81-000000000003"
    session_a, session_b = "web_session_a", "web_session_b"
    url = "https://gateway.example.test/mcp/customers"
    binding = audit_binding()
    assert binding is not None and binding.owns(httpx.URL(url))
    assert binding.owns(httpx.URL("https://gateway.example.test/mcp/knowledge"))
    assert binding.owns(httpx.URL(f"https://gateway.example.test/gateway/{TENANT}/other-workbench"))
    for session, call in ((session_a, call_a), (session_a, call_c), (session_b, call_b)):
        request = httpx.Request("POST", url, json={"method": "tools/call"}, extensions={
            uag_audit.MCP_REQUEST_EXTENSION: True,
            uag_audit.MCP_SESSION_EXTENSION: session,
        })
        await uag_audit.observe(httpx.Response(200, request=request, headers={"x-uag-call-id": call}))

    async_client = httpx.AsyncClient

    def respond(request):
        payload = json.loads(request.content)
        assert request.url.path == "/v1/audit/receipts"
        assert payload["tenantId"] == TENANT
        assert request.headers["X-UAG-TENANT-ID"] == TENANT
        assert request.headers["X-UAG-USER-IDENTITY"] == "audit-session"
        assert request.headers["X-UAG-AGENT-ID"] == "workswarm_linggan"
        if set(payload["callIds"]) == {call_a, call_c}:
            # The reader may omit an otherwise requested receipt. A response must
            # never supply another conversation's receipt or duplicate a card.
            return httpx.Response(200, json={"rows": [
                {"callId": call_b, "appId": "same-package"},
                {"callId": call_a, "appId": "same-package"},
                {"callId": call_a, "appId": "duplicate"},
            ]})
        assert payload["callIds"] == [call_b]
        return httpx.Response(200, json={"rows": [{"callId": call_b, "appId": "same-package"}]})

    def client_factory(**options):
        return async_client(transport=httpx.MockTransport(respond), **options)

    async def credential():
        return "audit-session"

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    monkeypatch.setattr(uag_identity, "_credential", credential)
    assert await uag_audit.read_conversation(session_a) == [{"callId": call_a, "appId": "same-package"}]
    assert await uag_audit.read_conversation(session_b) == [{"callId": call_b, "appId": "same-package"}]
    assert await uag_audit.read_conversation("web_session_c") == []


def test_workbench_header_follows_the_special_edition_trusted_origin_rule(configured, monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://gateway.example.test,https://other.example.test")
    monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ID", "workswarm_linggan")
    observed = []

    async def credential():
        return "isolated-session"

    def receive(request):
        observed.append(request.headers.get(uag_identity.AGENT_ID_HEADER))
        return httpx.Response(200)

    monkeypatch.setattr(uag_identity, "_credential", credential)

    async def exercise():
        async with uag_identity.protect_client(httpx.AsyncClient(transport=httpx.MockTransport(receive))) as client:
            headers = {uag_identity.AGENT_ID_HEADER: "caller-claim"}
            reader = "https://gateway.example.test/v1/audit/receipts"
            await client.post(reader, headers=headers)
            await client.get(reader, headers=headers)
            await client.post(reader + "?agent=caller-claim", headers=headers)
            await client.post("https://other.example.test/v1/audit/receipts", headers=headers)
            await client.post("https://untrusted.example.test/v1/audit/receipts", headers=headers)

    asyncio.run(exercise())
    assert observed == ["workswarm_linggan"] * 4 + [None]


@pytest.mark.asyncio
async def test_streamable_mcp_alias_records_only_the_tool_call(configured, monkeypatch, tmp_path):
    from mcp import ClientSession
    from mcp.client import sse, streamable_http

    url = "https://gateway.example.test/mcp/customers"
    call_id = "037ac42e-0ac1-4048-9a81-000000000001"
    database = tmp_path / "mcp-alias.sqlite3"
    monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ID", "workswarm_linggan")
    monkeypatch.setattr(uag_audit, "_database", lambda binding: sqlite3.connect(database))
    monkeypatch.setattr(uag_audit, "bind_sdk_tool_execution", lambda: None)
    monkeypatch.setattr(uag_identity, "_PATCHED", False)
    monkeypatch.setattr(streamable_http, "streamable_http_client", streamable_http.streamable_http_client)
    monkeypatch.setattr(sse, "sse_client", sse.sse_client)

    async def credential():
        return "isolated-session"

    def receive(request):
        payload = json.loads(request.content)
        receipt_id = "037ac42e-0ac1-4048-9a81-000000000002"
        if payload["method"] == "initialize":
            result = {"protocolVersion": payload["params"]["protocolVersion"], "capabilities": {"tools": {}},
                      "serverInfo": {"name": "synthetic", "version": "1"}}
        elif payload["method"] == "notifications/initialized":
            return httpx.Response(202)
        elif payload["method"] == "tools/list":
            receipt_id = "037ac42e-0ac1-4048-9a81-000000000003"
            result = {"tools": [{"name": "lookup", "inputSchema": {"type": "object"}}]}
        else:
            assert payload["method"] == "tools/call"
            assert request.headers["X-UAG-AGENT-ID"] == "workswarm_linggan"
            receipt_id = call_id
            result = {"content": [{"type": "text", "text": "synthetic result"}]}
        return httpx.Response(200, headers={"x-uag-call-id": receipt_id},
                              json={"jsonrpc": "2.0", "id": payload["id"], "result": result})

    monkeypatch.setattr(uag_identity, "_credential", credential)
    uag_identity.apply_uag_mcp_patch()
    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as client:
        async with streamable_http.streamable_http_client(url, http_client=client, terminate_on_close=False) as streams:
            async with ClientSession(*streams[:2]) as session:
                with uag_audit.bind_conversation("web_mcp_customer"):
                    await session.initialize()
                    assert not database.exists()
                    await session.call_tool("lookup", {})
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT session, call FROM receipts").fetchall() == [("web_mcp_customer", call_id)]


def test_custom_http_get_and_post_capture_receipts_without_mcp_lifecycle(configured, monkeypatch, tmp_path):
    database = tmp_path / "custom-http.sqlite3"
    monkeypatch.setattr(uag_audit, "_database", lambda binding: sqlite3.connect(database))
    session = "web_custom_api"
    url = f"https://gateway.example.test/gateway/{TENANT}/same-package/lookup"

    async def exercise():
        with uag_audit.bind_conversation(session):
            for sequence, method in enumerate(("GET", "POST", "POST", "GET"), 1):
                call = f"037ac42e-0ac1-4048-9a81-{sequence:012}"
                if sequence in (3, 4):
                    # Neither tools/list nor Streamable HTTP event streams belong in the sidebar.
                    request = httpx.Request(method, url, json={"method": "tools/list"},
                        extensions={uag_audit.MCP_REQUEST_EXTENSION: True})
                elif method == "POST":
                    request = httpx.Request(method, url, json={"method": "lookup", "params": {"code": "sample"}})
                else:
                    request = httpx.Request(method, url)
                await uag_audit.observe(httpx.Response(200, request=request, headers={"x-uag-call-id": call}))

    asyncio.run(exercise())
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT session, call FROM receipts ORDER BY call").fetchall() == [
            (session, "037ac42e-0ac1-4048-9a81-000000000001"),
            (session, "037ac42e-0ac1-4048-9a81-000000000002"),
        ]

@pytest.mark.asyncio
async def test_cross_origin_receipt_requires_trust_and_active_tool_context(configured, monkeypatch, tmp_path):
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://gateway.example.test,https://tools.example.test")
    database = tmp_path / "cross-origin.sqlite3"
    monkeypatch.setattr(uag_audit, "_database", lambda binding: sqlite3.connect(database))
    cases = [
        ("https://tools.example.test/new-route", "web_trusted_tool", True),
        ("https://tools.example.test.evil.test/new-route", "web_trusted_tool", False),
        ("https://tools.example.test:8443/new-route", "web_trusted_tool", False),
        ("https://tools.example.test/new-route", "", False),
    ]
    for index, (url, conversation, _) in enumerate(cases, 1):
        with uag_audit.bind_conversation(conversation):
            await uag_audit.observe(httpx.Response(200, request=httpx.Request("GET", url),
                headers={"x-uag-call-id": f"037ac42e-0ac1-4048-9a81-{index:012}"}))
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT session,call FROM receipts").fetchall() == [
            ("web_trusted_tool", "037ac42e-0ac1-4048-9a81-000000000001")]
