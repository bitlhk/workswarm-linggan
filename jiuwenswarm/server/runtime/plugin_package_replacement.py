"""Safely replace installed plugin contents with a staged release."""

from __future__ import annotations

import base64
import binascii
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
from contextlib import AsyncExitStack
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from jiuwenswarm.server.runtime.marketplace.hub_asset_port import HubAssetQuery, create_default_hub_asset_port
from jiuwenswarm.server.runtime.marketplace.hub_install_state import HubInstallStateStore
from jiuwenswarm.server.runtime.plugin_package_lifecycle import (
    PluginPackageBusy,
    package_fingerprint,
    replace_plugin,
)

_NTFS_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.3, 0.4)
_WINDOWS_RETRYABLE_WINERRORS = frozenset({5, 32})


def _is_retryable_fs_error(exc: OSError) -> bool:
    winerror = getattr(exc, "winerror", None)
    if winerror in _WINDOWS_RETRYABLE_WINERRORS:
        return True
    return isinstance(exc, PermissionError) or exc.errno in (errno.EACCES, errno.EPERM)


def _replace_path_retry(src: Path, dst: Path) -> None:
    """Replace ``dst`` with ``src`` using exponential backoff for Windows NTFS contention."""
    for attempt, delay in enumerate(_NTFS_RETRY_DELAYS):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            if not _is_retryable_fs_error(exc):
                raise
            if attempt == len(_NTFS_RETRY_DELAYS) - 1:
                raise
            time.sleep(delay)
    os.replace(src, dst)


def _clear_readonly_and_retry(func: Callable[..., Any], path: str, exc: BaseException) -> None:
    if isinstance(exc, OSError) and _is_retryable_fs_error(exc):
        try:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
        func(path)
        return
    raise exc


def _rmtree_robust(path: Path, *, ignore_errors: bool = False) -> None:
    """Remove a directory tree with read-only bit clearing and Windows NTFS retry."""
    if not path.exists() and not path.is_symlink():
        return
    last_exc: OSError | None = None
    for attempt, delay in enumerate(_NTFS_RETRY_DELAYS):
        try:
            shutil.rmtree(path, onexc=_clear_readonly_and_retry)
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            last_exc = exc
            if not _is_retryable_fs_error(exc) or attempt == len(_NTFS_RETRY_DELAYS) - 1:
                break
            time.sleep(delay)
    if ignore_errors:
        shutil.rmtree(path, ignore_errors=True)
        return
    if last_exc is not None:
        raise last_exc


def _restore_file(path: Path, content: bytes | None) -> None:
    if content is None:
        path.unlink(missing_ok=True)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(content)
    try:
        _replace_path_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


async def _replace_staged_plugin(
    destination: Path,
    staged: Path,
    *,
    is_current: Callable[[], bool],
    commit: Callable[[], None],
    metadata_paths: tuple[Path, ...],
    before_replace: Any,
) -> tuple[bool, dict]:
    package_id = destination.name
    stale = {"error": "Local plugin changed; refresh and retry", "error_code": "PLUGIN_REPLACEMENT_STALE"}
    try:
        with replace_plugin(package_id):
            if not is_current():
                return False, stale
            async with AsyncExitStack() as live_rollback:
                if before_replace is not None:
                    restore = await before_replace(package_id)
                    if restore is not None:
                        live_rollback.push_async_callback(restore)
                if not is_current():
                    return False, stale
                snapshots = {path: path.read_bytes() if path.is_file() else None for path in metadata_paths}
                # Keep the backup on disk if restoring it fails.
                backup_parent = Path(tempfile.mkdtemp(prefix=".plugin-previous-", dir=destination.parent))
                backup = backup_parent / package_id
                try:
                    _replace_path_retry(destination, backup)
                    try:
                        _replace_path_retry(staged, destination)
                        commit()
                    except BaseException:
                        if destination.exists():
                            _rmtree_robust(destination)
                        _replace_path_retry(backup, destination)
                        for path, content in snapshots.items():
                            _restore_file(path, content)
                        raise
                    live_rollback.pop_all()
                    _rmtree_robust(backup, ignore_errors=True)
                finally:
                    if not backup.exists():
                        try:
                            backup_parent.rmdir()
                        except OSError:
                            pass
    except PluginPackageBusy:
        return False, {"error": "Plugin is executing or closing; retry when idle",
                       "error_code": "PLUGIN_REPLACEMENT_BUSY"}
    return True, {"id": package_id, "replaced": True}


async def update_linggan_plugin(params: dict, *, before_replace: Any = None) -> tuple[bool, dict]:
    """Replace an installed, unmodified Linggan plugin with a pinned newer release."""
    from jiuwenswarm.server.runtime import extension_package_manager as catalog
    from jiuwenswarm.server.runtime.marketplace.npm_plugin_source import download_workswarm_zip, is_npm_upgrade

    kind = "plugin_packages"
    package_id = catalog.lifecycle_package_id(params, "plugin")
    name = params.get("linggan_package")
    current_version = params.get("linggan_current_version")
    target_version = params.get("linggan_version")
    if not all(isinstance(value, str) for value in (name, current_version, target_version)):
        raise ValueError("A Linggan package and pinned current/target versions are required")
    if not is_npm_upgrade(current_version, target_version):
        raise ValueError("The selected Linggan release is not newer than the installed version")

    destination = catalog.get_local_root(kind) / package_id
    entry = catalog._linggan_local_packages().get(name)
    if not entry or entry["id"] != package_id or not entry.get("installed"):
        raise ValueError("The installed plugin has no matching Linggan origin")
    catalog.assert_no_symlinks(destination)
    origin = entry["origin"]
    if origin["version"] != current_version:
        return False, {"error": "The installed version changed; refresh and retry",
                       "error_code": "PLUGIN_REPLACEMENT_STALE"}

    def is_current() -> bool:
        return (catalog._linggan_local_packages().get(name) == entry
                and package_fingerprint(destination) == origin.get("fingerprint"))

    if not is_current():
        return False, {"error": "The local plugin has been modified", "error_code": "PLUGIN_LINGGAN_LOCAL_MODIFIED"}

    with tempfile.TemporaryDirectory(prefix=".linggan-update-", dir=destination.parent) as temporary:
        staging = Path(temporary)
        archive = staging / "workswarm.zip"
        await download_workswarm_zip(f"{name}@{target_version}", archive, linggan=True)
        unpacked = staging / "contents"
        catalog._extract_archive(archive, unpacked)
        staged = catalog._find_package_root(unpacked, "plugin")
        manifest, staged_id = catalog.validate_linggan_plugin(staged)
        if staged_id != package_id:
            raise ValueError("The Linggan release has a different WorkSwarm plugin ID")
        connectors = catalog._connector_names_from_manifest(manifest)
        pending = catalog.unready_connectors(connectors)
        if pending:
            return False, {"error": "Plugin connectors are not ready", "pending_connectors": pending}
        new_origin = {**origin, "version": target_version, "fingerprint": package_fingerprint(staged)}

        def commit() -> None:
            if catalog.unready_connectors(connectors):
                raise RuntimeError("Plugin dependencies changed during replacement")
            catalog.upsert_plugin_marketplace_entry(package_id, installed=True, origin=new_origin)

        return await _replace_staged_plugin(
            destination, staged, is_current=is_current, commit=commit,
            metadata_paths=(catalog.marketplace_path(kind),), before_replace=before_replace,
        )


async def handle_local_conflict(
    params: dict, *, hub_port: Any = None, downloader: Any = None, before_replace: Any = None,
) -> tuple[bool, dict] | None:
    """Return None for ordinary installs, or an explicit conflict/replacement result."""
    from jiuwenswarm.server.runtime import extension_package_manager as catalog

    kind = "plugin_packages"
    asset_id = catalog.lifecycle_package_id(params, "plugin")
    store = catalog.hub_install_state_store(kind)
    if store.get(asset_id) or store.get_by_package_id(asset_id):
        return None
    root = catalog.get_local_root(kind)
    if not root.is_dir() or not any(root.iterdir()):
        return None
    # A local-id request is an ordinary install of an imported package.
    if (root / asset_id).is_dir() and not params.get("replace_local") and not params.get("from_hub"):
        return None
    port = hub_port or create_default_hub_asset_port()
    detail = await port.query_asset(HubAssetQuery(kind="plugin", asset_id=asset_id))
    if detail.kind != "plugin" or detail.asset_id != asset_id:
        raise ValueError("Hub plugin identity mismatch")
    package_id = catalog.reject_package_name(detail.package_name, "plugin")
    destination = root / package_id
    manifest = catalog.read_package_manifest(destination)
    if not destination.is_dir() or manifest is None or manifest.get("id") != package_id:
        return None
    if store.get_by_package_id(package_id) is not None:
        return None
    catalog.assert_no_symlinks(destination)
    fingerprint = package_fingerprint(destination)
    conflict = {
        "package_id": package_id, "local_version": str(manifest.get("version") or ""),
        "hub_version": detail.version, "local_fingerprint": fingerprint,
    }
    if params.get("replace_local") is not True or params.get("local_fingerprint") != fingerprint:
        return False, {
            "error": "A local plugin already exists; confirm replacement",
            "error_code": "PLUGIN_LOCAL_CONFLICT", "conflict": conflict,
        }

    # Download and validate first. No live files or install records change here.
    with tempfile.TemporaryDirectory(prefix=".plugin-replacement-", dir=root) as temporary:
        staging = Path(temporary)
        prepared_id = await catalog.prepare_hub_equipment(
            kind, asset_id, hub_port=port, downloader=downloader, staging_root=staging,
        )
        if prepared_id != package_id:
            raise ValueError("Hub plugin identity changed during replacement")
        staged = staging / package_id
        staged_manifest = catalog.read_package_manifest(staged) or {}
        connectors = catalog.parse_manifest_connector_names(
            staged_manifest, kind_label="plugin", package_name=package_id,
        )
        pending = catalog.unready_connectors(connectors)
        if pending:
            return False, {"error": "Plugin connectors are not ready", "pending_connectors": pending}
        record = HubInstallStateStore(staging).get(asset_id)
        if record is None:
            raise ValueError("Staged plugin is missing Hub provenance")
        def is_current() -> bool:
            return (store.get_by_package_id(package_id) is None and destination.is_dir()
                    and package_fingerprint(destination) == fingerprint)

        def commit() -> None:
            ok, _ = catalog.install_equipment_gated(kind, {"id": package_id})
            if not ok:
                raise RuntimeError("Plugin dependencies changed during replacement")
            store.upsert(record)
            catalog.upsert_plugin_marketplace_entry(package_id, installed=True, source="hub")

        return await _replace_staged_plugin(
            destination, staged, is_current=is_current, commit=commit,
            metadata_paths=(store.path, catalog.marketplace_path(kind)), before_replace=before_replace,
        )


LOCAL_REPLACE_HANDLER_VERSION = "local-replace-v1"


def _parse_semver(version: str | None) -> tuple[int, int, int] | None:
    if not isinstance(version, str):
        return None
    match = re.fullmatch(r"\s*v?(\d+)\.(\d+)\.(\d+)\s*", version)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def _next_monotonic_version(current_version: str | None, highest_allocated: str | None = None) -> str:
    candidates = [
        parsed
        for parsed in (_parse_semver(current_version), _parse_semver(highest_allocated))
        if parsed is not None
    ]
    if not candidates:
        return "1.0.1"
    major, minor, patch = max(candidates)
    return f"{major}.{minor}.{patch + 1}"


def _safe_candidate_relpath(raw: str) -> str:
    if not isinstance(raw, str) or not raw.strip() or "\\" in raw:
        raise ValueError(f"Invalid candidate path: {raw!r}")
    pure = PurePosixPath(raw)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise ValueError(f"Unsafe candidate path: {raw!r}")
    normalized = pure.as_posix()
    if normalized == "manifest.json":
        raise ValueError("Candidate patch must not overwrite manifest.json directly")
    return normalized


async def handle_local_plugin_upgrade(
    params: dict,
    *,
    before_replace: Any = None,
    assert_idle: Any = None,
) -> tuple[bool, dict]:
    """Local plugin preflight, atomic upgrade with backup, and rollback without self-deadlock."""
    from jiuwenswarm.server.runtime import extension_package_manager as catalog

    action = str(params.get("local_replace_action") or "").strip().lower()
    if action == "probe":
        return True, {"handler_version": LOCAL_REPLACE_HANDLER_VERSION}

    kind = "plugin_packages"
    try:
        package_id = catalog.lifecycle_package_id(params, "plugin")
    except ValueError as exc:
        return False, {"error": str(exc), "error_code": "TARGET_NOT_PLUGIN"}

    destination = catalog.get_local_root(kind) / package_id
    manifest = catalog.read_package_manifest(destination)
    if not destination.is_dir() or manifest is None or manifest.get("package_type") != "plugin":
        return False, {
            "error": f"目标不是已安装的本机 WorkSwarm 插件: {package_id}",
            "error_code": "TARGET_NOT_PLUGIN",
        }
    catalog.assert_no_symlinks(destination)
    current_version = catalog.read_manifest_version(destination) or str(manifest.get("version") or "0.0.0")
    current_fingerprint = package_fingerprint(destination)
    highest_allocated = params.get("highest_allocated_version")
    next_version = _next_monotonic_version(current_version, highest_allocated)

    if action in ("preflight", "preview"):
        baseline_fp = params.get("baseline_plugin_fingerprint")
        if isinstance(baseline_fp, str) and baseline_fp and current_fingerprint != baseline_fp:
            return False, {
                "error": "Local plugin changed; refresh and retry",
                "error_code": "PLUGIN_REPLACEMENT_STALE",
                "current_fingerprint": current_fingerprint,
                "expected_fingerprint": baseline_fp,
                "current_version": current_version,
            }
        try:
            with replace_plugin(package_id):
                if assert_idle is not None:
                    assert_idle(package_id)
        except PluginPackageBusy:
            return False, {
                "error": "Plugin is executing or closing; retry when idle",
                "error_code": "PLUGIN_REPLACEMENT_BUSY",
            }
        return True, {
            "package_id": package_id,
            "plugin_dir": str(destination),
            "current_version": current_version,
            "next_version": next_version,
            "current_fingerprint": current_fingerprint,
            "idle": True,
            "handler_version": LOCAL_REPLACE_HANDLER_VERSION,
        }

    if action == "apply":
        return await _apply_local_plugin_upgrade(
            catalog=catalog,
            kind=kind,
            package_id=package_id,
            destination=destination,
            current_version=current_version,
            current_fingerprint=current_fingerprint,
            next_version=next_version,
            params=params,
            before_replace=before_replace,
            assert_idle=assert_idle,
        )

    if action == "rollback":
        return await _rollback_local_plugin_upgrade(
            catalog=catalog,
            kind=kind,
            package_id=package_id,
            destination=destination,
            current_fingerprint=current_fingerprint,
            params=params,
            before_replace=before_replace,
            assert_idle=assert_idle,
        )

    return False, {"error": f"Unsupported local_replace_action: {action!r}", "error_code": "UNSUPPORTED_ACTION"}


async def _apply_local_plugin_upgrade(
    *,
    catalog: Any,
    kind: str,
    package_id: str,
    destination: Path,
    current_version: str,
    current_fingerprint: str,
    next_version: str,
    params: dict,
    before_replace: Any,
    assert_idle: Any,
) -> tuple[bool, dict]:
    baseline_fp = params.get("baseline_plugin_fingerprint")
    if not isinstance(baseline_fp, str) or not baseline_fp:
        return False, {"error": "baseline_plugin_fingerprint is required", "error_code": "PLUGIN_REPLACEMENT_STALE"}
    if current_fingerprint != baseline_fp:
        return False, {
            "error": "Local plugin changed; refresh and retry",
            "error_code": "PLUGIN_REPLACEMENT_STALE",
            "current_fingerprint": current_fingerprint,
            "expected_fingerprint": baseline_fp,
        }
    candidate_files = params.get("candidate_files")
    if not isinstance(candidate_files, dict) or not candidate_files:
        return False, {"error": "candidate_files must be a non-empty mapping", "error_code": "PATCH_INVALID"}
    backup_id = str(params.get("backup_id") or "").strip()
    raw_backup_dir = params.get("backup_dir")
    if not backup_id or not isinstance(raw_backup_dir, str) or not Path(raw_backup_dir).is_absolute():
        return False, {"error": "backup_id and absolute backup_dir are required", "error_code": "BACKUP_INVALID"}
    backup_root = Path(raw_backup_dir)
    target_version = str(params.get("target_version") or "").strip() or next_version
    if _parse_semver(target_version) is not None and _parse_semver(next_version) is not None:
        if _parse_semver(target_version) < _parse_semver(next_version):
            target_version = next_version

    with tempfile.TemporaryDirectory(prefix=".local-upgrade-", dir=destination.parent) as temporary:
        staged = Path(temporary) / package_id
        shutil.copytree(destination, staged)
        applied_files: list[dict[str, Any]] = []
        for raw_rel, spec in candidate_files.items():
            try:
                rel = _safe_candidate_relpath(raw_rel)
            except ValueError as exc:
                return False, {"error": str(exc), "error_code": "PATCH_INVALID"}
            if not isinstance(spec, dict):
                return False, {"error": f"Invalid file spec for {rel}", "error_code": "PATCH_INVALID"}
            target_file = (staged / rel).resolve()
            if not target_file.is_relative_to(staged.resolve()) or not target_file.is_file() or target_file.is_symlink():
                return False, {"error": f"Target file not found in plugin: {rel}", "error_code": "PATCH_INVALID"}
            before_sha = spec.get("before_sha256")
            after_sha = spec.get("after_sha256")
            encoded = spec.get("content_base64")
            if not all(isinstance(v, str) and v for v in (before_sha, after_sha, encoded)):
                return False, {"error": f"Incomplete file spec for {rel}", "error_code": "PATCH_INVALID"}
            actual_before = hashlib.sha256(target_file.read_bytes()).hexdigest()
            if actual_before != before_sha:
                return False, {
                    "error": f"Plugin file changed since baseline: {rel}",
                    "error_code": "PLUGIN_REPLACEMENT_STALE",
                }
            try:
                new_bytes = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error):
                return False, {"error": f"Invalid base64 payload for {rel}", "error_code": "PATCH_INVALID"}
            if hashlib.sha256(new_bytes).hexdigest() != after_sha:
                return False, {"error": f"Candidate hash mismatch for {rel}", "error_code": "PATCH_INVALID"}
            target_file.write_bytes(new_bytes)
            applied_files.append({"path": rel, "before_sha256": before_sha, "after_sha256": after_sha})

        staged_manifest = catalog.read_package_manifest(staged)
        if staged_manifest is None:
            return False, {"error": "Staged manifest missing", "error_code": "PATCH_INVALID"}
        staged_manifest["version"] = target_version
        (staged / "manifest.json").write_text(
            json.dumps(staged_manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        new_fingerprint = package_fingerprint(staged)

        def is_current() -> bool:
            return destination.is_dir() and package_fingerprint(destination) == baseline_fp

        async def locked_before_replace(pid: str) -> Any:
            # Runs inside _replace_staged_plugin's sole replace_plugin lock (never double-lock).
            if assert_idle is not None:
                assert_idle(pid)
            backup_root.mkdir(mode=0o700, parents=True, exist_ok=True)
            backup_pkg = backup_root / "package"
            if backup_pkg.exists():
                _rmtree_robust(backup_pkg)
            shutil.copytree(destination, backup_pkg)
            meta = {
                "schema_version": 1,
                "backup_id": backup_id,
                "plugin_id": package_id,
                "version": current_version,
                "fingerprint": baseline_fp,
                "created_at": time.time(),
            }
            (backup_root / "backup-meta.json").write_text(
                json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            if before_replace is not None:
                return await before_replace(pid)
            return None

        def commit() -> None:
            catalog.upsert_plugin_marketplace_entry(package_id, installed=True, source="local")

        try:
            ok, result = await _replace_staged_plugin(
                destination,
                staged,
                is_current=is_current,
                commit=commit,
                metadata_paths=(catalog.marketplace_path(kind),),
                before_replace=locked_before_replace,
            )
        except Exception as exc:
            return False, {
                "error": f"Upgrade failed and rolled back: {exc}",
                "error_code": "UPGRADE_FAILED_ROLLED_BACK",
                "state": "upgrade_failed_rolled_back",
            }
        if not ok:
            return False, result
        return True, {
            "id": package_id,
            "replaced": True,
            "state": "installed_pending_reload",
            "previous_version": current_version,
            "new_version": target_version,
            "previous_fingerprint": baseline_fp,
            "new_fingerprint": new_fingerprint,
            "backup_id": backup_id,
            "backup_dir": str(backup_root),
            "applied_files": applied_files,
            "live_unload_confirmed": True,
            "applied_at": time.time(),
            "handler_version": LOCAL_REPLACE_HANDLER_VERSION,
        }


async def _rollback_local_plugin_upgrade(
    *,
    catalog: Any,
    kind: str,
    package_id: str,
    destination: Path,
    current_fingerprint: str,
    params: dict,
    before_replace: Any,
    assert_idle: Any,
) -> tuple[bool, dict]:
    backup_id = str(params.get("backup_id") or "").strip()
    raw_backup_dir = params.get("backup_dir")
    expected_backup_fp = params.get("expected_backup_fingerprint")
    if (
        not backup_id
        or not isinstance(raw_backup_dir, str)
        or not Path(raw_backup_dir).is_absolute()
        or not isinstance(expected_backup_fp, str)
        or not expected_backup_fp
    ):
        return False, {"error": "Invalid rollback backup parameters", "error_code": "BACKUP_INVALID"}
    backup_root = Path(raw_backup_dir)
    backup_pkg = backup_root / "package"
    if not backup_pkg.is_dir():
        return False, {"error": "Backup package directory missing", "error_code": "BACKUP_MISSING"}
    catalog.assert_no_symlinks(backup_pkg)
    if package_fingerprint(backup_pkg) != expected_backup_fp:
        return False, {"error": "Backup fingerprint mismatch", "error_code": "BACKUP_CORRUPT"}
    expected_installed_fp = params.get("expected_installed_fingerprint")
    if isinstance(expected_installed_fp, str) and expected_installed_fp and current_fingerprint != expected_installed_fp:
        return False, {
            "error": "Local plugin changed since upgrade; refresh before rollback",
            "error_code": "PLUGIN_REPLACEMENT_STALE",
            "current_fingerprint": current_fingerprint,
        }
    restored_version = catalog.read_manifest_version(backup_pkg)

    with tempfile.TemporaryDirectory(prefix=".local-rollback-", dir=destination.parent) as temporary:
        staged = Path(temporary) / package_id
        shutil.copytree(backup_pkg, staged)

        def is_current() -> bool:
            if isinstance(expected_installed_fp, str) and expected_installed_fp:
                return destination.is_dir() and package_fingerprint(destination) == expected_installed_fp
            return destination.is_dir()

        async def locked_before_rollback(pid: str) -> Any:
            if assert_idle is not None:
                assert_idle(pid)
            if before_replace is not None:
                return await before_replace(pid)
            return None

        def commit_rollback() -> None:
            catalog.upsert_plugin_marketplace_entry(package_id, installed=True, source="local")

        try:
            ok, result = await _replace_staged_plugin(
                destination,
                staged,
                is_current=is_current,
                commit=commit_rollback,
                metadata_paths=(catalog.marketplace_path(kind),),
                before_replace=locked_before_rollback,
            )
        except Exception as exc:
            disk_fp = package_fingerprint(destination) if destination.is_dir() else None
            return False, {
                "error": f"Rollback failed: {exc}",
                "error_code": "ROLLBACK_INCOMPLETE",
                "state": "rollback_incomplete",
                "backup_dir": str(backup_root),
                "current_fingerprint": disk_fp,
            }
        if not ok:
            return False, result
        return True, {
            "id": package_id,
            "rolled_back": True,
            "state": "rolled_back_pending_reload",
            "restored_version": restored_version,
            "restored_fingerprint": expected_backup_fp,
            "backup_id": backup_id,
            "live_unload_confirmed": True,
            "rolled_back_at": time.time(),
            "handler_version": LOCAL_REPLACE_HANDLER_VERSION,
        }
