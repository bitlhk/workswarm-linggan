"""Exercise creator preparation without changing real user plugins."""

import importlib.util
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from unittest.mock import AsyncMock, Mock

import pytest

from jiuwenswarm.server.runtime.marketplace import plugin_editing as editing


@pytest.mark.asyncio
async def test_creator_runs_with_worker_python_outside_the_repo(tmp_path, monkeypatch):
    from jiuwenswarm.server.supervisor import worker_process

    data = tmp_path / "plugin workspace"
    data.mkdir()
    monkeypatch.setenv("JIUWENSWARM_DATA_DIR", str(data))
    monkeypatch.setenv("JIUWENSWARM_EXECUTABLE", "stale-parent-path")
    script = Path(__file__).resolve().parents[4] / (
        "jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/"
        "references/capabilities/plugin-creator/scripts/init_plugin.py"
    )
    probe = (
        "import os, subprocess, sys\n"
        "sys.stdin.buffer.read()\n"
        "runtime = os.environ['JIUWENSWARM_EXECUTABLE']\n"
        "assert runtime == sys.executable\n"
        "subprocess.run([runtime, sys.argv[1], 'runtime-probe'], cwd=os.environ['JIUWENSWARM_DATA_DIR'], check=True)"
    )
    command = Mock(return_value=[sys.executable, "-c", probe, str(script)])
    monkeypatch.setattr(worker_process, "build_worker_command", command)
    worker = worker_process.WorkerProcess(str(tmp_path / "worker.pipe"), host="127.0.0.1", port=0)
    try:
        await worker.spawn()
        assert await worker.wait(timeout=30) == 0, worker.stderr_path.read_text(encoding="utf-8", errors="replace")
    finally:
        await worker.stop()
    assert (data / "agent/workspace/plugins/plugin_packages/local/runtime-probe/manifest.json").is_file()
    assert os.environ["JIUWENSWARM_EXECUTABLE"] == "stale-parent-path"


def test_creator_scripts_register_in_the_host_workspace(tmp_path, monkeypatch):
    from jiuwenswarm.enterprise.tenant.tenant_context import TenantContext

    monkeypatch.setattr(TenantContext, "current_agent_workspace_root", lambda: tmp_path)
    scripts = Path(__file__).resolve().parents[4] / (
        "jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/"
        "references/capabilities/plugin-creator/scripts"
    )
    init = runpy.run_path(str(scripts / "init_plugin.py"))
    validate = runpy.run_path(str(scripts / "validate_plugin.py"))
    register = runpy.run_path(str(scripts / "register_plugin.py"))

    package_id = "workspace-probe"
    target = init["resolve_init_target"](package_id)
    expected = editing.packages.get_local_root("plugin_packages") / package_id
    assert expected.is_relative_to(tmp_path)
    assert target == expected
    init["init_package"](target)
    assert validate["resolve_pkg"](package_id).samefile(expected)
    manifest = {
        "id": package_id,
        "name": "Workspace probe",
        "package_type": "plugin",
        "source": "local",
        "version": "1.0.0",
    }
    (target / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    register["register_package"](register["resolve_pkg"](package_id))
    assert editing.packages.resolve_plugin_dir(package_id).samefile(expected)
    assert package_id in {entry["id"] for entry in editing.packages.read_plugin_marketplace_entries()}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "plugin_packages"
    local, built_in = root / "local", root / "built_in"
    local.mkdir(parents=True)
    built_in.mkdir()
    entries = []
    monkeypatch.setattr(editing.packages, "get_local_root", lambda kind: local)
    monkeypatch.setattr(editing.packages, "read_plugin_marketplace_entries", lambda: entries)

    monkeypatch.setattr(editing.packages, "_built_in_root", lambda kind: built_in)
    monkeypatch.setattr(editing, "get_linggan_account_profile", AsyncMock(return_value={"id": "724", "name": "Current User"}))
    monkeypatch.setattr(editing, "list_linggan_plugins", AsyncMock(return_value=[
        {"name": "@studio/wealth", "authorAccountId": "724"},
    ]))

    def package(package_id="wealth", *, builtin=False, linked=True):
        path = (built_in if builtin else local) / package_id
        path.mkdir()
        manifest = {"id": package_id, "name": "Wealth", "version": "1.2.3", "source": "local",
                    "package_type": "plugin", "authorName": "Original Author", "authorAccountId": "other" if linked else "",
                    "display_name": {"en": "Wealth", "zh": "财富助手"},
                    "skills": [{"dir": "./skills/probe", "mode": "all"}]}
        (path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (path / "README.md").write_text("# Wealth\n", encoding="utf-8")
        skill = path / "skills" / "probe"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: probe\ndescription: Test skill\n---\n\nReply with PROBE_OK.\n", encoding="utf-8")
        if linked:
            entries.append({"id": package_id, "source": "local", "installed": True, "origin": {
                "registry": "linggan", "package": "@studio/wealth", "version": "1.1.0", "fingerprint": "baseline",
            }})
        return path

    return root, entries, package


@pytest.mark.asyncio
@pytest.mark.parametrize("copy", [False, True])
async def test_prepare_gbk_plugin_normalizes_only_the_approved_target(workspace, copy):
    root, entries, package = workspace
    source = package(builtin=copy, linked=False)
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    files = {
        "manifest.json": json.dumps(manifest, ensure_ascii=False),
        "README.md": "# 财富助手\r\n使用说明\r\n",
        "skills/probe/SKILL.md": "---\nname: probe\ndescription: 中文技能\n---\n\n测试内容\n",
    }
    for name, content in files.items():
        (source / name).write_bytes(content.encode("gbk"))
    result = await editing.prepare_plugin_edit("wealth")
    target = Path(result["path"])
    assert result["cloned"] is copy
    assert result["encodingConversions"] == {name: "GBK" for name in files}
    assert json.loads((target / "manifest.json").read_text(encoding="utf-8"))["id"] == target.name
    assert (target / "README.md").read_bytes().startswith(files["README.md"].encode())
    assert (target / "skills/probe/SKILL.md").read_bytes() == files["skills/probe/SKILL.md"].encode()
    if copy:
        for name, content in files.items():
            assert (source / name).read_bytes() == content.encode("gbk")


@pytest.mark.asyncio
async def test_preparation_failure_does_not_reencode_unverified_plugin(workspace, monkeypatch):
    root, entries, package = workspace
    source = package()
    readme = source / "README.md"
    original = "不能改动原始文件".encode("gbk")
    readme.write_bytes(original)
    monkeypatch.setattr(editing, "get_linggan_account_profile", AsyncMock(return_value=None))
    with pytest.raises(ValueError, match="Sign in"):
        await editing.prepare_plugin_edit("wealth")
    assert readme.read_bytes() == original


@pytest.mark.asyncio
async def test_own_published_plugin_updates_in_place_and_uses_login_profile(workspace):
    root, entries, package = workspace
    source = package()
    result = await editing.prepare_plugin_edit("wealth")
    manifest = json.loads((source / "manifest.json").read_text())
    assert result["cloned"] is False
    assert result["registrationMode"] == "update"
    # Native Windows resolution can return an extended-length path to the same directory.
    assert Path(result["path"]).samefile(source)
    assert manifest["id"] == "wealth" and manifest["version"] == "1.2.3"
    assert manifest["authorAccountId"] == "724" and manifest["authorName"] == "Current User"
    assert manifest["linggan"] == {"publishMode": "update", "packageName": "@studio/wealth"}
    assert entries[0]["origin"]["fingerprint"] == "baseline"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["create", "update"])
async def test_native_resolver_path_preserves_local_package_identity(workspace, mode):
    root, entries, package = workspace
    source = package(linked=mode == "update")
    result = await editing.prepare_plugin_edit("wealth", mode=mode)
    assert result["cloned"] is False
    assert Path(result["path"]).samefile(source)
    assert result["registrationMode"] == mode
    assert json.loads((source / "manifest.json").read_text(encoding="utf-8"))["authorAccountId"] == "724"


@pytest.mark.asyncio
async def test_other_author_copies_capabilities_without_touching_source(workspace, monkeypatch):
    root, entries, package = workspace
    source = package()
    original = (source / "manifest.json").read_bytes()
    monkeypatch.setattr(editing, "list_linggan_plugins", AsyncMock(return_value=[
        {"name": "@studio/wealth", "authorAccountId": "28"},
    ]))
    result = await editing.prepare_plugin_edit("wealth", new_id="wealth-copy")
    target = Path(result["path"])
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert result["mode"] == "update" and result["registrationMode"] == "create" and result["cloned"]
    assert target == root / "local" / "wealth-copy"
    assert manifest["id"] == manifest["name"] == "wealth-copy"
    assert manifest["version"] == "1.0.0"
    assert manifest["default_enabled"] is False
    assert manifest["authorName"] == "Current User" and manifest["authorAccountId"] == "724"
    assert manifest["linggan"] == {"publishMode": "create", "packageName": "", "derivedFrom": {
        "pluginId": "wealth", "version": "1.1.0", "registry": "linggan", "packageName": "@studio/wealth",
    }}
    assert (target / "skills/probe/SKILL.md").read_bytes() == (source / "skills/probe/SKILL.md").read_bytes()
    assert (source / "manifest.json").read_bytes() == original
    assert len(entries) == 1


@pytest.mark.asyncio
async def test_other_author_is_copied_without_requiring_a_new_name(workspace, monkeypatch):
    root, entries, package = workspace
    source = package()
    original = (source / "manifest.json").read_bytes()
    monkeypatch.setattr(editing, "list_linggan_plugins", AsyncMock(return_value=[
        {"name": "@studio/wealth", "authorAccountId": "28"},
    ]))
    result = await editing.prepare_plugin_edit("wealth")
    assert result["cloned"] and result["id"].startswith("wealth-copy-")
    assert (source / "manifest.json").read_bytes() == original


@pytest.mark.asyncio
async def test_read_only_plugin_is_copied_even_for_current_author(workspace):
    root, entries, package = workspace
    source = package(builtin=True)
    original = (source / "manifest.json").read_bytes()
    result = await editing.prepare_plugin_edit("wealth")
    assert result["cloned"] and Path(result["path"]).parent == root / "local"
    assert (source / "manifest.json").read_bytes() == original


@pytest.mark.asyncio
async def test_new_local_scaffold_gets_author_without_publication_or_registration(workspace):
    root, entries, package = workspace
    source = package(linked=False)
    result = await editing.prepare_plugin_edit("wealth", mode="create")
    assert result["registrationMode"] == "create" and not result["cloned"]
    assert result["publication"] == {"publishMode": "create", "packageName": ""}
    assert result["authorName"] == "Current User" and result["authorAccountId"] == "724"
    assert entries == []


@pytest.mark.asyncio
async def test_local_author_metadata_also_causes_a_copy(workspace):
    root, entries, package = workspace
    source = package(linked=False)
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    manifest["authorAccountId"] = "28"
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    before = (source / "manifest.json").read_bytes()
    result = await editing.prepare_plugin_edit("wealth")
    assert result["cloned"] and result["registrationMode"] == "create"
    assert (source / "manifest.json").read_bytes() == before


@pytest.mark.asyncio
async def test_switching_account_during_catalog_lookup_never_overwrites_source(workspace, monkeypatch):
    root, entries, package = workspace
    source = package()
    before = (source / "manifest.json").read_bytes()
    monkeypatch.setattr(editing, "get_linggan_account_profile", AsyncMock(side_effect=[
        {"id": "724", "name": "First"}, {"id": "28", "name": "Second"},
    ]))
    with pytest.raises(ValueError, match="account changed"):
        await editing.prepare_plugin_edit("wealth")
    assert (source / "manifest.json").read_bytes() == before


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["no_login", "no_author", "missing_package", "network"])
async def test_unverifiable_identity_never_changes_source(workspace, monkeypatch, failure):
    root, entries, package = workspace
    source = package()
    before = (source / "manifest.json").read_bytes()
    if failure == "no_login":
        monkeypatch.setattr(editing, "get_linggan_account_profile", AsyncMock(return_value=None))
    elif failure == "no_author":
        monkeypatch.setattr(editing, "list_linggan_plugins", AsyncMock(return_value=[{"name": "@studio/wealth"}]))
    elif failure == "missing_package":
        monkeypatch.setattr(editing, "list_linggan_plugins", AsyncMock(return_value=[]))
    else:
        monkeypatch.setattr(editing, "list_linggan_plugins", AsyncMock(side_effect=RuntimeError("offline")))
    with pytest.raises((ValueError, RuntimeError)):
        await editing.prepare_plugin_edit("wealth")
    assert (source / "manifest.json").read_bytes() == before
    assert list((root / "local").iterdir()) == [source]


@pytest.mark.asyncio
@pytest.mark.parametrize("new_id", ["wealth", "../escape", "Bad Name"])
async def test_copy_cannot_overwrite_or_escape(workspace, new_id):
    root, entries, package = workspace
    source = package()
    before = (source / "manifest.json").read_bytes()
    with pytest.raises(ValueError):
        await editing.prepare_plugin_edit("wealth", new_id=new_id)
    assert (source / "manifest.json").read_bytes() == before


@pytest.mark.asyncio
async def test_failed_copy_removes_only_the_new_target(workspace, monkeypatch):
    root, entries, package = workspace
    source = package()
    original = (source / "manifest.json").read_bytes()
    monkeypatch.setattr(editing.shutil, "copytree", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("copy failed")))
    with pytest.raises(OSError):
        await editing.prepare_plugin_edit("wealth", new_id="failed-copy")
    assert not (root / "local" / "failed-copy").exists()
    assert (source / "manifest.json").read_bytes() == original


@pytest.mark.asyncio
async def test_registration_preserves_source_origin_and_does_not_bump_a_copy(workspace, monkeypatch):
    root, entries, package = workspace
    source = package()
    result = await editing.prepare_plugin_edit("wealth", new_id="wealth-copy")
    marketplace = root / "marketplace.json"
    marketplace.write_text(json.dumps({"plugins": entries}), encoding="utf-8")
    script = Path(__file__).resolve().parents[4] / (
        "jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities"
        "/plugin-creator/scripts/register_plugin.py"
    )
    spec = importlib.util.spec_from_file_location("creator_register", script)
    registrar = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(registrar)
    registered = registrar.register_package(Path(result["path"]), bump=result["registrationMode"] == "update")
    assert registered["_version"] == "1.0.0" and "origin" not in registered
    assert json.loads(marketplace.read_text(encoding="utf-8"))["plugins"][0] == entries[0]
    registered = registrar.register_package(source, bump=True)
    assert registered["_version"] == "1.2.4" and registered["origin"] == entries[0]["origin"]


@pytest.mark.asyncio
@pytest.mark.parametrize("bound", [True, False])
async def test_prepared_copy_loads_and_unloads_through_the_real_plugin_loader(workspace, tmp_path, monkeypatch, bound):
    from jiuwenswarm.agents.harness.common.tools import command_tools

    root, entries, package = workspace
    package()
    result = await editing.prepare_plugin_edit("wealth", new_id="wealth-load-probe")
    worker = Path(__file__).resolve().parents[4] / (
        "jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities"
        "/plugin-creator/scripts/validate_plugin_hot_load_worker.py"
    )
    root = tmp_path / "session workspace"
    root.mkdir()
    scripts = tmp_path / "skill/scripts"
    scripts.mkdir(parents=True)
    monkeypatch.setenv("JIUWENSWARM_SESSION_WORKSPACE", str(tmp_path / "stale"))
    monkeypatch.setattr(command_tools, "_context_workspace_root", lambda: root if bound else None)
    monkeypatch.setattr(command_tools, "_context_project_root", lambda: root)
    env = command_tools._execution_process_environment()
    workspace_value = env.get("JIUWENSWARM_SESSION_WORKSPACE")
    assert workspace_value == (str(root) if bound else None)
    parent_value = os.environ["JIUWENSWARM_SESSION_WORKSPACE"]
    assert parent_value == str(tmp_path / "stale")
    env = {key: value for key, value in env.items() if not key.startswith("JIUWENSWARM_RECOVERY_")}
    env["JIUWENSWARM_DATA_DIR"] = str(tmp_path / "isolated-data")
    completed = subprocess.run([sys.executable, str(worker), result["path"]], env=env, cwd=scripts,
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    reports = []
    for line in completed.stdout.splitlines():
        try:
            reports.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    assert completed.returncode == 0, completed.stderr[-1500:]
    assert reports and reports[-1]["status"] == "pass", reports
    assert not list(scripts.iterdir())
    assert bool(list((root / ".logs/plugin-creator").rglob("*.log"))) == bound
