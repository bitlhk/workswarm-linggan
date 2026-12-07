#!/usr/bin/env python3
"""PyInstaller-frozen-safe unified bootstrap entry for FlashRSI subprocesses.

PyInstaller frozen executables set Py_IgnoreEnvironmentFlag=1, ignoring PYTHONPATH
and chdir-ing to ~/.jiuwenswarm on startup. This entry script is invoked via
jiuwenswarm_exe_entry.py's built-in `.py` runpy dispatcher (or standard python):

    <exe> <plugin_dir>/runtime/bootstrap_entry.py --mode <mode> [--cwd <dir>] -- <args...>

Supported modes:
- runner         : workswarm_rsi_flash.__main__.main(<args>)
- native_adapter : flashrsi.agents.jiuwenswarm.native_adapter.main()
- entry          : flashrsi.agents.jiuwenswarm._entry.main() with sys.argv = [_entry.py, *args]
- probe_runtime  : emit JSON runtime fingerprint (python_version, distributions, sha256)
- verify_env     : verify frozen execution-environment manifest via workswarm_rsi_flash
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import re
import sys
from pathlib import Path

_PLUGIN_ROOT = Path(__file__).resolve().parents[1]


def _bootstrap_paths() -> None:
    for rel in ("runner", "flashrsi_vendor", "vendor_host_helpers", ""):
        candidate = str((_PLUGIN_ROOT / rel).resolve()) if rel else str(_PLUGIN_ROOT.resolve())
        if candidate not in sys.path:
            sys.path.insert(0, candidate)


def _reconfigure_utf8() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _run_probe_runtime() -> int:
    rows = []
    seen: set[str] = set()
    for dist in importlib.metadata.distributions():
        name = dist.metadata.get("Name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
            continue
        version = dist.version
        if not isinstance(version, str) or not version or len(version) > 256:
            continue
        norm = re.sub(r"[-_.]+", "-", name).lower()
        if norm in seen:
            continue
        seen.add(norm)
        rows.append({"name": norm, "version": version})
    rows.sort(key=lambda item: (item["name"], item["version"]))
    raw = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    exe_path = Path(os.path.realpath(sys.executable))
    exe_sha = hashlib.sha256(exe_path.read_bytes()).hexdigest() if exe_path.is_file() else ""
    print(
        json.dumps(
            {
                "python_version": platform.python_version(),
                "python_executable_sha256": exe_sha,
                "distributions": rows,
                "distributions_sha256": hashlib.sha256(raw).hexdigest(),
            }
        )
    )
    return 0


def _run_verify_env(rest: list[str]) -> int:
    from workswarm_rsi_flash.snapshots import _manifest
    from workswarm_rsi_flash.task_environment import verify_environment

    run_path = Path(rest[0])
    source_path = Path(rest[1])
    ref = json.loads(rest[2])
    model = rest[3]
    verify_environment(run_path, ref, _manifest(source_path), model_ref=model)
    return 0


def main(argv: list[str] | None = None) -> int:
    _reconfigure_utf8()
    _bootstrap_paths()
    args = list(sys.argv[1:] if argv is None else argv)

    mode = ""
    cwd: str | None = None
    rest: list[str] = []
    idx = 0
    while idx < len(args):
        token = args[idx]
        if token == "--":
            rest = args[idx + 1 :]
            break
        if token == "--mode" and idx + 1 < len(args):
            mode = args[idx + 1]
            idx += 2
            continue
        if token == "--cwd" and idx + 1 < len(args):
            cwd = args[idx + 1]
            idx += 2
            continue
        rest = args[idx:]
        break

    if cwd:
        os.chdir(cwd)

    if mode == "runner":
        from workswarm_rsi_flash.__main__ import main as runner_main

        return int(runner_main(rest))
    if mode == "native_adapter":
        from flashrsi.agents.jiuwenswarm import native_adapter

        return int(native_adapter.main() or 0)
    if mode == "entry":
        from flashrsi.agents.jiuwenswarm import _entry

        sys.argv = [str(Path(_entry.__file__).resolve()), *rest]
        _entry.main()
        return 0
    if mode == "probe_runtime":
        return _run_probe_runtime()
    if mode == "verify_env":
        return _run_verify_env(rest)

    print(json.dumps({"ok": False, "error": f"unsupported bootstrap mode: {mode}"}), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
