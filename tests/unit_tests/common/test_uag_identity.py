"""Destination and credential boundaries for desktop UAG identity."""

from contextlib import asynccontextmanager

import json

import httpx
import pytest

from jiuwenswarm.common import uag_identity as uag


@pytest.mark.parametrize("url,expected", [
    ("https://uag.example/mcp", True),
    ("https://UAG.EXAMPLE:443/mcp?x=1", True),
    ("https://uag.example:8443/mcp", False),
    ("http://uag.example/mcp", False),
    ("https://uag.example.evil.test/mcp", False),
    ("https://evil-uag.example/mcp", False),
    ("https://sub.uag.example/mcp", False),
    ("https://uag.example@evil.test/mcp", False),
    ("https://user@uag.example/mcp", False),
    ("https://uag.example./mcp", False),
    ("https://evil.test/mcp?next=https://uag.example", False),
])
def test_exact_origin(monkeypatch, url, expected):
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://uag.example")
    assert uag.is_uag_url(httpx.URL(url)) is expected


@pytest.mark.parametrize("value", ["http://uag.example", "https://*.example", "https://uag.example/path", "https://uag.example?q=1", "https://user@uag.example"])
def test_invalid_allowlist_fails_closed(monkeypatch, value):
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", value)
    with pytest.raises(ValueError):
        uag.trusted_origins()


@pytest.mark.asyncio
async def test_linggan_trace_identity_uses_only_the_loopback_identity_route(monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_URL", "http://127.0.0.1:19007/credential")
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_TOKEN", "synthetic-secret")
    monkeypatch.delenv("JIUWENSWARM_SSO_ENABLED", raising=False)
    responses = iter([
        httpx.Response(200, json={"user_id": "42"}),
        httpx.Response(200, json={"user_id": "cookie-or-name"}),
        httpx.Response(307, headers={"location": "https://other.example/"}),
    ])

    def receive(request):
        assert str(request.url) == "http://127.0.0.1:19007/identity"
        assert request.headers["authorization"] == "Bearer synthetic-secret"
        assert "cookie" not in request.headers
        return next(responses)

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: client(
        transport=httpx.MockTransport(receive), **options,
    ))
    assert await uag.get_linggan_account_id() == "42"
    assert await uag.get_linggan_account_id() is None
    assert await uag.get_linggan_account_id() is None
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_URL", "http://untrusted.example:19007/credential")
    assert await uag.get_linggan_account_id() is None


@pytest.mark.asyncio
async def test_custom_client_forwards_identity_and_tenant_on_trusted_redirects(monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://uag.example")
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_TENANT", "finance-lab")
    credentials = iter(["session-one", "session-two"])
    async def credential():
        return next(credentials)
    monkeypatch.setattr(uag, "_credential", credential)
    received = []
    def handler(request):
        received.append((str(request.url), dict(request.headers)))
        if request.url.path == "/start":
            return httpx.Response(307, headers={"location": "/next"})
        if request.url.path == "/next":
            return httpx.Response(307, headers={"location": "https://other.example/end"})
        return httpx.Response(200)
    async_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: async_client(
        transport=httpx.MockTransport(handler), **options,
    ))
    async with uag.create_uag_http_client(headers={
        "Authorization": "Bearer existing",
        uag.IDENTITY_HEADER: "stale",
        uag.TENANT_ID_HEADER: "stale-tenant",
    }) as client:
        await client.post("https://uag.example/start", json={"lookup": "test"}, follow_redirects=True)
    assert received[0][1]["x-uag-user-identity"] == "session-one"
    assert received[1][1]["x-uag-user-identity"] == "session-two"
    assert [headers["x-uag-tenant-id"] for _, headers in received[:2]] == ["finance-lab", "finance-lab"]
    assert received[0][1]["authorization"] == "Bearer existing"
    assert "x-uag-user-identity" not in received[2][1]
    assert "x-uag-tenant-id" not in received[2][1]


@pytest.mark.asyncio
async def test_non_uag_never_reads_credential_and_logout_blocks_send(monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://uag.example")
    async def unavailable():
        raise RuntimeError("Sign in required")
    monkeypatch.setattr(uag, "_credential", unavailable)
    sent = []
    def handler(request):
        sent.append(request)
        return httpx.Response(200)
    async with uag.protect_client(httpx.AsyncClient(transport=httpx.MockTransport(handler))) as client:
        await client.get("https://other.example", headers={uag.IDENTITY_HEADER: "stale"})
        with pytest.raises(RuntimeError, match="Sign in required"):
            await client.get("https://uag.example")
    assert len(sent) == 1
    assert uag.IDENTITY_HEADER not in sent[0].headers


@pytest.mark.asyncio
async def test_two_plugin_routes_share_one_workbench_id_and_preserve_user_and_source_auth(monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://uag.example")
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_TENANT", "finance-lab")
    monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ID", "workswarm_linggan")
    monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ROUTES", json.dumps([
        "https://uag.example/gateway/finance-lab/wealth",
        "https://uag.example/gateway/finance-lab/reports",
    ]))

    async def credential():
        return "session-example"

    monkeypatch.setattr(uag, "_credential", credential)
    base = {uag.AGENT_ID_HEADER: "caller-claim", uag.APP_ID_HEADER: "legacy", "Authorization": "Bearer source"}
    outgoing = []

    def receive(request):
        outgoing.append(request)
        return httpx.Response(200)

    async with uag.protect_client(httpx.AsyncClient(transport=httpx.MockTransport(receive))) as client:
        await client.get("https://uag.example/gateway/finance-lab/wealth?limit=4", headers=base)
        await client.get("https://uag.example/gateway/finance-lab/reports", headers=base)
        await client.get("https://uag.example/gateway/finance-lab/old", headers=base)
        await client.get("https://unrelated.example/gateway/finance-lab/wealth", headers=base)

    dedicated, reports, legacy, unrelated = outgoing
    assert dedicated.headers[uag.AGENT_ID_HEADER] == "workswarm_linggan"
    assert reports.headers[uag.AGENT_ID_HEADER] == "workswarm_linggan"
    assert dedicated.headers[uag.IDENTITY_HEADER] == "session-example"
    assert dedicated.headers[uag.TENANT_ID_HEADER] == "finance-lab"
    assert dedicated.headers["Authorization"] == "Bearer source"
    assert uag.APP_ID_HEADER not in dedicated.headers
    assert legacy.headers[uag.APP_ID_HEADER] == "legacy"
    assert uag.AGENT_ID_HEADER not in legacy.headers
    assert uag.AGENT_ID_HEADER not in unrelated.headers
    assert uag.IDENTITY_HEADER not in unrelated.headers


@pytest.mark.parametrize("code, routes", [
    ("workswarm_linggan", ["https://other.example/mcp"]),
    ("workswarm_linggan", ["https://uag.example/mcp?mode=2"]),
    ("WORKSWARM_LINGGAN", ["https://uag.example/mcp"]),
    ("", ["https://uag.example/mcp"]),
    ("workswarm_linggan", ["https://uag.example/mcp"] * 2),
    ("workswarm_linggan", []),
])
def test_invalid_workbench_configuration_fails_closed(monkeypatch, code, routes):
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://uag.example")
    monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ID", code)
    monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ROUTES", json.dumps(routes))
    with pytest.raises(ValueError, match="Invalid UAG workbench configuration"):
        uag.configured_workspace_agent(httpx.URL("https://uag.example/mcp"))


@pytest.mark.asyncio
async def test_actual_mcp_entrypoints_install_hooks(monkeypatch):
    from mcp.client import sse, streamable_http
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://uag.example")
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_TENANT", "finance-lab")
    monkeypatch.delenv("JIUWENSWARM_UAG_AUDIT_ORIGIN", raising=False)
    monkeypatch.setattr(uag, "_PATCHED", False)
    seen = []
    requests = []

    async def credential():
        return "mcp-session"

    def receive(request):
        requests.append(request)
        return httpx.Response(200)

    monkeypatch.setattr(uag, "_credential", credential)
    async_client = httpx.AsyncClient

    @asynccontextmanager
    async def fake_sse(url, headers, timeout, sse_read_timeout, httpx_client_factory, auth):
        async with httpx_client_factory(headers=headers, timeout=httpx.Timeout(1), auth=auth) as client:
            seen.append(client.event_hooks["request"])
            await client.get(url)
            yield ("reader", "writer")
    @asynccontextmanager
    async def fake_http(url, *, http_client, terminate_on_close):
        seen.append(http_client.event_hooks["request"])
        await http_client.post(url, json={"method": "tools/call"})
        yield ("reader", "writer", "session")
    monkeypatch.setattr(sse, "sse_client", fake_sse)
    monkeypatch.setattr(streamable_http, "streamable_http_client", fake_http)
    uag.apply_uag_mcp_patch()
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: async_client(
        transport=httpx.MockTransport(receive), **options,
    ))
    async with sse.sse_client("https://uag.example/sse"):
        pass
    async with streamable_http.streamable_http_client("https://uag.example/mcp"):
        pass
    with pytest.warns(DeprecationWarning):
        async with streamable_http.streamablehttp_client("https://uag.example/mcp"):
            pass
    assert len(seen) == 3
    assert all(hooks.count(uag.inject_uag_identity) == 1 for hooks in seen)
    assert [request.method for request in requests] == ["GET", "POST", "POST"]
    assert all(request.headers[uag.TENANT_ID_HEADER] == "finance-lab" for request in requests)
    assert all(request.headers[uag.IDENTITY_HEADER] == "mcp-session" for request in requests)


def test_reserved_identity_redaction():
    from jiuwenswarm.common.utils import mask_sensitive
    for text in ['X-UAG-USER-IDENTITY: super-sensitive-value', '{"X-UAG-USER-IDENTITY": "super-sensitive-value"}', 'app_session_id=super-sensitive-value']:
        assert "super-sensitive-value" not in mask_sensitive(text)
