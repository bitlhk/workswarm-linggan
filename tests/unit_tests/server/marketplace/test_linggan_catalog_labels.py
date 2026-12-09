"""Verify bounded label assignment and preservation of existing classifications."""

import json
from unittest.mock import AsyncMock

import httpx
import pytest

from jiuwenswarm.server.runtime.marketplace import linggan_catalog_labels as labels

PACKAGE = "@lg-724/example"


@pytest.fixture
def registry(monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "1")
    credential = AsyncMock(return_value="current-credential")
    profile = AsyncMock(return_value={"id": "724", "name": "Current User"})
    monkeypatch.setattr(labels.uag_identity, "_credential", credential)
    monkeypatch.setattr(labels.uag_identity, "get_linggan_account_profile", profile)
    state = {
        "management": {"subject": "studio_724", "revision": "r1", "canManageLabels": False,
                       "assignableLabels": ["course-development"],
                       "config": {"labels": {"course-baseline": "基线", "course-development": "开发", "custom": "Custom"},
                                  "packages": {PACKAGE: ["course-baseline", "custom"], "@other/package": ["course-baseline"]}}},
        "requests": [], "posts": [], "get_status": 200, "post_status": 200,
        "conflicts": 0, "persist": True, "lose_response": False,
    }

    def handler(request):
        state["requests"].append(request)
        assert str(request.url) == "https://registry.linggan.top/platform-catalog/api/manage"
        assert request.headers["X-UAG-USER-IDENTITY"] == "current-credential"
        management = state["management"]
        if request.method == "GET":
            assert request.content == b""
            return httpx.Response(state["get_status"], json=management)
        assert request.method == "POST"
        body = json.loads(request.content)
        state["posts"].append(body)
        assert body["action"] == "assign" and body["package"] == PACKAGE
        assert set(body) == {"action", "package", "labels", "revision"}
        if state["conflicts"]:
            state["conflicts"] -= 1
            management["revision"] += "-new"
            management["config"]["packages"][PACKAGE].append("parallel")
            return httpx.Response(409, json={"error": "REVISION_CHANGED"})
        if state["post_status"] != 200:
            return httpx.Response(state["post_status"], json={"error": "private-error"})
        if state["persist"]:
            management["config"]["packages"][PACKAGE] = body["labels"]
            management["revision"] += "-saved"
        if state["lose_response"]:
            raise httpx.ReadError("private-network-error", request=request)
        return httpx.Response(200, json={"ok": True})

    original = httpx.AsyncClient
    def client(*, timeout, trust_env, follow_redirects):
        assert trust_env is False and follow_redirects is False
        return original(timeout=timeout, trust_env=trust_env, follow_redirects=follow_redirects,
                        transport=httpx.MockTransport(handler))

    monkeypatch.setattr(labels.httpx, "AsyncClient", client)
    return state, profile, credential


@pytest.mark.asyncio
async def test_assignment_adds_development_without_removing_other_labels(registry):
    state, profile, credential = registry
    result = await labels.ensure_development_label("724", PACKAGE)
    assert result == ["course-baseline", "custom", "course-development"]
    assert state["management"]["config"]["packages"]["@other/package"] == ["course-baseline"]
    assert state["posts"][0]["revision"] == "r1"
    assert credential.await_count == 3


@pytest.mark.asyncio
async def test_existing_label_is_a_read_only_success(registry):
    state, profile, credential = registry
    state["management"]["config"]["packages"][PACKAGE].append("course-development")
    assert "course-development" in await labels.ensure_development_label("724", PACKAGE)
    assert state["posts"] == []


@pytest.mark.asyncio
async def test_revision_conflict_rereads_and_preserves_concurrent_changes(registry):
    state, profile, credential = registry
    state["conflicts"] = 1
    result = await labels.ensure_development_label("724", PACKAGE)
    assert result == ["course-baseline", "custom", "parallel", "course-development"]
    assert len(state["posts"]) == 2 and state["posts"][1]["revision"] == "r1-new"


@pytest.mark.asyncio
async def test_repeated_revision_conflicts_stop_after_two_posts(registry):
    state, profile, credential = registry
    state["conflicts"] = 3
    with pytest.raises(ValueError, match="repeatedly"):
        await labels.ensure_development_label("724", PACKAGE)
    assert len(state["posts"]) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("persist", [True, False])
async def test_uncertain_post_verifies_without_replaying(registry, persist):
    state, profile, credential = registry
    state["persist"], state["lose_response"] = persist, True
    if persist:
        assert "course-development" in await labels.ensure_development_label("724", PACKAGE)
    else:
        with pytest.raises(ValueError, match="Could not reach"):
            await labels.ensure_development_label("724", PACKAGE)
    assert len(state["posts"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["subject", "missing-label", "permission", "account-switch"])
async def test_invalid_identity_or_permission_never_posts(registry, failure):
    state, profile, credential = registry
    if failure == "subject":
        state["management"]["subject"] = "studio_999"
    elif failure == "missing-label":
        del state["management"]["config"]["labels"]["course-development"]
    elif failure == "permission":
        state["management"]["assignableLabels"] = []
    else:
        profile.return_value = {"id": "999", "name": "Other User"}
    with pytest.raises(ValueError):
        await labels.ensure_development_label("724", PACKAGE)
    assert state["posts"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("method,status", [("GET", 403), ("GET", 307), ("POST", 403), ("POST", 307)])
async def test_auth_errors_and_redirects_do_not_escape_or_redirect_credentials(registry, method, status):
    state, profile, credential = registry
    state["get_status" if method == "GET" else "post_status"] = status
    with pytest.raises(ValueError) as failure:
        await labels.ensure_development_label("724", PACKAGE)
    assert "private-error" not in str(failure.value)
    assert len(state["posts"]) <= 1


@pytest.mark.asyncio
async def test_success_response_without_persisted_label_is_not_accepted(registry):
    state, profile, credential = registry
    state["persist"] = False
    with pytest.raises(ValueError, match="verify"):
        await labels.ensure_development_label("724", PACKAGE)
    assert len(state["posts"]) == 1


@pytest.mark.asyncio
async def test_disabled_login_does_not_read_credentials(registry, monkeypatch):
    state, profile, credential = registry
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "0")
    with pytest.raises(ValueError, match="disabled"):
        await labels.ensure_development_label("724", PACKAGE)
    credential.assert_not_awaited()
