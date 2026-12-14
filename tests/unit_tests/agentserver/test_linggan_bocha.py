# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Exercise both paid search tools with the real identity and audit hooks."""

import json
from copy import deepcopy
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from openjiuwen.harness.tools import WebPaidSearchTool, is_paid_search_enabled
from openjiuwen.harness.tools.web import _http

from jiuwenswarm.agents.harness.common.tools import search_tools, trusted_search_tool_adapter as mcp
from jiuwenswarm.common import _build_config, uag_audit, uag_identity, utils
from jiuwenswarm.common.agentos_runtime import RUNTIME_PROFILE_ENV
from jiuwenswarm.extensions.linggan import bocha
from jiuwenswarm.server.runtime.agent_adapter.interface_code import JiuwenSwarmCodeAdapter
from jiuwenswarm.server.runtime.agent_adapter.interface_deep import JiuWenSwarmDeepAdapter

_GATEWAY = "https://gateway.linggan.top"
_CALL_ID = "00000001-0000-0000-0000-000000000001"
_SESSION = "web_123456789"
_REPLY = {"code": 200, "data": {"webPages": {"value": [
    {"url": "https://example.test/first", "summary": "test summary"},
    {"url": "https://example.test/second"},
]}}}


@pytest.fixture
def gateway(monkeypatch, tmp_path):
    monkeypatch.setattr(_build_config, "EDITION", "linggan", raising=False)
    monkeypatch.setattr(utils, "get_user_workspace_dir", lambda: tmp_path)
    for name in (
        RUNTIME_PROFILE_ENV, "SERPER_API_KEY", "PERPLEXITY_API_KEY", "JINA_API_KEY",
        "PAID_SEARCH_PROVIDER", "WEB_PAID_SEARCH_PROVIDER",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BOCHA_API_KEY", "key-1")
    monkeypatch.setenv("BOCHA_API_URL", "https://untrusted.example.test/override")
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "1")
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_URL", "http://127.0.0.1:18371/credential")
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_TOKEN", "bridge-secret")
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", _GATEWAY)
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_ORIGIN", _GATEWAY)
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_TENANT", "linggan")
    monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ID", "WorkSwarm-Finance")
    monkeypatch.setattr(mcp.mcp_paid_search.card, "input_params", deepcopy(mcp.mcp_paid_search.card.input_params))
    monkeypatch.setattr(mcp.mcp_paid_search.card, "description", mcp.mcp_paid_search.card.description)
    mcp.refresh_paid_search_metadata()
    monkeypatch.setattr(_http, "request", AsyncMock(side_effect=pytest.fail.Exception("unexpected SDK network")))
    monkeypatch.setattr(search_tools, "_http_request", Mock(side_effect=pytest.fail.Exception("unexpected direct HTTP")))
    monkeypatch.setattr(WebPaidSearchTool, "_bocha_search", staticmethod(WebPaidSearchTool._bocha_search))
    calls = []
    replies = []

    def receive(request):
        if request.url.host == "127.0.0.1":
            assert request.headers["authorization"] == "Bearer bridge-secret"
            return httpx.Response(200, json={"credential": f"user-{len(calls) + 1}"})
        if request.url.path == "/v1/audit/receipts":
            assert json.loads(request.content) == {"tenantId": "linggan", "callIds": [_CALL_ID]}
            return httpx.Response(200, json={"rows": [{"callId": _CALL_ID}]})
        calls.append(request)
        if replies:
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        return httpx.Response(200, headers={"x-uag-call-id": _CALL_ID}, json=_REPLY)

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **opts: client(transport=httpx.MockTransport(receive), **opts))
    return calls, replies


@pytest.mark.asyncio
@pytest.mark.parametrize("adapter", [JiuWenSwarmDeepAdapter, JiuwenSwarmCodeAdapter])
async def test_registration_preserves_native_search_and_adds_uag_headers(gateway, monkeypatch, adapter):
    calls, _ = gateway
    monkeypatch.setattr(uag_identity, "apply_uag_mcp_patch", lambda: None)
    monkeypatch.delenv("BOCHA_API_KEY")
    adapter()
    assert not is_paid_search_enabled()
    patched = WebPaidSearchTool._bocha_search
    bocha.apply_uag_bocha_patch()
    assert WebPaidSearchTool._bocha_search is patched
    monkeypatch.setenv("BOCHA_API_KEY", "key-1")
    tool = WebPaidSearchTool()
    assert tool.card.input_params["properties"]["provider"]["enum"] == ["auto", "bocha"]
    for index, search in enumerate((tool, mcp.mcp_paid_search, WebPaidSearchTool()), start=1):
        monkeypatch.setenv("BOCHA_API_KEY", f"key-{index}")
        with uag_audit.bind_conversation(_SESSION):
            result = await search.invoke({"query": "查天气", "max_results": 1})
        assert "Paid search provider: bocha" in result and "test summary" in result
        assert "https://example.test/first" in result and "second" not in result
        assert len(calls) == index
        request = calls[-1]
        assert request.method == "POST" and str(request.url) == f"{_GATEWAY}/v1/search/bocha"
        assert request.headers["authorization"] == f"Bearer key-{index}"
        assert request.headers["x-uag-user-identity"] == f"user-{index}"
        assert request.headers["x-uag-tenant-id"] == "linggan"
        assert request.headers["x-uag-agent-id"] == "WorkSwarm-Finance"
        assert request.headers["content-type"] == "application/json"
        assert json.loads(request.content) == {"query": "查天气", "summary": True, "count": 1}
    assert await uag_audit.read_conversation(_SESSION) == [{"callId": _CALL_ID}]
    monkeypatch.delenv("BOCHA_API_KEY")
    assert not is_paid_search_enabled()
    assert "[ERROR]" in await tool.invoke({"query": "disabled"})
    assert len(calls) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("name", [
    "JIUWENSWARM_UAG_ORIGINS", "JIUWENSWARM_SSO_BRIDGE_TOKEN", "JIUWENSWARM_UAG_AUDIT_TENANT",
])
async def test_missing_trust_or_login_never_sends_the_key(gateway, monkeypatch, name):
    calls, _ = gateway
    monkeypatch.delenv(name)
    bocha.apply_uag_bocha_patch()
    for tool in (WebPaidSearchTool(), mcp.mcp_paid_search):
        result = await tool.invoke({"query": "test", "provider": "bocha"})
        assert "[ERROR]" in result
        assert "key-1" not in result and "bridge-secret" not in result
    assert not calls


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 307, 403, 502])
async def test_no_redirect_no_direct_retry_and_no_error_body(gateway, status):
    calls, replies = gateway
    bocha.apply_uag_bocha_patch()
    for tool in (WebPaidSearchTool(), mcp.mcp_paid_search):
        replies.append(httpx.Response(status, headers={"Location": "https://other.test"}, text="private-body"))
        result = await tool.invoke({"query": "test", "provider": "bocha"})
        assert "[ERROR]" in result and "private-body" not in result
    assert [str(request.url) for request in calls] == [f"{_GATEWAY}/v1/search/bocha"] * 2


@pytest.mark.asyncio
async def test_bocha_error_diagnostics_are_only_in_agent_log(gateway, caplog):
    calls, replies = gateway
    bocha.apply_uag_bocha_patch()
    for index, tool in enumerate((WebPaidSearchTool(), mcp.mcp_paid_search), start=1):
        caplog.clear()
        replies.append(httpx.Response(
            400,
            headers={"x-uag-call-id": _CALL_ID, "x-uag-trace-id": "trace-123", "set-cookie": "private-cookie"},
            json={
                "error": {"code": "BAD_REQUEST", "message": f"缺少字段 count\nkey-1 user-{index} private-query"},
                "data": {"token": "private-token"},
                "headers": {"authorization": "unrelated-secret"},
            },
        ))
        result = await tool.invoke({"query": "private-query", "provider": "bocha"})
        assert "Bocha UAG returned HTTP 400" in result
        assert "缺少字段" not in result and "trace-123" not in result
        logs = [r for r in caplog.records if "Bocha UAG failed" in r.getMessage()]
        assert len(logs) == 1 and utils._log_component_from_logger_name(logs[0].name) == "agent_server"
        message = logs[0].getMessage()
        for expected in (f"{_GATEWAY}/v1/search/bocha", "status=400", "elapsed_ms=", _CALL_ID,
                         "trace-123", "BAD_REQUEST", "缺少字段 count"):
            assert expected in message
        for secret in ("key-1", f"user-{index}", "private-query", "private-token", "private-cookie",
                       "unrelated-secret", "bridge-secret", "\n"):
            assert secret not in message
    assert len(calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(("reply", "expected"), [
    (httpx.Response(200, json={"code": 400, "msg": "invalid count", "traceId": "trace-456"}), "trace-456"),
    (httpx.Response(422, json={"detail": [{"msg": "Required field", "input": "hidden-token"}]}), "Required field"),
    (httpx.Response(502, text="hidden-token" + "x" * 65536), "[oversized]"),
    (httpx.Response(502, text="upstream unavailable\r\nBearer hidden-token " + "长" * 2000), "upstream unavailable"),
    (httpx.Response(400, text='{"token":"hidden-token"'), "status=400"),
    (httpx.ReadTimeout("hidden-token"), "timed out"),
])
async def test_bocha_error_log_is_bounded_and_redacted(gateway, caplog, reply, expected):
    _, replies = gateway
    replies.append(reply)
    with pytest.raises(RuntimeError) as error:
        await bocha.search_bocha("test", 3, 10)
    assert "hidden-token" not in str(error.value)
    message, = [r.getMessage() for r in caplog.records if "Bocha UAG failed" in r.getMessage()]
    assert expected in message
    assert "hidden-token" not in message and "\n" not in message and "\r" not in message
    assert len(message.split("response=")[1]) <= 1024


@pytest.mark.asyncio
async def test_bocha_diagnostics_do_not_log_success_or_mask_original_failure(gateway, caplog, monkeypatch):
    _, replies = gateway
    await bocha.search_bocha("test", 3, 10)
    assert "Bocha UAG failed" not in caplog.text
    monkeypatch.setattr(bocha, "mask_sensitive", Mock(side_effect=ValueError("hidden-token")))
    replies.append(httpx.Response(400, json={"message": "private error"}))
    with pytest.raises(RuntimeError, match="Bocha UAG returned HTTP 400"):
        await bocha.search_bocha("test", 3, 10)
    assert "response=[omitted]" in caplog.text
    assert "private error" not in caplog.text and "hidden-token" not in caplog.text


@pytest.mark.asyncio
async def test_bocha_timeout_preserves_auto_fallback_and_isolates_headers(gateway, monkeypatch):
    calls, replies = gateway
    monkeypatch.setenv("SERPER_API_KEY", "serper-only")
    monkeypatch.setenv("SERPER_API_URL", "https://other.example.test/search")
    mcp.refresh_paid_search_metadata()
    bocha.apply_uag_bocha_patch()
    data = {"organic": [{"link": "https://example.test/alternative"}]}
    sdk = AsyncMock(return_value=(200, {}, json.dumps(data).encode(), "", False))
    direct = Mock(return_value=httpx.Response(200, request=httpx.Request("POST", "https://example.test"), json=data))
    monkeypatch.setattr(_http, "request", sdk)
    monkeypatch.setattr(search_tools, "_http_request", direct)
    for tool in (WebPaidSearchTool(), mcp.mcp_paid_search):
        replies.append(httpx.ReadTimeout("private timeout details"))
        result = await tool.invoke({"query": "test", "provider": "auto"})
        assert "Paid search provider: serper" in result and "https://example.test/alternative" in result
    assert len(calls) == 2
    for transport in (sdk, direct):
        assert transport.call_count == 1
        assert transport.call_args.args[-1] == "https://other.example.test/search"
        assert transport.call_args.kwargs["headers"] == {"X-API-KEY": "serper-only", "Content-Type": "application/json"}


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [{"code": 403, "message": "private detail"}, {"data": None}, {}])
async def test_invalid_gateway_payload_is_not_a_search_result(gateway, payload):
    _, replies = gateway
    bocha.apply_uag_bocha_patch()
    for tool in (WebPaidSearchTool(), mcp.mcp_paid_search):
        replies.append(httpx.Response(200, json=payload))
        result = await tool.invoke({"query": "test", "provider": "bocha"})
        assert "[ERROR]" in result and "private detail" not in result


@pytest.mark.asyncio
@pytest.mark.parametrize("agentos", [False, True])
async def test_other_editions_keep_native_requests(gateway, monkeypatch, agentos):
    calls, _ = gateway
    if agentos:
        monkeypatch.setenv(RUNTIME_PROFILE_ENV, "agentos")
    else:
        monkeypatch.setattr(_build_config, "EDITION", "")
    original = WebPaidSearchTool._bocha_search
    bocha.apply_uag_bocha_patch()
    assert WebPaidSearchTool._bocha_search is original
    request = AsyncMock(return_value=(200, {}, json.dumps(_REPLY).encode(), "", False))
    monkeypatch.setattr(_http, "request", request)
    direct = Mock(return_value=httpx.Response(200, request=httpx.Request("POST", "https://example.test"), json=_REPLY))
    monkeypatch.setattr(search_tools, "_http_request", direct)
    for tool in (WebPaidSearchTool(), mcp.mcp_paid_search):
        assert "test summary" in await tool.invoke({"query": "test"})
    for transport in (request, direct):
        assert transport.call_args.args[-1] == "https://untrusted.example.test/override"
        assert "X-UAG-USER-IDENTITY" not in transport.call_args.kwargs["headers"]
    assert not calls
