import asyncio
import json
import sqlite3

import httpx
import pytest

from jiuwenswarm.common import uag_audit, uag_identity
from jiuwenswarm.common.uag_audit import audit_binding
from jiuwenswarm.common.uag_identity import _offers_uat_mcp_version


TENANT = "finance-lab"


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.delenv("JIUWENSWARM_WORKSWARM_UAT_AUDIT", raising=False)
    monkeypatch.delenv("JIUWENSWARM_UAG_ORIGINS", raising=False)
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_ORIGIN", "https://gateway.example.test")
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_TENANT", TENANT)


def test_receipts_use_the_configured_origin_and_tenant(configured):
    binding = audit_binding()
    assert binding is not None
    assert uag_identity.trusted_origins() == {("gateway.example.test", 443)}
    assert str(binding.reader) == "https://gateway.example.test/workswarm/audit/receipts"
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
    assert not uag_identity.trusted_origins()


@pytest.mark.parametrize("tenant", ["", "bad/code", "Finance", "de68909f-a11a-472d-9a88-d7ea5293d216"])
def test_missing_or_invalid_tenant_does_not_trust_audit_origin(configured, monkeypatch, tenant):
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


def test_managed_gateway_ignores_old_origins_and_blocks_misconfigured_app_calls(configured, monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_ORIGIN", "https://gateway.linggan.top")
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://127.0.0.1:8443")
    assert uag_identity.trusted_origins() == {("gateway.linggan.top", 443)}
    sent = []

    async def credential():
        return "isolated-session"

    def receive(request):
        sent.append(request)
        return httpx.Response(200)

    monkeypatch.setattr(uag_identity, "_credential", credential)

    async def exercise():
        async with uag_identity.protect_client(httpx.AsyncClient(transport=httpx.MockTransport(receive))) as client:
            headers = {"X-UAG-APP-ID": "test-app"}
            with pytest.raises(httpx.RequestError, match="must use the configured gateway"):
                await client.post("https://127.0.0.1:8443/mcp", headers=headers, json={})
            with pytest.raises(httpx.RequestError, match="must use the configured gateway and organization"):
                await client.post("https://gateway.linggan.top/gateway/another-team/lookup", headers=headers, json={})
            await client.post(f"https://gateway.linggan.top/gateway/{TENANT}/lookup", headers=headers, json={})
            await client.get("https://127.0.0.1:8443/independent-tool")

    asyncio.run(exercise())
    assert len(sent) == 2
    assert sent[0].headers[uag_identity.IDENTITY_HEADER] == "isolated-session"
    assert uag_identity.IDENTITY_HEADER not in sent[1].headers


def test_same_package_receipts_are_read_by_conversation(configured, monkeypatch, tmp_path):
    asyncio.run(check_conversation_receipts(monkeypatch, tmp_path))


async def check_conversation_receipts(monkeypatch, tmp_path):
    database = tmp_path / "receipts.sqlite3"
    monkeypatch.setattr(uag_audit, "_database", lambda binding: sqlite3.connect(database))
    call_a = "037ac42e-0ac1-4048-9a81-000000000001"
    call_b = "037ac42e-0ac1-4048-9a81-000000000002"
    session_a, session_b = "web_session_a", "web_session_b"
    url = f"https://gateway.example.test/gateway/{TENANT}/same-package/mcp"
    for session, call in ((session_a, call_a), (session_b, call_b)):
        request = httpx.Request("POST", url, json={"method": "tools/call"}, extensions={
            uag_audit.MCP_REQUEST_EXTENSION: True,
            uag_audit.MCP_SESSION_EXTENSION: session,
        })
        await uag_audit.observe(httpx.Response(200, request=request, headers={"x-uag-call-id": call}))

    async_client = httpx.AsyncClient

    def respond(request):
        payload = json.loads(request.content)
        assert request.url.path == "/workswarm/audit/receipts"
        assert payload["tenantId"] == TENANT
        return httpx.Response(200, json={"rows": [
            {"callId": call, "appId": "same-package"} for call in payload["callIds"]
        ]})

    def client_factory(**options):
        return async_client(transport=httpx.MockTransport(respond), **options)

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    monkeypatch.setattr(uag_identity, "protect_client", lambda client: client)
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
