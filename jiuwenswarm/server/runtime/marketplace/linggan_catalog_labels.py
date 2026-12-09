# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Assign the default course label without changing other catalog settings."""

import json
import os

import httpx

from jiuwenswarm.common import uag_identity
from .npm_plugin_source import _LINGGAN_REGISTRY, parse_npm_reference

DEFAULT_CATALOG_LABEL = "course-development"
_MANAGE_URL = f"{_LINGGAN_REGISTRY}/platform-catalog/api/manage"


class _RevisionConflict(ValueError):
    pass


async def _request(client: httpx.AsyncClient, method: str, payload: dict | None = None) -> dict:
    try:
        identity = await uag_identity._credential()
    except RuntimeError:
        raise ValueError("Desktop Linggan login is unavailable for catalog labeling") from None
    try:
        async with client.stream(method, _MANAGE_URL, headers={uag_identity.IDENTITY_HEADER: identity}, json=payload) as response:
            if response.status_code == 409:
                raise _RevisionConflict("Linggan catalog labels changed concurrently")
            if response.status_code not in {200, 201, 204}:
                raise ValueError(f"Linggan catalog labeling returned HTTP {response.status_code}")
            body = bytearray()
            async for chunk in response.aiter_bytes(chunk_size=8192):
                body.extend(chunk)
                if len(body) > 1024 * 1024:
                    raise ValueError("Linggan catalog label response exceeds the size limit")
        result = json.loads(body) if body else {}
    except httpx.HTTPError:
        raise ValueError("Could not reach Linggan catalog labeling") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("Invalid Linggan catalog label response") from None
    if not isinstance(result, dict):
        raise ValueError("Invalid Linggan catalog label response")
    return result


def _labels(management: dict, account_id: str, package_name: str) -> list[str]:
    config = management.get("config")
    revision = management.get("revision")
    if (management.get("subject") != f"studio_{account_id}" or not isinstance(config, dict)
            or not isinstance(revision, str) or not revision):
        raise ValueError("Catalog label management does not match the current account")
    labels, packages = config.get("labels"), config.get("packages")
    if not isinstance(labels, dict) or DEFAULT_CATALOG_LABEL not in labels or not isinstance(packages, dict):
        raise ValueError("The default course-development catalog label is unavailable")
    values = packages.get(package_name, [])
    if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
        raise ValueError("Invalid existing labels for the target package")
    return list(values)


async def ensure_development_label(account_id: str, package_name: str) -> list[str]:
    """Read/merge/assign one package, verifying the persisted result.

    Retry one confirmed revision conflict; an uncertain POST is only re-read,
    never blindly replayed. The server remains the authority on ownership.
    """
    parse_npm_reference(f"{package_name}@0.0.0")
    if os.environ.get("JIUWENSWARM_SSO_ENABLED") == "0":
        raise ValueError("Desktop Linggan login is disabled")
    async with httpx.AsyncClient(timeout=15, trust_env=False, follow_redirects=False) as client:
        for _ in range(2):
            management = await _request(client, "GET")
            current = _labels(management, account_id, package_name)
            if DEFAULT_CATALOG_LABEL in current:
                return current
            assignable = management.get("assignableLabels")
            if (management.get("canManageLabels") is not True
                    and (not isinstance(assignable, list) or DEFAULT_CATALOG_LABEL not in assignable)):
                raise ValueError("This account cannot assign the course-development label")
            profile = await uag_identity.get_linggan_account_profile()
            if not profile or profile["id"] != account_id:
                raise ValueError("Linggan account changed before catalog labeling")
            intended = [*current, DEFAULT_CATALOG_LABEL]
            try:
                await _request(client, "POST", {
                    "action": "assign", "package": package_name, "labels": intended, "revision": management["revision"],
                })
            except _RevisionConflict:
                continue
            except ValueError:
                # A lost response can follow a successful assignment. Verify
                # actual state before reporting failure, without re-posting.
                verified = _labels(await _request(client, "GET"), account_id, package_name)
                if all(label in verified for label in intended):
                    return verified
                raise
            verified = _labels(await _request(client, "GET"), account_id, package_name)
            if all(label in verified for label in intended):
                return verified
            raise ValueError("Could not verify the saved course-development label")
    raise ValueError("Catalog labels changed repeatedly; retry labeling without republishing")
