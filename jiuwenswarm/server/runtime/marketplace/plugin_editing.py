# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Prepare local plugin editing targets using the verified Linggan account."""

import json
from pathlib import Path
import re
import shutil
from uuid import uuid4

from jiuwenswarm.common.plugin_encoding import check_plugin_encoding, decode_plugin_text
from jiuwenswarm.common.uag_identity import get_linggan_account_profile
from jiuwenswarm.server.runtime import extension_package_manager as packages
from jiuwenswarm.server.runtime.marketplace.npm_plugin_source import list_linggan_plugins, parse_npm_reference


_ID = re.compile(r"[a-z0-9][a-z0-9-]*[a-z0-9]")


def _write_manifest(path: Path, manifest: dict) -> None:
    (path / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _check_copy_tree(source: Path) -> None:
    # Never follow package links into unrelated user files during a fork.
    for child in source.rglob("*"):
        info = child.lstat()
        if child.is_symlink() or getattr(info, "st_reparse_tag", 0):
            raise ValueError("Plugin copies cannot contain symlinks or directory junctions")


async def prepare_plugin_edit(
    package_id: str,
    *,
    mode: str = "update",
    new_id: str | None = None,
) -> dict:
    """Return a writable target and publication metadata without registering it.

    Args:
        package_id: Existing plugin ID; create is called after scaffold initialization.
        mode: Original creator intent, either create or update.
        new_id: Optional explicit ID for an independent copy.

    Returns:
        Target path, identity, clone status, and the required registration mode.
    """
    if mode not in {"create", "update"} or not _ID.fullmatch(package_id):
        raise ValueError("Expected create/update and a kebab-case plugin ID")
    # Read legacy metadata without changing the source before ownership is known.
    source = packages._find_package_dir(
        package_id, kind=packages._PLUGIN_PACKAGE_KIND, kind_label="plugin",
    ).resolve()
    local_root = packages.get_local_root(packages._PLUGIN_PACKAGE_KIND).resolve()
    manifest_path = source / "manifest.json"
    if not manifest_path.is_file() or manifest_path.is_symlink():
        raise ValueError("Expected a regular plugin manifest.json")
    original = manifest_path.read_bytes()
    text, _ = decode_plugin_text(original, "manifest.json")
    manifest = json.loads(text)
    if not isinstance(manifest, dict) or manifest.get("id") != package_id:
        raise ValueError("Plugin manifest identity does not match its directory")
    if manifest.get("package_type") != "plugin":
        raise ValueError("Expected package_type plugin in manifest.json")
    # The native Windows resolver uses extended-length paths (\\?\), while
    # workspace roots can use ordinary paths. Compare directory identity.
    local = local_root.is_dir() and source.parent.samefile(local_root)
    entries = packages.read_plugin_marketplace_entries()
    entry = next((item for item in entries if item.get("id") == package_id), {})
    origin = entry.get("origin")
    linked = isinstance(origin, dict) and origin.get("registry") == "linggan"
    profile = await get_linggan_account_profile()
    if not profile:
        raise ValueError("Sign in to Linggan before preparing plugin publication metadata")
    account_id, author_name = profile["id"], profile["name"]
    recorded_author = manifest.get("authorAccountId")
    recorded_author = recorded_author.strip() if isinstance(recorded_author, str) else ""
    if mode == "create" and (not local or linked or new_id or recorded_author and recorded_author != account_id):
        raise ValueError("Create preparation requires a new local scaffold without an existing Linggan origin")

    source_info = {"pluginId": package_id, "version": str(manifest.get("version", ""))}
    other_author = bool(recorded_author and recorded_author != account_id)
    if linked:
        package_name, imported_version = parse_npm_reference(f"{origin.get('package', '')}@{origin.get('version', '')}")
        catalog = await list_linggan_plugins()
        record = next((item for item in catalog if item.get("name") == package_name), None)
        owner = record.get("authorAccountId") if record else None
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("Could not verify the source plugin author; no files were changed")
        other_author = owner.strip() != account_id
        source_info.update({"registry": "linggan", "packageName": package_name, "version": imported_version})
        current_profile = await get_linggan_account_profile()
        if not current_profile or current_profile["id"] != account_id:
            raise ValueError("Linggan account changed during preparation; retry with the current login")
        author_name = current_profile["name"]

    if manifest_path.read_bytes() != original:
        raise ValueError("Plugin manifest changed during preparation; retry without overwriting it")

    cloned = mode == "update" and (other_author or not local or new_id is not None)
    target_id = package_id
    target = source
    if cloned:
        target_id = new_id or f"{package_id}-copy-{uuid4().hex[:8]}"
        if not _ID.fullmatch(target_id):
            raise ValueError("Copy ID must be kebab-case")
        target = local_root / target_id
        built_in = local_root.parent / "built_in" / target_id
        if target.exists() or built_in.exists() or any(item.get("id") == target_id for item in entries):
            raise ValueError("Copy ID already exists; choose a different ID")
        _check_copy_tree(source)
        local_root.mkdir(parents=True, exist_ok=True)
        target.mkdir()
        try:
            shutil.copytree(source, target, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__", ".git", ".state", ".env"))
            conversions = check_plugin_encoding(target, normalize=True)
            manifest["id"] = target_id
            manifest["name"] = target_id
            manifest["source"] = "local"
            manifest["version"] = "1.0.0"
            manifest["default_enabled"] = False
            display = manifest.get("display_name")
            if isinstance(display, dict):
                for language, suffix in [("zh", "（副本）"), ("en", " (Copy)")]:
                    if isinstance(display.get(language), str):
                        display[language] += suffix
            _set_metadata(manifest, account_id, author_name, publish_mode="create", source_info=source_info)
            _write_manifest(target, manifest)
            readme = target / "README.md"
            with readme.open("a", encoding="utf-8") as handle:
                handle.write(f"\n\n## Source\n\nDerived from {source_info.get('packageName', package_id)}"
                             f"@{source_info['version']}; original plugin ID: {package_id}.\n")
        except BaseException:
            # The directory was exclusively created above; never remove a source or pre-existing target.
            if target.resolve().parent == local_root and target.name == target_id:
                shutil.rmtree(target)
            raise
    else:
        conversions = check_plugin_encoding(target, normalize=True)
        publication_mode = "update" if linked else "create"
        _set_metadata(manifest, account_id, author_name, publish_mode=publication_mode,
                      package_name=origin["package"] if linked else "")
        _write_manifest(target, manifest)

    return {
        "mode": mode,
        "registrationMode": "create" if mode == "create" or cloned else "update",
        "cloned": cloned,
        "id": target_id,
        "path": str(target),
        "version": manifest.get("version"),
        "authorAccountId": account_id,
        "authorName": author_name,
        "publication": manifest["linggan"],
        "encodingConversions": conversions,
    }


def _set_metadata(
    manifest: dict,
    account_id: str,
    author_name: str,
    *,
    publish_mode: str,
    package_name: str = "",
    source_info: dict | None = None,
) -> None:
    previous = manifest.get("linggan")
    previous_source = previous.get("derivedFrom") if isinstance(previous, dict) else None
    manifest["authorAccountId"] = account_id
    manifest["authorName"] = author_name
    manifest["linggan"] = {"publishMode": publish_mode, "packageName": package_name}
    if source_info is not None:
        manifest["linggan"]["derivedFrom"] = source_info
    elif isinstance(previous_source, dict):
        manifest["linggan"]["derivedFrom"] = previous_source
