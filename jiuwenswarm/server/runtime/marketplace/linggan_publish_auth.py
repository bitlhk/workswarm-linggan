# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Exchange desktop identity for a package-scoped, temporary npm configuration."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile

import httpx

from jiuwenswarm.common import uag_identity
from .npm_plugin_source import _LINGGAN_REGISTRY


async def _request(
    client: httpx.AsyncClient, method: str, url: str, payload: dict, *, identity: str | None = None,
) -> dict:
    headers = {uag_identity.IDENTITY_HEADER: identity} if identity is not None else {}
    try:
        async with client.stream(method, url, json=payload, headers=headers) as response:
            if response.status_code not in {200, 201}:
                raise ValueError(f"Linggan publishing authorization returned HTTP {response.status_code}")
            body = bytearray()
            async for chunk in response.aiter_bytes(chunk_size=8192):
                body.extend(chunk)
                if len(body) > 64 * 1024:
                    raise ValueError("Invalid Linggan publishing authorization response")
        result = json.loads(body)
    except httpx.HTTPError:
        raise ValueError("Could not reach Linggan publishing authorization") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("Invalid Linggan publishing authorization response") from None
    if not isinstance(result, dict):
        raise ValueError("Invalid Linggan publishing authorization response")
    return result


def _validate_grant(grant: dict, account_id: str, package_name: str) -> str:
    username = f"studio_{account_id}"
    login_url = f"{_LINGGAN_REGISTRY}/-/user/org.couchdb.user:{username}"
    password = grant.get("password")
    expires_in = grant.get("expiresIn")
    try:
        expires_at = datetime.fromisoformat(str(grant.get("expiresAt", "")).replace("Z", "+00:00"))
        valid_expiry = expires_at.tzinfo is not None and expires_at > datetime.now(timezone.utc)
    except (ValueError, TypeError):
        valid_expiry = False
    if (
        grant.get("username") != username or grant.get("authType") != "npm-login"
        or grant.get("registry") != _LINGGAN_REGISTRY + "/" or grant.get("loginUrl") != login_url
        or grant.get("packages") != [package_name]
        or type(expires_in) is not int or not 0 < expires_in <= 900 or not valid_expiry
        or not isinstance(password, str) or not 1 <= len(password) <= 8192
        or any(ord(char) < 33 or ord(char) > 126 for char in password)
    ):
        raise ValueError("Publishing grant does not match the current account, package or validity period")
    return login_url


@asynccontextmanager
async def publishing_credentials(account_id: str, package_name: str) -> AsyncIterator[Path]:
    """Use the current desktop credential only at the fixed exchange endpoint.

    The grant and npm token never enter model output or persistent npm config.
    Each upload owns its config, including concurrent uploads in one process.
    """
    if not re.fullmatch(r"[1-9][0-9]{0,15}", account_id):
        raise ValueError("Invalid Linggan account ID")
    if os.environ.get("JIUWENSWARM_SSO_ENABLED") == "0":
        raise ValueError("Desktop Linggan login is disabled")
    try:
        identity = await uag_identity._credential()
    except RuntimeError:
        raise ValueError("Desktop Linggan login is unavailable; sign in from the application") from None
    async with httpx.AsyncClient(timeout=15, trust_env=False, follow_redirects=False) as client:
        grant = await _request(
            client, "POST", f"{_LINGGAN_REGISTRY}/registry-access/exchange",
            {"purpose": "npm-publish", "package": package_name}, identity=identity,
        )
        login_url = _validate_grant(grant, account_id, package_name)
        auth = await _request(client, "PUT", login_url, {"name": grant["username"], "password": grant["password"]})
    token = auth.get("token")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,8192}", token):
        raise ValueError("Invalid npm publishing token")
    current = await uag_identity.get_linggan_account_profile()
    if not current or current["id"] != account_id:
        raise ValueError("Linggan account changed during publishing authorization")
    with tempfile.TemporaryDirectory(prefix="linggan-publish-auth-") as temporary:
        directory = Path(temporary)
        directory.chmod(0o700)
        config = directory / "npmrc"
        descriptor = os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(f"registry={_LINGGAN_REGISTRY}/\n//registry.linggan.top/:_authToken={token}\n")
        yield config
