# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Fetch a pinned WorkSwarm plugin ZIP from an npm registry."""

import asyncio
import gzip
import hashlib
import hmac
import io
import json
import os
import tempfile
import re
import tarfile
import zlib
from base64 import b64encode
from pathlib import Path
from urllib.parse import quote

import httpx

from jiuwenswarm.common import uag_identity
from jiuwenswarm.server.runtime.marketplace.plugin_import_error import PluginImportError


REGISTRY = "https://registry.npmjs.org"
_LINGGAN_REGISTRY = "https://registry.linggan.top"
NPM_IMPORT_PREFIX = "npm:"
LINGGAN_NPM_IMPORT_PREFIX = "npm:linggan:"
_REQUEST_LIMIT = 60
_METADATA_LIMIT = 1024 * 1024
_TARBALL_LIMIT = 32 * 1024 * 1024
_TAR_LIMIT = 64 * 1024 * 1024
_ZIP_MEMBER = "package/workswarm.zip"
_NAME = r"[a-z0-9][a-z0-9._-]*"
_NUMBER = r"(?:0|[1-9][0-9]*)"
_VERSION = rf"{_NUMBER}\.{_NUMBER}\.{_NUMBER}(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
_PACKAGE_SPEC = re.compile(rf"(?P<name>(?:@{_NAME}/)?{_NAME})@(?P<version>{_VERSION})")


def parse_npm_reference(spec: str) -> tuple[str, str]:
    """Return the name and version of a pinned npm reference."""
    match = _PACKAGE_SPEC.fullmatch(spec) if len(spec) <= 320 else None
    if match is None:
        raise ValueError("Enter an npm package name and exact version, e.g. @scope/package@1.0.0.")
    return match.group("name", "version")


def _npm_version_key(version: str) -> tuple:
    core, separator, prerelease = version.partition("-")
    identifiers = tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in prerelease.split(".")
    )
    return tuple(map(int, core.split("."))), not separator, identifiers


def is_npm_upgrade(current: str, target: str) -> bool:
    """Check npm precedence for two supported pinned versions."""
    if any(len(value) > 320 or not re.fullmatch(_VERSION, value) for value in (current, target)):
        return False
    return _npm_version_key(target) > _npm_version_key(current)


async def _read_response(client: httpx.AsyncClient, url: str, limit: int) -> bytes:
    async with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
        response.raise_for_status()
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise ValueError("Unexpected content encoding from npm registry.")
        body = bytearray()
        async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
            if len(body) + len(chunk) > limit:
                raise ValueError("npm plugin download exceeds the size limit.")
            body.extend(chunk)
        return bytes(body)


def _extract_zip(tarball: bytes) -> bytes:
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(tarball)) as compressed:
            expanded = compressed.read(_TAR_LIMIT + 1)
        if len(expanded) > _TAR_LIMIT:
            raise ValueError("Expanded npm plugin archive exceeds the size limit.")
        with tarfile.open(fileobj=io.BytesIO(expanded), mode="r:") as archive:
            members = [member for member in archive if member.name == _ZIP_MEMBER]
            if len(members) != 1 or members[0].type not in (tarfile.REGTYPE, tarfile.AREGTYPE):
                raise ValueError("The npm package must contain one regular package/workswarm.zip file.")
            source = archive.extractfile(members[0])
            if source is None:
                raise ValueError("The npm package contains an unreadable workswarm.zip.")
            with source:
                return source.read()
    except (EOFError, gzip.BadGzipFile, tarfile.TarError, zlib.error) as exc:
        raise ValueError("Invalid npm plugin archive.") from exc


async def download_workswarm_zip(spec: str, destination: Path, *, linggan: bool = False) -> None:
    """Download npm name@version and write just the verified native ZIP."""
    name, version = parse_npm_reference(spec)
    registry = _LINGGAN_REGISTRY if linggan or name.startswith("@linggan/") else REGISTRY
    try:
        async with asyncio.timeout(_REQUEST_LIMIT):
            async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
                metadata_url = f"{registry}/{quote(name, safe='')}/{quote(version, safe='')}"
                metadata = json.loads(await _read_response(client, metadata_url, _METADATA_LIMIT))
                if not isinstance(metadata, dict) or metadata.get("name") != name or metadata.get("version") != version:
                    raise ValueError("npm registry metadata does not match the requested package and version.")
                dist = metadata.get("dist")
                if not isinstance(dist, dict):
                    raise ValueError("npm registry metadata is missing distribution information.")
                tarball_url = dist.get("tarball")
                integrity = dist.get("integrity")
                if not isinstance(tarball_url, str) or not tarball_url.startswith(registry + "/"):
                    raise ValueError("The npm plugin tarball must be served by the selected npm registry.")
                if not isinstance(integrity, str) or not integrity.isascii():
                    raise ValueError("npm registry metadata is missing a valid integrity digest.")
                tarball = await _read_response(client, tarball_url, _TARBALL_LIMIT)
            digest = "sha512-" + b64encode(hashlib.sha512(tarball).digest()).decode("ascii")
            if not hmac.compare_digest(digest, integrity):
                raise ValueError("npm plugin integrity verification failed.")
            archive = await asyncio.to_thread(_extract_zip, tarball)
        destination.write_bytes(archive)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise PluginImportError("The npm package or version was not found.", "PLUGIN_NPM_NOT_FOUND") from exc
        raise ValueError(f"npm registry returned HTTP {exc.response.status_code}.") from exc
    except (httpx.RequestError, TimeoutError) as exc:
        raise PluginImportError(
            "Could not download the npm plugin from the registry.", "PLUGIN_NPM_DOWNLOAD_FAILED",
        ) from exc


async def _inject_linggan_catalog_identity(request: httpx.Request) -> None:
    """Resolve desktop credentials for each send to the fixed catalog endpoint."""
    request.headers.pop(uag_identity.IDENTITY_HEADER, None)
    url = request.url
    registry = httpx.URL(_LINGGAN_REGISTRY)
    if (
        url.scheme != registry.scheme or url.host != registry.host or url.port != registry.port
        or url.userinfo or url.path != "/platform-catalog/api/packages"
    ):
        return
    if os.environ.get("JIUWENSWARM_SSO_ENABLED") == "0":
        return
    if (
        os.environ.get("JIUWENSWARM_SSO_ENABLED") != "1"
        and not os.environ.get("JIUWENSWARM_SSO_BRIDGE_URL")
    ):
        return
    request.headers[uag_identity.IDENTITY_HEADER] = await uag_identity._credential()


async def list_linggan_plugins() -> list[dict]:
    """List WorkSwarm packages across all platform catalog cursor pages."""
    packages: dict[str, dict] = {}
    cursor: str | None = None
    seen_cursors: set[str] = set()
    received = 0
    async with asyncio.timeout(_REQUEST_LIMIT):
        async with httpx.AsyncClient(
            timeout=15, follow_redirects=False,
            event_hooks={"request": [_inject_linggan_catalog_identity]},
        ) as client:
            while True:
                url = f"{_LINGGAN_REGISTRY}/platform-catalog/api/packages?limit=50&platform=workswarm"
                if cursor is not None:
                    url += f"&cursor={quote(cursor, safe='')}"
                result = json.loads(await _read_response(client, url, 4 * _METADATA_LIMIT))
                if not isinstance(result, dict) or not isinstance(result.get("packages"), list):
                    raise ValueError("Invalid Linggan platform catalog response.")
                total = result.get("total")
                has_more = result.get("hasMore")
                if type(total) is not int or total < 0 or type(has_more) is not bool:
                    raise ValueError("Invalid Linggan platform catalog pagination.")
                objects = result["packages"]
                for package in objects:
                    if not isinstance(package, dict):
                        continue
                    name, version = package.get("name"), package.get("version")
                    if not isinstance(name, str) or not isinstance(version, str):
                        continue
                    platforms = package.get("platforms")
                    if not isinstance(platforms, list) or "workswarm" not in platforms:
                        continue
                    reference = f"{name}@{version}"
                    if len(reference) > 320 or not _PACKAGE_SPEC.fullmatch(reference):
                        continue
                    description = package.get("description")
                    display_name = package.get("displayName")
                    author_name = package.get("authorName")
                    author_account_id = package.get("authorAccountId")
                    labels = package.get("catalogLabels")
                    packages[name] = {
                        "name": name,
                        "version": version,
                        "description": description if isinstance(description, str) else "",
                        "displayName": display_name.strip() if isinstance(display_name, str) else "",
                        "authorName": author_name.strip() if isinstance(author_name, str) else "",
                        "authorAccountId": author_account_id.strip() if isinstance(author_account_id, str) else "",
                        "catalogLabels": [label for label in labels if isinstance(label, str)]
                        if isinstance(labels, list) else [],
                    }
                received += len(objects)
                if not has_more:
                    if received != total:
                        raise ValueError("Linggan platform catalog is incomplete; please retry later.")
                    break
                cursor = result.get("nextCursor")
                if (not objects or received >= total or received >= 10000
                        or not isinstance(cursor, str) or not cursor or cursor in seen_cursors):
                    raise ValueError("Invalid Linggan platform catalog cursor.")
                seen_cursors.add(cursor)
    return sorted(packages.values(), key=lambda package: package["name"])


async def import_plugin_package_from_source(params: dict) -> dict:
    """Accept a local path or a pinned npm reference on the plugin import RPC."""
    from jiuwenswarm.server.runtime import extension_package_manager as packages

    source = params.get("path") if isinstance(params, dict) else None
    if not isinstance(source, str) or not source.startswith(NPM_IMPORT_PREFIX):
        return await packages.import_plugin_package_checked(params)
    with tempfile.TemporaryDirectory(prefix="jiuwenswarm_npm_plugin_") as tmp:
        archive = Path(tmp) / "workswarm.zip"
        linggan = source.startswith(LINGGAN_NPM_IMPORT_PREFIX)
        prefix = LINGGAN_NPM_IMPORT_PREFIX if linggan else NPM_IMPORT_PREFIX
        reference = source.removeprefix(prefix)
        await download_workswarm_zip(reference, archive, linggan=linggan)
        if not linggan:
            return await packages.import_plugin_package_checked({"path": str(archive)})
        name, version = parse_npm_reference(reference)
        return await packages.import_plugin_package_checked(
            {"path": str(archive)},
            origin={"registry": "linggan", "package": name, "version": version},
        )


def local_linggan_packages() -> dict[str, dict]:
    from jiuwenswarm.server.runtime import extension_package_manager as packages

    root = packages.get_local_root(packages._PLUGIN_PACKAGE_KIND)
    return {
        entry["origin"]["package"]: entry
        for entry in packages.read_plugin_marketplace_entries()
        if isinstance(entry.get("origin"), dict)
        and entry["origin"].get("registry") == "linggan" and isinstance(entry["origin"].get("package"), str)
        and isinstance(entry["origin"].get("version"), str) and isinstance(entry.get("id"), str)
        and entry.get("source") == "local" and (root / entry["id"]).is_dir()
    }


async def list_linggan_plugin_cards() -> list[dict]:
    """Join the registry catalog to the current workspace's plugin state."""
    from jiuwenswarm.server.runtime import extension_package_manager as packages

    catalog = await list_linggan_plugins()
    local_packages = local_linggan_packages()
    for package in catalog:
        entry = local_packages.get(package["name"])
        if entry is None:
            continue
        package_id = entry["id"]
        local_version = entry["origin"]["version"]
        installed = bool(entry.get("installed"))
        directory = packages.get_local_root(packages._PLUGIN_PACKAGE_KIND) / package_id
        manifest = packages.read_package_manifest(directory) or {}
        package["local"] = {
            "id": package_id,
            "version": local_version,
            "installed": installed,
            "connection_state": packages._package_connection_state(manifest, installed=installed),
            "update_available": installed and is_npm_upgrade(local_version, package["version"]),
        }
    return catalog

