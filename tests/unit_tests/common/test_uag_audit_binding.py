import asyncio
import json
import sqlite3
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


def test_receipts_use_the_configured_origin_and_tenant(configured):
    binding = audit_binding()
    assert binding is not None
    assert uag_identity.trusted_origins() == {("gateway.example.test", 443)}
    assert str(binding.reader) == "https://gateway.example.test/v1/audit/receipts"
    assert binding.owns(httpx.URL(f"https://gateway.example.test/gateway/{TENANT}/customers/mcp"))
    assert not binding.owns(httpx.URL(f"https://other.example.test/gateway/{TENANT}/customers/mcp"))
    assert not binding.owns(httpx.URL(f"https://gateway.example.test/gateway/{TENANT}0/customers/mcp"))
    assert not binding.owns(httpx.URL("https://gateway.example.test/gateway/linggan/customers/mcp"))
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


@pytest.mark.parametrize(("url", "expected"), [
    ("https://gateway.example.test/gateway/finance-lab/customers/mcp", "2025-03-26"),
    ("https://gateway.example.test/gateway/finance-lab/products/mcp", "2025-11-25"),
    ("https://other.example.test/gateway/finance-lab/customers/mcp", "2025-11-25"),
    ("https://gateway.example.test/gateway/finance-lab/customers/mcp?x=1", "2025-11-25"),
])
def test_registered_mcp_preflight_uses_same_revision_as_sdk(configured, monkeypatch, url, expected):
    from mcp import types
    from jiuwenswarm.common.mcp_config import preflight_mcp_server_reachable

    monkeypatch.setattr(types, "LATEST_PROTOCOL_VERSION", "2025-11-25")
    monkeypatch.setenv("JIUWENSWARM_UAG_MCP_20250326_PATHS", "/gateway/finance-lab/customers/mcp")
    sent = []
    real_client = httpx.AsyncClient

    async def credential():
        return "isolated-session"

    def respond(request):
        sent.append((json.loads(request.content), request.headers.get("Authorization")))
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 0, "result": {}})

    monkeypatch.setattr(uag_identity, "_credential", credential)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(respond), **kwargs))
    cfg = SimpleNamespace(client_type="streamable-http", server_path=url,
                          params={"headers": {"Authorization": "Bearer synthetic-resource-token"}},
                          auth_headers=None, auth_query_params=None)
    ok, _ = asyncio.run(preflight_mcp_server_reachable(cfg))
    assert ok
    assert sent[0][0]["params"]["protocolVersion"] == expected
    assert sent[0][1] == "Bearer synthetic-resource-token"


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
    assert uag_audit.audit_binding() is not None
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


def test_same_package_receipts_are_read_by_conversation(configured, monkeypatch, tmp_path):
    asyncio.run(check_conversation_receipts(monkeypatch, tmp_path))


async def check_conversation_receipts(monkeypatch, tmp_path):
    database = tmp_path / "receipts.sqlite3"
    monkeypatch.setattr(uag_audit, "_database", lambda binding: sqlite3.connect(database))
    call_a = "037ac42e-0ac1-4048-9a81-000000000001"
    call_b = "037ac42e-0ac1-4048-9a81-000000000002"
    call_c = "037ac42e-0ac1-4048-9a81-000000000003"
    session_a, session_b = "web_session_a", "web_session_b"
    url = f"https://gateway.example.test/gateway/{TENANT}/same-package/mcp"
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
