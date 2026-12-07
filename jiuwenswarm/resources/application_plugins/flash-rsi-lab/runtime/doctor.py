#!/usr/bin/env python3
"""Standalone cross-platform health diagnostics for the FlashRSI Application Plugin."""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import json
import os
import platform
import sys
from pathlib import Path
from typing import Any

_PLUGIN_ROOT = Path(__file__).resolve().parents[1]


def _ensure_paths() -> None:
    for rel in ("runner", "flashrsi_vendor", "vendor_host_helpers", ""):
        cand = str((_PLUGIN_ROOT / rel).resolve()) if rel else str(_PLUGIN_ROOT.resolve())
        if cand not in sys.path:
            sys.path.insert(0, cand)


def _check_windows_long_paths() -> bool | None:
    if os.name != "nt":
        return None
    try:
        import winreg  # type: ignore[import-not-found]

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\FileSystem",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "LongPathsEnabled")
            return bool(val)
    except Exception:
        return False


def _detect_host_capabilities() -> dict[str, bool]:
    caps = {
        "process_cli_schema_0_2": False,
        "local_plugin_replace_rpc": False,
        "plugin_load_receipts": False,
    }
    try:
        ver_mod = importlib.import_module("jiuwenswarm.channels.process_cli.protocol.version")
        supported = getattr(ver_mod, "SUPPORTED_SCHEMA_VERSIONS", ())
        caps["process_cli_schema_0_2"] = "0.2" in supported
    except Exception:
        pass
    try:
        rep_mod = importlib.import_module("jiuwenswarm.server.runtime.plugin_package_replacement")
        caps["local_plugin_replace_rpc"] = hasattr(rep_mod, "handle_local_plugin_upgrade")
    except Exception:
        pass
    try:
        deep_mod = importlib.import_module("jiuwenswarm.server.runtime.agent_adapter.interface_deep")
        import inspect

        src = inspect.getsource(deep_mod.JiuWenSwarmDeepAdapter._load_plugins_for_request)
        caps["plugin_load_receipts"] = "plugin-load-receipts" in src
    except Exception:
        pass
    return caps


def run_doctor(plugin_root: Path | None = None) -> dict[str, Any]:
    root = Path(plugin_root).resolve() if plugin_root else _PLUGIN_ROOT.resolve()
    _ensure_paths()
    from runtime.platform_proc import platform_display_label

    issues: list[str] = []
    warnings: list[str] = []

    for required in (
        "extension.yaml",
        "extension.py",
        "manifest.json",
        "runtime/platform_fs.py",
        "runtime/platform_proc.py",
        "runtime/bootstrap_entry.py",
        "tools/flash_lab_api.py",
        "runner/workswarm_rsi_flash/__main__.py",
        "flashrsi_vendor/flashrsi/agents/jiuwenswarm/native_adapter.py",
        "flashrsi_vendor/flashrsi/core/algorithm.py",
    ):
        if not (root / required).is_file():
            issues.append(f"missing:{required}")

    frontend_index = root / "frontend" / "dist" / "index.html"
    if not frontend_index.is_file():
        issues.append("missing:frontend/dist/index.html")

    versions: dict[str, str | None] = {
        "python": platform.python_version(),
        "workswarm": None,
        "openjiuwen": None,
        "openjiuwen_agent_gateway": None,
        "psutil": None,
        "pyyaml": None,
    }
    for key, dist_name in (
        ("workswarm", "workswarm"),
        ("openjiuwen", "openjiuwen"),
        ("openjiuwen_agent_gateway", "openjiuwen-agent-gateway"),
        ("psutil", "psutil"),
        ("pyyaml", "PyYAML"),
    ):
        try:
            versions[key] = importlib.metadata.version(dist_name)
        except importlib.metadata.PackageNotFoundError:
            if dist_name in ("workswarm", "openjiuwen", "PyYAML"):
                issues.append(f"package_missing:{dist_name}")
            else:
                warnings.append(f"package_missing:{dist_name}")

    imports_ok: dict[str, bool] = {}
    for mod_name in (
        "workswarm_rsi_flash.rubric",
        "workswarm_rsi_flash.beam_engine",
        "workswarm_rsi_flash.native",
        "flashrsi.agents.jiuwenswarm.native_adapter",
        "flashrsi.agents.jiuwenswarm._entry",
    ):
        try:
            importlib.import_module(mod_name)
            imports_ok[mod_name] = True
        except Exception as exc:
            imports_ok[mod_name] = False
            issues.append(f"import_failed:{mod_name}:{type(exc).__name__}")

    long_paths = _check_windows_long_paths()
    if long_paths is False:
        warnings.append("windows_long_paths_disabled_using_short_temp_root")

    manifest_path = root / "runtime" / "runtime-manifest.json"
    manifest_present = manifest_path.is_file()
    if manifest_present:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            py_path = manifest.get("python")
            if isinstance(py_path, str) and py_path and not Path(py_path).is_file():
                issues.append("runtime_manifest_python_missing")
        except (OSError, json.JSONDecodeError):
            issues.append("runtime_manifest_invalid")

    host_caps = _detect_host_capabilities()
    ok = len(issues) == 0
    return {
        "ok": ok,
        "status": "READY" if ok else "DEGRADED",
        "plugin_id": "flash-rsi-lab",
        "display_name": "FinRSI",
        "plugin_root": str(root),
        "platform": {
            "system": platform.system(),
            "machine": platform.machine(),
            "os_name": os.name,
            "frozen": bool(getattr(sys, "frozen", False)),
            "label": platform_display_label(),
            "windows_long_paths_enabled": long_paths,
        },
        "versions": versions,
        "imports": imports_ok,
        "runtime_manifest_present": manifest_present,
        "host_capabilities": host_caps,
        "issues": issues,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    import contextlib

    parser = argparse.ArgumentParser(description="FlashRSI self-contained plugin doctor.")
    parser.add_argument("--json", action="store_true", help="Print report as JSON.")
    parser.add_argument("--plugin-root", default=None)
    args = parser.parse_args(argv)
    if args.json:
        with contextlib.redirect_stdout(sys.stderr):
            report = run_doctor(Path(args.plugin_root) if args.plugin_root else None)
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        report = run_doctor(Path(args.plugin_root) if args.plugin_root else None)
        print(f"FlashRSI doctor: {report['status']} ({report['platform']['label']})")
        if report["issues"]:
            print("Issues:", ", ".join(report["issues"]))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
