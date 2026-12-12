"""Exercise publication with real archives and an isolated fake npm registry."""

from contextlib import asynccontextmanager
from base64 import b64encode
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
from unittest.mock import AsyncMock
import zipfile

import httpx
import pytest

from jiuwenswarm.server.runtime.marketplace import linggan_plugin_publish as publishing
from jiuwenswarm.server.runtime.marketplace.npm_plugin_source import _extract_zip


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / "local"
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
        assert "Authorization" not in request.headers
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


@pytest.mark.asyncio
async def test_update_sends_existing_labels_and_course_development(setup):
    source, manifest, state, saved, profile = setup
    name = "@lg-724/wealth-test"
    manifest["linggan"] = {"publishMode": "update", "packageName": name}
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    existing = {"name": name, "authorAccountId": "724", "version": "0.9.0", "catalogLabels": ["course-baseline"]}
    state["catalog"].side_effect = lambda: [state["remote"] or existing]
    result = await publishing.upload_plugin("wealth-test", publish=True)
    with tarfile.open(fileobj=io.BytesIO(state["blob"]), mode="r:gz") as archive:
        metadata = json.load(archive.extractfile("package/package.json"))
    assert metadata["catalogLabels"] == ["course-baseline", "course-development"]
    assert result["catalogLabelsApplied"] and result["catalogLabels"] == metadata["catalogLabels"]


@pytest.mark.asyncio
async def test_account_switch_before_upload_stops_mutation(setup):
    source, manifest, state, saved, profile = setup
    profile.side_effect = [{"id": "724", "name": "A"}, {"id": "999", "name": "B"}]
    with pytest.raises(ValueError, match="changed"):
        await publishing.upload_plugin("wealth-test", publish=True)
    assert state["calls"] == [["whoami"]] and not saved


@pytest.mark.asyncio
async def test_ambiguous_publish_never_retries_or_links_local_package(setup, monkeypatch):
    source, manifest, state, saved, profile = setup

    async def fail(arguments, *, userconfig):
        state["calls"].append(arguments)
        if arguments == ["whoami"]:
            return "studio_724"
        raise TimeoutError()

    monkeypatch.setattr(publishing, "_npm", fail)
    result = await publishing.upload_plugin("wealth-test", publish=True)
    assert result["status"] == "unknown"
    assert len(state["calls"]) == 2 and not saved
    state["catalog"].assert_awaited_once()
    assert json.loads((source / "manifest.json").read_text())["linggan"]["publishMode"] == "create"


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
async def test_old_catalog_version_cannot_confirm_labels_for_new_publication(setup):
    _, _, state, _, _ = setup
    old = {"name": "@lg-724/wealth-test", "version": "0.9.0", "catalogLabels": ["course-development"]}
    state["catalog"].side_effect = [[], [old]]
    result = await publishing.upload_plugin("wealth-test", publish=True)
    assert result["status"] == "published" and result["catalogLabelsApplied"] is False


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


def test_real_npm_accepts_tarball_in_offline_dry_run(tmp_path):
    executable = shutil.which("npm")
    if not executable:
        pytest.skip("npm unavailable")
    command = [executable]
    if Path(executable).suffix.lower() == ".cmd":
        command = [shutil.which("node"), str(Path(executable).parent / "node_modules/npm/bin/npm-cli.js")]
    metadata = {"name": "@lg-724/wealth-test", "version": "1.0.0", "description": "Test"}
    blob = publishing._tarball(metadata, b"zip-probe", b"# Test\n")
    target = tmp_path / "plugin.tgz"
    target.write_bytes(blob)
    config = tmp_path / "npmrc"
    config.write_text("registry=https://registry.linggan.top/\n", encoding="utf-8")
    result = subprocess.run(
        [*command, "publish", str(target), "--dry-run", "--offline", "--ignore-scripts", "--json",
         "--userconfig", str(config), "--cache", str(tmp_path / "cache")],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    if metadata["name"] in payload:
        payload = payload[metadata["name"]]
    assert payload["name"] == metadata["name"] and payload["version"] == "1.0.0"
    assert payload["integrity"] == "sha512-" + b64encode(hashlib.sha512(blob).digest()).decode()
    assert {entry["path"] for entry in payload["files"]} == {"package.json", "workswarm.zip", "README.md"}
