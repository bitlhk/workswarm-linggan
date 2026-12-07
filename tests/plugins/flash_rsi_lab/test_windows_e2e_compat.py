"""Comprehensive Windows compatibility E2E & unit tests for FinRSI (Workstream C)."""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
import os
import sqlite3
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "jiuwenswarm" / "resources" / "application_plugins" / "flash-rsi-lab"
TOOLS_DIR = PLUGIN_ROOT / "tools"
RUNNER_DIR = PLUGIN_ROOT / "runner"

for _p in (str(PLUGIN_ROOT), str(TOOLS_DIR), str(RUNNER_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import flash_lab_benchmark
import flash_lab_benchmark_job
import flash_lab_materials
import flash_lab_plugin_upgrade
import flash_lab_preparation
import flash_lab_process
import vendor_compat
from flash_lab_projector import project_run
from workswarm_rsi_flash import (
    _platform_compat,
    benchmark_draft,
    fresh_research,
    live_telemetry,
    native,
    restricted_proxy,
    snapshots,
)
from workswarm_rsi_flash.contracts import InputError
from workswarm_rsi_flash.store import RunStore


def _all_pfs_modules() -> list:
    mods = []
    for mod in (
        vendor_compat.load_platform_fs(),
        flash_lab_process._PLATFORM_FS,
        _platform_compat.platform_fs,
        snapshots._platform_fs,
    ):
        if mod is not None and mod not in mods:
            mods.append(mod)
    return mods


def _all_pproc_modules() -> list:
    mods = []
    for mod in (
        vendor_compat.load_platform_proc(),
        flash_lab_process._PLATFORM_PROC,
        _platform_compat.platform_proc,
        fresh_research._platform_proc,
    ):
        if mod is not None and mod not in mods:
            mods.append(mod)
    return mods


def _patch_pfs(monkeypatch: pytest.MonkeyPatch, attr: str, value) -> None:
    for mod in _all_pfs_modules():
        monkeypatch.setattr(mod, attr, value)


def _patch_pproc(monkeypatch: pytest.MonkeyPatch, attr: str, value) -> None:
    for mod in _all_pproc_modules():
        monkeypatch.setattr(mod, attr, value)


# ---------------------------------------------------------------------------
# 1. Paths, Drive Letters, Backslashes, Chinese Usernames & Spaces
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_path",
    [
        "C:/Windows/win.ini",
        "C:relative_drive.txt",
        "D:\\evil\\file.md",
        "//server/share/file.md",
        "/etc/passwd",
        "../escape.md",
    ],
)
def test_win_drive_letter_and_traversal_rejected_in_snapshots(bad_path: str) -> None:
    with pytest.raises(InputError) as exc_info:
        snapshots._normalize_relative(bad_path)
    assert exc_info.value.code == "PATCH_INVALID"


def test_win_benchmark_draft_accepts_windows_drive_absolute_path(tmp_path: Path) -> None:
    # Verify verify_research_read does NOT hardcode source_path.startswith('/')
    win_src = r"C:\Users\张三\AppData\Local\Temp\source.txt"
    events = [
        {
            "event_type": "chat.tool_call",
            "session_id": "s1",
            "request_id": "r1",
            "sequence": 1,
            "payload": {
                "tool_call": {
                    "name": "read_file",
                    "tool_call_id": "tc1",
                    "arguments": json.dumps({"file_path": win_src}),
                }
            },
        },
        {
            "event_type": "chat.tool_result",
            "session_id": "s1",
            "request_id": "r1",
            "sequence": 2,
            "payload": {
                "tool_call_id": "tc1",
                "success": True,
                "result": "董事会同意聘任李明先生为公司财务总监",
            },
        },
        {
            "type": "result",
            "session_id": "s1",
            "request_id": "r1",
            "sequence": 3,
            "status": "completed",
        },
    ]
    # On POSIX, Path('C:\\...') isn't recognized as absolute by POSIX Path, so verify
    # our helper accepts Windows drive paths without failing the initial startswith('/') check.
    matched = benchmark_draft.verify_research_read(
        events,
        source_path=win_src,
        excerpt="董事会同意聘任李明先生为公司财务总监",
    )
    assert matched["session_id"] == "s1"
    assert matched["tool_call_id"] == "tc1"


def test_win_benchmark_job_uses_posix_relative_paths_for_private_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows, str(Path.relative_to(...)) has backslashes which safe_read_under rejects."""
    root = tmp_path / "用户 张三" / "lab_data"
    root.mkdir(parents=True)
    mid = "material_win01"
    model_ref = "workswarm:demo"
    ws = flash_lab_benchmark_job._research_dir(root, mid, model_ref)
    ws.mkdir(parents=True, exist_ok=True)
    status_doc = {
        "material_submission_id": mid,
        "model_ref": model_ref,
        "status": "not_started",
        "official_ready": False,
    }
    (ws / "status.json").write_text(json.dumps(status_doc), encoding="utf-8")

    # Simulate Windows Path.relative_to returning backslash-formatted string on str()
    # while still exposing .as_posix() with forward slashes (scoped to _research_dir only).
    class _WinStyleRelPath:
        def __init__(self, rel: Path):
            self._rel = rel

        def __truediv__(self, other: str) -> "_WinStyleRelPath":
            return _WinStyleRelPath(self._rel / other)

        def __str__(self) -> str:
            return self._rel.as_posix().replace("/", "\\")

        def as_posix(self) -> str:
            return self._rel.as_posix()

    class _WinWorkspacePath(type(ws)):
        def relative_to(self, *other, **kwargs):
            return _WinStyleRelPath(super().relative_to(*other, **kwargs))

    monkeypatch.setattr(flash_lab_benchmark_job, "_research_dir", lambda r, m, mr: _WinWorkspacePath(ws))
    _patch_pfs(monkeypatch, "is_windows", lambda: True)
    result = flash_lab_benchmark_job.get_research_status(root, mid, model_ref)
    assert result["material_submission_id"] == mid
    assert result["status"] == "not_started"


def test_win_live_telemetry_handles_backslash_skills_and_chinese_space_sqlite_uri(tmp_path: Path) -> None:
    # 1. Backslash skill path extraction
    skill = live_telemetry._extract_skill_name(
        "read_file",
        {"path": r"C:\Users\张三\AppData\Local\skills\finance-review\SKILL.md"},
    )
    assert skill == "finance-review"

    # 2. SQLite read-only URI with Chinese chars, spaces, and '#' in directory name
    call_root = tmp_path / "用户 张三 #1" / "call_001"
    sess_dir = call_root / "native" / "data" / "agent" / "sessions" / "sess_win"
    sess_dir.mkdir(parents=True)
    db_path = sess_dir / "session_token_usage.sqlite3"
    con = sqlite3.connect(str(db_path))
    try:
        con.execute("CREATE TABLE usage_events (id INTEGER PRIMARY KEY)")
        con.executemany("INSERT INTO usage_events (id) VALUES (?)", [(1,), (2,), (3,)])
        con.commit()
    finally:
        con.close()

    count, mtime = live_telemetry._read_sqlite_model_calls(call_root)
    assert count == 3
    assert mtime is not None


def test_win_flash_lab_process_owned_path_comparison_case_and_slash_insensitive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_root = tmp_path / "RunDir"
    run_root.mkdir()
    monkeypatch.setattr(flash_lab_process._PLATFORM_PROC, "is_windows", lambda: True)
    monkeypatch.setattr(flash_lab_process, "_matching", lambda state: SimpleNamespace(pid=state["pid"]))

    # Simulate state recorded with different drive/directory casing and opposite slashes
    win_style_root = str(run_root).swapcase().replace("/", "\\")
    state = {"pid": 12345, "run_root": win_style_root, "owner_token": "tok_abc"}
    assert flash_lab_process._owned(state, run_root) is not None


# ---------------------------------------------------------------------------
# 2. Subprocess, Process Tree Termination, Frozen Dispatch, UTF-8 Env
# ---------------------------------------------------------------------------


def test_win_fresh_research_runtime_roots_utf8_and_frozen_support(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    def _fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return SimpleNamespace(
            stdout=json.dumps(["/opt/app", "/opt/venv", "/usr/local"]),
            returncode=0,
        )

    _patch_pproc(monkeypatch, "is_windows", lambda: True)
    monkeypatch.setattr(subprocess, "run", _fake_run)
    roots = fresh_research._runtime_roots(r"C:\Users\张三\.venv\Scripts\python.exe")
    assert len(roots) == 3
    assert captured["kwargs"].get("encoding") == "utf-8"
    env = captured["kwargs"].get("env") or {}
    assert env.get("PYTHONUTF8") == "1"
    assert env.get("PYTHONIOENCODING") == "utf-8"
    assert "creationflags" in captured["kwargs"]
    assert captured["kwargs"]["creationflags"] & 0x08000000

    # Frozen executable should resolve roots in-process without calling python -c
    called_subproc = {"n": 0}
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: called_subproc.__setitem__("n", 1))
    frozen_roots = fresh_research._runtime_roots(r"C:\Program Files\WorkSwarm\workswarm.exe")
    assert called_subproc["n"] == 0
    assert len(frozen_roots) >= 2


def test_win_native_stop_group_tolerates_permission_error_on_terminate_and_kill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _WinExitingProcess:
        pid = 55555
        returncode = None

        def terminate(self):
            err = PermissionError("WinError 5 Access is denied")
            err.winerror = 5
            raise err

        def kill(self):
            err = PermissionError("WinError 5 Access is denied")
            err.winerror = 5
            raise err

    async def _run():
        proc = _WinExitingProcess()
        comm = asyncio.create_task(asyncio.sleep(0))
        tree = native._ProcessTree(proc.pid)
        monkeypatch.setattr(native, "_process_table", mock.AsyncMock(return_value={}))
        monkeypatch.setattr(native, "_signal_owned", lambda *a, **kw: None)
        res = await native._stop_group(proc, comm, tree)
        assert isinstance(res, bool)

    asyncio.run(_run())


def test_win_subprocess_helpers_pass_create_no_window_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen_kwargs: list[dict] = []

    def _fake_run(cmd, **kwargs):
        seen_kwargs.append(kwargs)
        return SimpleNamespace(returncode=0, stdout='{"success":true}', stderr="")

    _patch_pproc(monkeypatch, "is_windows", lambda: True)
    monkeypatch.setattr(subprocess, "run", _fake_run)

    services = SimpleNamespace(
        runner_python=tmp_path / "python.exe",
        catalog=lambda: {},
    )
    flash_lab_preparation._run_prepare(services, {}, "json", {})
    assert seen_kwargs
    assert seen_kwargs[-1].get("creationflags", 0) & 0x08000000


# ---------------------------------------------------------------------------
# 3. File Locking, Atomic Replace Retry (WinError 32), O_BINARY, No Symlinks
# ---------------------------------------------------------------------------


def test_win_atomic_writes_retry_on_transient_permission_error_and_write_lf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_replace = os.replace
    calls = {"n": 0}

    def _flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] % 2 == 1:
            err = PermissionError("simulated WinError 32")
            err.winerror = 32
            raise err
        return real_replace(src, dst)

    _patch_pfs(monkeypatch, "is_windows", lambda: True)
    _patch_pfs(monkeypatch, "_RETRY_DELAYS_S", (0.001, 0.001, 0.001))
    monkeypatch.setattr(os, "replace", _flaky_replace)

    # 1. RunStore._atomic_write + append_event strict LF
    run_dir = tmp_path / "用户 张三" / "run_store_test"
    store = RunStore(run_dir)
    store.write_plan({"task_id": "t1", "experiment_id": "e1", "run_id": "r1"})
    store.append_event("run.started", stage="baseline", payload={"msg": "中文测试\n第二行"})
    assert b"\r\n" not in (run_dir / "plan.json").read_bytes()
    assert b"\r\n" not in (run_dir / "events.jsonl").read_bytes()

    # 2. flash_lab_process._save
    proc_json = run_dir / "process.json"
    flash_lab_process._save(proc_json, {"state": "running", "pid": 1})
    assert json.loads(proc_json.read_text(encoding="utf-8"))["state"] == "running"
    assert b"\r\n" not in proc_json.read_bytes()

    # 3. flash_lab_plugin_upgrade._write_json_atomic
    upg_json = run_dir / "upgrade.json"
    flash_lab_plugin_upgrade._write_json_atomic(upg_json, {"state": "installed_pending_reload"})
    assert json.loads(upg_json.read_text(encoding="utf-8"))["state"] == "installed_pending_reload"
    assert b"\r\n" not in upg_json.read_bytes()

    # 4. flash_lab_benchmark_job._write_status
    flash_lab_benchmark_job._write_status(run_dir, {"status": "running"})
    assert json.loads((run_dir / "status.json").read_text(encoding="utf-8"))["status"] == "running"

    assert calls["n"] >= 8


def test_win_materials_freeze_uses_open_private_create_excl_with_obinary_and_blocks_symlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. _read_bounded must reject symlinks even when O_NOFOLLOW is unavailable (Windows)
    secret = tmp_path / "real.txt"
    secret.write_bytes(b"hello\nworld\n")
    link = tmp_path / "link.txt"
    link.symlink_to(secret)
    monkeypatch.setattr(os, "O_NOFOLLOW", 0, raising=False)
    with pytest.raises(OSError):
        flash_lab_materials._read_bounded(link, 1024)

    # 2. freeze() must route file creation through pfs.open_private_create_excl (which sets O_BINARY)
    excl_paths: list[Path] = []
    live_pfs = vendor_compat.load_platform_fs()
    real_excl = live_pfs.open_private_create_excl

    def _spy_excl(path: Path, **kwargs):
        excl_paths.append(Path(path))
        return real_excl(path, **kwargs)

    _patch_pfs(monkeypatch, "open_private_create_excl", _spy_excl)
    monkeypatch.setattr(
        flash_lab_materials,
        "_prepare",
        lambda sid, reqs, supps: (
            {"digest": "dig_001", "session_id": sid, "request_ids": reqs},
            b'[{"content":"line1\\nline2"}]\n',
            [("snap1", "SKILL.md", b"# skill\nbody\n")],
            [("supplements/rubric.md", b"# rubric\n")],
            [],
            [],
        ),
    )
    out = flash_lab_materials.freeze(tmp_path / "data", "s1", ["r1"], "dig_001")
    assert out["submission_id"].startswith("material_")
    names = {p.name for p in excl_paths}
    assert {"selected-records.json", "SKILL.md", "rubric.md", "manifest.json"} <= names


def test_win_snapshots_crlf_baseline_produces_clean_lf_diff_and_handles_readonly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "用户 张三" / "src_plugin"
    src.mkdir(parents=True)
    # Write CRLF source file (typical Windows git checkout)
    (src / "SKILL.md").write_bytes(b"# Title\r\nLine A\r\nLine B\r\n")
    (src / "SKILL.md").chmod(0o444)

    _patch_pfs(monkeypatch, "is_windows", lambda: True)
    before = snapshots.freeze_source(src, tmp_path / "frozen_before")
    patch = json.dumps(
        {
            "edits": [
                {
                    "op": "replace",
                    "path": "SKILL.md",
                    "target": "Line A",
                    "content": "Line A Improved",
                }
            ]
        }
    )
    after = snapshots.apply_candidate(
        Path(before.root_ref),
        tmp_path / "cand_after",
        patch,
        editable_paths=("SKILL.md",),
        edit_budget=1,
    )
    # Candidate file must be LF-normalized and writable
    after_bytes = (Path(after.root_ref) / "SKILL.md").read_bytes()
    assert after_bytes == b"# Title\nLine A Improved\nLine B\n"
    # Diff must only show the single changed line, NOT phantom CRLF whole-file diff!
    diffs = snapshots.compute_patch_diffs(before, after)
    assert len(diffs) == 1
    unified = diffs[0]["unified_diff"]
    assert "-Line A\n" in unified
    assert "+Line A Improved\n" in unified
    assert "-# Title" not in unified


# ---------------------------------------------------------------------------
# 4. build-assets.mjs Deterministic POSIX Paths & CRLF->LF Hashing
# ---------------------------------------------------------------------------


def test_win_build_assets_mjs_normalizes_crlf_and_posix_paths() -> None:
    script = (PLUGIN_ROOT / "frontend" / "scripts" / "build-assets.mjs").read_text(encoding="utf-8")
    # Script must normalize Windows backslashes in target/source paths and CRLF in text files
    assert "replace(/\\\\/g, '/')" in script or "replaceAll('\\\\', '/')" in script
    assert "\\r\\n" in script
    # Execute build-assets.mjs and verify dist/build.json has zero backslashes & zero CRLF in text outputs
    proc = subprocess.run(
        ["node", str(PLUGIN_ROOT / "frontend" / "scripts" / "build-assets.mjs")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=True,
    )
    assert "built " in proc.stdout
    build_json = json.loads((PLUGIN_ROOT / "frontend" / "dist" / "build.json").read_text(encoding="utf-8"))
    for entry in build_json["files"]:
        assert "\\" not in entry["path"]
        assert "\\" not in entry["source"]
        if entry["path"].endswith((".js", ".css", ".html", ".md", ".json")):
            assert b"\r\n" not in (PLUGIN_ROOT / "frontend" / "dist" / entry["path"]).read_bytes()


# ---------------------------------------------------------------------------
# 5. Network & IPC — Loopback HTTP/TCP Works Without AF_UNIX
# ---------------------------------------------------------------------------


def test_win_loopback_http_proxy_works_without_af_unix() -> None:
    token = "t" * 40
    handler = restricted_proxy.create_handler(
        token=token,
        allowed_hosts={"example.com"},
        fetcher=lambda url, **kw: {"url": url, "status": 200, "content": b"ok-win"},
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/fetch",
            data=json.dumps({"url": "https://example.com/doc"}).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 200
            body = json.loads(resp.read().decode("utf-8"))
            assert body["url"] == "https://example.com/doc"

        # Unauthorized request rejected cleanly
        bad_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/fetch",
            data=json.dumps({"url": "https://example.com/doc"}).encode("utf-8"),
            headers={"Authorization": "Bearer wrong", "Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(bad_req, timeout=5)
        assert exc_info.value.code == 401
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_win_gbk_default_locale_chinese_io_and_lock_fallback_and_process_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Explicit UTF-8 I/O works with Chinese paths + emoji/symbols even when locale.getpreferredencoding -> gbk
    import locale

    monkeypatch.setattr(locale, "getpreferredencoding", lambda do_setlocale=True: "cp936")
    cn_root = tmp_path / "用户 张三" / "中文路径测试"
    store = RunStore(cn_root)
    plan = {
        "task_id": "t_cn",
        "experiment_id": "e_cn",
        "run_id": "run_cn_001",
        "plugin_id": "demo-cn",
        "task_input": {"name": "任务", "prompt": "生成中文分析报告 · 含特殊符号 € ✓"},
    }
    store.write_plan(plan)
    store.append_event("run.started", stage="baseline", payload={"note": "中文 UTF-8 写入 € ✓"})
    proj = project_run(cn_root)
    assert proj["run_id"] == "run_cn_001"
    assert "€ ✓" in proj["task"]["prompt"]

    # 2. Windows stdlib atomic O_CREAT|O_EXCL lock fallback (when portalocker/filelock absent)
    live_pfs = vendor_compat.load_platform_fs()
    live_pproc = vendor_compat.load_platform_proc()
    _patch_pfs(monkeypatch, "is_windows", lambda: True)
    with mock.patch.dict(sys.modules, {"portalocker": None, "filelock": None}):
        lock_target = cn_root / "win_fallback.lock"
        with live_pfs.run_file_lock(lock_target, timeout_seconds=2.0):
            assert (cn_root / "win_fallback.lock.excl").exists()
        assert not (cn_root / "win_fallback.lock.excl").exists()

    # 3. Windows stop_process_group falls back to taskkill /F /T /PID when psutil fails
    taskkill_cmds: list[list[str]] = []

    def _fake_taskkill(cmd, **kwargs):
        taskkill_cmds.append(list(cmd))
        assert kwargs.get("creationflags", 0) & 0x08000000
        return SimpleNamespace(returncode=0)

    _patch_pproc(monkeypatch, "is_windows", lambda: True)
    monkeypatch.setattr(subprocess, "run", _fake_taskkill)
    with mock.patch("psutil.Process", side_effect=RuntimeError("access denied")):
        live_pproc.stop_process_group(42424, force=True, grace_seconds=0.0)
    assert taskkill_cmds == [["taskkill.exe", "/F", "/T", "/PID", "42424"]]
