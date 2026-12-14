import json
import ssl

import httpx
import pytest

from jiuwenswarm.common import semantic_gateway_identity as gateway


@pytest.mark.asyncio
async def test_gateway_identity_is_current_preserves_auth_and_strips_on_redirect(monkeypatch):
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
        chunks = [chunk async for chunk in client.stream([UserMessage(content="test")])]
        assert chunks
        assert [headers["x-employee-id"] for headers in received] == ["42", "43"]
        assert all(headers["authorization"] == "Bearer synthetic-key" for headers in received)
        assert all(headers["x-existing"] == "preserved" for headers in received)
        assert client.model_client_config.custom_headers["X-Employee-Id"] == "stale"
    finally:
        await OpenAIModelClient.aclose_connections([client.model_client_config])
