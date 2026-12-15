import asyncio
import json
import ssl
from urllib.parse import unquote

import httpx
import pytest

from jiuwenswarm.common import semantic_gateway_identity as gateway
from jiuwenswarm.common.uag_identity import configured_uag_agent_id


@pytest.fixture(autouse=True)
def block_live_gateway_requests(monkeypatch):
    async def reject(_transport, _request):
        pytest.fail("Gateway identity tests must use MockTransport")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reject)


@pytest.mark.asyncio
async def test_gateway_identity_is_current_preserves_auth_and_strips_on_redirect(monkeypatch):
    monkeypatch.delenv("JIUWENSWARM_UAG_AGENT_ID", raising=False)
    identities = iter(["42", "43"])

    async def identity():
        return next(identities)

    monkeypatch.setattr(gateway, "get_linggan_account_id", identity)
    received = []

    def handle(request):
        received.append(dict(request.headers))
        if request.url.host == "sr.linggan.top":
            return httpx.Response(307, headers={"location": "https://other.example/finish"})
        return httpx.Response(200)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handle),
        event_hooks={"request": [gateway.inject_semantic_gateway_identity]},
    ) as client:
        for _ in range(2):
            await client.post(
                "https://sr.linggan.top/auto-sr/volcengine/v1/chat/completions",
                headers={"Authorization": "Bearer model-key", "x-employee-id": "stale"},
                follow_redirects=True,
            )
    assert received[0]["x-employee-id"] == "42"
    assert received[0]["authorization"] == "Bearer model-key"
    assert received[2]["x-employee-id"] == "43"
    assert "x-employee-id" not in received[1]
    assert "x-employee-id" not in received[3]
    assert received[0]["x-sr-client-type"] == "swarm"
    assert received[0]["x-sr-agent-name"] == received[2]["x-sr-agent-name"] == "WorkSwarm-Finance"
    assert all(k.lower() not in received[1] for k in gateway._CONTEXT_HEADERS)


@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "https://other.example/v1/chat/completions",
    "https://sr.linggan.top.evil.example/auto-sr/volcengine/v1/chat/completions",
    "http://sr.linggan.top/auto-sr/volcengine/v1/chat/completions",
    "https://sr.linggan.top:444/auto-sr/volcengine/v1/chat/completions",
    "https://sr.linggan.top/auto-sr/volcengine/v10/chat/completions",
])
async def test_other_destinations_do_not_request_identity(monkeypatch, url):
    async def forbidden():
        pytest.fail("Unrelated destinations must not request the Linggan identity")

    monkeypatch.setattr(gateway, "get_linggan_account_id", forbidden)
    request = httpx.Request("POST", url, headers={"X-Employee-Id": "stale"})
    await gateway.inject_semantic_gateway_identity(request)
    assert "X-Employee-Id" not in request.headers


@pytest.mark.asyncio
async def test_concurrent_agent_context_and_optional_llm_parent(monkeypatch):
    from openjiuwen.core.foundation.llm.call_scope import LlmCallScope
    from openjiuwen.extensions.observability import span_context
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.trace import get_current_span, set_span_in_context
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

    async def identity():
        await asyncio.sleep(0)
        return "42"

    monkeypatch.setattr(gateway, "get_linggan_account_id", identity)
    monkeypatch.delenv("JIUWENSWARM_UAG_AGENT_ID", raising=False)
    tracker = span_context.ActiveSpanTracker()
    monkeypatch.setattr(span_context, "get_active_span_tracker", lambda: tracker)
    provider = TracerProvider(shutdown_on_exit=False)
    tracer = provider.get_tracer("test")

    async def send(name, turn, with_model):
        agent = tracer.start_span("agent", attributes={
            "gen_ai.agent.name": name, "gen_ai.agent.id": turn + "-agent", "openjiuwen.turn.id": turn,
        })
        previous = span_context.get_current_agent_span()
        span_context.set_current_agent_span(agent)
        model = None
        try:
            with LlmCallScope() as scope:
                if with_model:
                    model = tracer.start_span(
                        "llm.call", context=set_span_in_context(agent), attributes={"gen_ai.agent.name": "model-agent"},
                    )
                    tracker.register_llm_span(scope.call_id, model)
                request = httpx.Request("POST", str(gateway._GATEWAY_BASE) + "/chat/completions",
                                        headers={key: "stale" for key in gateway._CONTEXT_HEADERS})
                await gateway.inject_semantic_gateway_identity(request)
                headers = request.headers
                assert headers["X-SR-Agent-Name"] == "WorkSwarm-Finance"
                assert agent.attributes["gen_ai.agent.name"] == name
                assert headers["X-SR-Agent-Id"] == turn + "-agent"
                assert headers["X-SR-Turn-Id"] == turn
                if model:
                    context = model.get_span_context()
                    received = get_current_span(TraceContextTextMapPropagator().extract(headers)).get_span_context()
                    assert received.trace_id == context.trace_id
                    assert received.span_id == context.span_id
                    assert received.trace_flags == context.trace_flags
                else:
                    assert "traceparent" not in headers
                request.url = httpx.URL("https://other.example/chat/completions")
                await gateway.inject_semantic_gateway_identity(request)
                assert all(key not in headers for key in gateway._CONTEXT_HEADERS)
        finally:
            span_context.set_current_agent_span(previous)
            if model:
                model.end()
            agent.end()

    try:
        await asyncio.gather(send("main_agent", "turn-a", True), send("财务 / 分析+%", "turn-b", False))
    finally:
        provider.shutdown()


@pytest.mark.asyncio
async def test_business_name_without_observation_and_invalid_override(monkeypatch):
    async def identity():
        return "42"

    def unavailable(_headers: httpx.Headers) -> None:
        raise RuntimeError("No observability context")

    monkeypatch.setattr(gateway, "get_linggan_account_id", identity)
    monkeypatch.setattr(gateway, "_attach_context", unavailable)
    request = httpx.Request("POST", gateway._GATEWAY_BASE, headers={"X-SR-Agent-Name": "main_agent"})
    monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ID", "  Finance / Desk+%  ")
    await gateway.inject_semantic_gateway_identity(request)
    assert request.headers["X-SR-Agent-Name"] == "Finance%20%2F%20Desk%2B%25"
    assert unquote(request.headers["X-SR-Agent-Name"]) == configured_uag_agent_id()
    assert "traceparent" not in request.headers

    monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ID", "bad\r\nX: value")
    await gateway.inject_semantic_gateway_identity(request)
    assert "X-SR-Agent-Name" not in request.headers
    assert request.headers["X-Employee-Id"] == "42"


@pytest.mark.asyncio
async def test_invalid_agent_fields_never_reuse_custom_headers(monkeypatch):
    from openjiuwen.extensions.observability import span_context

    class Agent:
        attributes = {"gen_ai.agent.name":"bad\r\nX: 1", "gen_ai.agent.id":"a" * 129,
                      "openjiuwen.turn.id":"bad value"}

        @staticmethod
        def is_recording():
            return True

    async def identity():
        return "42"

    monkeypatch.setattr(gateway, "get_linggan_account_id", identity)
    monkeypatch.setattr(span_context, "get_current_agent_span", lambda: Agent())
    monkeypatch.delenv("JIUWENSWARM_UAG_AGENT_ID", raising=False)
    request = httpx.Request("POST", str(gateway._GATEWAY_BASE) + "/chat/completions",
                            headers={key:"stale" for key in gateway._CONTEXT_HEADERS})
    await gateway.inject_semantic_gateway_identity(request)
    assert request.headers["X-SR-Client-Type"] == "swarm"
    assert request.headers["X-SR-Agent-Name"] == "WorkSwarm-Finance"
    assert all(key not in request.headers for key in ("X-SR-Agent-Id", "X-SR-Turn-Id", "traceparent"))


@pytest.mark.asyncio
async def test_missing_login_blocks_send_without_forwarding_a_stale_identity(monkeypatch):
    async def identity():
        return None

    monkeypatch.setattr(gateway, "get_linggan_account_id", identity)
    request = httpx.Request(
        "POST", "https://sr.linggan.top/auto-sr/volcengine/v1/chat/completions",
        headers={"X-Employee-Id": "old-user"},
    )
    with pytest.raises(RuntimeError, match="Linggan sign-in"):
        await gateway.inject_semantic_gateway_identity(request)
    assert "X-Employee-Id" not in request.headers


@pytest.mark.asyncio
@pytest.mark.parametrize("verify_ssl", [False, True])
async def test_native_openai_invoke_and_stream_use_current_identity_on_a_shared_client(monkeypatch, verify_ssl):
    from openjiuwen.core.foundation.llm.model_clients.openai_model_client import OpenAIModelClient
    from openjiuwen.core.foundation.llm.schema.config import ModelClientConfig, ModelRequestConfig
    from openjiuwen.core.foundation.llm.schema.message import UserMessage

    monkeypatch.delenv("JIUWENSWARM_UAG_AGENT_ID", raising=False)
    original = OpenAIModelClient._build_async_openai_client
    monkeypatch.setattr(OpenAIModelClient, "_build_async_openai_client", original)
    gateway.patch_semantic_gateway_transport(OpenAIModelClient)
    patched = OpenAIModelClient._build_async_openai_client
    gateway.patch_semantic_gateway_transport(OpenAIModelClient)
    assert OpenAIModelClient._build_async_openai_client is patched
    identities = iter(["42", "43"])

    async def identity():
        return next(identities)

    monkeypatch.setattr(gateway, "get_linggan_account_id", identity)
    received = []

    def handle(request):
        body = json.loads(request.content)
        received.append(dict(request.headers))
        assert body["model"] == "Auto-sr"
        if body.get("stream"):
            chunk = {
                "id": "test", "object": "chat.completion.chunk", "created": 1, "model": "Auto-sr",
                "choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"}],
            }
            return httpx.Response(
                200, headers={"content-type": "text/event-stream"},
                content=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode(),
            )
        return httpx.Response(200, json={
            "id": "test", "object": "chat.completion", "created": 1, "model": "Auto-sr",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
        })

    async_client = httpx.AsyncClient

    class TestAsyncClient(async_client):
        def __init__(self, **options):
            if verify_ssl:
                assert isinstance(options["verify"], ssl.SSLContext)
                assert options["verify"].verify_mode == ssl.CERT_REQUIRED
            else:
                assert options["verify"] is False
            # Explicit SDK proxy mounts otherwise take precedence over MockTransport.
            options["proxy"] = None
            options["trust_env"] = False
            super().__init__(transport=httpx.MockTransport(handle), **options)

    monkeypatch.setattr(httpx, "AsyncClient", TestAsyncClient)
    client = OpenAIModelClient(
        model_config=ModelRequestConfig(model="Auto-sr"),
        model_client_config=ModelClientConfig(
            client_provider="OpenAI", api_key="synthetic-key",
            api_base="https://sr.linggan.top/auto-sr/volcengine/v1",
            verify_ssl=verify_ssl,
            custom_headers={"X-Employee-Id": "stale", "X-Existing": "preserved"},
        ),
    )
    try:
        result = await client.invoke([UserMessage(content="test")])
        assert result.content == "ok"
        monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ID", "Desk-B")
        chunks = [chunk async for chunk in client.stream([UserMessage(content="test")])]
        assert chunks
        assert [headers["x-employee-id"] for headers in received] == ["42", "43"]
        assert [headers["x-sr-agent-name"] for headers in received] == ["WorkSwarm-Finance", "Desk-B"]
        assert all(headers["authorization"] == "Bearer synthetic-key" for headers in received)
        assert all(headers["x-existing"] == "preserved" for headers in received)
        assert client.model_client_config.custom_headers["X-Employee-Id"] == "stale"
    finally:
        await OpenAIModelClient.aclose_connections([client.model_client_config])
