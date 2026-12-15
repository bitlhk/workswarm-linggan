# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Publish native plugin snapshots through the official npm registry protocol."""

import asyncio
from base64 import b64encode
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import quote

import httpx

from jiuwenswarm.common.plugin_encoding import check_plugin_encoding
from jiuwenswarm.common.plugin_mcp import validate_plugin_mcps
from jiuwenswarm.common.utils import get_builtin_skills_dir
from jiuwenswarm.common.safe_archive import (
    ArchiveLimits,
    collect_archive_files,
    copy_files_digest,
    extract_archive_safely,
    pack_directory_single_root,
)
from jiuwenswarm.common.uag_identity import get_linggan_account_profile
from jiuwenswarm.common.windows_cli_paths import windows_npm_root
from jiuwenswarm.server.runtime import extension_package_manager as packages
from .linggan_publish_auth import publishing_credentials
from .npm_plugin_source import _LINGGAN_REGISTRY, list_linggan_plugins, parse_npm_reference, _read_response


DEFAULT_CATALOG_LABEL = "course-development"


async def _npm(arguments: list[str], *, userconfig: Path) -> str:
    executable = shutil.which("npm")
    if not executable:
        raise ValueError("Node.js and npm are required for Linggan publication")
    if not userconfig.is_file():
        raise ValueError("Temporary publishing authorization is unavailable")
    # Arguments contain no credential, command string, or user-provided registry.
    command = [executable]
    if Path(executable).suffix.lower() == ".cmd":
        launcher = Path(executable)
        root = windows_npm_root()
        if launcher == root / "bin" / "npm.cmd":
            # The managed launcher pins both Node and npm to the same prefix.
            prefix = root / "global"
            node = str(prefix / "node.exe")
        else:
            prefix = launcher.parent
            node = shutil.which("node")
        cli = prefix / "node_modules/npm/bin/npm-cli.js"
        if not node or not Path(node).is_file() or not cli.is_file():
            raise ValueError("Could not locate the Node.js npm CLI")
        command = [node, str(cli)]
    process = await asyncio.create_subprocess_exec(
        *command, *arguments, "--userconfig", str(userconfig), "--registry", _LINGGAN_REGISTRY,
        "--fetch-retries=0", "--fetch-timeout=30000", "--logs-max=0",
        "--cache", str(userconfig.parent / "cache"), cwd=str(userconfig.parent),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=90)
    except (TimeoutError, asyncio.CancelledError):
        process.kill()
        await process.communicate()
        raise
    if process.returncode:
        # npm output may contain credentials or server bodies; never echo it.
        raise ValueError("Registry command failed; check publishing login, permissions and exact version")
    return stdout.decode("utf-8", errors="replace").strip()


def _tarball(metadata: dict, archive: bytes, readme: bytes) -> bytes:
    result = io.BytesIO()
    with gzip.GzipFile(fileobj=result, mode="wb", mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w") as tar:
            for name, body in (
                ("package/package.json", json.dumps(metadata, ensure_ascii=False, sort_keys=True).encode()),
                ("package/workswarm.zip", archive), ("package/README.md", readme),
            ):
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(body), 0o644
                tar.addfile(info, io.BytesIO(body))
    return result.getvalue()


async def _remote_version(name: str, version: str) -> dict | None:
    async with httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=False) as client:
        try:
            body = await _read_response(client, f"{_LINGGAN_REGISTRY}/{quote(name, safe='')}/{version}", 1024 * 1024)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise ValueError(f"Registry metadata returned HTTP {exc.response.status_code}") from None
    payload = json.loads(body)
    if not isinstance(payload, dict) or payload.get("name") != name or payload.get("version") != version:
        raise ValueError("Registry metadata does not match the target")
    return payload


def _source_digest(source: Path) -> str:
    """Hash exactly the publishable material, including additions and removals."""
    limits = ArchiveLimits()
    files, _ = collect_archive_files(source, limits=limits)
    return copy_files_digest(source, files, limits)


def _existing_catalog_labels(record: dict | None, account_id: str) -> list[str]:
    if not record or record.get("authorAccountId") != account_id:
        raise ValueError("Could not verify ownership of the target package")
    return list(record.get("catalogLabels", []))


def _verify_mixed_bindings(snapshot: Path) -> None:
    """Check actual ToolCard names in the worker without invoking tools during publication."""
    worker = get_builtin_skills_dir() / (
        "workswarm-builtin/references/capabilities/plugin-creator/scripts/validate_plugin_hot_load_worker.py"
    )
    try:
        completed = subprocess.run(
            [sys.executable, str(worker), str(snapshot), "--bindings-only"],
            capture_output=True, timeout=120, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("mcps 和工具的名称冲突检查未能完成，停止上传") from None
    try:
        report = json.loads(completed.stdout.splitlines()[-1])
    except (IndexError, ValueError):
        report = None
    if completed.returncode or not isinstance(report, dict) or report.get("status") != "pass":
        raise ValueError("mcps 与本地工具绑定检查失败，请运行 validate_plugin.py 查看冲突或加载错误")


async def upload_plugin(
    package_id: str,
    *,
    publish: bool = False,
    catalog_labels: list[str] | None = None,
) -> dict:
    """Preview or publish a prepared local plugin without bumping its version.

    Args:
        package_id: ID of the prepared local plugin.
        publish: Send the package only when the caller has explicit upload intent.
        catalog_labels: Complete set of requested label IDs. When omitted,
            retain existing labels and include Course Development.
    """
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*[a-z0-9]", package_id):
        raise ValueError("Expected a kebab-case plugin ID")
    if catalog_labels is not None:
        if not isinstance(catalog_labels, list) or not catalog_labels or any(
            not isinstance(label, str) or not label.strip() for label in catalog_labels
        ):
            raise ValueError("Provide a non-empty catalog label ID for each --label")
        catalog_labels = list(dict.fromkeys(label.strip() for label in catalog_labels))
    root = packages.get_local_root(packages._PLUGIN_PACKAGE_KIND).resolve()
    source = root / package_id
    if source.is_symlink() or source.resolve().parent != root:
        raise ValueError("Only local plugin packages can be uploaded")
    check_plugin_encoding(source)
    manifest, native_id = packages.validate_staged_plugin(source)
    if native_id != package_id:
        raise ValueError("Plugin ID does not match its directory")
    profile = await get_linggan_account_profile()
    if not profile or manifest.get("authorAccountId") != profile["id"]:
        raise ValueError("Sign in as the prepared plugin author; prepare a copy for another author")
    publication = manifest.get("linggan")
    if not isinstance(publication, dict) or publication.get("publishMode") not in {"create", "update"}:
        raise ValueError("Run the plugin creator's preparation step before uploading")
    mode = publication["publishMode"]
    name = publication.get("packageName")
    if mode == "create":
        if name:
            raise ValueError("New plugins must not reuse an existing platform package identity")
        name = f"@lg-{profile['id']}/{package_id}"
    if not isinstance(name, str):
        raise ValueError("Missing platform package name")
    version = manifest.get("version")
    name, version = parse_npm_reference(f"{name}@{version}")
    existing_labels: list[str] = []
    if mode == "update":
        catalog = await list_linggan_plugins()
        record = next((item for item in catalog if item["name"] == name), None)
        existing_labels = _existing_catalog_labels(record, profile["id"])
    requested_labels = catalog_labels if catalog_labels is not None else list(
        dict.fromkeys([*existing_labels, DEFAULT_CATALOG_LABEL])
    )
    with tempfile.TemporaryDirectory(prefix="linggan-publish-") as temp:
        stage = Path(temp)
        packed = pack_directory_single_root(source, stage / "workswarm.zip", root_name=package_id)
        # Validate the exact snapshot being sent, rather than the mutable source.
        snapshot = stage / "snapshot"
        snapshot.mkdir()
        extract_archive_safely(stage / "workswarm.zip", snapshot)
        snapshot_root = snapshot / package_id
        check_plugin_encoding(snapshot_root)
        snapshot_manifest, _ = packages.validate_staged_plugin(snapshot_root)
        if snapshot_manifest != manifest:
            raise ValueError("Plugin changed during packing; retry after editing finishes")
        names = validate_plugin_mcps(snapshot_root, snapshot_manifest)
        if names and snapshot_manifest.get("tools"):
            await asyncio.to_thread(_verify_mixed_bindings, snapshot_root)
        source_digest = _source_digest(snapshot_root)
        snapshot_manifest["authorName"] = profile["name"]
        (snapshot_root / "manifest.json").write_text(
            json.dumps(snapshot_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )
        pack_directory_single_root(snapshot_root, stage / "workswarm.zip", root_name=package_id)
        metadata = {
            "name": name, "version": version,
            "description": _text(manifest.get("display_description")),
            "displayName": _text(manifest.get("display_name")),
            "author": profile["name"], "authorName": profile["name"], "authorAccountId": profile["id"],
            "keywords": ["workswarm"], "catalogLabels": requested_labels,
        }
        blob = _tarball(metadata, (stage / "workswarm.zip").read_bytes(), (snapshot_root / "README.md").read_bytes())
        if len(blob) > 32 * 1024 * 1024:
            raise ValueError("npm plugin archive exceeds the 32 MiB download limit")
        integrity = "sha512-" + b64encode(hashlib.sha512(blob).digest()).decode("ascii")
        result = {
            "status": "preview", "packageName": name, "version": version, "publishMode": mode,
            "authorAccountId": profile["id"], "authorName": profile["name"],
            "sha256": hashlib.sha256(blob).hexdigest(), "sizeBytes": len(blob),
            "files": list(packed.files), "excluded": list(packed.excluded),
            "requestedCatalogLabels": requested_labels,
        }
        if not publish:
            return result
        async with publishing_credentials(profile["id"], name) as userconfig:
            username = await _npm(["whoami"], userconfig=userconfig)
            if username != f"studio_{profile['id']}":
                raise ValueError("Publishing account differs from the current Linggan desktop account")
            catalog = await list_linggan_plugins()
            record = next((item for item in catalog if item.get("name") == name), None)
            if mode == "update" and set(_existing_catalog_labels(record, profile["id"])) != set(existing_labels):
                raise ValueError("Catalog labels changed before upload; preview again")
            if mode == "create" and record:
                raise ValueError("Target package already exists; do not silently change create to update")
            # The full npm document also detects package names outside the WorkSwarm catalog.
            async with httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=False) as client:
                async with client.stream("GET", f"{_LINGGAN_REGISTRY}/{quote(name, safe='')}") as response:
                    if response.status_code != 404:
                        if response.status_code != 200:
                            raise ValueError(f"Registry lookup returned HTTP {response.status_code}")
                        if mode == "create":
                            raise ValueError("Target package already exists")
            if await _remote_version(name, version) is not None:
                raise ValueError("This version is already published; create a new local version first")
            current = await get_linggan_account_profile()
            if not current or current["id"] != profile["id"]:
                raise ValueError("Linggan account changed before upload")
            if _source_digest(source) != source_digest:
                raise ValueError("Plugin changed before upload; retry after editing finishes")
            archive = stage / "plugin.tgz"
            archive.write_bytes(blob)
            try:
                await _npm(["publish", str(archive), "--ignore-scripts", "--access", "public"], userconfig=userconfig)
            except (ValueError, TimeoutError):
                # The registry may have committed before a response was lost. Verify
                # once by immutable content and never retry the mutation automatically.
                pass
            try:
                remote = await _remote_version(name, version)
            except (ValueError, httpx.HTTPError):
                remote = None
            dist = remote.get("dist") if remote else None
            if not isinstance(dist, dict) or dist.get("integrity") != integrity:
                return {**result, "status": "unknown", "message": "Upload outcome could not be verified; check the registry before retrying"}
            result["status"] = "published"
            try:
                linked = _record_published(source, manifest, publication, profile, name, version, package_id, source_digest)
            except (OSError, ValueError):
                # A local write failure cannot undo an independently verified publish.
                linked = False
            try:
                catalog = await list_linggan_plugins()
                labels = next(
                    (item["catalogLabels"] for item in catalog if item["name"] == name and item["version"] == version),
                    [],
                )
            except (ValueError, RuntimeError, httpx.HTTPError, TimeoutError):
                labels = []
            if all(label in labels for label in requested_labels):
                result.update({"catalogLabelsApplied": True, "catalogLabels": labels})
            else:
                result.update({
                    "catalogLabelsApplied": False,
                    "catalogLabelError": (
                        "Package published with catalogLabels. Catalog labels are unconfirmed for this version. "
                        "Refresh the catalog later. Do not assign labels separately or republish."
                    ),
                })
            return {**result, "localMetadataUpdated": linked}


def _record_published(
    source: Path, manifest: dict, publication: dict, profile: dict, name: str, version: str, package_id: str,
    source_digest: str,
) -> bool:
    # Do not overwrite concurrent edits after the network operation.
    if packages.read_package_manifest(source) != manifest or _source_digest(source) != source_digest:
        return False
    manifest["linggan"] = {**publication, "publishMode": "update", "packageName": name}
    manifest["authorName"] = profile["name"]
    (source / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    from jiuwenswarm.server.runtime.plugin_package_lifecycle import package_fingerprint

    existing = next((item for item in packages.read_plugin_marketplace_entries() if item.get("id") == package_id), {})
    packages.upsert_plugin_marketplace_entry(
        package_id, installed=bool(existing.get("installed")), source="local",
        origin={"registry": "linggan", "package": name, "version": version, "fingerprint": package_fingerprint(source)},
    )
    return True


def _text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return str(value.get("zh") or value.get("en") or "")
    return ""
