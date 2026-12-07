#!/usr/bin/env python3
"""Lifecycle manager for the self-contained FlashRSI WorkSwarm Application Plugin.

Supports status, package (.tar.gz + plugin-package.json), install, upgrade, and rollback
with 4 mandatory verification gates (security scan, frontend dist check, runtime doctor +
runner smoke, and real ExtensionLoader local_only RPC check) and Windows NTFS retry safety.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PLUGIN_ID = "flash-rsi-lab"
DISPLAY_NAME = "FinRSI"
DEFAULT_DESKTOP_PLUGINS_REL = Path(".jiuwenswarm") / "application_plugins"
DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE_DIR = DEFAULT_REPO_ROOT / "jiuwenswarm" / "resources" / "application_plugins" / PLUGIN_ID

_EXCLUDE_DIR_NAMES = {"__pycache__", ".pytest_cache", "node_modules", ".git", "logs", "calls", "runs", "plugin-load-receipts", "sources"}
_EXCLUDE_FILE_NAMES = {".DS_Store", ".deploy-receipt.json"}
_EXCLUDE_FILE_SUFFIXES = {".pyc", ".pyo", ".log"}
_PRESERVED_DATA_DIRS = ("runs", "plugin-load-receipts", "sources")
_PRESERVED_DATA_FILES = ("runtime/runtime-manifest.json",)
_COPY_IGNORE_PATTERNS = ("__pycache__", "*.pyc", "*.pyo")
_TEXT_EXTENSIONS = {".py", ".mjs", ".js", ".json", ".yaml", ".yml", ".md", ".txt", ".html", ".css", ".sh", ".svg"}
_RETRY_DELAYS_S = (0.05, 0.1, 0.2, 0.3, 0.4)
_WIN_RETRY_WINERRORS = {5, 32, 33, 145}
_WIN_RETRY_ERRNOS = {errno.EACCES, errno.EBUSY, errno.EPERM}

_SECRET_PATTERNS = [
    ("secret_sk_token", re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b")),
    ("secret_ghp_token", re.compile(r"\bghp_[A-Za-z0-9]{10,}\b")),
    ("secret_aws_key", re.compile(r"\bAKIA[0-9A-Z]{12,}\b")),
    ("secret_bearer", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}")),
    (
        "secret_kv_assignment",
        re.compile(r"(?i)\b(?:api[-_]?key|access[-_]?token|client[-_]?secret)\s*[:=]\s*['\"]?[A-Za-z0-9._~+/=-]{8,}"),
    ),
]
_KNOWN_PLACEHOLDER_LITERALS = frozenset({
    "sk-xxxxxxxxx",
    "sk-xxxxxxxx",
    "sk-xxxxxxxxxxxx",
    "sk-placeholder",
})
_PERSONAL_PATH_PATTERNS = [
    ("personal_macos_home", re.compile(r"/Users/[A-Za-z0-9._-]+/")),
    ("personal_windows_home", re.compile(r"C:\\\\Users\\\\")),
    ("hardcoded_tmp_path", re.compile(r"['\"/]/tmp/[A-Za-z0-9._-]+")),
]
# Intentionally matches only legacy `plugin.rsi_lab.*` — never `plugin.flash_rsi_lab.*`!
_ACTIVE_LEGACY_PATTERNS = [
    ("legacy_rpc_rsi_lab", re.compile(r"\bplugin\.rsi_lab\.(?:http|meta)\b")),
    ("legacy_corsi_backend", re.compile(r"(?i)\b(?:co[-_]?rsi[-_]?backend|docker-compose|uvicorn\s+co_rsi)\b")),
    ("legacy_corsi_port", re.compile(r"127\.0\.0\.1:8000")),
]
_FRONTEND_FORBIDDEN_PATTERNS = [
    ("forbidden_inner_html", re.compile(r"\.\s*(?:innerHTML|outerHTML)\b")),
    ("forbidden_external_cdn", re.compile(r"https?://(?:cdn\.|fonts\.googleapis\.com|unpkg\.com|cdnjs\.cloudflare\.com)")),
]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _is_win_transient(exc: OSError) -> bool:
    if os.name != "nt":
        return False
    return getattr(exc, "winerror", None) in _WIN_RETRY_WINERRORS or exc.errno in _WIN_RETRY_ERRNOS


def _rmtree_robust(path: Path, *, ignore_errors: bool = False) -> None:
    target = Path(path)
    if not target.exists() and not target.is_symlink():
        return

    def _onexc(_func: Any, fspath: str, exc: BaseException) -> None:
        try:
            os.chmod(fspath, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
        if isinstance(exc, PermissionError):
            try:
                if os.path.isdir(fspath) and not os.path.islink(fspath):
                    os.rmdir(fspath)
                else:
                    os.unlink(fspath)
                return
            except OSError:
                pass
        raise exc

    for idx, delay in enumerate((*_RETRY_DELAYS_S, None)):
        try:
            shutil.rmtree(target, onexc=_onexc)
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            if delay is not None and (_is_win_transient(exc) or exc.errno in _WIN_RETRY_ERRNOS):
                time.sleep(delay)
                continue
            if ignore_errors:
                return
            raise


def _replace_retry(src: Path, dst: Path) -> None:
    for delay in (*_RETRY_DELAYS_S, None):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            if delay is not None and (_is_win_transient(exc) or exc.errno in _WIN_RETRY_ERRNOS):
                time.sleep(delay)
                continue
            raise


def _atomic_replace_dir(src: Path, dst: Path) -> None:
    nonce = secrets.token_hex(4)
    staging = dst.parent / f".{dst.name}.staging.{os.getpid()}.{nonce}"
    if staging.exists():
        _rmtree_robust(staging)
    shutil.copytree(
        src,
        staging,
        symlinks=False,
        ignore=shutil.ignore_patterns(*_COPY_IGNORE_PATTERNS),
    )
    if dst.exists():
        old_tmp = dst.parent / f".{dst.name}.old.{os.getpid()}.{nonce}"
        if old_tmp.exists():
            _rmtree_robust(old_tmp)
        _replace_retry(dst, old_tmp)
        try:
            _replace_retry(staging, dst)
        except Exception:
            _replace_retry(old_tmp, dst)
            _rmtree_robust(staging, ignore_errors=True)
            raise
        _rmtree_robust(old_tmp, ignore_errors=True)
    else:
        _replace_retry(staging, dst)


def _sync_version_files(plugin_dir: Path, version: str) -> None:
    """Keep extension.yaml and manifest.json version fields strictly synchronized."""
    yaml_path = plugin_dir / "extension.yaml"
    if yaml_path.is_file():
        lines = yaml_path.read_text(encoding="utf-8").splitlines()
        replaced = False
        new_lines: list[str] = []
        for line in lines:
            if not replaced and line.lstrip().startswith("version:"):
                indent = line[: len(line) - len(line.lstrip())]
                new_lines.append(f"{indent}version: {version}")
                replaced = True
            else:
                new_lines.append(line)
        if not replaced:
            new_lines.append(f"version: {version}")
        yaml_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8", newline="\n")

    manifest_path = plugin_dir / "manifest.json"
    if manifest_path.is_file():
        try:
            doc = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            doc = None
        if isinstance(doc, dict):
            doc["version"] = version
            manifest_path.write_text(
                json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )


def verify_package_manifest(plugin_dir: Path) -> dict[str, Any]:
    """Verify plugin-package.json exists and every listed file matches its SHA-256 digest."""
    root = Path(plugin_dir).resolve()
    pkg_path = root / "plugin-package.json"
    if not pkg_path.is_file() or pkg_path.is_symlink():
        raise RuntimeError(f"Package integrity check failed: missing plugin-package.json in {root}")
    try:
        manifest = json.loads(pkg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Package integrity check failed: invalid plugin-package.json ({exc})") from exc
    files = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(files, list) or not files:
        raise RuntimeError("Package integrity check failed: plugin-package.json has empty files list")

    verified = 0
    for entry in files:
        if not isinstance(entry, dict):
            raise RuntimeError("Package integrity check failed: malformed file entry")
        rel = str(entry.get("path") or "").strip()
        expected_sha = str(entry.get("sha256") or "").strip().lower()
        if not rel or not expected_sha or rel.startswith("/") or ".." in Path(rel).parts:
            raise RuntimeError(f"Package integrity check failed: invalid manifest path {rel!r}")
        target = (root / rel).resolve()
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise RuntimeError(f"Package integrity check failed: escaping path {rel!r}") from exc
        if target.is_symlink() or not target.is_file():
            raise RuntimeError(f"Package integrity check failed: missing file {rel}")
        actual_sha = _sha256_file(target).lower()
        if actual_sha != expected_sha:
            raise RuntimeError(
                f"Package integrity check failed: sha256 mismatch for {rel} "
                f"(expected {expected_sha[:12]}, got {actual_sha[:12]})"
            )
        verified += 1
    return {
        "ok": True,
        "verified_files": verified,
        "manifest_version": str(manifest.get("version") or ""),
    }


def _preserve_runtime_data(existing_target: Path, staged_dir: Path) -> list[str]:
    """Preserve any persistent runtime data directories/files located inside the plugin directory."""
    if not existing_target.is_dir():
        return []
    preserved: list[str] = []
    existing_root = existing_target.resolve()

    for rel_dir in _PRESERVED_DATA_DIRS:
        src_dir = existing_target / rel_dir
        if not src_dir.is_dir() or src_dir.is_symlink():
            continue
        try:
            src_dir.resolve().relative_to(existing_root)
        except ValueError:
            continue
        dst_dir = staged_dir / rel_dir
        if dst_dir.exists():
            _rmtree_robust(dst_dir)
        shutil.copytree(src_dir, dst_dir, symlinks=False)
        preserved.append(rel_dir)

    for rel_file in _PRESERVED_DATA_FILES:
        src_file = existing_target / rel_file
        if not src_file.is_file() or src_file.is_symlink():
            continue
        try:
            src_file.resolve().relative_to(existing_root)
        except ValueError:
            continue
        dst_file = staged_dir / rel_file
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, dst_file)
        preserved.append(rel_file)

    return preserved


def _notify_gateway_reload(gateway_url: str | None) -> dict[str, Any]:
    """Probe running Gateway /api/application-plugins to trigger & confirm plugin hot-reload."""
    if not gateway_url:
        return {"notified": False, "skipped": True}
    base = gateway_url.rstrip("/")
    url = f"{base}/api/application-plugins"
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        items = data.get("plugins") if isinstance(data, dict) else []
        match = next(
            (p for p in (items or []) if isinstance(p, dict) and p.get("plugin_id") == PLUGIN_ID),
            None,
        )
        return {
            "notified": True,
            "gateway_url": base,
            "plugin_found": match is not None,
            "plugin_version": match.get("plugin_version") if isinstance(match, dict) else None,
            "entry_url": match.get("entry_url") if isinstance(match, dict) else None,
        }
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        return {
            "notified": False,
            "gateway_url": base,
            "error": str(exc),
        }


def _read_plugin_version(plugin_root: Path) -> str:
    yaml_path = plugin_root / "extension.yaml"
    if yaml_path.is_file():
        for line in yaml_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("version:"):
                return stripped.split(":", 1)[1].strip().strip("'\"")
    pkg_json = plugin_root / "plugin-package.json"
    if pkg_json.is_file():
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("version"):
                return str(data["version"])
        except (OSError, json.JSONDecodeError):
            pass
    return "0.2.0"


def scan_plugin_security(plugin_root: Path) -> dict[str, Any]:
    """Gate 1: Scan plugin directory for secrets, personal paths, logs, and legacy deps."""
    root = Path(plugin_root).resolve()
    violations: list[dict[str, str]] = []
    scanned_files = 0

    for item in sorted(root.rglob("*")):
        if not item.is_file() or item.is_symlink():
            continue
        rel_posix = item.relative_to(root).as_posix()
        if rel_posix in {"runtime/runtime-manifest.json", ".deploy-receipt.json"}:
            continue
        if any(part in _EXCLUDE_DIR_NAMES for part in item.relative_to(root).parts):
            continue
        scanned_files += 1

        if item.name.endswith(".log") or item.name == ".env" or item.name.startswith(".env."):
            violations.append({"file": rel_posix, "rule": "disallowed_log_or_env", "detail": item.name})
            continue
        if item.suffix.lower() not in _TEXT_EXTENSIONS:
            continue
        try:
            text = item.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue

        patterns = list(_SECRET_PATTERNS + _PERSONAL_PATH_PATTERNS)
        if not rel_posix.startswith(("upstream/", "frontend/vendor/")):
            patterns.extend(_ACTIVE_LEGACY_PATTERNS)
        for rule_name, pattern in patterns:
            for match in pattern.finditer(text):
                matched = match.group(0)
                if rule_name in ("secret_sk_token", "secret_kv_assignment") and any(
                    ph in matched.lower() for ph in _KNOWN_PLACEHOLDER_LITERALS
                ):
                    continue
                violations.append({"file": rel_posix, "rule": rule_name, "detail": matched[:80]})
                break

    return {
        "ok": len(violations) == 0,
        "scanned_files": scanned_files,
        "violations": violations,
    }


def verify_frontend_bundle(plugin_root: Path, *, repo_root: Path | None = None) -> dict[str, Any]:
    """Gate 2: Verify pre-built frontend/dist assets, build.json, zero innerHTML/CDN, and .gitignore."""
    root = Path(plugin_root).resolve()
    dist_dir = root / "frontend" / "dist"
    index_html = dist_dir / "index.html"
    build_json = dist_dir / "build.json"
    errors: list[str] = []
    if not index_html.is_file():
        errors.append("missing frontend/dist/index.html")
    if not build_json.is_file():
        errors.append("missing frontend/dist/build.json")

    asset_count = 0
    if build_json.is_file():
        try:
            meta = json.loads(build_json.read_text(encoding="utf-8"))
            assets = (meta.get("assets") or meta.get("files")) if isinstance(meta, dict) else None
            if isinstance(assets, dict):
                asset_count = len(assets)
            elif isinstance(assets, list):
                asset_count = len(assets)
        except (OSError, json.JSONDecodeError):
            errors.append("invalid frontend/dist/build.json")

    if dist_dir.is_dir():
        for js_file in sorted(dist_dir.rglob("*.js")):
            if not js_file.is_file() or js_file.is_symlink():
                continue
            text = js_file.read_text(encoding="utf-8", errors="replace")
            rel = js_file.relative_to(root).as_posix()
            for rule_name, pat in _FRONTEND_FORBIDDEN_PATTERNS:
                m = pat.search(text)
                if m:
                    errors.append(f"{rel}: {rule_name} ({m.group(0)[:60]})")

    if repo_root is not None:
        gitignore = Path(repo_root) / ".gitignore"
        if gitignore.is_file():
            gi_text = gitignore.read_text(encoding="utf-8", errors="replace")
            if "!jiuwenswarm/resources/application_plugins/flash-rsi-lab/frontend/dist/" not in gi_text:
                errors.append(".gitignore missing frontend/dist whitelist for flash-rsi-lab")

    return {"ok": len(errors) == 0, "asset_count": asset_count, "errors": errors}


def _discover_python(repo_root: Path, explicit: str | None) -> Path:
    if explicit:
        cand = Path(os.path.abspath(os.path.expanduser(explicit)))
        if cand.is_file():
            return cand
        raise FileNotFoundError(f"WorkSwarm Python not found: {cand}")
    for rel in (Path(".venv/bin/python"), Path(".venv/Scripts/python.exe")):
        cand = repo_root / rel
        if cand.is_file():
            return cand
    return Path(sys.executable)


def _subprocess_env(repo_root: Path | None = None, extra_pythonpath: list[Path] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    parts: list[str] = []
    if extra_pythonpath:
        parts.extend(str(p) for p in extra_pythonpath)
    if repo_root is not None and (repo_root / "jiuwenswarm").is_dir():
        parts.append(str(repo_root))
    existing = env.get("PYTHONPATH", "")
    if existing:
        parts.extend(x for x in existing.split(os.pathsep) if x)
    dedup: list[str] = []
    for item in parts:
        if item and item not in dedup:
            dedup.append(item)
    if dedup:
        env["PYTHONPATH"] = os.pathsep.join(dedup)
    return env


def _extract_source_to_stage(source: Path, stage_dir: Path) -> Path:
    src = Path(os.path.abspath(os.path.expanduser(os.fspath(source))))
    if src.is_dir():
        plugin_src = src / PLUGIN_ID if (src / PLUGIN_ID / "extension.yaml").is_file() else src
    elif src.is_file() and (src.name.endswith(".tar.gz") or src.name.endswith(".tgz")):
        extract_dir = stage_dir / "_extract"
        extract_dir.mkdir(parents=True, exist_ok=True)
        with tarfile.open(src, "r:gz") as tf:
            tf.extractall(extract_dir, filter="data")
        if (extract_dir / "extension.yaml").is_file():
            plugin_src = extract_dir
        elif (extract_dir / PLUGIN_ID / "extension.yaml").is_file():
            plugin_src = extract_dir / PLUGIN_ID
        elif (extract_dir / "plugins" / PLUGIN_ID / "extension.yaml").is_file():
            plugin_src = extract_dir / "plugins" / PLUGIN_ID
        else:
            raise FileNotFoundError(f"Archive {src} does not contain {PLUGIN_ID}/extension.yaml")
    else:
        raise FileNotFoundError(f"Plugin source not found: {src}")

    if not (plugin_src / "extension.yaml").is_file() or not (plugin_src / "extension.py").is_file():
        raise FileNotFoundError(f"Incomplete plugin directory: {plugin_src}")

    staged_plugin = stage_dir / PLUGIN_ID
    staged_plugin.mkdir(parents=True, exist_ok=True)
    for item in sorted(plugin_src.rglob("*")):
        if item.is_symlink() or not item.is_file():
            continue
        rel = item.relative_to(plugin_src)
        if any(part in _EXCLUDE_DIR_NAMES for part in rel.parts):
            continue
        if any(item.name.endswith(sfx) for sfx in _EXCLUDE_FILE_SUFFIXES) or item.name in _EXCLUDE_FILE_NAMES:
            continue
        if rel.as_posix() == "runtime/runtime-manifest.json":
            continue
        dst = staged_plugin / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, dst)
    return staged_plugin


def _build_package_manifest(plugin_dir: Path, *, version: str) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for item in sorted(plugin_dir.rglob("*")):
        if not item.is_file() or item.is_symlink():
            continue
        rel = item.relative_to(plugin_dir).as_posix()
        if rel in {"plugin-package.json", ".deploy-receipt.json", "runtime/runtime-manifest.json"}:
            continue
        if any(part in _EXCLUDE_DIR_NAMES for part in item.relative_to(plugin_dir).parts):
            continue
        entries.append({"path": rel, "sha256": _sha256_file(item), "bytes": item.stat().st_size})
    return {
        "schema_version": 1,
        "plugin_id": PLUGIN_ID,
        "display_name": DISPLAY_NAME,
        "version": version,
        "file_count": len(entries),
        "files": entries,
    }


def _verify_installed_plugin(
    plugin_dir: Path,
    python_bin: Path,
    *,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Run Gate 2 (frontend), Gate 3 (doctor + self-contained runner smoke), and Gate 4 (ExtensionLoader)."""
    fe = verify_frontend_bundle(plugin_dir, repo_root=repo_root)
    if not fe["ok"]:
        raise RuntimeError(f"Frontend dist gate failed: {fe['errors']}")

    env = _subprocess_env(
        repo_root=repo_root,
        extra_pythonpath=[
            plugin_dir / "runner",
            plugin_dir / "flashrsi_vendor",
            plugin_dir / "vendor_host_helpers",
            plugin_dir / "tools",
        ],
    )
    doc_proc = subprocess.run(
        [str(python_bin), str(plugin_dir / "runtime" / "doctor.py"), "--json"],
        capture_output=True, text=True, encoding="utf-8", check=False, env=env,
    )
    if doc_proc.returncode != 0:
        raise RuntimeError(f"doctor.py failed ({doc_proc.returncode}): {doc_proc.stderr.strip() or doc_proc.stdout.strip()}")
    doctor_report = json.loads(doc_proc.stdout.strip())
    if not doctor_report.get("ok") or doctor_report.get("status") != "READY":
        raise RuntimeError(f"Plugin doctor not READY: {doctor_report}")

    smoke_code = """
import contextlib, json, sys
with contextlib.redirect_stdout(sys.stderr):
    from workswarm_rsi_flash.rubric import load_rubric
    from flashrsi.agents.jiuwenswarm._entry import _validate_package_versions
    from flash_lab_rubric_parse import parse_rubric_deterministic

    _validate_package_versions()
    sample = json.dumps({
        "schema_version": "workswarm.task-rubric.v1",
        "rubric_id": "smoke-check",
        "revision": "1",
        "aggregation": {"kind": "sum", "scale_min": 0, "scale_max": 100},
        "dimensions": [
            {"id": "completeness", "name": "完整性", "min_score": 0, "max_score": 50},
            {"id": "accuracy", "name": "准确性", "min_score": 0, "max_score": 50},
        ],
    }, ensure_ascii=False)
    parsed = parse_rubric_deterministic(sample, format="auto")
    assert parsed is not None and len(parsed[0]["dimensions"]) == 2, "rubric parse failed"
    rubric = load_rubric(parsed[0], format="json")
    assert rubric.rubric_id == "smoke-check", "load_rubric failed"
print(json.dumps({"ok": True, "dimensions": len(parsed[0]["dimensions"])}))
"""
    smoke_proc = subprocess.run(
        [str(python_bin), "-X", "utf8", "-c", smoke_code],
        capture_output=True, text=True, encoding="utf-8", check=False, env=env,
    )
    if smoke_proc.returncode != 0:
        raise RuntimeError(f"Self-contained runner smoke failed: {smoke_proc.stderr.strip() or smoke_proc.stdout.strip()}")

    loader_code = """
import asyncio, contextlib, json, logging, sys
from pathlib import Path
with contextlib.redirect_stdout(sys.stderr):
    from agent_gateway.extensions.loader import ExtensionLoader
    from agent_gateway.extensions.registry import ExtensionRegistry
    from jiuwenswarm.extensions.sdk import ApplicationPluginExtension

    plugin_dir = Path(sys.argv[1])
    registry = ExtensionRegistry(callback_framework=None, config={}, logger=logging.getLogger("plugin-verify"))
    loader = ExtensionLoader(registry)
    asyncio.run(loader.load_extension(plugin_dir))
    plugin = registry.get_application_plugin("flash-rsi-lab")
    if plugin is None or not isinstance(plugin, ApplicationPluginExtension):
        raise SystemExit("flash-rsi-lab not registered as ApplicationPluginExtension")
    contribs = plugin.frontend_contributions()
    asset_root = plugin.frontend_asset_root()
    if not contribs or contribs[0].nav_key != "app:flash-rsi-lab":
        raise SystemExit(f"Unexpected nav_key: {contribs}")
    if contribs[0].title != "FinRSI":
        raise SystemExit(f"Unexpected title: {contribs[0].title}")
    if asset_root is None or not (asset_root / "index.html").is_file():
        raise SystemExit("Missing frontend entrypoint index.html")
    methods = {}
    class _Spy:
        def register_method(self, name, handler, *, local_only=False):
            methods[name] = {"local_only": bool(local_only)}
    plugin.bind_web_channel(_Spy(), None)
    for req in ("plugin.flash_rsi_lab.meta", "plugin.flash_rsi_lab.http"):
        if req not in methods or not methods[req]["local_only"]:
            raise SystemExit(f"Missing or non-local_only RPC method {req}")
print(json.dumps({
    "ok": True,
    "plugin_id": plugin.plugin_id,
    "title": contribs[0].title,
    "nav_key": contribs[0].nav_key,
    "frontend_index": str(asset_root / "index.html"),
    "rpc_methods": sorted(methods.keys()),
    "all_local_only": all(v["local_only"] for v in methods.values()),
}, ensure_ascii=False))
"""
    loader_proc = subprocess.run(
        [str(python_bin), "-X", "utf8", "-c", loader_code, str(plugin_dir)],
        capture_output=True, text=True, encoding="utf-8", check=False, env=env,
    )
    if loader_proc.returncode != 0:
        raise RuntimeError(f"ExtensionLoader check failed: {loader_proc.stderr.strip() or loader_proc.stdout.strip()}")

    return {
        "frontend_bundle": fe,
        "doctor_status": doctor_report["status"],
        "runner_smoke": json.loads(smoke_proc.stdout.strip()),
        "extension_loader": json.loads(loader_proc.stdout.strip()),
    }


def _is_live_default_dir(target_dir: Path) -> bool:
    default_dir = (Path.home() / DEFAULT_DESKTOP_PLUGINS_REL).resolve()
    try:
        return target_dir.resolve() == default_dir
    except OSError:
        return False


def _resolve_desktop_dir(args: argparse.Namespace) -> Path:
    isolated = getattr(args, "install_isolated", None)
    if isolated:
        return Path(os.path.abspath(os.path.expanduser(isolated))) / "application_plugins"
    return Path(os.path.abspath(os.path.expanduser(args.desktop_plugins_dir)))


def cmd_install(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    desktop_dir = _resolve_desktop_dir(args)
    dry_run = bool(getattr(args, "dry_run", False))
    if not dry_run and _is_live_default_dir(desktop_dir) and not args.confirm_live_host:
        return 2, {
            "ok": False,
            "error_code": "LIVE_HOST_CONFIRMATION_REQUIRED",
            "message": "Pass --confirm-live-host to install or upgrade in the live ~/.jiuwenswarm/application_plugins directory.",
            "target_dir": str(desktop_dir / PLUGIN_ID),
        }

    repo_root = Path(os.path.abspath(os.path.expanduser(args.workswarm_repo)))
    python_bin = _discover_python(repo_root, args.workswarm_python)
    source_path = Path(os.path.abspath(os.path.expanduser(args.source)))
    is_archive = source_path.is_file() and (source_path.name.endswith(".tar.gz") or source_path.name.endswith(".tgz"))

    with tempfile.TemporaryDirectory(prefix="flash-rsi-install-") as tmp:
        staged = _extract_source_to_stage(source_path, Path(tmp))
        integrity: dict[str, Any] | None = None
        if is_archive or bool(getattr(args, "verify_manifest", False)):
            integrity = verify_package_manifest(staged)
        security = scan_plugin_security(staged)
        if not security["ok"]:
            raise RuntimeError(f"Plugin security scan failed: {security['violations']}")
        version = _read_plugin_version(staged)
        if not is_archive:
            _sync_version_files(staged, version)
            manifest = _build_package_manifest(staged, version=version)
            (staged / "plugin-package.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
            )
        staged_verify = _verify_installed_plugin(staged, python_bin, repo_root=repo_root)
        if dry_run:
            return 0, {
                "ok": True,
                "mode": args.command,
                "dry_run": True,
                "plugin_id": PLUGIN_ID,
                "version": version,
                "target_plugin_dir": str(desktop_dir / PLUGIN_ID),
                "integrity": integrity,
                "security": security,
                **staged_verify,
            }

        desktop_dir.mkdir(parents=True, exist_ok=True)
        backups_root = desktop_dir / f".{PLUGIN_ID}-backups"
        backups_root.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_entry = backups_root / ts
        suffix = 0
        while backup_entry.exists():
            suffix += 1
            backup_entry = backups_root / f"{ts}-{suffix}"
        backup_entry.mkdir(parents=True, exist_ok=True)

        target_plugin = desktop_dir / PLUGIN_ID
        existed_before = target_plugin.exists()
        previous_version = _read_plugin_version(target_plugin) if existed_before else None
        if existed_before:
            shutil.copytree(
                target_plugin,
                backup_entry / PLUGIN_ID,
                symlinks=False,
                ignore=shutil.ignore_patterns(*_COPY_IGNORE_PATTERNS, *_PRESERVED_DATA_DIRS),
            )
        backup_manifest = {
            "timestamp_utc": ts,
            "plugin_id": PLUGIN_ID,
            "existed_before": existed_before,
            "previous_version": previous_version,
            "target_plugin_dir": str(target_plugin),
        }
        (backup_entry / "backup-manifest.json").write_text(
            json.dumps(backup_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        preserved_data = _preserve_runtime_data(target_plugin, staged)
        _atomic_replace_dir(staged, target_plugin)

    verify = _verify_installed_plugin(target_plugin, python_bin, repo_root=repo_root)
    version = _read_plugin_version(target_plugin)
    gateway_reload = _notify_gateway_reload(getattr(args, "gateway_url", None))
    if getattr(args, "require_gateway", False) and not gateway_reload.get("notified"):
        raise RuntimeError(f"Gateway reload notification failed: {gateway_reload}")
    receipt = {
        "deployed_at_utc": ts,
        "plugin_id": PLUGIN_ID,
        "display_name": DISPLAY_NAME,
        "version": version,
        "previous_version": previous_version,
        "source": str(source_path),
        "backup_dir": str(backup_entry),
        "preserved_data": preserved_data,
        "integrity": integrity,
        "gateway_reload": gateway_reload,
        "workswarm_repo": str(repo_root),
        "workswarm_python": str(python_bin),
        "doctor_status": verify["doctor_status"],
        "runner_smoke": verify["runner_smoke"],
        "extension_loader": verify["extension_loader"],
    }
    (target_plugin / ".deploy-receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return 0, {"ok": True, "mode": args.command, "target_plugin_dir": str(target_plugin), **receipt}


def cmd_package(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    repo_root = Path(os.path.abspath(os.path.expanduser(args.workswarm_repo)))
    python_bin = _discover_python(repo_root, args.workswarm_python)
    with tempfile.TemporaryDirectory(prefix="flash-rsi-pkg-") as tmp:
        staged = _extract_source_to_stage(Path(args.source), Path(tmp))
        security = scan_plugin_security(staged)
        if not security["ok"]:
            raise RuntimeError(f"Plugin security scan failed: {security['violations']}")
        version = args.version or _read_plugin_version(staged)
        _sync_version_files(staged, version)
        manifest = _build_package_manifest(staged, version=version)
        manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        (staged / "plugin-package.json").write_text(manifest_text, encoding="utf-8", newline="\n")
        verify = _verify_installed_plugin(staged, python_bin, repo_root=repo_root)

        if getattr(args, "write_manifest", False):
            src_path = Path(os.path.abspath(os.path.expanduser(args.source)))
            if src_path.is_dir():
                target_dir = src_path / PLUGIN_ID if (src_path / PLUGIN_ID / "extension.yaml").is_file() else src_path
                if args.version:
                    _sync_version_files(target_dir, version)
                (target_dir / "plugin-package.json").write_text(manifest_text, encoding="utf-8", newline="\n")

        default_out = DEFAULT_REPO_ROOT / "dist" / "plugins" / f"{PLUGIN_ID}-{version}.tar.gz"
        out_path = Path(os.path.abspath(os.path.expanduser(args.output))) if args.output else default_out
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(out_path, "w:gz") as tf:
            for item in sorted(staged.rglob("*")):
                if item.is_file():
                    rel = item.relative_to(staged).as_posix()
                    tf.add(item, arcname=f"{PLUGIN_ID}/{rel}", recursive=False)
        return 0, {
            "ok": True,
            "mode": "package",
            "plugin_id": PLUGIN_ID,
            "display_name": DISPLAY_NAME,
            "version": version,
            "archive_path": str(out_path),
            "archive_sha256": _sha256_file(out_path),
            "file_count": manifest["file_count"] + 1,
            "security": security,
            "doctor_status": verify["doctor_status"],
            "extension_loader": verify["extension_loader"],
        }


def cmd_rollback(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    desktop_dir = _resolve_desktop_dir(args)
    if _is_live_default_dir(desktop_dir) and not args.confirm_live_host:
        return 2, {
            "ok": False,
            "error_code": "LIVE_HOST_CONFIRMATION_REQUIRED",
            "message": "Pass --confirm-live-host to rollback in the live ~/.jiuwenswarm/application_plugins directory.",
        }

    backups_root = desktop_dir / f".{PLUGIN_ID}-backups"
    requested_backup = getattr(args, "backup_id", None)
    if requested_backup:
        selected = backups_root / str(requested_backup)
        if not selected.is_dir() or not (selected / "backup-manifest.json").is_file():
            return 1, {"ok": False, "error_code": "BACKUP_NOT_FOUND", "message": f"Backup not found: {selected}"}
        latest = selected
    else:
        candidates = sorted([p for p in backups_root.iterdir() if p.is_dir()], reverse=True) if backups_root.is_dir() else []
        if not candidates:
            return 1, {"ok": False, "error_code": "NO_BACKUP_AVAILABLE", "message": f"No backups under {backups_root}"}
        latest = candidates[0]

    manifest = json.loads((latest / "backup-manifest.json").read_text(encoding="utf-8"))
    target_plugin = desktop_dir / PLUGIN_ID
    preserved_data: list[str] = []
    if manifest.get("existed_before") and (latest / PLUGIN_ID).is_dir():
        with tempfile.TemporaryDirectory(prefix="flash-rsi-rollback-") as tmp:
            staged_restore = Path(tmp) / PLUGIN_ID
            shutil.copytree(
                latest / PLUGIN_ID,
                staged_restore,
                symlinks=False,
                ignore=shutil.ignore_patterns(*_COPY_IGNORE_PATTERNS),
            )
            preserved_data = _preserve_runtime_data(target_plugin, staged_restore)
            _atomic_replace_dir(staged_restore, target_plugin)
        action = "restored_previous_version"
    else:
        if target_plugin.exists():
            _rmtree_robust(target_plugin)
        action = "removed_newly_installed_plugin"

    gateway_reload = _notify_gateway_reload(getattr(args, "gateway_url", None))
    return 0, {
        "ok": True,
        "mode": "rollback",
        "action": action,
        "backup_dir": str(latest),
        "target_plugin_dir": str(target_plugin),
        "preserved_data": preserved_data,
        "gateway_reload": gateway_reload,
        "restored_version": _read_plugin_version(target_plugin) if (target_plugin / "extension.yaml").is_file() else None,
    }


def cmd_status(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    desktop_dir = _resolve_desktop_dir(args)
    target_plugin = desktop_dir / PLUGIN_ID
    installed = (target_plugin / "extension.yaml").is_file()
    receipt = None
    if (target_plugin / ".deploy-receipt.json").is_file():
        try:
            receipt = json.loads((target_plugin / ".deploy-receipt.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            receipt = None

    doctor_res = None
    loader_res = None
    if installed:
        repo_root = Path(os.path.abspath(os.path.expanduser(args.workswarm_repo)))
        python_bin = _discover_python(repo_root, args.workswarm_python)
        try:
            verify = _verify_installed_plugin(target_plugin, python_bin, repo_root=repo_root)
            doctor_res = {"ok": True, "status": verify["doctor_status"], "runner_smoke": verify["runner_smoke"]}
            loader_res = verify["extension_loader"]
        except Exception as exc:
            doctor_res = {"ok": False, "error": str(exc)}

    backups_root = desktop_dir / f".{PLUGIN_ID}-backups"
    backups = sorted([p.name for p in backups_root.iterdir() if p.is_dir()], reverse=True) if backups_root.is_dir() else []

    gateway_plugins = None
    gateway_loaded = False
    try:
        with urllib.request.urlopen(f"{args.gateway_url.rstrip('/')}/api/application-plugins", timeout=2) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            items = data.get("plugins") if isinstance(data, dict) else []
            gateway_plugins = [p.get("plugin_id") for p in items if isinstance(p, dict)]
            gateway_loaded = PLUGIN_ID in gateway_plugins
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        pass

    return 0, {
        "ok": True,
        "plugin_id": PLUGIN_ID,
        "display_name": DISPLAY_NAME,
        "installed": installed,
        "version": _read_plugin_version(target_plugin) if installed else None,
        "target_plugin_dir": str(target_plugin),
        "receipt": receipt,
        "doctor": doctor_res,
        "extension_loader": loader_res,
        "backups": backups,
        "gateway_url": args.gateway_url,
        "gateway_plugins": gateway_plugins,
        "gateway_loaded": gateway_loaded,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FlashRSI WorkSwarm Application Plugin lifecycle tool.")
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd_name in ("install", "upgrade", "hot-update"):
        p = sub.add_parser(cmd_name, help=f"{cmd_name.capitalize()} self-contained flash-rsi-lab plugin.")
        p.add_argument("--source", default=str(DEFAULT_SOURCE_DIR), help="Plugin directory or .tar.gz package.")
        p.add_argument("--desktop-plugins-dir", default=str(Path.home() / DEFAULT_DESKTOP_PLUGINS_REL))
        p.add_argument("--install-isolated", default=None, help="Install into <DIR>/application_plugins.")
        p.add_argument("--workswarm-repo", default=str(DEFAULT_REPO_ROOT))
        p.add_argument("--workswarm-python", default=None)
        p.add_argument("--gateway-url", default=None, help="Optional running Gateway URL to trigger/verify hot-reload.")
        p.add_argument("--require-gateway", action="store_true", help="Fail if --gateway-url notification fails.")
        p.add_argument("--verify-manifest", action="store_true", help="Require plugin-package.json SHA-256 verification even for directory sources.")
        p.add_argument("--dry-run", action="store_true")
        p.add_argument("--confirm-live-host", action="store_true")

    pkg = sub.add_parser("package", help="Build a standalone distributable .tar.gz plugin package.")
    pkg.add_argument("--source", default=str(DEFAULT_SOURCE_DIR))
    pkg.add_argument("--output", default=None)
    pkg.add_argument("--version", default=None)
    pkg.add_argument("--write-manifest", action="store_true")
    pkg.add_argument("--workswarm-repo", default=str(DEFAULT_REPO_ROOT))
    pkg.add_argument("--workswarm-python", default=None)

    rb = sub.add_parser("rollback", help="Restore previous version from backup.")
    rb.add_argument("--desktop-plugins-dir", default=str(Path.home() / DEFAULT_DESKTOP_PLUGINS_REL))
    rb.add_argument("--install-isolated", default=None)
    rb.add_argument("--backup-id", default=None, help="Optional backup timestamp directory name (defaults to latest).")
    rb.add_argument("--gateway-url", default=None, help="Optional running Gateway URL to trigger/verify hot-reload.")
    rb.add_argument("--confirm-live-host", action="store_true")

    st = sub.add_parser("status", help="Inspect installed plugin health and Gateway registration.")
    st.add_argument("--desktop-plugins-dir", default=str(Path.home() / DEFAULT_DESKTOP_PLUGINS_REL))
    st.add_argument("--install-isolated", default=None)
    st.add_argument("--workswarm-repo", default=str(DEFAULT_REPO_ROOT))
    st.add_argument("--workswarm-python", default=None)
    st.add_argument("--gateway-url", default="http://127.0.0.1:19000")

    args = parser.parse_args(argv)
    if args.command in ("install", "upgrade", "hot-update"):
        rc, payload = cmd_install(args)
    elif args.command == "package":
        rc, payload = cmd_package(args)
    elif args.command == "rollback":
        rc, payload = cmd_rollback(args)
    elif args.command == "status":
        rc, payload = cmd_status(args)
    else:
        rc, payload = 1, {"ok": False, "error": f"Unknown command: {args.command}"}

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
