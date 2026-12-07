"""Cross-platform, Linggan SSO, runtime doctor, and 4-gate installer tests for FlashRSI plugin."""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import importlib.util
import json
import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "jiuwenswarm" / "resources" / "application_plugins" / "flash-rsi-lab"
INSTALLER_PATH = REPO_ROOT / "scripts" / "install_flash_rsi_plugin.py"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_plugin_runtime():
    if str(PLUGIN_ROOT) not in sys.path:
        sys.path.insert(0, str(PLUGIN_ROOT))
    pfs = importlib.import_module("runtime.platform_fs")
    pproc = importlib.import_module("runtime.platform_proc")
    doctor = importlib.import_module("runtime.doctor")
    return pfs, pproc, doctor


def test_platform_fs_lock_lf_and_private_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pfs, _, _ = _load_plugin_runtime()

    # 1. CRLF -> LF determinism & identical SHA-256
    lf_file = tmp_path / "skill_lf.md"
    crlf_file = tmp_path / "skill_crlf.md"
    pfs.write_utf8_lf(lf_file, "line1\nline2\n")
    pfs.write_utf8_lf(crlf_file, "line1\r\nline2\r\n")
    assert lf_file.read_bytes() == crlf_file.read_bytes() == b"line1\nline2\n"
    assert hashlib.sha256(lf_file.read_bytes()).hexdigest() == hashlib.sha256(crlf_file.read_bytes()).hexdigest()
    assert pfs.read_utf8_lf(crlf_file) == "line1\nline2\n"

    # 2. Private directory enforcement (POSIX + Windows simulation)
    priv = tmp_path / "priv"
    priv.mkdir(mode=0o700)
    assert pfs.is_private_dir(priv) is True
    if os.name != "nt":
        world = tmp_path / "world"
        world.mkdir(mode=0o755)
        world.chmod(0o755)
        assert pfs.is_private_dir(world) is False

    link_dir = tmp_path / "link_priv"
    link_dir.symlink_to(priv)
    assert pfs.is_private_dir(link_dir) is False

    monkeypatch.setattr(pfs, "is_windows", lambda: True)
    assert pfs.is_private_dir(priv, allow_root=tmp_path) is True
    assert pfs.is_private_dir(link_dir, allow_root=tmp_path) is False
    monkeypatch.undo()

    # 3. open_nofollow_read blocks symlinks & escaping paths
    secret = tmp_path / "outside.txt"
    secret.write_text("nope", encoding="utf-8")
    escape_link = priv / "escape.txt"
    escape_link.symlink_to(secret)
    with pytest.raises((ValueError, OSError)):
        pfs.open_nofollow_read(escape_link, root=priv)

    # 4. Concurrent inter-thread run_file_lock mutual exclusion
    lock_path = tmp_path / "run.lock"
    overlap = []
    active = 0
    guard = threading.Lock()

    def _worker() -> None:
        nonlocal active
        with pfs.run_file_lock(lock_path, timeout_seconds=5.0):
            with guard:
                active += 1
                overlap.append(active)
            time.sleep(0.03)
            with guard:
                active -= 1

    threads = [threading.Thread(target=_worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert overlap == [1, 1, 1, 1]


def test_platform_fs_windows_retry_and_short_call_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pfs, _, _ = _load_plugin_runtime()

    # 1. rmtree_robust clears read-only bits and retries transient PermissionError
    ro_dir = tmp_path / "ro_tree"
    ro_dir.mkdir()
    ro_file = ro_dir / "locked.txt"
    ro_file.write_text("readonly", encoding="utf-8")
    ro_file.chmod(0o444)
    pfs.rmtree_robust(ro_dir)
    assert not ro_dir.exists()

    # 2. atomic_replace_dir_retry recovers from transient PermissionError
    src = tmp_path / "src_dir"
    dst = tmp_path / "dst_dir"
    src.mkdir()
    dst.mkdir()
    (src / "version.txt").write_text("new", encoding="utf-8")
    (dst / "version.txt").write_text("old", encoding="utf-8")
    real_replace = os.replace
    attempts = {"n": 0}

    def _flaky_replace(a, b):
        attempts["n"] += 1
        if attempts["n"] == 1:
            err = PermissionError("simulated WinError 32")
            err.winerror = 32
            raise err
        return real_replace(a, b)

    monkeypatch.setattr(pfs, "is_windows", lambda: True)
    monkeypatch.setattr(pfs, "_RETRY_DELAYS_S", (0.001, 0.001))
    monkeypatch.setattr(os, "replace", _flaky_replace)
    pfs.atomic_replace_dir_retry(src, dst)
    assert attempts["n"] >= 2
    assert (dst / "version.txt").read_text(encoding="utf-8") == "new"
    monkeypatch.undo()

    # 3. short_native_call_root copies back events, config, receipt, and installed plugin
    call_dir = tmp_path / "call_001"
    call_dir.mkdir()
    with pfs.short_native_call_root(call_dir, force_short=True) as short_root:
        assert short_root != call_dir / "native"
        (short_root / "events.jsonl").write_text('{"type":"event"}\n', encoding="utf-8")
        (short_root / "data" / "config").mkdir(parents=True)
        (short_root / "data" / "config" / "config.yaml").write_text("permissions: {}\n", encoding="utf-8")
        plugin_dir = short_root / "data" / "workspace" / "plugin_packages" / "demo-plugin"
        plugin_dir.mkdir(parents=True)
        (plugin_dir / "manifest.json").write_text('{"id":"demo-plugin"}', encoding="utf-8")
        receipt = {
            "schema": "workswarm.task-environment-receipt.v1",
            "plugin": {"installed_relative_path": "workspace/plugin_packages/demo-plugin"},
        }
        (short_root / "data" / "task-environment-receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
        short_path = short_root

    assert not short_path.exists()
    assert (call_dir / "native" / "events.jsonl").is_file()
    assert (call_dir / "native" / "data" / "config" / "config.yaml").is_file()
    assert (call_dir / "native" / "data" / "task-environment-receipt.json").is_file()
    assert (call_dir / "native" / "data" / "workspace" / "plugin_packages" / "demo-plugin" / "manifest.json").is_file()


def test_platform_proc_windows_and_frozen_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    _, pproc, doctor = _load_plugin_runtime()

    # 1. popen_isolated_kwargs on Windows vs POSIX
    monkeypatch.setattr(pproc, "is_windows", lambda: True)
    win_kw = pproc.popen_isolated_kwargs()
    assert "creationflags" in win_kw
    assert (win_kw["creationflags"] & 0x00000200) and (win_kw["creationflags"] & 0x08000000)
    monkeypatch.setattr(pproc, "is_windows", lambda: False)
    assert pproc.popen_isolated_kwargs() == {"start_new_session": True}
    monkeypatch.undo()

    # 2. build_python_cmd non-frozen (-X utf8) vs frozen (bootstrap_entry.py)
    normal = pproc.build_python_cmd("/usr/bin/python3", "/tmp/entry.py", "arg1", frozen=False)
    assert normal == ["/usr/bin/python3", "-I", "-B", "-X", "utf8", "/tmp/entry.py", "arg1"]
    frozen = pproc.build_python_cmd(
        "C:\\WorkSwarm\\workswarm.exe",
        "/tmp/entry.py",
        "arg1",
        frozen=True,
        bootstrap_entry="C:\\WorkSwarm\\bootstrap_entry.py",
        bootstrap_mode="entry",
        cwd="C:\\work",
    )
    assert frozen == [
        "C:\\WorkSwarm\\workswarm.exe",
        "C:\\WorkSwarm\\bootstrap_entry.py",
        "--mode",
        "entry",
        "--cwd",
        "C:\\work",
        "--",
        "arg1",
    ]

    # 3. observe_process_table Windows psutil mock
    fake_proc = SimpleNamespace(info={"pid": 4242, "ppid": 100, "status": "running", "create_time": 1700000000.5})
    monkeypatch.setattr(pproc, "is_windows", lambda: True)
    with mock.patch("psutil.process_iter", return_value=[fake_proc]):
        table = asyncio.run(pproc.observe_process_table())
    assert table[4242] == (100, "R", "1700000000.500000")
    monkeypatch.undo()

    # 4. install_cancel_handlers ProactorEventLoop NotImplementedError fallback
    class _FakeLoop:
        def add_signal_handler(self, *_args, **_kwargs):
            raise NotImplementedError("ProactorEventLoop")

        def call_soon_threadsafe(self, fn):
            fn()

    ev = asyncio.Event()
    with mock.patch("signal.signal") as sig_spy:
        pproc.install_cancel_handlers(_FakeLoop(), ev)
        assert sig_spy.called

    # 5. Dynamic platform label switches cleanly for Windows vs macOS and doctor reports READY
    with mock.patch("platform.system", return_value="Windows"), mock.patch("platform.machine", return_value="AMD64"):
        win_label = pproc.platform_display_label()
        assert "Windows" in win_label and "Apple Silicon" not in win_label
    label = pproc.platform_display_label()
    assert "本机进程" in label and "无需 Docker" in label
    report = doctor.run_doctor()
    assert report["ok"] is True
    assert report["status"] == "READY"
    assert report["host_capabilities"]["process_cli_schema_0_2"] is True
    assert report["host_capabilities"]["local_plugin_replace_rpc"] is True


def test_extension_zero_config_and_linggan_sso_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ext_mod = _load_module("test_flash_rsi_ext", PLUGIN_ROOT / "extension.py")
    monkeypatch.setenv("JIUWENSWARM_DATA_DIR", str(tmp_path / "host_data"))

    plugin = ext_mod.FlashRsiLabPlugin()
    monkeypatch.setattr(plugin, "_get_extension_dir", lambda: PLUGIN_ROOT)
    monkeypatch.setattr(plugin, "_load_config_from_yaml", lambda: {})
    asyncio.run(plugin.initialize({}))

    # 1. Zero-config readiness & frontend dist resolution
    assert plugin.data_root == tmp_path / "host_data" / "flash-rsi-lab"
    assert plugin.data_root.is_dir()
    assert plugin.readiness()["ready"] is True
    asset_root = plugin.frontend_asset_root()
    assert asset_root == PLUGIN_ROOT / "frontend" / "dist"
    assert (asset_root / "index.html").is_file()

    # 2. Linggan SSO 3-step contract
    fake_models = [
        {
            "model_id": "mdl_custom",
            "alias": "Custom Model",
            "model_client_config": {
                "model_name": "deepseek-v3",
                "api_base": "https://api.example.com/v1",
                "api_key": "sk-secret-custom-key-0000",
                "client_provider": "OpenAI",
                "endpoint_profile": "openai_compatible",
            },
        },
        {
            "source": "huawei-maas-login",
            "alias": "Linggan GLM-5",
            "model_client_config": {
                "model_name": "glm-5",
                "api_base": "https://maas.linggan.example/v1",
                "api_key": "",
                "client_provider": "OpenAI",
                "endpoint_profile": "openai_compatible",
            },
        },
    ]
    token_calls: list[tuple[str | None, bool]] = []
    fake_token = "eyJ.linggan.ephemeral.token.xyz"

    def _fake_resolve_id_token(sid: str | None, allow_refresh: bool = False):
        token_calls.append((sid, allow_refresh))
        return fake_token if sid == "sso_sess_1" else None

    monkeypatch.setattr("jiuwenswarm.common.config.get_available_models", lambda cfg, session_id=None: fake_models)
    monkeypatch.setattr("jiuwenswarm.common.auth.service.resolve_id_token", _fake_resolve_id_token)

    tok = ext_mod._AUTH_SESSION_VAR.set("sso_sess_1")
    try:
        cat = plugin.catalog()
        assert ("sso_sess_1", False) in token_calls
        assert "workswarm:login:glm-5" in cat["models"]
        login_entry = cat["models"]["workswarm:login:glm-5"]
        assert login_entry["configured"] is True
        assert login_entry["available"] is True
        assert login_entry["source"] == "huawei-maas-login"
        # NEVER leak token or api_key in catalog JSON
        cat_json = json.dumps(cat, ensure_ascii=False)
        assert fake_token not in cat_json
        assert "sk-secret-custom-key-0000" not in cat_json

        # Step 3: resolve_role_configs resolves with allow_refresh=True in memory
        resolved = plugin.resolve_role_configs({
            "target": "workswarm:login:glm-5",
            "optimizer": "workswarm:login:glm-5",
            "judge": "workswarm:mdl_custom",
        })
        assert ("sso_sess_1", True) in token_calls
        assert resolved["target"]["api_key"] == fake_token
        assert resolved["target"]["model_name"] == "glm-5"
        assert resolved["judge"]["api_key"] == "sk-secret-custom-key-0000"
    finally:
        ext_mod._AUTH_SESSION_VAR.reset(tok)

    # Expired Linggan session -> clean MODEL_REQUIRED error
    tok2 = ext_mod._AUTH_SESSION_VAR.set("expired_sess")
    try:
        LabError = plugin._load_api().LabError
        with pytest.raises(LabError) as exc_info:
            plugin.resolve_role_configs({
                "target": "workswarm:login:glm-5",
                "optimizer": "workswarm:login:glm-5",
                "judge": "workswarm:login:glm-5",
            })
        assert exc_info.value.code == "MODEL_REQUIRED"
    finally:
        ext_mod._AUTH_SESSION_VAR.reset(tok2)

    # 3. handle_meta returns FinRSI display_name & dynamic platform
    captured: list[dict] = []

    class _FakeChannel:
        async def send_response(self, ws, req_id, *, ok, payload):
            captured.append(payload)

        def register_method(self, name, handler, *, local_only=False):
            pass

    plugin.bind_web_channel(_FakeChannel(), None)
    asyncio.run(plugin.handle_meta(None, "req-1", {}, None))
    assert len(captured) == 1
    assert captured[0]["success"] is True
    assert captured[0]["plugin"] == "flash-rsi-lab"
    assert captured[0]["display_name"] == "FinRSI"
    assert captured[0]["doctor_status"] == "READY"
    assert "本机进程" in captured[0]["platform"]


def test_installer_security_gate_and_live_host_guard(tmp_path: Path) -> None:
    installer = _load_module("test_flash_rsi_installer", INSTALLER_PATH)

    # 1. Real plugin directory passes Gate 1 (no self-kill on plugin.flash_rsi_lab.*) & Gate 2
    sec = installer.scan_plugin_security(PLUGIN_ROOT)
    assert sec["ok"] is True, f"Unexpected security violations: {sec['violations']}"
    fe = installer.verify_frontend_bundle(PLUGIN_ROOT, repo_root=REPO_ROOT)
    assert fe["ok"] is True, f"Unexpected frontend errors: {fe['errors']}"

    # 2. Negative security tests: synthetic bad files MUST be rejected
    bad_dir = tmp_path / "bad_plugin"
    bad_dir.mkdir()
    (bad_dir / "ok_flash.py").write_text('RPC = "plugin.flash_rsi_lab.http"\n', encoding="utf-8")
    assert installer.scan_plugin_security(bad_dir)["ok"] is True

    (bad_dir / "legacy.py").write_text('RPC = "plugin.rsi_lab.http"\n', encoding="utf-8")
    (bad_dir / "secret.py").write_text('TOKEN = "sk-realSecretToken123456"\n', encoding="utf-8")
    (bad_dir / "path.py").write_text('P = "/Users/developer/private"\n', encoding="utf-8")
    (bad_dir / "port.py").write_text('U = "http://127.0.0.1:8000/api"\n', encoding="utf-8")
    (bad_dir / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (bad_dir / "debug.log").write_text("log\n", encoding="utf-8")

    bad_sec = installer.scan_plugin_security(bad_dir)
    assert bad_sec["ok"] is False
    rules = {v["rule"] for v in bad_sec["violations"]}
    assert {"legacy_rpc_rsi_lab", "secret_sk_token", "personal_macos_home", "legacy_corsi_port", "disallowed_log_or_env"} <= rules

    # 3. Live ~/.jiuwenswarm/application_plugins guard returns exit code 2 without --confirm-live-host
    rc = installer.main(["install", "--source", str(PLUGIN_ROOT)])
    assert rc == 2
    rc_rb = installer.main(["rollback"])
    assert rc_rb == 2


def test_installer_isolated_full_lifecycle(tmp_path: Path) -> None:
    installer = _load_module("test_flash_rsi_installer_lifecycle", INSTALLER_PATH)
    isolated = tmp_path / "isolated_host"
    archive_v1 = tmp_path / "flash-rsi-lab-0.2.0.tar.gz"
    archive_v2 = tmp_path / "flash-rsi-lab-0.2.1.tar.gz"

    # 1. Dry-run install passes all 4 gates without writing target
    rc_dry = installer.main([
        "install",
        "--source", str(PLUGIN_ROOT),
        "--install-isolated", str(isolated),
        "--workswarm-python", sys.executable,
        "--dry-run",
    ])
    assert rc_dry == 0
    assert not (isolated / "application_plugins" / "flash-rsi-lab").exists()

    # 2. Package v0.2.0 tarball
    rc_pkg = installer.main([
        "package",
        "--source", str(PLUGIN_ROOT),
        "--output", str(archive_v1),
        "--workswarm-python", sys.executable,
    ])
    assert rc_pkg == 0
    assert archive_v1.is_file()

    # 3. Install from tarball into isolated directory
    rc_inst = installer.main([
        "install",
        "--source", str(archive_v1),
        "--install-isolated", str(isolated),
        "--workswarm-python", sys.executable,
    ])
    assert rc_inst == 0
    installed_dir = isolated / "application_plugins" / "flash-rsi-lab"
    assert (installed_dir / "extension.yaml").is_file()
    assert (installed_dir / ".deploy-receipt.json").is_file()
    assert installer._read_plugin_version(installed_dir) == "0.2.0"

    # 4. Status reports installed + READY + ExtensionLoader verified
    rc_st = installer.main([
        "status",
        "--install-isolated", str(isolated),
        "--workswarm-python", sys.executable,
    ])
    assert rc_st == 0

    # 5. Prepare bumped v0.2.1 copy, package, and upgrade
    v2_src = tmp_path / "v2_src"
    import shutil
    shutil.copytree(PLUGIN_ROOT, v2_src, ignore=shutil.ignore_patterns("__pycache__", "node_modules", "*.pyc"))
    yaml_text = (v2_src / "extension.yaml").read_text(encoding="utf-8").replace("version: 0.2.0", "version: 0.2.1", 1)
    (v2_src / "extension.yaml").write_text(yaml_text, encoding="utf-8")
    assert installer.main([
        "package",
        "--source", str(v2_src),
        "--output", str(archive_v2),
        "--workswarm-python", sys.executable,
    ]) == 0
    assert installer.main([
        "upgrade",
        "--source", str(archive_v2),
        "--install-isolated", str(isolated),
        "--workswarm-python", sys.executable,
    ]) == 0
    assert installer._read_plugin_version(installed_dir) == "0.2.1"

    # 6. Rollback restores v0.2.0 cleanly
    assert installer.main([
        "rollback",
        "--install-isolated", str(isolated),
    ]) == 0
    assert installer._read_plugin_version(installed_dir) == "0.2.0"


def test_self_contained_export_candidate_and_frozen_research_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools_dir = str(PLUGIN_ROOT / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    artifacts_mod = importlib.import_module("flash_lab_artifacts")
    benchmark_job_mod = importlib.import_module("flash_lab_benchmark_job")

    # 1. export_candidate injects self-contained runner PYTHONPATH + UTF-8 even without site-packages install
    run_root = tmp_path / "run_export_test"
    run_root.mkdir()
    (run_root / "final.json").write_text(
        json.dumps({"accepted": True, "selected_ref": "cand_v1"}),
        encoding="utf-8",
    )
    # Use a minimal services object WITHOUT runner_subcommand/runner_env to verify fallback path too
    bare_services = SimpleNamespace(runner_python=Path(sys.executable))
    # Clear any inherited PYTHONPATH so only flash_lab_artifacts's self-contained injection makes workswarm_rsi_flash importable
    monkeypatch.delenv("PYTHONPATH", raising=False)
    with pytest.raises(artifacts_mod.LabError) as exc_info:
        artifacts_mod.export_candidate(
            run_root, version_ref="cand_v1", idempotency_key="idem-1", services=bare_services
        )
    # Must reach workswarm_rsi_flash CLI (not ModuleNotFoundError!)
    assert "No module named" not in exc_info.value.message
    assert exc_info.value.code == "EXPORT_NOT_ALLOWED"

    # Also verify with full FlashRsiLabPlugin services that runner_subcommand & runner_env are used
    ext_mod = _load_module("test_flash_rsi_ext_export", PLUGIN_ROOT / "extension.py")
    plugin = ext_mod.FlashRsiLabPlugin()
    monkeypatch.setattr(plugin, "_get_extension_dir", lambda: PLUGIN_ROOT)
    monkeypatch.setattr(plugin, "_load_config_from_yaml", lambda: {})
    seen_kwargs: dict = {}

    def _fake_run(cmd, **kwargs):
        seen_kwargs["cmd"] = cmd
        seen_kwargs.update(kwargs)
        dest = Path(cmd[cmd.index("--output") + 1])
        import zipfile
        with zipfile.ZipFile(dest, "w") as zf:
            zf.writestr("SKILL.md", "# candidate\n")
        digest = hashlib.sha256(dest.read_bytes()).hexdigest()
        return SimpleNamespace(returncode=0, stdout=json.dumps({"exported": True, "digest": digest}), stderr="")

    with mock.patch.object(artifacts_mod.subprocess, "run", side_effect=_fake_run):
        res = artifacts_mod.export_candidate(
            run_root, version_ref="cand_v1", idempotency_key="idem-2", services=plugin
        )
    assert res["exported"] is True
    assert seen_kwargs["encoding"] == "utf-8"
    assert str(PLUGIN_ROOT / "runner") in seen_kwargs["env"]["PYTHONPATH"]
    assert seen_kwargs["env"]["PYTHONUTF8"] == "1"
    assert "-X" in seen_kwargs["cmd"] and "utf8" in seen_kwargs["cmd"]

    # 2. _research_runtime_roots avoids subprocess `-c` when native_python is frozen exe
    with mock.patch.object(benchmark_job_mod.subprocess, "run", side_effect=AssertionError("must not spawn -c")):
        roots = benchmark_job_mod._research_runtime_roots("C:\\WorkSwarm\\jiuwenswarm.exe")
    assert sys.prefix in roots and sys.base_prefix in roots

    # 3. flash_lab_subagent_trace has no unguarded host rsi_capture_export_policy import
    trace_src = (PLUGIN_ROOT / "tools" / "flash_lab_subagent_trace.py").read_text(encoding="utf-8")
    assert "from jiuwenswarm.server.runtime.rsi_capture_export_policy" not in trace_src
