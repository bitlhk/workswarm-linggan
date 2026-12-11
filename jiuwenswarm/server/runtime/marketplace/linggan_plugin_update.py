"""Acquire Linggan releases and reuse the native plugin replacement transaction."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from jiuwenswarm.server.runtime.plugin_package_lifecycle import package_fingerprint
from jiuwenswarm.server.runtime.plugin_package_replacement import _replace_staged_plugin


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
    from jiuwenswarm.server.runtime.marketplace.npm_plugin_source import local_linggan_packages

    entry = local_linggan_packages().get(name)
    if not entry or entry["id"] != package_id or not entry.get("installed"):
        raise ValueError("The installed plugin has no matching Linggan origin")
    catalog.assert_no_symlinks(destination)
    origin = entry["origin"]
    if origin["version"] != current_version:
        return False, {"error": "The installed version changed; refresh and retry",
                       "error_code": "PLUGIN_REPLACEMENT_STALE"}

    def is_current() -> bool:
        return (local_linggan_packages().get(name) == entry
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
