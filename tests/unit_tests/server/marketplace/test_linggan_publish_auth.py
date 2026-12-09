"""Check the exchange boundary and the lifetime of package-scoped credentials."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from jiuwenswarm.server.runtime.marketplace import linggan_publish_auth as auth


@pytest.fixture
def registry(monkeypatch, tmp_path):
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "1")
    credential = AsyncMock(return_value="raw-desktop-credential")
    profile = AsyncMock(return_value={"id": "724", "name": "Current User"})
    monkeypatch.setattr(auth.uag_identity, "_credential", credential)
    monkeypatch.setattr(auth.uag_identity, "get_linggan_account_profile", profile)
    state = {"requests": [], "status": 200, "login_status": 201, "grant_override": {}, "token": "temporary.npm-token"}

    def handler(request):
        state["requests"].append(request)
        assert request.url.host == "registry.linggan.top"
        if request.url.path == "/registry-access/exchange":
            assert request.method == "POST"
            payload = json.loads(request.content)
            assert payload["purpose"] == "npm-publish"
            assert request.headers["X-UAG-USER-IDENTITY"] == "raw-desktop-credential"
            assert request.headers["Content-Type"] == "application/json"
            grant = {
                "username": "studio_724", "password": "temporary-grant-password", "authType": "npm-login",
                "registry": "https://registry.linggan.top/",
                "loginUrl": "https://registry.linggan.top/-/user/org.couchdb.user:studio_724",
                "packages": [payload["package"]], "expiresIn": 900,
                "expiresAt": (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(),
            }
            grant.update(state["grant_override"])
            return httpx.Response(state["status"], json=grant if state["status"] == 200 else {"error": "secret-server-body"})
        assert request.method == "PUT" and request.url.path == "/-/user/org.couchdb.user:studio_724"
        assert "X-UAG-USER-IDENTITY" not in request.headers
        assert json.loads(request.content) == {"name": "studio_724", "password": "temporary-grant-password"}
        return httpx.Response(state["login_status"], json={"token": state["token"]})

    original = httpx.AsyncClient
    def client(*, timeout, trust_env, follow_redirects):
        assert trust_env is False and follow_redirects is False
        return original(transport=httpx.MockTransport(handler), timeout=timeout,
                        trust_env=trust_env, follow_redirects=follow_redirects)

    monkeypatch.setattr(auth.httpx, "AsyncClient", client)
    return state, credential, profile


@pytest.mark.asyncio
async def test_exchange_scopes_the_grant_and_cleans_private_config(registry, tmp_path, monkeypatch):
    state, credential, profile = registry
    home_config = tmp_path / ".config/linggan-registry/npmrc"
    home_config.parent.mkdir(parents=True)
    home_config.write_text("existing-config", encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    async with auth.publishing_credentials("724", "@lg-724/example") as config:
        assert config.is_file() and config != home_config
        material = config.read_text(encoding="utf-8")
        assert "temporary.npm-token" in material
        assert "raw-desktop-credential" not in material and "temporary-grant-password" not in material
        assert json.loads(state["requests"][0].content) == {"purpose": "npm-publish", "package": "@lg-724/example"}
    assert not config.exists() and not config.parent.exists()
    assert home_config.read_text(encoding="utf-8") == "existing-config"
    credential.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [RuntimeError, asyncio.CancelledError])
async def test_failure_or_cancellation_inside_publish_cleans_config(registry, error):
    with pytest.raises(error):
        async with auth.publishing_credentials("724", "@lg-724/example") as config:
            raise error()
    assert not config.exists() and not config.parent.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 403, 429, 500, 307])
async def test_exchange_rejects_errors_and_redirects_without_leaking_response(registry, status):
    state, credential, profile = registry
    state["status"] = status
    with pytest.raises(ValueError) as failure:
        async with auth.publishing_credentials("724", "@lg-724/example"):
            pytest.fail("Rejected exchanges must not permit publishing")
    assert "secret-server-body" not in str(failure.value)
    assert "raw-desktop-credential" not in str(failure.value)
    assert len(state["requests"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("override", [
    {"username": "studio_999"}, {"packages": ["@lg-999/example"]},
    {"packages": ["@lg-724/example", "@lg-724/other"]},
    {"registry": "https://untrusted.example/"}, {"loginUrl": "https://untrusted.example/login"},
    {"authType": "other"}, {"expiresIn": 3600}, {"expiresIn": True}, {"expiresAt": "2000-01-01T00:00:00Z"},
    {"password": "credential\ninjection"},
])
async def test_untrusted_or_mismatched_grant_is_rejected_before_password_send(registry, override):
    state, credential, profile = registry
    state["grant_override"] = override
    with pytest.raises(ValueError, match="grant does not match"):
        async with auth.publishing_credentials("724", "@lg-724/example"):
            pytest.fail("Invalid grant")
    assert len(state["requests"]) == 1


@pytest.mark.asyncio
async def test_login_rejection_and_invalid_token_do_not_escape_as_success(registry):
    state, credential, profile = registry
    state["login_status"] = 403
    with pytest.raises(ValueError, match="HTTP 403"):
        async with auth.publishing_credentials("724", "@lg-724/example"):
            pytest.fail("Login failed")
    state["login_status"] = 201
    state["token"] = "token\nregistry=untrusted"
    with pytest.raises(ValueError, match="Invalid npm"):
        async with auth.publishing_credentials("724", "@lg-724/example"):
            pytest.fail("Invalid token")


@pytest.mark.asyncio
async def test_account_change_stops_before_npm_config_is_exposed(registry):
    state, credential, profile = registry
    profile.return_value = {"id": "999", "name": "Another User"}
    with pytest.raises(ValueError, match="changed"):
        async with auth.publishing_credentials("724", "@lg-724/example"):
            pytest.fail("Account changed")


@pytest.mark.asyncio
async def test_concurrent_uploads_own_separate_configs(registry):
    entered = 0
    ready = asyncio.Event()

    async def acquire(name):
        nonlocal entered
        async with auth.publishing_credentials("724", name) as config:
            entered += 1
            if entered == 2:
                ready.set()
            await ready.wait()
            assert config.is_file()
            return config

    first, second = await asyncio.gather(acquire("@lg-724/first"), acquire("@lg-724/second"))
    assert first != second and not first.exists() and not second.exists()


@pytest.mark.asyncio
async def test_disabled_or_expired_desktop_login_does_not_start_exchange(registry, monkeypatch):
    state, credential, profile = registry
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "0")
    with pytest.raises(ValueError, match="disabled"):
        async with auth.publishing_credentials("724", "@lg-724/example"):
            pytest.fail("Disabled SSO")
    credential.assert_not_awaited()
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "1")
    credential.side_effect = RuntimeError("bridge-secret-must-not-escape")
    with pytest.raises(ValueError) as failure:
        async with auth.publishing_credentials("724", "@lg-724/example"):
            pytest.fail("Expired SSO")
    assert "bridge-secret" not in str(failure.value) and state["requests"] == []
