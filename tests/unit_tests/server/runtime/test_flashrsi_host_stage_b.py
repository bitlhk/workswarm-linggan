"""Unit tests for FlashRSI Stage B host backend patches and desktop packaging hooks."""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from jiuwenswarm.common import utils as common_utils
from jiuwenswarm.common.schema.agent import AgentRequest
from jiuwenswarm.common.schema.message import ReqMethod
from jiuwenswarm.server.runtime import extension_package_manager as catalog
from jiuwenswarm.server.runtime import plugin_package_replacement as replacement
from jiuwenswarm.server.runtime.agent_adapter.interface import JiuWenSwarm
from jiuwenswarm.server.runtime.agent_adapter.interface_deep import (
    JiuWenSwarmDeepAdapter,
    _write_plugin_load_receipt,
)
from jiuwenswarm.server.runtime.plugin_package_lifecycle import (
    PluginPackageBusy,
    package_fingerprint,
    replace_plugin,
)


def _create_sample_plugin(root: Path, plugin_id: str = "demo-skill-plugin", version: str = "1.0.0") -> Path:
    plugin_dir = root / plugin_id
    skill_dir = plugin_dir / "skills" / "demo-skill"
    skill_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "id": plugin_id,
        "name": "Demo Skill Plugin",
        "version": version,
        "package_type": "plugin",
        "skills": ["skills/demo-skill"],
    }
    (plugin_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (skill_dir / "SKILL.md").write_text("# Demo Skill\nInitial rules.\n", encoding="utf-8", newline="\n")
    return plugin_dir


@pytest.mark.asyncio
async def test_local_plugin_upgrade_probe_preflight_apply_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local_root = tmp_path / "plugins" / "plugin_packages" / "local"
    local_root.mkdir(parents=True)
    plugin_dir = _create_sample_plugin(local_root)
    marketplace_file = tmp_path / "marketplace.json"
    marketplace_file.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(catalog, "get_local_root", lambda kind: local_root)
    monkeypatch.setattr(catalog, "marketplace_path", lambda kind: marketplace_file)
    monkeypatch.setattr(catalog, "upsert_plugin_marketplace_entry", lambda *a, **kw: None)

    # 1. probe
    ok, payload = await replacement.handle_local_plugin_upgrade({"local_replace_action": "probe"})
    assert ok is True
    assert payload["handler_version"] == replacement.LOCAL_REPLACE_HANDLER_VERSION

    # 2. preflight
    ok, pre = await replacement.handle_local_plugin_upgrade(
        {"local_replace_action": "preflight", "id": "demo-skill-plugin"}
    )
    assert ok is True
    assert pre["current_version"] == "1.0.0"
    assert pre["next_version"] == "1.0.1"
    baseline_fp = pre["current_fingerprint"]

    # 2b. busy preflight rejected cleanly
    with replace_plugin("demo-skill-plugin"):
        ok_busy, busy = await replacement.handle_local_plugin_upgrade(
            {"local_replace_action": "preflight", "id": "demo-skill-plugin"}
        )
        assert ok_busy is False
        assert busy["error_code"] == "PLUGIN_REPLACEMENT_BUSY"

    # 3. apply (no double-lock deadlock; monotonic version bump + backup)
    skill_file = plugin_dir / "skills" / "demo-skill" / "SKILL.md"
    before_bytes = skill_file.read_bytes()
    after_bytes = b"# Demo Skill\nOptimized rules v2.\n"
    backup_dir = tmp_path / "backups" / "bkp-001"
    before_replace_called: list[str] = []

    async def fake_before_replace(pid: str):
        before_replace_called.append(pid)
        return None

    ok, applied = await replacement.handle_local_plugin_upgrade(
        {
            "local_replace_action": "apply",
            "id": "demo-skill-plugin",
            "baseline_plugin_fingerprint": baseline_fp,
            "backup_id": "bkp-001",
            "backup_dir": str(backup_dir),
            "candidate_files": {
                "skills/demo-skill/SKILL.md": {
                    "before_sha256": hashlib.sha256(before_bytes).hexdigest(),
                    "after_sha256": hashlib.sha256(after_bytes).hexdigest(),
                    "content_base64": base64.b64encode(after_bytes).decode("ascii"),
                }
            },
        },
        before_replace=fake_before_replace,
        assert_idle=lambda pid: None,
    )
    assert ok is True
    assert applied["new_version"] == "1.0.1"
    assert applied["state"] == "installed_pending_reload"
    assert before_replace_called == ["demo-skill-plugin"]
    assert skill_file.read_bytes() == after_bytes
    assert (backup_dir / "backup-meta.json").is_file()

    # 4. rollback restores 1.0.0
    ok_rb, rolled = await replacement.handle_local_plugin_upgrade(
        {
            "local_replace_action": "rollback",
            "id": "demo-skill-plugin",
            "backup_id": "bkp-001",
            "backup_dir": str(backup_dir),
            "expected_backup_fingerprint": baseline_fp,
            "expected_installed_fingerprint": applied["new_fingerprint"],
        },
        before_replace=fake_before_replace,
        assert_idle=lambda pid: None,
    )
    assert ok_rb is True
    assert rolled["restored_version"] == "1.0.0"
    assert skill_file.read_bytes() == before_bytes
    assert package_fingerprint(plugin_dir) == baseline_fp


def test_windows_ntfs_backoff_retry_and_readonly_rmtree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "src.txt"
    dst = tmp_path / "dst.txt"
    src.write_text("new", encoding="utf-8")
    dst.write_text("old", encoding="utf-8")

    real_replace = os.replace
    attempts = {"count": 0}

    def flaky_replace(a, b):
        attempts["count"] += 1
        if attempts["count"] < 3:
            err = PermissionError("WinError 32 sharing violation")
            err.winerror = 32  # type: ignore[attr-defined]
            raise err
        return real_replace(a, b)

    monkeypatch.setattr(replacement.os, "replace", flaky_replace)
    monkeypatch.setattr(replacement.time, "sleep", lambda _s: None)

    replacement._replace_path_retry(src, dst)
    assert attempts["count"] == 3
    assert dst.read_text(encoding="utf-8") == "new"

    ro_dir = tmp_path / "readonly_tree"
    ro_dir.mkdir()
    ro_file = ro_dir / "locked.txt"
    ro_file.write_text("ro", encoding="utf-8")
    os.chmod(ro_file, stat.S_IREAD)
    replacement._rmtree_robust(ro_dir)
    assert not ro_dir.exists()


@pytest.mark.asyncio
async def test_interface_routes_local_replace_action(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    async def fake_handler(params, *, before_replace=None, assert_idle=None):
        captured["params"] = params
        captured["has_before"] = callable(before_replace)
        captured["has_idle"] = callable(assert_idle)
        return True, {"handler_version": "local-replace-v1"}

    monkeypatch.setattr(replacement, "handle_local_plugin_upgrade", fake_handler)
    swarm = object.__new__(JiuWenSwarm)
    swarm._adapter = SimpleNamespace(
        assert_plugin_replacement_idle=lambda pid: None,
        prepare_plugin_replacement=AsyncMock(return_value=None),
    )

    req = AgentRequest(
        request_id="req-up-1",
        channel_id="web",
        session_id="sess-1",
        req_method=ReqMethod.PLUGIN_PACKAGES_INSTALL,
        params={"local_replace_action": "probe"},
    )
    resp = await swarm._handle_package_catalog_request(req)
    assert resp is not None
    assert resp.ok is True
    assert resp.payload == {"handler_version": "local-replace-v1"}
    assert captured["has_before"] is True
    assert captured["has_idle"] is True


@pytest.mark.asyncio
async def test_load_plugins_for_request_writes_atomic_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "data"
    plugin_dir = _create_sample_plugin(tmp_path / "installed", plugin_id="receipt-plugin", version="1.0.1")
    monkeypatch.setattr(common_utils, "get_user_workspace_dir", lambda: workspace)

    receipt = _write_plugin_load_receipt(
        "receipt-plugin",
        plugin_dir,
        loaded_version="1.0.1",
        session_id="sess-new-1",
        request_id="req-new-1",
    )
    receipt_path = workspace / "plugin-load-receipts" / "receipt-plugin.json"
    assert receipt_path.is_file()
    saved = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert saved["plugin_id"] == "receipt-plugin"
    assert saved["loaded_version"] == "1.0.1"
    assert saved["session_id"] == "sess-new-1"
    assert saved["request_id"] == "req-new-1"
    assert saved["fingerprint"] == receipt["fingerprint"]

    # Also verify _load_plugins_for_request invokes receipt write
    adapter = object.__new__(JiuWenSwarmDeepAdapter)
    adapter._loaded_plugins = {}
    adapter._instance = SimpleNamespace(load_plugin=AsyncMock(return_value="rec-1"))
    adapter._select_rsi_harness_for_request = AsyncMock()
    monkeypatch.setattr(catalog, "resolve_plugin_dir", lambda name: plugin_dir)
    monkeypatch.setattr(catalog, "read_manifest_version", lambda d: "1.0.1")

    await adapter._load_plugins_for_request(
        {"plugin_names": ["receipt-plugin"]},
        session_id="sess-new-2",
        request_id="req-new-2",
    )
    updated = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert updated["session_id"] == "sess-new-2"
    assert updated["request_id"] == "req-new-2"


def test_ensure_bundled_application_plugins_seed_upgrade_and_no_downgrade(tmp_path: Path) -> None:
    src_root = tmp_path / "resources" / "application_plugins"
    dst_root = tmp_path / "data" / "application_plugins"
    seed = src_root / "flash-rsi-lab"
    (seed / "frontend" / "dist").mkdir(parents=True)
    (seed / "frontend" / "node_modules" / "pkg").mkdir(parents=True)
    (seed / "frontend" / "node_modules" / "pkg" / "index.js").write_text("module.exports={}", encoding="utf-8")
    (seed / "__pycache__").mkdir(parents=True)
    (seed / "__pycache__" / "junk.pyc").write_bytes(b"pyc")
    (seed / ".pytest_cache").mkdir(parents=True)
    (seed / ".pytest_cache" / "README.md").write_text("cache", encoding="utf-8")
    (seed / ".git").mkdir(parents=True)
    (seed / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (seed / "logs").mkdir(parents=True)
    (seed / "logs" / "debug.log").write_text("log", encoding="utf-8")
    (seed / "calls").mkdir(parents=True)
    (seed / "calls" / "c1.json").write_text("{}", encoding="utf-8")
    (seed / "runs").mkdir(parents=True)
    (seed / "runs" / "r1.json").write_text("{}", encoding="utf-8")
    (seed / "runtime").mkdir(parents=True)
    (seed / "runtime" / "runtime-manifest.json").write_text("{}", encoding="utf-8")
    (seed / ".deploy-receipt.json").write_text("{}", encoding="utf-8")
    (seed / ".DS_Store").write_bytes(b"\x00\x01")
    (seed / "stray.log").write_text("trace", encoding="utf-8")
    (seed / "extension.yaml").write_text("id: flash-rsi-lab\n", encoding="utf-8")
    (seed / "manifest.json").write_text(
        json.dumps({"id": "flash-rsi-lab", "version": "1.0.0"}), encoding="utf-8"
    )
    (seed / "frontend" / "dist" / "index.html").write_text("<h1>v1</h1>", encoding="utf-8")

    # 1. Initial seed excludes dev/runtime artifacts
    common_utils._ensure_bundled_application_plugins(src_root, dst_root)
    installed = dst_root / "flash-rsi-lab"
    assert (installed / "frontend" / "dist" / "index.html").read_text(encoding="utf-8") == "<h1>v1</h1>"
    for forbidden in (
        installed / "__pycache__",
        installed / "frontend" / "node_modules",
        installed / ".pytest_cache",
        installed / ".git",
        installed / "logs",
        installed / "calls",
        installed / "runs",
        installed / "runtime" / "runtime-manifest.json",
        installed / ".deploy-receipt.json",
        installed / ".DS_Store",
        installed / "stray.log",
    ):
        assert not forbidden.exists(), f"unexpected artifact copied: {forbidden}"

    # 2. Version bump triggers atomic upgrade
    (seed / "manifest.json").write_text(
        json.dumps({"id": "flash-rsi-lab", "version": "1.1.0"}), encoding="utf-8"
    )
    (seed / "frontend" / "dist" / "index.html").write_text("<h1>v1.1</h1>", encoding="utf-8")
    common_utils._ensure_bundled_application_plugins(src_root, dst_root)
    assert (installed / "frontend" / "dist" / "index.html").read_text(encoding="utf-8") == "<h1>v1.1</h1>"

    # 3. Newer manually installed version (2.0.0) is NOT downgraded by bundled 1.1.0
    (installed / "manifest.json").write_text(
        json.dumps({"id": "flash-rsi-lab", "version": "2.0.0"}), encoding="utf-8"
    )
    (installed / "frontend" / "dist" / "index.html").write_text("<h1>v2-manual</h1>", encoding="utf-8")
    common_utils._ensure_bundled_application_plugins(src_root, dst_root)
    assert (installed / "frontend" / "dist" / "index.html").read_text(encoding="utf-8") == "<h1>v2-manual</h1>"


def test_exe_entry_flashrsi_dispatch_and_spec_bundling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = Path(__file__).resolve().parents[4]
    entry_path = repo_root / "scripts" / "jiuwenswarm_exe_entry.py"
    spec_path = repo_root / "scripts" / "jiuwenswarm.spec"

    # Verify spec explicitly bundles flash-rsi-lab and excludes dev/runtime artifacts
    spec_text = spec_path.read_text(encoding="utf-8")
    assert '"application_plugins"' in spec_text
    assert '"flash-rsi-lab"' in spec_text
    assert '"node_modules"' in spec_text
    assert '"runtime-manifest.json"' in spec_text
    assert '".deploy-receipt.json"' in spec_text
    assert '".DS_Store"' in spec_text
    assert '"jiuwenswarm.channels.process_cli"' in spec_text

    # Load jiuwenswarm_exe_entry.py dynamically and verify --_flashrsi-* dispatch
    mod_spec = importlib.util.spec_from_file_location("test_exe_entry_mod", entry_path)
    assert mod_spec is not None and mod_spec.loader is not None
    exe_mod = importlib.util.module_from_spec(mod_spec)
    mod_spec.loader.exec_module(exe_mod)

    probe_out = tmp_path / "dispatch_out.json"
    fake_bootstrap = tmp_path / "bootstrap_entry.py"
    fake_bootstrap.write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        f"Path({str(probe_out)!r}).write_text(json.dumps({{'argv': sys.argv, 'cwd': os.getcwd()}}), encoding='utf-8')\n"
        "raise SystemExit(0)\n",
        encoding="utf-8",
    )
    caller_cwd = tmp_path / "caller_dir"
    caller_cwd.mkdir()

    monkeypatch.setenv("FLASH_RSI_BOOTSTRAP_ENTRY", str(fake_bootstrap))
    monkeypatch.setattr(exe_mod, "_ORIGINAL_CWD", str(caller_cwd))
    monkeypatch.setattr(sys, "argv", ["jiuwenswarm.exe", "--_flashrsi-runner", "run", "--flag"])

    rc = exe_mod._dispatch()
    assert rc == 0
    recorded = json.loads(probe_out.read_text(encoding="utf-8"))
    assert recorded["argv"][1:4] == ["--mode", "runner", "--cwd"]
    assert Path(recorded["argv"][4]).resolve() == caller_cwd.resolve()
    assert recorded["argv"][5:] == ["--", "run", "--flag"]
    assert Path(recorded["cwd"]).resolve() == caller_cwd.resolve()


def test_prepare_workspace_creates_empty_env_when_template_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pkg_root = tmp_path / "pkg"
    res = pkg_root / "resources"
    (res / "agent" / "workspace" / "memory").mkdir(parents=True)
    (res / "config.yaml").write_text("preferred_language: zh\n", encoding="utf-8")
    (res / "application_plugins" / "flash-rsi-lab").mkdir(parents=True)
    (res / "application_plugins" / "flash-rsi-lab" / "extension.yaml").write_text(
        "id: flash-rsi-lab\n", encoding="utf-8"
    )
    (res / "application_plugins" / "flash-rsi-lab" / "manifest.json").write_text(
        json.dumps({"id": "flash-rsi-lab", "version": "1.0.0"}), encoding="utf-8"
    )

    monkeypatch.setattr(common_utils, "_find_package_root", lambda: pkg_root)
    monkeypatch.setattr(common_utils, "_find_config_template_path", lambda: res / "config.yaml")
    monkeypatch.setattr(common_utils, "_install_default_builtin_skills", lambda **kw: None)
    monkeypatch.setattr(common_utils, "_ensure_mcp_builtins", lambda **kw: None)

    workspace = tmp_path / "user_data"
    common_utils.prepare_workspace(overwrite=False, workspace_dir=workspace, migrate_config=False)
    assert (workspace / "config" / ".env").is_file()
    assert (workspace / "config" / ".env").read_text(encoding="utf-8") == ""
    assert (workspace / "application_plugins" / "flash-rsi-lab" / "manifest.json").is_file()
