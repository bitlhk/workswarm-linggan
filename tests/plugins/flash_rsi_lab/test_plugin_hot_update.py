"""End-to-end TDD tests for FinRSI (flash-rsi-lab) standalone plugin hot-update & rollback."""

from __future__ import annotations

import asyncio
import hashlib
import http.server
import importlib.util
import io
import json
import logging
import shutil
import socketserver
import sys
import tarfile
import threading
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "jiuwenswarm" / "resources" / "application_plugins" / "flash-rsi-lab"
INSTALLER_PATH = REPO_ROOT / "scripts" / "install_flash_rsi_plugin.py"


def _load_installer():
    spec = importlib.util.spec_from_file_location("test_flash_rsi_hot_installer", INSTALLER_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["test_flash_rsi_hot_installer"] = mod
    spec.loader.exec_module(mod)
    return mod


class _SpyChannel:
    def __init__(self) -> None:
        self.methods: dict[str, dict[str, Any]] = {}
        self.responses: list[dict[str, Any]] = []

    def register_method(self, name: str, handler: Any, *, local_only: bool = False) -> None:
        self.methods[name] = {"handler": handler, "local_only": bool(local_only)}

    async def send_response(self, ws: Any, req_id: Any, *, ok: bool, payload: dict[str, Any]) -> None:
        self.responses.append({"req_id": req_id, "ok": ok, "payload": payload})


def _make_v2_source(
    tmp_path: Path,
    *,
    tools_marker: str = "v0.2.1-tools",
    ext_marker: str = "v0.2.1-ext",
    html_marker: str = "<!-- finrsi-v0.2.1 -->",
) -> Path:
    v2_src = tmp_path / "v2_src"
    shutil.copytree(
        PLUGIN_ROOT,
        v2_src,
        symlinks=False,
        ignore=shutil.ignore_patterns("__pycache__", "node_modules", "*.pyc", "*.pyo"),
    )

    # Modify tools/flash_lab_api.py to emit a clear v0.2.1 runtime marker in _bootstrap
    api_path = v2_src / "tools" / "flash_lab_api.py"
    api_text = api_path.read_text(encoding="utf-8")
    target = '"readiness": services.readiness(),'
    assert target in api_text
    api_text = api_text.replace(
        target,
        f'{target}\n        "hot_update_marker": {tools_marker!r},',
        1,
    )
    api_path.write_text(api_text, encoding="utf-8", newline="\n")

    # Modify extension.py itself to emit a clear v0.2.1 delegate marker in handle_meta
    ext_path = v2_src / "extension.py"
    ext_text = ext_path.read_text(encoding="utf-8")
    meta_anchor = '"display_name": DISPLAY_NAME,'
    assert meta_anchor in ext_text
    ext_text = ext_text.replace(
        meta_anchor,
        f'{meta_anchor}\n                "extension_rev": {ext_marker!r},',
        1,
    )
    ext_path.write_text(ext_text, encoding="utf-8", newline="\n")

    # Modify frontend/dist/index.html + build.json to verify cache-busting revision changes
    idx_path = v2_src / "frontend" / "dist" / "index.html"
    idx_text = idx_path.read_text(encoding="utf-8") + f"\n{html_marker}\n"
    idx_path.write_text(idx_text, encoding="utf-8", newline="\n")

    build_json_path = v2_src / "frontend" / "dist" / "build.json"
    build_meta = json.loads(build_json_path.read_text(encoding="utf-8"))
    new_idx_sha = hashlib.sha256(idx_path.read_bytes()).hexdigest()
    for entry in build_meta.get("files", []):
        if isinstance(entry, dict) and entry.get("path") == "index.html":
            entry["sha256"] = new_idx_sha
    build_json_path.write_text(
        json.dumps(build_meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return v2_src


def test_hot_update_v020_to_v021_reloads_modules_metadata_cache_bust_preserves_data_and_rolls_back(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent_gateway.extensions.application_host import application_plugin_manifest
    from agent_gateway.extensions.loader import ExtensionLoader
    from agent_gateway.extensions.registry import ExtensionRegistry
    from jiuwenswarm.common import utils as common_utils

    installer = _load_installer()
    isolated = tmp_path / "isolated_home"
    data_root = isolated / "flash-rsi-lab"
    monkeypatch.setenv("JIUWENSWARM_DATA_DIR", str(isolated))

    archive_v1 = tmp_path / "flash-rsi-lab-0.2.0.tar.gz"
    archive_v2 = tmp_path / "flash-rsi-lab-0.2.1.tar.gz"

    # 1. Package & install v0.2.0 into isolated host
    assert installer.main([
        "package",
        "--source", str(PLUGIN_ROOT),
        "--version", "0.2.0",
        "--output", str(archive_v1),
        "--workswarm-python", sys.executable,
    ]) == 0
    assert installer.main([
        "install",
        "--source", str(archive_v1),
        "--install-isolated", str(isolated),
        "--workswarm-python", sys.executable,
    ]) == 0

    installed_dir = isolated / "application_plugins" / "flash-rsi-lab"
    assert installer._read_plugin_version(installed_dir) == "0.2.0"
    assert json.loads((installed_dir / "manifest.json").read_text(encoding="utf-8"))["version"] == "0.2.0"

    # 2. Seed persistent experiment data in BOTH standard data_root and in-plugin directory
    ext_run_file = data_root / "runs" / "run_001" / "final.json"
    ext_run_file.parent.mkdir(parents=True, exist_ok=True)
    ext_run_file.write_text(json.dumps({"run_id": "run_001", "score": 95}), encoding="utf-8")
    ext_receipt = data_root / "plugin-load-receipts" / "demo-plugin.json"
    ext_receipt.parent.mkdir(parents=True, exist_ok=True)
    ext_receipt.write_text(json.dumps({"loaded_version": "0.1.3"}), encoding="utf-8")

    local_run_file = installed_dir / "runs" / "local_run_001" / "state.json"
    local_run_file.parent.mkdir(parents=True, exist_ok=True)
    local_run_file.write_text(json.dumps({"local": True}), encoding="utf-8")
    local_receipt = installed_dir / "plugin-load-receipts" / "local-demo.json"
    local_receipt.parent.mkdir(parents=True, exist_ok=True)
    local_receipt.write_text(json.dumps({"local_receipt": True}), encoding="utf-8")

    # 3. Boot a live in-memory ExtensionRegistry + ExtensionLoader (NO restart after this point!)
    registry = ExtensionRegistry(
        callback_framework=None,
        config={},
        logger=logging.getLogger("hot-update-test"),
    )
    loader = ExtensionLoader(registry)
    asyncio.run(loader.load_extension(installed_dir))
    plugin = registry.get_application_plugin("flash-rsi-lab")
    assert plugin is not None

    channel = _SpyChannel()
    plugin.bind_web_channel(channel, None)
    assert "plugin.flash_rsi_lab.meta" in channel.methods
    assert "plugin.flash_rsi_lab.http" in channel.methods
    assert "plugin.flash_rsi_lab.reload" in channel.methods
    assert all(m["local_only"] for m in channel.methods.values())

    # Verify v0.2.0 manifest, cache-busting entry_url, meta, and bootstrap API
    m_v1 = application_plugin_manifest(registry)
    p_v1 = [p for p in m_v1["plugins"] if p["plugin_id"] == "flash-rsi-lab"][0]
    assert p_v1["plugin_version"] == "0.2.0"
    assert "?v=0.2.0-" in p_v1["entry_url"]

    asyncio.run(channel.methods["plugin.flash_rsi_lab.meta"]["handler"](None, "meta-1", {}, None))
    meta_v1 = channel.responses[-1]["payload"]
    assert meta_v1["success"] is True
    assert meta_v1["version"] == "0.2.0"
    assert "extension_rev" not in meta_v1

    asyncio.run(
        channel.methods["plugin.flash_rsi_lab.http"]["handler"](
            None, "boot-1", {"method": "GET", "path": "/api/bootstrap"}, None
        )
    )
    boot_v1 = channel.responses[-1]["payload"]
    assert boot_v1["success"] is True
    assert "hot_update_marker" not in boot_v1

    # 4. Build v0.2.1 tarball and execute `hot-update` while registry stays alive in-memory
    v2_src = _make_v2_source(tmp_path)
    assert installer.main([
        "package",
        "--source", str(v2_src),
        "--version", "0.2.1",
        "--output", str(archive_v2),
        "--workswarm-python", sys.executable,
    ]) == 0
    assert installer.main([
        "hot-update",
        "--source", str(archive_v2),
        "--install-isolated", str(isolated),
        "--workswarm-python", sys.executable,
    ]) == 0

    # Verify disk version sync across extension.yaml, manifest.json, plugin-package.json
    assert installer._read_plugin_version(installed_dir) == "0.2.1"
    assert json.loads((installed_dir / "manifest.json").read_text(encoding="utf-8"))["version"] == "0.2.1"
    assert json.loads((installed_dir / "plugin-package.json").read_text(encoding="utf-8"))["version"] == "0.2.1"

    # Verify host startup bundler will NEVER downgrade hot-updated v0.2.1 back to bundled v0.2.0
    assert common_utils._bundled_plugin_should_sync(
        seed_version="0.2.0",
        seed_signature="0.2.0:deadbeef",
        target_dir=installed_dir,
        overwrite=False,
    ) is False

    # 5. WITHOUT restarting Gateway/Registry, live manifest + meta + tools + extension.py must reflect v0.2.1!
    m_v2 = application_plugin_manifest(registry)
    p_v2 = [p for p in m_v2["plugins"] if p["plugin_id"] == "flash-rsi-lab"][0]
    assert p_v2["plugin_version"] == "0.2.1"
    assert "?v=0.2.1-" in p_v2["entry_url"]
    assert p_v2["entry_url"] != p_v1["entry_url"]

    asyncio.run(channel.methods["plugin.flash_rsi_lab.meta"]["handler"](None, "meta-2", {}, None))
    meta_v2 = channel.responses[-1]["payload"]
    assert meta_v2["success"] is True
    assert meta_v2["version"] == "0.2.1"
    assert meta_v2["extension_rev"] == "v0.2.1-ext"

    asyncio.run(
        channel.methods["plugin.flash_rsi_lab.http"]["handler"](
            None, "boot-2", {"method": "GET", "path": "/api/bootstrap"}, None
        )
    )
    boot_v2 = channel.responses[-1]["payload"]
    assert boot_v2["success"] is True
    assert boot_v2["hot_update_marker"] == "v0.2.1-tools"

    # Explicit HTTP/RPC reload endpoint also succeeds cleanly
    asyncio.run(
        channel.methods["plugin.flash_rsi_lab.http"]["handler"](
            None, "reload-1", {"method": "POST", "path": "/api/plugin/reload"}, None
        )
    )
    reload_resp = channel.responses[-1]["payload"]
    assert reload_resp["success"] is True
    assert reload_resp["version"] == "0.2.1"

    # Persistent data intact after hot-update
    assert json.loads(ext_run_file.read_text(encoding="utf-8"))["score"] == 95
    assert json.loads(ext_receipt.read_text(encoding="utf-8"))["loaded_version"] == "0.1.3"
    assert json.loads(local_run_file.read_text(encoding="utf-8"))["local"] is True
    assert json.loads(local_receipt.read_text(encoding="utf-8"))["local_receipt"] is True

    # Create additional post-upgrade run data before rollback
    ext_run_v2 = data_root / "runs" / "run_002_after_v021" / "final.json"
    ext_run_v2.parent.mkdir(parents=True, exist_ok=True)
    ext_run_v2.write_text(json.dumps({"run_id": "run_002", "score": 98}), encoding="utf-8")
    local_run_v2 = installed_dir / "runs" / "local_run_002" / "state.json"
    local_run_v2.parent.mkdir(parents=True, exist_ok=True)
    local_run_v2.write_text(json.dumps({"after_v021": True}), encoding="utf-8")

    # 6. Rollback to v0.2.0 while registry stays alive in-memory
    assert installer.main([
        "rollback",
        "--install-isolated", str(isolated),
    ]) == 0
    assert installer._read_plugin_version(installed_dir) == "0.2.0"
    assert json.loads((installed_dir / "manifest.json").read_text(encoding="utf-8"))["version"] == "0.2.0"

    # Live manifest + meta + tools + extension.py revert cleanly to v0.2.0 without restart!
    m_rb = application_plugin_manifest(registry)
    p_rb = [p for p in m_rb["plugins"] if p["plugin_id"] == "flash-rsi-lab"][0]
    assert p_rb["plugin_version"] == "0.2.0"
    assert p_rb["entry_url"] == p_v1["entry_url"]

    asyncio.run(channel.methods["plugin.flash_rsi_lab.meta"]["handler"](None, "meta-3", {}, None))
    meta_rb = channel.responses[-1]["payload"]
    assert meta_rb["success"] is True
    assert meta_rb["version"] == "0.2.0"
    assert "extension_rev" not in meta_rb

    asyncio.run(
        channel.methods["plugin.flash_rsi_lab.http"]["handler"](
            None, "boot-3", {"method": "GET", "path": "/api/bootstrap"}, None
        )
    )
    boot_rb = channel.responses[-1]["payload"]
    assert boot_rb["success"] is True
    assert "hot_update_marker" not in boot_rb

    # ALL pre-upgrade AND post-upgrade persistent data intact after rollback
    assert json.loads(ext_run_file.read_text(encoding="utf-8"))["score"] == 95
    assert json.loads(ext_run_v2.read_text(encoding="utf-8"))["score"] == 98
    assert json.loads(ext_receipt.read_text(encoding="utf-8"))["loaded_version"] == "0.1.3"
    assert json.loads(local_run_file.read_text(encoding="utf-8"))["local"] is True
    assert json.loads(local_run_v2.read_text(encoding="utf-8"))["after_v021"] is True


def test_package_manifest_integrity_rejects_tampered_tarball(tmp_path: Path) -> None:
    installer = _load_installer()
    isolated = tmp_path / "isolated_integrity"
    archive_v1 = tmp_path / "v1.tar.gz"
    tampered = tmp_path / "v2_tampered.tar.gz"

    assert installer.main([
        "package",
        "--source", str(PLUGIN_ROOT),
        "--version", "0.2.0",
        "--output", str(archive_v1),
        "--workswarm-python", sys.executable,
    ]) == 0
    assert installer.main([
        "install",
        "--source", str(archive_v1),
        "--install-isolated", str(isolated),
        "--workswarm-python", sys.executable,
    ]) == 0

    # Tamper with frontend/dist/index.html inside a copied tarball without updating plugin-package.json
    with tarfile.open(archive_v1, "r:gz") as src_tf, tarfile.open(tampered, "w:gz") as dst_tf:
        for member in src_tf.getmembers():
            data = src_tf.extractfile(member).read() if member.isfile() else b""
            if member.name.endswith("/frontend/dist/index.html"):
                data += b"\n<!-- tampered -->\n"
                member.size = len(data)
            dst_tf.addfile(member, io.BytesIO(data))

    with pytest.raises(RuntimeError, match="integrity|sha256|mismatch"):
        installer.main([
            "hot-update",
            "--source", str(tampered),
            "--install-isolated", str(isolated),
            "--workswarm-python", sys.executable,
        ])

    # Installed v0.2.0 remains intact
    installed_dir = isolated / "application_plugins" / "flash-rsi-lab"
    assert installer._read_plugin_version(installed_dir) == "0.2.0"


def test_fastapi_asset_route_serves_cache_busted_entry_url_and_hot_updates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from agent_gateway.extensions.application_host import mount_application_plugin_http_routes
    from agent_gateway.extensions.loader import ExtensionLoader
    from agent_gateway.extensions.registry import ExtensionRegistry

    installer = _load_installer()
    isolated = tmp_path / "isolated_http"
    monkeypatch.setenv("JIUWENSWARM_DATA_DIR", str(isolated))

    archive_v1 = tmp_path / "v1.tar.gz"
    archive_v2 = tmp_path / "v2.tar.gz"
    assert installer.main([
        "package",
        "--source", str(PLUGIN_ROOT),
        "--version", "0.2.0",
        "--output", str(archive_v1),
        "--workswarm-python", sys.executable,
    ]) == 0
    assert installer.main([
        "install",
        "--source", str(archive_v1),
        "--install-isolated", str(isolated),
        "--workswarm-python", sys.executable,
    ]) == 0

    installed_dir = isolated / "application_plugins" / "flash-rsi-lab"
    registry = ExtensionRegistry(callback_framework=None, config={}, logger=logging.getLogger("http-hot-test"))
    loader = ExtensionLoader(registry)
    asyncio.run(loader.load_extension(installed_dir))

    app = FastAPI()
    mount_application_plugin_http_routes(app, registry)
    client = TestClient(app)

    # v0.2.0 HTTP manifest + asset response
    resp1 = client.get("/api/application-plugins")
    assert resp1.status_code == 200
    entry_v1 = [p for p in resp1.json()["plugins"] if p["plugin_id"] == "flash-rsi-lab"][0]
    assert entry_v1["plugin_version"] == "0.2.0"
    html_v1 = client.get(entry_v1["entry_url"])
    assert html_v1.status_code == 200
    assert html_v1.headers.get("cache-control") == "no-cache"
    assert "<!-- finrsi-v0.2.1 -->" not in html_v1.text

    # Hot-update to v0.2.1 without touching FastAPI app or ExtensionRegistry
    v2_src = _make_v2_source(tmp_path, html_marker="<!-- finrsi-v0.2.1 -->")
    assert installer.main([
        "package",
        "--source", str(v2_src),
        "--version", "0.2.1",
        "--output", str(archive_v2),
        "--workswarm-python", sys.executable,
    ]) == 0
    assert installer.main([
        "hot-update",
        "--source", str(archive_v2),
        "--install-isolated", str(isolated),
        "--workswarm-python", sys.executable,
    ]) == 0

    # v0.2.1 HTTP manifest returns new cache-busted URL and serves new HTML immediately
    resp2 = client.get("/api/application-plugins")
    assert resp2.status_code == 200
    entry_v2 = [p for p in resp2.json()["plugins"] if p["plugin_id"] == "flash-rsi-lab"][0]
    assert entry_v2["plugin_version"] == "0.2.1"
    assert entry_v2["entry_url"] != entry_v1["entry_url"]
    html_v2 = client.get(entry_v2["entry_url"])
    assert html_v2.status_code == 200
    assert html_v2.headers.get("cache-control") == "no-cache"
    assert "<!-- finrsi-v0.2.1 -->" in html_v2.text


def test_hot_update_and_rollback_notify_gateway_manifest_endpoint(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    installer = _load_installer()
    isolated = tmp_path / "isolated_gw"
    archive_v1 = tmp_path / "v1.tar.gz"
    archive_v2 = tmp_path / "v2.tar.gz"
    hits: list[str] = []

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            hits.append(self.path)
            installed_dir = isolated / "application_plugins" / "flash-rsi-lab"
            ver = installer._read_plugin_version(installed_dir) if installed_dir.is_dir() else "unknown"
            body = json.dumps({
                "api_version": 1,
                "plugins": [{
                    "plugin_id": "flash-rsi-lab",
                    "plugin_version": ver,
                    "entry_url": f"/api/application-plugins/flash-rsi-lab/assets/index.html?v={ver}-test",
                }],
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: Any) -> None:
            return

    server = socketserver.TCPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        gw_url = f"http://127.0.0.1:{port}"
        assert installer.main([
            "package", "--source", str(PLUGIN_ROOT), "--version", "0.2.0",
            "--output", str(archive_v1), "--workswarm-python", sys.executable,
        ]) == 0
        assert installer.main([
            "install", "--source", str(archive_v1), "--install-isolated", str(isolated),
            "--workswarm-python", sys.executable,
        ]) == 0
        capsys.readouterr()

        v2_src = _make_v2_source(tmp_path)
        assert installer.main([
            "package", "--source", str(v2_src), "--version", "0.2.1",
            "--output", str(archive_v2), "--workswarm-python", sys.executable,
        ]) == 0
        capsys.readouterr()

        rc_up = installer.main([
            "hot-update",
            "--source", str(archive_v2),
            "--install-isolated", str(isolated),
            "--workswarm-python", sys.executable,
            "--gateway-url", gw_url,
        ])
        assert rc_up == 0
        out_up = json.loads(capsys.readouterr().out)
        assert out_up["gateway_reload"]["notified"] is True
        assert out_up["gateway_reload"]["plugin_version"] == "0.2.1"
        assert "?v=0.2.1-" in out_up["gateway_reload"]["entry_url"]

        rc_rb = installer.main([
            "rollback",
            "--install-isolated", str(isolated),
            "--gateway-url", gw_url,
        ])
        assert rc_rb == 0
        out_rb = json.loads(capsys.readouterr().out)
        assert out_rb["gateway_reload"]["notified"] is True
        assert out_rb["gateway_reload"]["plugin_version"] == "0.2.0"
        assert len(hits) >= 2
    finally:
        server.shutdown()
        server.server_close()
