"""Exercise publication with real archives and an isolated fake npm registry."""

from contextlib import asynccontextmanager
from base64 import b64encode
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile
from unittest.mock import AsyncMock
import zipfile

import httpx
import pytest

from jiuwenswarm.common.utils import get_builtin_skills_dir
from jiuwenswarm.server.runtime.marketplace import linggan_plugin_publish as publishing
from jiuwenswarm.server.runtime.marketplace.npm_plugin_source import _extract_zip, list_linggan_plugins


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / "plugin_packages" / "local"
    source = root / "wealth-test"
    source.mkdir(parents=True)
    manifest = {
        "id": "wealth-test", "name": "wealth-test", "version": "1.0.0", "source": "local",
        "package_type": "plugin", "authorAccountId": "724", "authorName": "Old Name",
        "display_name": {"zh": "财富测试", "en": "Wealth Test"},
        "display_description": {"zh": "测试插件", "en": "Test plugin"},
        "skills": [{"dir": "./skills/probe", "mode": "all"}],
        "linggan": {"publishMode": "create", "packageName": "", "derivedFrom": {"pluginId": "original"}},
    }
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (source / "README.md").write_text("# Test plugin\n", encoding="utf-8")
    skill = source / "skills/probe"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: probe\ndescription: Test\n---\nReply PROBE_OK\n", encoding="utf-8")
    (source / ".env").write_text("PRIVATE=not-for-upload", encoding="utf-8")
    monkeypatch.setattr(publishing.packages, "get_local_root", lambda kind: root)
    profile = AsyncMock(return_value={"id": "724", "name": "Current Name"})
    monkeypatch.setattr(publishing, "get_linggan_account_profile", profile)
    entries = [{"id": "wealth-test", "installed": True, "source": "local"}]
    monkeypatch.setattr(publishing.packages, "read_plugin_marketplace_entries", lambda: entries)
    saved = []
    monkeypatch.setattr(publishing.packages, "upsert_plugin_marketplace_entry", lambda *args, **kwargs: saved.append((args, kwargs)))
    state = {"remote": None, "package_exists": False, "calls": [], "blob": None, "configs": [], "authorizations": 0}
    state["catalog"] = AsyncMock(side_effect=lambda: [state["remote"]] if state["remote"] else [])
    monkeypatch.setattr(publishing, "list_linggan_plugins", state["catalog"])

    def registry(request):
        assert request.url.host == "registry.linggan.top"
        assert request.method == "GET"
        assert "Authorization" not in request.headers
        if request.url.path == "/platform-catalog/api/packages":
            state["catalog_reads"].append(request.url.params["platform"])
            records = state["indexed"] if state["remote"] else []
            return httpx.Response(200, json={"packages": records, "total": len(records), "hasMore": False})
        assert request.url.path in {"/@lg-724/wealth-test", "/@lg-724/wealth-test/1.0.0"}
        if request.url.path.endswith("/1.0.0"):
            return httpx.Response(200, json=state["remote"]) if state["remote"] else httpx.Response(404)
        return httpx.Response(200, json={}) if state["package_exists"] else httpx.Response(404)

    original = httpx.AsyncClient
    monkeypatch.setattr(publishing.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(registry), **kwargs))

    async def npm(arguments, *, userconfig):
        state["calls"].append(arguments)
        assert userconfig.is_file()
        state["configs"].append(userconfig)
        if arguments == ["whoami"]:
            return "studio_724"
        blob = Path(arguments[1]).read_bytes()
        state["blob"] = blob
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
            metadata = json.load(archive.extractfile("package/package.json"))
        state["remote"] = {
            **metadata,
            "dist": {"integrity": "sha512-" + b64encode(hashlib.sha512(blob).digest()).decode()},
        }
        return "{}"

    monkeypatch.setattr(publishing, "_npm", npm)

    @asynccontextmanager
    async def credentials(account_id, package_name):
        state["authorizations"] += 1
        assert account_id == "724" and package_name == "@lg-724/wealth-test"
        config = tmp_path / "test-npmrc"
        config.write_text("registry=https://registry.linggan.top/\n", encoding="utf-8")
        try:
            yield config
        finally:
            config.unlink()

    monkeypatch.setattr(publishing, "publishing_credentials", credentials)
    return source, manifest, state, saved, profile


@pytest.mark.asyncio
@pytest.mark.parametrize("publish", [False, True])
@pytest.mark.parametrize("filename", ["manifest.json", "README.md", "skills/probe/SKILL.md", "extra.txt"])
async def test_non_utf8_cannot_reach_preview_or_publish_and_is_not_rewritten(setup, publish, filename):
    source, manifest, state, saved, profile = setup
    path = source / filename
    content = json.dumps(manifest, ensure_ascii=False) if filename == "manifest.json" else "中文插件"
    path.write_bytes(content.encode("gbk"))
    with pytest.raises(ValueError, match="UTF-8") as exc:
        await publishing.upload_plugin("wealth-test", publish=publish)
    assert filename in str(exc.value) and "GBK" in str(exc.value)
    assert path.read_bytes() == content.encode("gbk")
    assert not state["calls"] and not state["authorizations"] and not saved
    profile.assert_not_awaited()


@pytest.mark.asyncio
async def test_encoding_is_rechecked_on_the_archive_snapshot(setup, monkeypatch):
    source, manifest, state, saved, profile = setup
    pack = publishing.pack_directory_single_root

    def edit_before_packing(directory, destination, *, root_name):
        (directory / "README.md").write_bytes("打包期间发生变化".encode("gbk"))
        return pack(directory, destination, root_name=root_name)

    monkeypatch.setattr(publishing, "pack_directory_single_root", edit_before_packing)
    with pytest.raises(ValueError, match="README.md"):
        await publishing.upload_plugin("wealth-test", publish=True)
    assert not state["calls"] and not state["authorizations"]


@pytest.mark.asyncio
async def test_converted_gbk_package_roundtrips_in_fake_registry(setup):
    from jiuwenswarm.common.plugin_encoding import check_plugin_encoding

    source, manifest, state, saved, profile = setup
    files = {
        "manifest.json": json.dumps(manifest, ensure_ascii=False),
        "README.md": "# 财富插件\r\n使用说明\r\n",
        "skills/probe/SKILL.md": "---\nname: probe\ndescription: 中文测试\n---\n\n回答成功\n",
        "tools/helper.py": "message = '中文内容'\n",
    }
    for name, content in files.items():
        (source / name).parent.mkdir(exist_ok=True, parents=True)
        (source / name).write_bytes(content.encode("gbk"))
    image = b"\x89PNG\r\n\x1a\n\xff\x00"
    (source / "logo.png").write_bytes(image)
    bridge = b'const tokens = ["\x02", "\x18", "\x1f"];\r\n'
    (source / "tools/bridge.mjs").write_bytes(bridge)
    assert check_plugin_encoding(source, normalize=True) == {name: "GBK" for name in files}
    preview = await publishing.upload_plugin(source.name)
    assert preview["status"] == "preview" and not state["calls"]
    for name, content in files.items():
        assert (source / name).read_bytes() == content.encode()
    published = await publishing.upload_plugin(source.name, publish=True)
    assert published["status"] == "published" and published["sha256"] == preview["sha256"]
    with zipfile.ZipFile(io.BytesIO(_extract_zip(state["blob"]))) as archive:
        assert archive.read("wealth-test/logo.png") == image
        assert archive.read("wealth-test/tools/bridge.mjs") == bridge
        for name, content in files.items():
            raw = archive.read(f"wealth-test/{name}")
            if name == "manifest.json":
                assert json.loads(raw.decode())["display_name"]["zh"] == "财富测试"
            else:
                assert raw == content.encode()


@pytest.mark.asyncio
async def test_preview_is_deterministic_and_never_uploads_or_mutates(setup):
    source, manifest, state, saved, profile = setup
    before = (source / "manifest.json").read_bytes()
    first = await publishing.upload_plugin("wealth-test")
    second = await publishing.upload_plugin("wealth-test")
    assert first == second
    assert first["status"] == "preview" and first["packageName"] == "@lg-724/wealth-test"
    assert first["authorName"] == "Current Name"
    assert ".env" in first["excluded"]
    assert state["calls"] == [] and saved == []
    assert state["authorizations"] == 0
    state["catalog"].assert_not_awaited()
    assert first["requestedCatalogLabels"] == ["course-development"]
    assert (source / "manifest.json").read_bytes() == before


@pytest.mark.asyncio
async def test_publish_roundtrips_through_existing_downloader_and_preserves_local_install(setup):
    source, manifest, state, saved, profile = setup
    result = await publishing.upload_plugin("wealth-test", publish=True)
    assert result["status"] == "published" and result["localMetadataUpdated"]
    native_zip = _extract_zip(state["blob"])
    with zipfile.ZipFile(io.BytesIO(native_zip)) as archive:
        assert "wealth-test/skills/probe/SKILL.md" in archive.namelist()
        assert not any(name.endswith("/.env") for name in archive.namelist())
        packed_manifest = json.loads(archive.read("wealth-test/manifest.json"))
        assert packed_manifest["authorName"] == "Current Name"
    with tarfile.open(fileobj=io.BytesIO(state["blob"]), mode="r:gz") as archive:
        package = json.load(archive.extractfile("package/package.json"))
        assert package["catalogLabels"] == ["course-development"]
        assert package["name"] == "@lg-724/wealth-test" and package["authorAccountId"] == "724"
    updated = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    assert updated["version"] == "1.0.0"
    assert updated["linggan"]["publishMode"] == "update"
    assert updated["linggan"]["derivedFrom"] == manifest["linggan"]["derivedFrom"]
    assert saved[0][1]["installed"] is True
    assert saved[0][1]["origin"]["package"] == "@lg-724/wealth-test"
    assert "--ignore-scripts" in state["calls"][1]
    assert state["configs"][0] == state["configs"][1]
    assert not state["configs"][0].exists()
    assert result["catalogLabelsApplied"] is True and result["catalogLabels"] == ["course-development"]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["login", "owner", "metadata", "name", "version"])
async def test_preflight_rejects_invalid_identity_and_metadata_without_upload(setup, failure):
    source, manifest, state, saved, profile = setup
    if failure == "login":
        profile.return_value = None
    elif failure == "owner":
        manifest["authorAccountId"] = "99"
    elif failure == "metadata":
        manifest.pop("linggan")
    elif failure == "name":
        manifest["linggan"]["packageName"] = "@someone/existing"
    else:
        manifest["version"] = "latest"
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError):
        await publishing.upload_plugin("wealth-test", publish=True)
    assert not state["calls"] and not saved


@pytest.mark.asyncio
async def test_create_cannot_publish_into_existing_non_catalog_package(setup):
    source, manifest, state, saved, profile = setup
    state["package_exists"] = True
    with pytest.raises(ValueError, match="already exists"):
        await publishing.upload_plugin("wealth-test", publish=True)
    assert state["calls"] == [["whoami"]] and not saved


@pytest.mark.asyncio
async def test_update_checks_live_owner_and_keeps_target_name(setup, monkeypatch):
    source, manifest, state, saved, profile = setup
    manifest["linggan"] = {"publishMode": "update", "packageName": "@lg-724/wealth-test"}
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(publishing, "list_linggan_plugins", AsyncMock(return_value=[
        {"name": "@lg-724/wealth-test", "authorAccountId": "999"},
    ]))
    with pytest.raises(ValueError, match="ownership"):
        await publishing.upload_plugin("wealth-test", publish=True)
    assert not state["calls"]


@pytest.mark.parametrize("options, expected", [
    ([], ["course-development"]),
    (["--label", "course-baseline"], ["course-baseline"]),
    (["--label", "custom-ID"], ["custom-ID"]),
    (["--label", "custom-ID", "--label", "course-baseline", "--label", "custom-ID"],
     ["custom-ID", "course-baseline"]),
])
def test_cli_preview_and_publish_use_the_same_labels(setup, monkeypatch, capfd, options, expected):
    _, _, state, _, _ = setup
    script = get_builtin_skills_dir() / (
        "workswarm-builtin/references/capabilities/plugin-uploader/scripts/upload_plugin.py"
    )
    main = runpy.run_path(str(script))["main"]
    args = [str(script), "wealth-test", *options]
    monkeypatch.setattr(sys, "argv", args)
    assert main() == 0
    preview = json.loads(capfd.readouterr().out)
    assert preview["requestedCatalogLabels"] == expected
    assert not state["calls"]
    monkeypatch.setattr(sys, "argv", [*args, "--publish"])
    assert main() == 0
    published = json.loads(capfd.readouterr().out)
    assert published["status"] == "published"
    assert published["sha256"] == preview["sha256"]
    assert published["catalogLabels"] == state["remote"]["catalogLabels"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", [[], [""], ["course-baseline", "  "], "custom-ID"])
async def test_empty_or_malformed_label_input_never_falls_back_to_default(setup, invalid):
    _, _, state, saved, profile = setup
    with pytest.raises(ValueError, match="label ID"):
        await publishing.upload_plugin("wealth-test", publish=True, catalog_labels=invalid)
    profile.assert_not_awaited()
    assert not state["calls"] and not saved


@pytest.mark.asyncio
@pytest.mark.parametrize("selection, expected", [
    (None, ["course-baseline", "course-development"]),
    (["course-baseline"], ["course-baseline"]),
    (["custom-ID"], ["custom-ID"]),
])
async def test_update_uses_explicit_labels_or_preserves_default_behavior(setup, selection, expected):
    source, manifest, state, saved, profile = setup
    name = "@lg-724/wealth-test"
    manifest["linggan"] = {"publishMode": "update", "packageName": name}
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    existing = {"name": name, "authorAccountId": "724", "version": "0.9.0", "catalogLabels": ["course-baseline"]}
    state["catalog"].side_effect = lambda: [state["remote"] or existing]
    preview = await publishing.upload_plugin("wealth-test", catalog_labels=selection)
    result = await publishing.upload_plugin("wealth-test", publish=True, catalog_labels=selection)
    with tarfile.open(fileobj=io.BytesIO(state["blob"]), mode="r:gz") as archive:
        metadata = json.load(archive.extractfile("package/package.json"))
    assert metadata["catalogLabels"] == preview["requestedCatalogLabels"] == expected
    assert result["sha256"] == preview["sha256"]
    assert result["catalogLabelsApplied"] and result["catalogLabels"] == metadata["catalogLabels"]


@pytest.mark.asyncio
@pytest.mark.parametrize("field, changed, reason", [
    ("authorAccountId", "999", "ownership"),
    ("catalogLabels", ["new-label"], "labels changed"),
])
async def test_explicit_update_still_checks_ownership_and_concurrent_changes(setup, field, changed, reason):
    source, manifest, state, saved, _ = setup
    name = "@lg-724/wealth-test"
    manifest["linggan"] = {"publishMode": "update", "packageName": name}
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    existing = {"name": name, "authorAccountId": "724", "catalogLabels": ["course-development"]}
    state["catalog"].side_effect = [[existing], [{**existing, field: changed}]]
    with pytest.raises(ValueError, match=reason):
        await publishing.upload_plugin("wealth-test", publish=True, catalog_labels=["course-baseline"])
    assert state["calls"] == [["whoami"]] and not saved


@pytest.mark.asyncio
async def test_account_switch_before_upload_stops_mutation(setup):
    source, manifest, state, saved, profile = setup
    profile.side_effect = [{"id": "724", "name": "A"}, {"id": "999", "name": "B"}]
    with pytest.raises(ValueError, match="changed"):
        await publishing.upload_plugin("wealth-test", publish=True)
    assert state["calls"] == [["whoami"]] and not saved


@pytest.mark.asyncio
@pytest.mark.parametrize("selection", [None, ["course-baseline"]])
async def test_ambiguous_publish_never_retries_or_links_local_package(setup, monkeypatch, selection):
    source, manifest, state, saved, profile = setup

    async def fail(arguments, *, userconfig):
        state["calls"].append(arguments)
        if arguments == ["whoami"]:
            return "studio_724"
        raise TimeoutError()

    monkeypatch.setattr(publishing, "_npm", fail)
    result = await publishing.upload_plugin("wealth-test", publish=True, catalog_labels=selection)
    assert result["status"] == "unknown"
    assert result["requestedCatalogLabels"] == (selection or ["course-development"])
    assert len(state["calls"]) == 2 and not saved
    state["catalog"].assert_awaited_once()
    assert json.loads((source / "manifest.json").read_text())["linggan"]["publishMode"] == "create"


@pytest.mark.asyncio
async def test_unconfirmed_explicit_label_never_retries_with_the_default(setup):
    _, _, state, _, _ = setup
    state["catalog"].side_effect = [[], [{
        "name": "@lg-724/wealth-test", "version": "1.0.0", "catalogLabels": ["course-development"],
    }]]
    result = await publishing.upload_plugin("wealth-test", publish=True, catalog_labels=["course-baseline"])
    assert result["status"] == "published" and result["catalogLabelsApplied"] is False
    assert state["remote"]["catalogLabels"] == ["course-baseline"]
    assert [call[0] for call in state["calls"]] == ["whoami", "publish"]


@pytest.mark.asyncio
async def test_label_failure_preserves_published_result_without_reupload(setup):
    source, manifest, state, saved, profile = setup
    state["catalog"].side_effect = [[], ValueError("sensitive-server-body")]
    result = await publishing.upload_plugin("wealth-test", publish=True)
    assert result["status"] == "published" and result["localMetadataUpdated"] is True
    assert result["catalogLabelsApplied"] is False and "catalogLabels" not in result
    assert "sensitive-server-body" not in result["catalogLabelError"]
    assert len([call for call in state["calls"] if call[0] == "publish"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("indexed_version, labels", [
    (None, []),
    ("0.9.0", ["course-development"]),
    ("1.0.0", []),
])
async def test_unconfirmed_labels_only_read_the_catalog_after_publish(setup, monkeypatch, indexed_version, labels):
    _, _, state, _, _ = setup
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "0")
    monkeypatch.setattr(publishing, "list_linggan_plugins", list_linggan_plugins)
    state["catalog_reads"] = []
    state["indexed"] = [] if indexed_version is None else [{
        "name": "@lg-724/wealth-test", "version": indexed_version,
        "platforms": ["workswarm"], "catalogLabels": labels,
    }]
    result = await publishing.upload_plugin("wealth-test", publish=True)
    assert result["status"] == "published" and result["catalogLabelsApplied"] is False
    assert state["remote"]["catalogLabels"] == ["course-development"]
    assert state["catalog_reads"] == ["workswarm", "workswarm"]
    assert [call[0] for call in state["calls"]] == ["whoami", "publish"]


@pytest.mark.asyncio
async def test_verified_commit_after_lost_response_is_success(setup, monkeypatch):
    source, manifest, state, saved, profile = setup
    original = publishing._npm

    async def lose_response(arguments, *, userconfig):
        result = await original(arguments, userconfig=userconfig)
        if arguments[0] == "publish":
            raise TimeoutError()
        return result

    monkeypatch.setattr(publishing, "_npm", lose_response)
    assert (await publishing.upload_plugin("wealth-test", publish=True))["status"] == "published"
    assert len(state["calls"]) == 2


@pytest.mark.asyncio
async def test_concurrent_edit_after_publish_is_not_overwritten(setup, monkeypatch):
    source, manifest, state, saved, profile = setup
    original = publishing._npm

    async def edit(arguments, *, userconfig):
        result = await original(arguments, userconfig=userconfig)
        if arguments[0] == "publish":
            manifest["version"] = "1.0.1"
            (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return result

    monkeypatch.setattr(publishing, "_npm", edit)
    result = await publishing.upload_plugin("wealth-test", publish=True)
    assert result["status"] == "published" and result["localMetadataUpdated"] is False
    assert json.loads((source / "manifest.json").read_text())["version"] == "1.0.1" and not saved


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["edit", "add", "remove"])
async def test_capability_changes_during_upload_are_not_marked_as_published(setup, monkeypatch, mutation):
    source, manifest, state, saved, profile = setup
    original = publishing._npm
    before = (source / "manifest.json").read_bytes()

    async def change_capability(arguments, *, userconfig):
        result = await original(arguments, userconfig=userconfig)
        if arguments[0] == "publish":
            skill = source / "skills/probe/SKILL.md"
            if mutation == "edit":
                skill.write_text("Changed during upload", encoding="utf-8")
            elif mutation == "add":
                (source / "skills/probe/notes.md").write_text("New local file", encoding="utf-8")
            else:
                skill.unlink()
        return result

    monkeypatch.setattr(publishing, "_npm", change_capability)
    result = await publishing.upload_plugin("wealth-test", publish=True)
    assert result["status"] == "published" and not result["localMetadataUpdated"]
    assert (source / "manifest.json").read_bytes() == before and not saved


@pytest.mark.asyncio
async def test_capability_edit_during_preflight_stops_before_remote_mutation(setup, monkeypatch):
    source, manifest, state, saved, profile = setup
    original = publishing._npm

    async def edit_during_auth(arguments, *, userconfig):
        result = await original(arguments, userconfig=userconfig)
        if arguments == ["whoami"]:
            (source / "skills/probe/SKILL.md").write_text("Changed before upload", encoding="utf-8")
        return result

    monkeypatch.setattr(publishing, "_npm", edit_during_auth)
    with pytest.raises(ValueError, match="changed before upload"):
        await publishing.upload_plugin("wealth-test", publish=True)
    assert state["calls"] == [["whoami"]] and not saved


@pytest.mark.asyncio
async def test_publishing_credential_for_other_account_is_rejected(setup, monkeypatch):
    source, manifest, state, saved, profile = setup
    command = AsyncMock(return_value="studio_999")
    monkeypatch.setattr(publishing, "_npm", command)
    with pytest.raises(ValueError, match="differs"):
        await publishing.upload_plugin("wealth-test", publish=True)
    assert command.await_count == 1 and command.await_args.args == (["whoami"],)
    assert "userconfig" in command.await_args.kwargs
    assert not saved


@pytest.mark.asyncio
async def test_existing_update_version_is_never_overwritten(setup, monkeypatch):
    source, manifest, state, saved, profile = setup
    manifest["linggan"] = {"publishMode": "update", "packageName": "@lg-724/wealth-test"}
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(publishing, "list_linggan_plugins", AsyncMock(return_value=[
        {"name": "@lg-724/wealth-test", "authorAccountId": "724"},
    ]))
    state["remote"] = {"name": "@lg-724/wealth-test", "version": "1.0.0", "dist": {"integrity": "existing"}}
    with pytest.raises(ValueError, match="already published"):
        await publishing.upload_plugin("wealth-test", publish=True)
    assert state["calls"] == [["whoami"]] and not saved


@pytest.mark.asyncio
async def test_local_write_failure_does_not_hide_verified_publish(setup, monkeypatch):
    source, manifest, state, saved, profile = setup
    monkeypatch.setattr(publishing, "_record_published", lambda *args: (_ for _ in ()).throw(OSError("disk full")))
    result = await publishing.upload_plugin("wealth-test", publish=True)
    assert result["status"] == "published" and not result["localMetadataUpdated"]


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", [None, "node.exe", "node_modules/npm/bin/npm-cli.js"])
async def test_managed_npm_uses_its_own_node_and_cli(tmp_path, monkeypatch, missing):
    monkeypatch.setattr("jiuwenswarm.common.utils.get_user_workspace_dir", lambda: tmp_path)
    root = tmp_path / "runtime" / "npm"
    launcher = root / "bin" / "npm.cmd"
    node = root / "global" / "node.exe"
    cli = root / "global" / "node_modules/npm/bin/npm-cli.js"
    config = tmp_path / "npmrc"
    for path in (launcher, node, cli, config):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    if missing:
        (root / "global" / missing).unlink()
    monkeypatch.setattr(shutil, "which", {"npm": str(launcher)}.get)
    spawn = AsyncMock()
    spawn.return_value.returncode = 0
    spawn.return_value.communicate.return_value = (b"studio_724", b"")
    monkeypatch.setattr(publishing.asyncio, "create_subprocess_exec", spawn)
    if missing:
        with pytest.raises(ValueError, match="Could not locate"):
            await publishing._npm(["whoami"], userconfig=config)
        spawn.assert_not_awaited()
        return
    assert await publishing._npm(["whoami"], userconfig=config) == "studio_724"
    assert spawn.await_args.args[:3] == (str(node), str(cli), "whoami")


@pytest.mark.asyncio
async def test_real_npm_accepts_tarball_in_offline_dry_run(tmp_path):
    if not shutil.which("npm"):
        pytest.skip("npm unavailable")
    metadata = {"name": "@lg-724/wealth-test", "version": "1.0.0", "description": "Test"}
    blob = publishing._tarball(metadata, b"zip-probe", b"# Test\n")
    target = tmp_path / "plugin.tgz"
    target.write_bytes(blob)
    config = tmp_path / "npmrc"
    config.write_text("registry=https://registry.linggan.top/\n", encoding="utf-8")
    result = await publishing._npm(
        ["publish", str(target), "--dry-run", "--offline", "--ignore-scripts", "--json"],
        userconfig=config,
    )
    payload = json.loads(result)
    if metadata["name"] in payload:
        payload = payload[metadata["name"]]
    assert payload["name"] == metadata["name"] and payload["version"] == "1.0.0"
    assert payload["integrity"] == "sha512-" + b64encode(hashlib.sha512(blob).digest()).decode()
    assert {entry["path"] for entry in payload["files"]} == {"package.json", "workswarm.zip", "README.md"}


@pytest.mark.asyncio
@pytest.mark.parametrize("publish", [False, True])
@pytest.mark.parametrize("mcps", [
    {"connector": "external"}, [None], [{}], [{"connector": " "}],
    [{"connector": "external", "url": "https://example.org"}],
    [{"name": "bad", "transport": "unsupported", "url": "https://example.org"}],
    [{"name": "bad", "transport": "sse", "url": "file:///unexpected"}],
    [{"name": "bad", "transport": "streamable-http", "url": "https://example.org:wrong"}],
    [{"name": "bad", "transport": "stdio", "command": " "}],
    [{"name": "test", "command": "test", "args": "server.py"}], [{"name": "test", "command": "test", "env": []}],
    [{"command": "test"}, {"command": "other", "name": "test"}],
    [{"file": "../outside.json"}], [{"dir": "missing"}],
    [{"name": "same", "type": "stdio", "command": "local"}] * 2,
    [{"name": "a", "server_id": "dup", "command": "one"},
     {"name": "b", "server_id": "dup", "command": "two"}],
])
async def test_invalid_mcp_stops_before_npm_without_editing_source(setup, publish, mcps):
    source, manifest, state, _, _ = setup
    path = source / "manifest.json"
    path.write_text(json.dumps(dict(manifest, mcps=mcps)), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="mcps"):
        await publishing.upload_plugin(source.name, publish=publish)
    assert path.read_bytes() == before
    assert not state["calls"]


@pytest.mark.asyncio
async def test_empty_mcp_reference_is_not_hidden_by_multi_server_file(setup):
    source, manifest, state, _, _ = setup
    manifest["mcps"] = [{"file": "many.json"}, {"dir": "other"}]
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (source / "many.json").write_text(json.dumps({"mcpServers": {
        name: {"type": "sse", "url": "https://example.invalid"} for name in ("one", "two")
    }}), encoding="utf-8")
    (source / "other").mkdir()
    (source / "other/mcp.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match=r"mcps\[1\]"):
        await publishing.upload_plugin(source.name, publish=True)
    assert not state["calls"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["create", "update"])
async def test_upload_validation_and_published_archive_preserve_existing_mcps(setup, tmp_path, mode):
    source, manifest, state, _, _ = setup
    if mode == "update":
        name = "@lg-724/wealth-test"
        manifest["linggan"] = {"publishMode": mode, "packageName": name}
        existing = {"name": name, "authorAccountId": "724", "version": "0.9.0", "catalogLabels": []}
        state["catalog"].side_effect = lambda: [state["remote"] or existing]
    fields = manifest["display_name"]
    manifest.update(
        category="Engineering", description="Test plugin", default_init_input=fields,
        quick_inputs=[fields] * 3, tags=[fields] * 3,
        mcps=[
            {"name": "one", "transport": "streamable-http", "url": "https://example.invalid/one"},
            {"connector": "managed"},
            {"file": "mcps/services.json"},
        ],
    )
    path = source / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    config = source / "mcps/services.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"mcpServers": {
        "two": {"type": "sse", "url": "https://example.invalid/two"},
        "three": {"type": "stdio", "command": "must-not-be-launched"},
    }}), encoding="utf-8")
    before, services = path.read_bytes(), config.read_bytes()
    validator = _CREATOR / "validate_plugin.py"
    env = dict(os.environ, JIUWENSWARM_DATA_DIR=str(tmp_path / "data"),
               JIUWENSWARM_SESSION_WORKSPACE=str(tmp_path))
    for args, expected in [(["--normalize-encoding"], "PASS"), (["--for-upload", "--no-hot-load"], "PARTIAL"),
                           (["--for-upload"], "PASS")]:
        proc = subprocess.run(
            [sys.executable, str(validator), str(source), *args], cwd=tmp_path,
            env=env, capture_output=True, encoding="utf-8", timeout=150,
        )
        assert f"RESULT: {expected}" in proc.stdout, proc.stdout + proc.stderr[-1200:]
        assert proc.returncode == (0 if expected == "PASS" else 1)
        assert "移除 mcps" not in proc.stdout
        if expected == "PASS":
            assert "已离线校验" in proc.stdout
            assert ("register_plugin.py" in proc.stdout) == ("--for-upload" not in args)

    assert (await publishing.upload_plugin(source.name))["status"] == "preview"
    assert path.read_bytes() == before and config.read_bytes() == services
    assert (await publishing.upload_plugin(source.name, publish=True))["status"] == "published"
    with zipfile.ZipFile(io.BytesIO(_extract_zip(state["blob"]))) as archive:
        assert json.loads(archive.read(f"{source.name}/manifest.json"))["mcps"] == manifest["mcps"]
        assert archive.read(f"{source.name}/mcps/services.json") == services
    assert json.loads(path.read_bytes())["mcps"] == manifest["mcps"]


_CREATOR = Path(__file__).resolve().parents[4] / (
    "jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/"
    "plugin-creator/scripts"
)


def _validate_plugin(source, tmp_path, *args):
    env = dict(os.environ, JIUWENSWARM_DATA_DIR=str(tmp_path / "isolated"),
               JIUWENSWARM_SESSION_WORKSPACE=str(tmp_path))
    proc = subprocess.run(
        [sys.executable, str(_CREATOR / "validate_plugin.py"), str(source), *args],
        cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", timeout=150,
    )
    assert proc.returncode in (0, 1), proc.stderr[-1200:]
    return proc.stdout


def _complete_manifest(source, manifest, mcps):
    fields = manifest["display_name"]
    manifest.update(category="Engineering", description="Test plugin", default_init_input=fields,
                    quick_inputs=[fields] * 3, tags=[fields] * 3, mcps=mcps)
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


@pytest.mark.asyncio
@pytest.mark.parametrize("reference", ["file", "dir"])
async def test_invalid_service_in_reference_blocks_preview_and_publish(setup, reference, tmp_path):
    source, manifest, state, _, _ = setup
    config = source / "services/mcp.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"mcpServers": {
        "good": {"command": "noop", "env": {"TEST": "private-sentinel"}}, "bad": None,
    }}), encoding="utf-8")
    _complete_manifest(source, manifest, [{reference: "services" if reference == "dir" else "services/mcp.json"}])
    output = _validate_plugin(source, tmp_path, "--no-hot-load")
    assert "RESULT: FAIL" in output and "private-sentinel" not in output
    for publish in (False, True):
        with pytest.raises(ValueError, match=r"services/mcp\.json.*mcpServers") as error:
            await publishing.upload_plugin(source.name, publish=publish)
        assert "private-sentinel" not in str(error.value)
    assert not state["calls"]


@pytest.mark.asyncio
@pytest.mark.parametrize("filename, payload, location", [
    ("services.json", '{"mcpServers":{"report":{"command":"private-sentinel"},'
                      '"report":{"command":"second"}}}', "services.json"),
    ("mcps.yaml", "mcpServers:\n  report: {command: private-sentinel}\n  report: {command: second}\n",
     "mcps.yaml"),
    ("mcps.yaml", "mcpServers:\n  <<:\n    report: {command: private-sentinel}\n    report: {command: second}\n",
     "mcps.yaml"),
    ("mcps.yaml", "mcpServers:\n  <<: [{report: {command: private-sentinel}, report: {command: second}}]\n",
     "mcps.yaml"),
    (None, {"args": "private-sentinel"}, "params.args"),
    (None, {"command": None}, "params.command"),
    (None, {"env": ["private-sentinel"]}, "params.env"),
    (None, {"cwd": 123}, "params.cwd"),
])
async def test_ambiguous_mcp_stops_validation_and_upload(setup, tmp_path, filename, payload, location):
    source, manifest, state, _, _ = setup
    if filename:
        (source / filename).write_text(payload, encoding="utf-8")
        service = {"file": filename} if filename.endswith(".json") else {"dir": "."}
    else:
        service = {"command": "python", "args": ["main.py"], "params": payload}
    _complete_manifest(source, manifest, [service])
    output = _validate_plugin(source, tmp_path, "--no-hot-load")
    assert "RESULT: FAIL" in output
    errors = [output]
    for publish in (False, True):
        with pytest.raises(ValueError) as exc:
            await publishing.upload_plugin(source.name, publish=publish)
        errors.append(str(exc.value))
    for message in errors:
        assert location in message and "private-sentinel" not in message
        if filename:
            assert "report" in message and "重复" in message
    assert not state["calls"] and not state["authorizations"]


@pytest.mark.parametrize("key, value", [
    ("args", None), ("args", [3]), ("args", {"arg": "x"}),
    ("command", "  "), ("command", 123), ("env", {"MODE": 1}), ("cwd", " "),
])
def test_invalid_nested_stdio_fields_in_reference(tmp_path, key, value):
    from jiuwenswarm.common.plugin_mcp import check_mcp_declarations

    item = {"command": "report", "args": ["main.py"], "params": {key: value}}
    (tmp_path / "mcp.json").write_text(json.dumps({"servers": [item]}), encoding="utf-8")
    with pytest.raises(ValueError, match=rf"mcp\.json.*servers\[0\]\.params\.{key}"):
        check_mcp_declarations(tmp_path, {"mcps": [{"dir": "."}]})


@pytest.mark.parametrize("overrides", [
    {"command": "python3", "args": ["actual.py"], "env": {"MODE": "test"}, "cwd": "tools"},
    {"command": "python3", "args": [], "env": None, "cwd": None},
])
def test_valid_stdio_overrides_preserve_runtime_precedence(tmp_path, overrides):
    from mcp import StdioServerParameters
    from openjiuwen.harness.resources.extension_resolver import _build_mcp_server_config
    from openjiuwen.harness.resources import load_plugin_package
    from jiuwenswarm.common.plugin_mcp import check_mcp_declarations

    service = {"command": "python", "args": ["default.py"], "env": {"MODE": "default"}, "params": overrides}
    manifest = {"id": "demo", "version": "1.0.0", "name": "demo", "package_type": "plugin", "mcps": [service]}
    assert check_mcp_declarations(tmp_path, manifest) == {"python"}
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    config = _build_mcp_server_config(load_plugin_package(path).mcps[0])
    params = StdioServerParameters(
        command=config.params["command"], args=config.params["args"],
        env=config.params["env"], cwd=config.params["cwd"],
    )
    assert params.model_dump(include=set(overrides)) == overrides


@pytest.mark.parametrize("merge", ["*defaults", "[*defaults, *fallback]"])
def test_yaml_merge_defaults_are_not_duplicate_declarations(tmp_path, merge):
    from openjiuwen.harness.resources import load_plugin_package
    from jiuwenswarm.common.plugin_mcp import validate_plugin_mcps

    (tmp_path / "mcps.yaml").write_text(
        "defaults: &defaults {command: python, args: [base.py]}\n"
        "fallback: &fallback {args: [fallback.py]}\n"
        f"mcpServers:\n  report: {{<<: {merge}, args: [report.py]}}\n", encoding="utf-8",
    )
    manifest = {"id": "demo", "package_type": "plugin", "mcps": [{"file": "mcps.yaml"}]}
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert validate_plugin_mcps(tmp_path, manifest) == {"report"}
    assert load_plugin_package(path).mcps[0].args == ["report.py"]


@pytest.fixture
def probe_tool(setup):
    source, manifest, *_ = setup
    tool = source / "tools/example.py"
    tool.parent.mkdir()
    tool.write_text("""import os
from pathlib import Path

from openjiuwen.core.foundation.tool import Tool, ToolCard


class Example(Tool):
    def __init__(self):
        super().__init__(ToolCard(id="other_id", name="my_" + "tool", description="Probe",
                                  input_params={"type": "object", "properties": {}}))

    async def invoke(self, inputs, **kwargs):
        (Path(os.environ["JIUWENSWARM_SESSION_WORKSPACE"]) / "tool-invoked").touch()
        return {"success": True}

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
""", encoding="utf-8")
    manifest["tools"] = [{"file": "tools/example.py", "class": "Example",
                          "display_name": manifest["display_name"], "display_description": manifest["display_description"]}]
    return setup


@pytest.mark.parametrize("upload", [False, True])
def test_plugin_hot_load_binds_tool_without_invoking_it(probe_tool, tmp_path, upload):
    source, manifest, *_ = probe_tool
    _complete_manifest(source, manifest, [{"name": "unique", "command": "never-launch"}] if upload else [])
    output = _validate_plugin(source, tmp_path, "--for-upload" if upload else "--normalize-encoding")
    assert "RESULT: PASS" in output and "tool=1" in output, output
    assert not (tmp_path / "tool-invoked").exists()


@pytest.mark.asyncio
async def test_mcp_tool_collision_uses_bound_card_name(probe_tool, tmp_path):
    source, manifest, state, _, _ = probe_tool
    _complete_manifest(source, manifest, [{"name": "my_tool", "command": "never-launch"}])
    output = _validate_plugin(source, tmp_path, "--for-upload")
    assert "RESULT: FAIL" in output and "my_tool" in output, output
    for publish in (False, True):
        with pytest.raises(ValueError, match="mcps"):
            await publishing.upload_plugin(source.name, publish=publish)
    assert not state["calls"]
    _complete_manifest(source, manifest, [{"name": "unique", "command": "never-launch"}])
    assert (await publishing.upload_plugin(source.name))["status"] == "preview"


@pytest.mark.asyncio
async def test_copy_validate_register_publish_and_install_mcp_plugin(setup, tmp_path, monkeypatch):
    from jiuwenswarm.server.runtime.marketplace import plugin_editing as editing

    target, manifest, state, _, profile = setup
    source = target.with_name("original")
    target.rename(source)
    manifest.update(id="original", name="original", authorAccountId="999")
    services = source / "services.json"
    services.write_text(json.dumps({"servers": [{"type": "http", "name": "remote",
                                                  "url": "https://example.invalid/mcp"}]}), encoding="utf-8")
    _complete_manifest(source, manifest, [{"command": "never-launch"}, {"file": "services.json", "description": "API"}])
    original = (source / "manifest.json").read_bytes()
    entries = [{"id": "original", "installed": True, "source": "local"}]
    with monkeypatch.context() as prepare:
        prepare.setattr(editing, "get_linggan_account_profile", profile)
        prepare.setattr(editing.packages, "read_plugin_marketplace_entries", lambda: entries)
        prepare.setattr(editing.packages, "_built_in_root", lambda kind: tmp_path / "built_in")
        result = await editing.prepare_plugin_edit("original", mode="update", new_id=target.name)
    assert Path(result["path"]).samefile(target) and result["registrationMode"] == "create"
    output = _validate_plugin(target, tmp_path, "--normalize-encoding")
    assert "RESULT: PASS" in output and "register_plugin.py" in output, output
    register = runpy.run_path(str(_CREATOR / "register_plugin.py"))
    assert register["register_package"](target, bump=result["registrationMode"] == "update")["_version"] == "1.0.0"
    indexed = json.loads((target.parent.parent / "marketplace.json").read_bytes())["plugins"]
    assert indexed[0]["id"] == target.name and indexed[0]["installed"]
    assert (await publishing.upload_plugin(target.name))["status"] == "preview"
    assert (await publishing.upload_plugin(target.name, publish=True))["status"] == "published"
    assert (source / "manifest.json").read_bytes() == original
    archive = tmp_path / "workswarm.zip"
    archive.write_bytes(_extract_zip(state["blob"]))
    install = """
import asyncio, json, sys
from jiuwenswarm.server.runtime import extension_package_manager as packages
from openjiuwen.harness.resources import load_plugin_package
result = asyncio.run(packages.import_plugin_package_checked({"path": sys.argv[1]}))
assert result["id"] == "wealth-test"
packages.install_plugin_package({"id": result["id"]})
installed = packages.resolve_plugin_dir(result["id"])
assert json.loads((installed / "manifest.json").read_text(encoding="utf-8"))["mcps"] == json.loads(sys.argv[2])
assert (installed / "services.json").read_bytes() == open(sys.argv[3], "rb").read()
assert len(load_plugin_package(installed / "manifest.json").mcps) == 2
"""
    proc = subprocess.run(
        [sys.executable, "-c", install, str(archive), json.dumps(manifest["mcps"]), str(services)],
        cwd=tmp_path, env=dict(os.environ, JIUWENSWARM_DATA_DIR=str(tmp_path / "recipient")),
        capture_output=True, encoding="utf-8", timeout=90,
    )
    assert proc.returncode == 0, proc.stderr[-1200:]


@pytest.mark.asyncio
async def test_edit_mcp_only_plugin_bumps_version_once(setup, monkeypatch, tmp_path):
    from jiuwenswarm.server.runtime.marketplace import plugin_editing as editing

    source, manifest, _, _, profile = setup
    del manifest["skills"]
    _complete_manifest(source, manifest, [{"command": "never-start"}])
    monkeypatch.setattr(editing, "get_linggan_account_profile", profile)
    monkeypatch.setattr(editing.packages, "_built_in_root", lambda kind: tmp_path / "built_in")
    result = await editing.prepare_plugin_edit(source.name, mode="update")
    assert result["registrationMode"] == "update" and Path(result["path"]).samefile(source)
    output = _validate_plugin(source, tmp_path, "--normalize-encoding")
    assert "RESULT: PASS" in output, output
    register = runpy.run_path(str(_CREATOR / "register_plugin.py"))
    assert register["register_package"](source, bump=True)["_version"] == "1.0.1"
    assert (await publishing.upload_plugin(source.name))["version"] == "1.0.1"
    assert json.loads((source / "manifest.json").read_bytes())["mcps"] == manifest["mcps"]


@pytest.mark.parametrize("item, field", [
    ({"name": "a", "command": "local", "args": "server.py"}, "args"),
    ({"name": "a", "command": "local", "args": [None]}, "args"),
    ({"name": "a", "command": "local", "env": {"HOME": None}}, "env"),
    ({"name": "a", "type": "http", "url": "https://example.invalid", "headers": []}, "headers"),
])
def test_malformed_fields_report_location_without_value(item, field, tmp_path):
    from jiuwenswarm.common.plugin_mcp import check_mcp_declarations

    with pytest.raises(ValueError, match=rf"manifest.json: mcps\[0\]\.{field}"):
        check_mcp_declarations(tmp_path, {"mcps": [item]})
    (tmp_path / "mcps.yaml").write_text(json.dumps({"mcps": [item]}), encoding="utf-8")
    with pytest.raises(ValueError, match=rf"mcps\.yaml.*mcps\[0\]\.{field}"):
        check_mcp_declarations(tmp_path, {"mcps": [{"dir": "."}]})
