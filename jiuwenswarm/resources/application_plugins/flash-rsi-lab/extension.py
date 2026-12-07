"""FinRSI application plugin entry (WorkSwarm 0.2.9 self-contained plugin).

Registers two local-only RPC methods on the host channel (`plugin.flash_rsi_lab.meta`
and `plugin.flash_rsi_lab.http`) and exposes one iframe workbench (`FinRSI`).
Supports zero-config startup (auto-derived data_root, runtime manifest, native template),
Linggan SSO login models (`workswarm:login:<model_name>`), and Windows/macOS/Linux
cross-platform execution without modifying or writing to the plugin source directory.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import importlib
import importlib.util
import json
import os
import secrets
import shutil
import sys
import threading
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from jiuwenswarm.extensions.sdk import (
    ApplicationPluginExtension,
    FrontendContribution,
)

PLUGIN_ID = "flash-rsi-lab"
DISPLAY_NAME = "FinRSI"
RPC_PREFIX = "plugin.flash_rsi_lab."
CONTRACT_VERSION = 1
ALLOWED_METHODS = ("GET", "POST")
ROUTES = (
    ("GET", "/api/bootstrap"),
    ("GET", "/api/task-sources"),
    ("GET", "/api/task-turns"),
    ("POST", "/api/materials/check"),
    ("POST", "/api/materials/freeze"),
    ("POST", "/api/rubric/parse"),
    ("GET", "/api/benchmark/status"),
    ("GET", "/api/research/status"),
    ("POST", "/api/experiment"),
    ("POST", "/api/start"),
    ("GET", "/api/runs"),
    ("GET", "/api/run"),
    ("GET", "/api/events"),
    ("GET", "/api/call-record"),
    ("POST", "/api/stop"),
    ("GET", "/api/artifact"),
    ("POST", "/api/artifact/export"),
    ("POST", "/api/plugin-upgrade/preflight"),
    ("POST", "/api/plugin-upgrade/apply"),
    ("POST", "/api/plugin-upgrade/rollback"),
    ("GET", "/api/plugin-upgrade/status"),
    ("POST", "/api/plugin/reload"),
)

_HOT_WATCH_SENTINELS = (
    "extension.yaml",
    "manifest.json",
    "plugin-package.json",
    ".deploy-receipt.json",
    "extension.py",
    "frontend/dist/build.json",
    "frontend/dist/index.html",
    "tools/flash_lab_api.py",
)
_HOT_WATCH_DIRS = ("tools", "runtime")

_AUTH_SESSION_VAR: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "flash_rsi_lab_auth_session_id", default=None
)
_TEMPLATE_IGNORE_DIRS = frozenset({
    "__pycache__", "node_modules", ".pytest_cache", ".git", "logs", "calls", "runs",
    "application_plugins", "frontend", "electron",
})
_TEMPLATE_IGNORE_EXTS = frozenset({".pyc", ".pyo", ".pem", ".key", ".p12", ".pfx", ".log"})


class FlashRsiLabPlugin(ApplicationPluginExtension):
    plugin_id = PLUGIN_ID

    def __init__(self) -> None:
        self._channel: Any = None
        self._logger: Any = None
        self._services: Any = None
        self._agent_client: Any = None
        self._event_loop: asyncio.AbstractEventLoop | None = None
        self._api: Any = None
        self._enabled = True
        self._lab_data_root = ""
        self._runtime_manifest = ""
        self._plugin_config: dict[str, Any] = {}
        self._host_config_override: dict[str, Any] = {}
        self._reload_lock = threading.RLock()
        self._loaded_stat_sig: tuple[tuple[str, int, int, int], ...] | None = None
        self._loaded_asset_rev: str = ""
        self._initial_ext_py_sha: str | None = None
        self._active_ext_py_sha: str | None = None
        self._delegate: Any = None
        self._is_delegate: bool = False
        self._reload_count: int = 0
        self._runtime_modules: dict[str, Any] = {}

    def _plugin_dir(self) -> Path:
        root = self._get_extension_dir()
        return Path(root) if root is not None else Path(__file__).resolve().parent

    @staticmethod
    def _file_sha256_short(path: Path, length: int = 16) -> str:
        try:
            return hashlib.sha256(path.read_bytes()).hexdigest()[:length]
        except OSError:
            return ""

    def _disk_stat_signature(self, root: Path | None = None) -> tuple[tuple[str, int, int, int], ...]:
        base = root if root is not None else self._plugin_dir()
        entries: list[tuple[str, int, int, int]] = []
        seen: set[str] = set()
        for rel in _HOT_WATCH_SENTINELS:
            seen.add(rel)
            candidate = base / rel
            try:
                st = candidate.stat()
                entries.append((rel, int(st.st_ino), int(st.st_size), int(st.st_mtime_ns)))
            except OSError:
                entries.append((rel, 0, -1, -1))
        for subdir in _HOT_WATCH_DIRS:
            folder = base / subdir
            if not folder.is_dir():
                continue
            try:
                children = sorted(folder.iterdir(), key=lambda p: p.name)
            except OSError:
                continue
            for item in children:
                if item.suffix != ".py" or item.is_symlink():
                    continue
                rel = f"{subdir}/{item.name}"
                if rel in seen:
                    continue
                seen.add(rel)
                try:
                    st = item.stat()
                    entries.append((rel, int(st.st_ino), int(st.st_size), int(st.st_mtime_ns)))
                except OSError:
                    entries.append((rel, 0, -1, -1))
        return tuple(entries)

    def _compute_asset_revision(self, root: Path, version: str) -> str:
        digest = hashlib.sha256()
        digest.update(version.encode("utf-8"))
        for rel in ("frontend/dist/build.json", "frontend/dist/index.html", "plugin-package.json"):
            candidate = root / rel
            if candidate.is_file():
                try:
                    digest.update(rel.encode("utf-8"))
                    digest.update(candidate.read_bytes())
                except OSError:
                    pass
        return digest.hexdigest()[:10]

    def _asset_revision(self) -> str:
        if self._delegate is not None and not self._is_delegate:
            return self._delegate._asset_revision()
        root = self._plugin_dir()
        ver = str(getattr(super().metadata, "version", "0.2.0") or "0.2.0")
        if not self._loaded_asset_rev:
            self._loaded_asset_rev = self._compute_asset_revision(root, ver)
        return self._loaded_asset_rev

    def _evict_plugin_modules(self, root: Path) -> list[str]:
        evicted: list[str] = []
        try:
            resolved_root = root.resolve()
        except OSError:
            resolved_root = root
        root_str = str(resolved_root)
        own_module_name = type(self).__module__

        def _is_under_plugin_root(path_val: str | None) -> bool:
            if not path_val:
                return False
            try:
                p = Path(path_val).resolve()
                return p == resolved_root or p.is_relative_to(resolved_root)
            except OSError:
                return path_val.startswith(root_str)

        for mod_name, mod in list(sys.modules.items()):
            if mod is None or mod_name == own_module_name:
                continue
            if mod_name.startswith("_flash_rsi_lab_hot_"):
                sys.modules.pop(mod_name, None)
                evicted.append(mod_name)
                continue
            mod_file = getattr(mod, "__file__", None)
            mod_paths = list(getattr(mod, "__path__", []) or [])
            matched = _is_under_plugin_root(mod_file) or any(
                _is_under_plugin_root(str(p)) for p in mod_paths
            )
            if not matched and (
                mod_name == "flash_lab_api"
                or mod_name.startswith("flash_lab_")
                or mod_name == "runtime"
                or mod_name.startswith("runtime.")
            ):
                # If the old directory was atomically swapped away, mod_file may no longer exist
                # or live under a `.flash-rsi-lab.old.*` sibling directory.
                if isinstance(mod_file, str) and (
                    not os.path.exists(mod_file)
                    or f".{PLUGIN_ID}.old." in mod_file
                    or f"/{PLUGIN_ID}/" in mod_file.replace("\\", "/")
                ):
                    matched = True
            if matched:
                sys.modules.pop(mod_name, None)
                evicted.append(mod_name)

        self._api = None
        self._runtime_modules.clear()
        importlib.invalidate_caches()
        return evicted

    def _build_delegate(self, root: Path, ext_py_sha: str) -> Any:
        ext_path = root / "extension.py"
        if not ext_path.is_file():
            return None
        mod_name = f"_flash_rsi_lab_hot_{ext_py_sha}_{self._reload_count + 1}"
        spec = importlib.util.spec_from_file_location(mod_name, ext_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"无法热重载扩展入口: {ext_path}")
        module = importlib.util.module_from_spec(spec)
        module.__path__ = [str(root.resolve())]
        module.__package__ = mod_name
        sys.modules[mod_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(mod_name, None)
            raise
        plugin_cls = getattr(module, "FlashRsiLabPlugin", None)
        if plugin_cls is None:
            sys.modules.pop(mod_name, None)
            raise RuntimeError(f"热重载模块缺少 FlashRsiLabPlugin: {ext_path}")
        delegate = plugin_cls()
        delegate._is_delegate = True
        delegate.set_extension_dir(root)
        delegate._channel = self._channel
        delegate._logger = self._logger
        delegate._services = self._services
        delegate._agent_client = self._agent_client
        delegate._event_loop = self._event_loop
        delegate._lab_data_root = self._lab_data_root
        delegate._runtime_manifest = self._runtime_manifest
        delegate._plugin_config = dict(self._plugin_config)
        delegate._host_config_override = dict(self._host_config_override)
        delegate._enabled = self._enabled
        delegate._loaded_stat_sig = self._disk_stat_signature(root)
        delegate._initial_ext_py_sha = ext_py_sha
        delegate._active_ext_py_sha = ext_py_sha
        return delegate

    def _sync_delegate_bindings(self) -> None:
        delegate = self._delegate
        if delegate is None:
            return
        delegate._channel = self._channel
        delegate._logger = self._logger
        delegate._services = self._services
        delegate._agent_client = self._agent_client
        delegate._event_loop = self._event_loop
        delegate._lab_data_root = self._lab_data_root
        delegate._runtime_manifest = self._runtime_manifest

    def reload(self, *, force: bool = False) -> dict[str, Any]:
        """Reload plugin metadata, config, tools/runtime modules, and extension.py if changed on disk."""
        with self._reload_lock:
            root = self._plugin_dir()
            current_sig = self._disk_stat_signature(root)
            if self._initial_ext_py_sha is None:
                self._initial_ext_py_sha = self._file_sha256_short(root / "extension.py")
                self._active_ext_py_sha = self._initial_ext_py_sha
            if not force and self._loaded_stat_sig == current_sig:
                ver = str(getattr(self.metadata, "version", "0.2.0") or "0.2.0")
                return {
                    "ok": True,
                    "reloaded": False,
                    "plugin_id": PLUGIN_ID,
                    "version": ver,
                    "previous_version": ver,
                    "asset_revision": self._asset_revision(),
                    "extension_code_reloaded": False,
                    "evicted_modules": 0,
                    "reload_count": self._reload_count,
                }

            prev_version: str | None = None
            if self._metadata_cache is not None:
                prev_version = str(getattr(self._metadata_cache, "version", "") or "") or None
            elif self._delegate is not None and getattr(self._delegate, "_metadata_cache", None) is not None:
                prev_version = str(getattr(self._delegate._metadata_cache, "version", "") or "") or None

            evicted = self._evict_plugin_modules(root)
            self._metadata_cache = None
            self._config_cache = None
            settings = dict(self._load_config_from_yaml() or {})
            settings.update(self._host_config_override)
            self._plugin_config = settings
            self._enabled = settings.get("enabled", True) is not False

            ext_py_sha = self._file_sha256_short(root / "extension.py")
            ext_code_reloaded = False
            if not self._is_delegate:
                if ext_py_sha and ext_py_sha != self._initial_ext_py_sha:
                    self._delegate = self._build_delegate(root, ext_py_sha)
                    self._active_ext_py_sha = ext_py_sha
                    ext_code_reloaded = True
                else:
                    self._delegate = None
                    self._active_ext_py_sha = ext_py_sha or self._initial_ext_py_sha

            self._reload_count += 1
            self._loaded_stat_sig = current_sig
            new_meta = self._delegate.metadata if self._delegate is not None else super().metadata
            new_version = str(getattr(new_meta, "version", "0.2.0") or "0.2.0")
            self._loaded_asset_rev = self._compute_asset_revision(root, new_version)
            if self._delegate is not None:
                self._delegate._loaded_asset_rev = self._loaded_asset_rev
                self._delegate._reload_count = self._reload_count

            return {
                "ok": True,
                "reloaded": True,
                "plugin_id": PLUGIN_ID,
                "version": new_version,
                "previous_version": prev_version or new_version,
                "asset_revision": self._loaded_asset_rev,
                "extension_code_reloaded": ext_code_reloaded,
                "evicted_modules": len(evicted),
                "reload_count": self._reload_count,
            }

    def _ensure_fresh(self) -> None:
        if self._is_delegate:
            return
        root = self._plugin_dir()
        if self._loaded_stat_sig is None:
            with self._reload_lock:
                if self._loaded_stat_sig is None:
                    self._loaded_stat_sig = self._disk_stat_signature(root)
                    if self._initial_ext_py_sha is None:
                        self._initial_ext_py_sha = self._file_sha256_short(root / "extension.py")
                        self._active_ext_py_sha = self._initial_ext_py_sha
            return
        current_sig = self._disk_stat_signature(root)
        if current_sig != self._loaded_stat_sig:
            self.reload(force=True)

    @property
    def metadata(self) -> Any:
        self._ensure_fresh()
        if self._delegate is not None and not self._is_delegate:
            return self._delegate.metadata
        return super().metadata

    def _load_runtime_module(self, name: str) -> Any:
        with self._reload_lock:
            cached = self._runtime_modules.get(name)
            if cached is not None:
                return cached
            plugin_dir = self._plugin_dir()
            mod_path = plugin_dir / "runtime" / f"{name}.py"
            if mod_path.is_file():
                pkg_key = "runtime"
                mod_key = f"runtime.{name}"
                # Ensure `runtime` package points to the current plugin_dir
                existing_pkg = sys.modules.get(pkg_key)
                expected_pkg_dir = str((plugin_dir / "runtime").resolve())
                if existing_pkg is not None:
                    pkg_paths = [str(Path(p).resolve()) for p in (getattr(existing_pkg, "__path__", []) or [])]
                    if expected_pkg_dir not in pkg_paths:
                        for k in list(sys.modules):
                            if k == "runtime" or k.startswith("runtime."):
                                sys.modules.pop(k, None)
                plugin_dir_str = str(plugin_dir)
                if plugin_dir_str in sys.path:
                    sys.path.remove(plugin_dir_str)
                sys.path.insert(0, plugin_dir_str)
                mod = importlib.import_module(mod_key)
                self._runtime_modules[name] = mod
                return mod
            plugin_dir_str = str(plugin_dir)
            if plugin_dir_str not in sys.path:
                sys.path.insert(0, plugin_dir_str)
            mod = importlib.import_module(f"runtime.{name}")
            self._runtime_modules[name] = mod
            return mod

    def _default_data_root(self) -> Path:
        env_root = os.environ.get("JIUWENSWARM_DATA_DIR", "").strip()
        if env_root:
            return Path(env_root).expanduser() / PLUGIN_ID
        try:
            from agent_gateway.common.paths import get_root_dir

            return Path(get_root_dir()) / PLUGIN_ID
        except Exception:
            pass
        try:
            from jiuwenswarm.common.utils import get_data_dir

            return Path(get_data_dir()) / PLUGIN_ID
        except Exception:
            return Path.home() / ".jiuwenswarm" / PLUGIN_ID

    async def initialize(self, config: Any) -> None:
        self._logger = getattr(config, "logger", None)
        settings = dict(self._load_config_from_yaml() or {})
        raw_cfg = config if isinstance(config, dict) else getattr(config, "config", None)
        if isinstance(raw_cfg, dict):
            self._host_config_override = dict(raw_cfg)
            settings.update(raw_cfg)
        self._plugin_config = settings
        self._enabled = settings.get("enabled", True) is not False
        configured_root = str(settings.get("lab_data_root") or settings.get("data_root") or "").strip()
        resolved_root = Path(configured_root).expanduser() if configured_root else self._default_data_root()
        resolved_root.mkdir(parents=True, exist_ok=True)
        self._lab_data_root = str(resolved_root)
        self._runtime_manifest = str(settings.get("runtime_manifest") or "").strip()
        root = self._plugin_dir()
        self._loaded_stat_sig = self._disk_stat_signature(root)
        self._initial_ext_py_sha = self._file_sha256_short(root / "extension.py")
        self._active_ext_py_sha = self._initial_ext_py_sha
        ver = str(getattr(super().metadata, "version", "0.2.0") or "0.2.0")
        self._loaded_asset_rev = self._compute_asset_revision(root, ver)

    async def shutdown(self) -> None:
        self._channel = None
        self._services = None
        self._agent_client = None
        self._event_loop = None
        self._api = None
        self._delegate = None
        self._runtime_modules.clear()

    def is_enabled(self) -> bool:
        self._ensure_fresh()
        if self._delegate is not None and not self._is_delegate:
            return self._delegate.is_enabled()
        return self._enabled

    def frontend_asset_root(self) -> Path | None:
        self._ensure_fresh()
        if self._delegate is not None and not self._is_delegate:
            return self._delegate.frontend_asset_root()
        root = self._plugin_dir()
        dist_dir = root / "frontend" / "dist"
        if (dist_dir / "index.html").is_file():
            return dist_dir
        direct_dir = root / "frontend"
        return direct_dir if direct_dir.is_dir() else None

    @staticmethod
    def _with_cache_bust_entrypoint(entrypoint: str, version: str, asset_rev: str) -> str:
        raw = str(entrypoint or "index.html").strip()
        if not raw:
            return raw
        parts = urlsplit(raw)
        params = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "v"]
        tag = f"{version}-{asset_rev}" if asset_rev else version
        params.append(("v", tag))
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment))

    def frontend_contributions(self) -> tuple[FrontendContribution, ...]:
        self._ensure_fresh()
        if self._delegate is not None and not self._is_delegate:
            return self._delegate.frontend_contributions()
        meta = super().metadata
        version = str(getattr(meta, "version", "0.2.0") or "0.2.0")
        asset_rev = self._asset_revision()
        contributions: list[FrontendContribution] = []
        raw_items = getattr(meta, "frontend", None) or [
            {
                "id": "flash-rsi-lab-workbench",
                "nav_key": f"app:{PLUGIN_ID}",
                "title": DISPLAY_NAME,
                "render_mode": "iframe",
                "entrypoint": "index.html",
                "position": 120,
            }
        ]
        for index, raw in enumerate(raw_items):
            payload = dict(raw)
            render_mode = str(payload.get("render_mode") or "iframe")
            raw_entry = str(payload.get("entrypoint") or "index.html")
            entrypoint = (
                self._with_cache_bust_entrypoint(raw_entry, version, asset_rev)
                if render_mode == "iframe" and raw_entry
                else raw_entry
            )
            contributions.append(
                FrontendContribution(
                    id=str(payload.get("id") or f"{PLUGIN_ID}-page"),
                    nav_key=str(payload.get("nav_key") or f"app:{PLUGIN_ID}"),
                    title=str(payload.get("title") or getattr(meta, "name", None) or DISPLAY_NAME),
                    title_i18n_key=str(payload.get("title_i18n_key") or ""),
                    render_mode=render_mode,
                    component=str(payload.get("component") or ""),
                    entrypoint=entrypoint,
                    position=int(payload.get("position", 120 + index)),
                )
            )
        return tuple(contributions)

    def bind_web_channel(self, channel: Any, services: Any) -> None:
        self._services = services
        self._channel = channel
        req_client = getattr(services, "require_agent_client", None)
        if callable(req_client):
            try:
                self._agent_client = req_client()
            except Exception:
                self._agent_client = None
        else:
            self._agent_client = getattr(services, "agent_client", None)
        self._sync_delegate_bindings()
        channel.register_method(RPC_PREFIX + "meta", self.handle_meta, local_only=True)
        channel.register_method(RPC_PREFIX + "http", self.handle_http, local_only=True)
        channel.register_method(RPC_PREFIX + "reload", self.handle_reload, local_only=True)

    async def _async_local_plugin_replace(self, params: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        client = self._agent_client
        if client is None:
            return False, {"code": "UPGRADE_UNAVAILABLE", "error": "宿主插件升级链路尚未接通"}
        from e2a.message import ReqMethod
        from e2a.models import E2AEnvelope

        envelope = E2AEnvelope(
            request_id=f"flash-rsi-upgrade-{secrets.token_hex(8)}",
            channel="web",
            method=ReqMethod.PLUGIN_PACKAGES_INSTALL.value,
            params=dict(params),
        )
        timeout = 10.0 if params.get("local_replace_action") == "probe" else 120.0
        response = await client.send_request(envelope, timeout=timeout)
        payload = response.payload if isinstance(getattr(response, "payload", None), dict) else {}
        return bool(getattr(response, "ok", False)), payload

    def local_plugin_replace(self, params: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        if self._agent_client is None or self._event_loop is None:
            return False, {"code": "UPGRADE_UNAVAILABLE", "error": "宿主插件升级链路尚未接通"}
        future = asyncio.run_coroutine_threadsafe(
            self._async_local_plugin_replace(params), self._event_loop
        )
        timeout = 12.0 if params.get("local_replace_action") == "probe" else 125.0
        return future.result(timeout=timeout)

    @property
    def data_root(self) -> Path | None:
        if not self._lab_data_root:
            resolved = self._default_data_root()
            resolved.mkdir(parents=True, exist_ok=True)
            self._lab_data_root = str(resolved)
        return Path(self._lab_data_root).expanduser()

    @property
    def runner_python(self) -> Path | None:
        manifest = self._runtime_manifest_data()
        python = manifest.get("python")
        return Path(python) if isinstance(python, str) and python else None

    def runner_subcommand(self, *args: str) -> list[str]:
        python = self.runner_python
        if python is None:
            raise LookupError("runtime manifest 缺少解释器")
        pproc = self._load_runtime_module("platform_proc")
        bootstrap = self._plugin_dir() / "runtime" / "bootstrap_entry.py"
        if pproc.is_frozen_executable(python):
            if bootstrap.is_file():
                return [str(python), str(bootstrap), "--mode", "runner", "--", *(str(a) for a in args)]
            return [str(python), "--_flashrsi-runner", *(str(a) for a in args)]
        return [str(python), "-X", "utf8", "-m", "workswarm_rsi_flash", *(str(a) for a in args)]

    def runner_command(self, plan_path: Path) -> list[str]:
        return self.runner_subcommand("run", "--plan", str(plan_path))

    def runner_env(self, roles: dict[str, Any] | None = None) -> dict[str, str]:
        pproc = self._load_runtime_module("platform_proc")
        plugin_dir = self._plugin_dir()
        env = pproc.utf8_env(os.environ)
        extra = [
            str(plugin_dir / "runner"),
            str(plugin_dir / "flashrsi_vendor"),
            str(plugin_dir / "vendor_host_helpers"),
        ]
        existing = [item for item in env.get("PYTHONPATH", "").split(os.pathsep) if item]
        merged: list[str] = []
        for entry in [*extra, *existing]:
            if entry and entry not in merged:
                merged.append(entry)
        env["PYTHONPATH"] = os.pathsep.join(merged)
        if isinstance(roles, dict):
            urls = [
                str(cfg["base_url"])
                for cfg in roles.values()
                if isinstance(cfg, dict) and isinstance(cfg.get("base_url"), str) and cfg["base_url"].strip()
            ]
            if urls:
                pproc.ensure_direct_no_proxy(env, urls)
        return env

    def _extract_auth_session_id(self, ws: Any = None, params: Any = None) -> str | None:
        if isinstance(params, dict):
            raw = params.get("auth_session_id")
            if isinstance(raw, str) and raw.strip():
                return raw.strip()
        if ws is not None:
            ws_sid = getattr(ws, "_jiuwen_auth_session", None)
            if isinstance(ws_sid, str) and ws_sid.strip():
                return ws_sid.strip()
            headers = getattr(ws, "request_headers", None)
            if headers is None and getattr(ws, "request", None) is not None:
                headers = getattr(ws.request, "headers", None)
            if headers is not None:
                for key in ("x-auth-session", "X-Auth-Session", "x-jiuwen-session"):
                    val = headers.get(key) if hasattr(headers, "get") else None
                    if isinstance(val, str) and val.strip():
                        return val.strip()
                cookie_header = headers.get("cookie") or headers.get("Cookie") if hasattr(headers, "get") else None
                if isinstance(cookie_header, str):
                    for part in cookie_header.split(";"):
                        name, _, val = part.strip().partition("=")
                        if name in ("jiuwen_auth_session", "jiuwen_session", "auth_session", "session_id") and val.strip():
                            return val.strip()
        try:
            from jiuwenswarm.common.auth.session_store import get_session_store

            store = get_session_store()
            any_fn = getattr(store, "any_session", None)
            if callable(any_fn):
                sess = any_fn()
                sid = getattr(sess, "session_id", None)
                if isinstance(sid, str) and sid.strip():
                    return sid.strip()
            list_fn = getattr(store, "list_sessions", None)
            if callable(list_fn):
                sessions = list_fn()
                for item in sessions or ():
                    if isinstance(item, str) and item.strip():
                        return item.strip()
                    if isinstance(item, dict):
                        sid = item.get("session_id") or item.get("id")
                        if isinstance(sid, str) and sid.strip():
                            return sid.strip()
                    sid = getattr(item, "session_id", None)
                    if isinstance(sid, str) and sid.strip():
                        return sid.strip()
        except Exception:
            pass
        return None

    def _current_auth_session_id(self) -> str | None:
        sid = _AUTH_SESSION_VAR.get()
        if sid:
            return sid
        return self._extract_auth_session_id()

    @staticmethod
    def _is_login_model_entry(entry: dict[str, Any]) -> bool:
        if entry.get("_is_login_model") is True:
            return True
        try:
            from jiuwenswarm.common.auth.model_catalog import is_login_model

            return bool(is_login_model(entry))
        except Exception:
            return entry.get("source") == "huawei-maas-login"

    def _resolve_login_token(self, auth_session_id: str | None, *, allow_refresh: bool) -> str | None:
        try:
            from jiuwenswarm.common.auth.service import resolve_id_token

            token = resolve_id_token(auth_session_id, allow_refresh=allow_refresh)
            return token.strip() if isinstance(token, str) and token.strip() else None
        except Exception:
            return None

    def _host_model_entries(self, auth_session_id: str | None = None) -> list[dict[str, Any]]:
        """Read configured host models + Linggan SSO login models."""
        from jiuwenswarm.common.config import get_config, get_default_models

        cfg = get_config()
        sid = auth_session_id if auth_session_id is not None else self._current_auth_session_id()
        try:
            from jiuwenswarm.common.config import get_available_models

            raw_entries = list(get_available_models(cfg, session_id=sid))
        except Exception:
            raw_entries = list(get_default_models(cfg))

        normalized: list[dict[str, Any]] = []
        for entry in raw_entries:
            if not isinstance(entry, dict):
                continue
            if self._is_login_model_entry(entry):
                client = entry.get("model_client_config") or {}
                model_name = str(client.get("model_name") or "").strip() if isinstance(client, dict) else ""
                if not model_name:
                    continue
                cloned = dict(entry)
                cloned["model_id"] = f"login:{model_name}"
                cloned["_is_login_model"] = True
                normalized.append(cloned)
            else:
                normalized.append(entry)
        return normalized

    @staticmethod
    def _host_model_supported(entry: dict[str, Any]) -> bool:
        client = entry.get("model_client_config") or {}
        return (
            isinstance(client, dict)
            and str(client.get("client_provider") or "").lower() == "openai"
            and not client.get("custom_headers")
            and str(client.get("endpoint_profile") or "") in ("", "openai_compatible")
        )

    def catalog(self) -> dict[str, Any]:
        settings = dict(self._load_config_from_yaml() or {})
        raw_models = settings.get("models") or {}
        models = {
            reference: {
                key: entry[key]
                for key in ("configured", "endpoint_profile", "display_name")
                if key in entry and isinstance(entry[key], (str, bool, int, float))
            }
            for reference, entry in raw_models.items()
            if isinstance(reference, str) and isinstance(entry, dict)
        } if isinstance(raw_models, dict) else {}

        sid = self._current_auth_session_id()
        host_entries = self._host_model_entries(auth_session_id=sid)
        ids = [entry.get("model_id") for entry in host_entries if isinstance(entry, dict)]
        login_token_checked = False
        login_token_ok = False
        for entry in host_entries:
            if not isinstance(entry, dict):
                continue
            identifier = entry.get("model_id")
            client = entry.get("model_client_config") or {}
            if (
                not isinstance(identifier, str)
                or not identifier
                or ids.count(identifier) != 1
                or not isinstance(client, dict)
                or not str(client.get("model_name") or "").strip()
            ):
                continue
            supported = self._host_model_supported(entry)
            is_login = self._is_login_model_entry(entry)
            if is_login:
                if not login_token_checked:
                    login_token_ok = bool(self._resolve_login_token(sid, allow_refresh=False))
                    login_token_checked = True
                base_ok = all(
                    isinstance(client.get(key), str) and client[key].strip()
                    for key in ("model_name", "api_base")
                )
                configured = supported and base_ok and login_token_ok
            else:
                configured = supported and all(
                    isinstance(client.get(key), str) and client[key].strip()
                    for key in ("model_name", "api_base", "api_key")
                )
            item: dict[str, Any] = {
                "display_name": str(entry.get("alias") or client["model_name"]),
                "model_name": client["model_name"],
                "configured": bool(configured),
                "available": bool(configured),
                "endpoint_profile": "openai_compatible" if supported else "unsupported",
            }
            if is_login:
                item["source"] = "huawei-maas-login"
            models[f"workswarm:{identifier}"] = item

        return {
            "models": models,
            "sources": self._source_options(),
            "plugins": self._installed_plugins(),
            "execution_profiles": [
                {
                    key: entry[key]
                    for key in ("id", "reference", "display_name", "configured")
                    if key in entry and isinstance(entry[key], (str, bool))
                }
                for entry in (settings.get("execution_profiles") or [])
                if isinstance(entry, dict)
            ],
            "algorithms": {
                "flashrsi_shared_beam_v1": {
                    "available": True,
                    "parameters": {
                        "max_rounds": {"type": "int", "min": 1, "max": 3, "default": 2},
                        "candidates_per_round": {"const": 3},
                        "beam_width": {"type": "int", "min": 1, "max": 3, "default": 1},
                        "elitism": {"const": True},
                        "operators": {
                            "subset_of": ["gepa", "opro", "ace", "evoprompt", "skilladam", "skillopt"],
                            "min_items": 1,
                            "max_items": 3,
                            "default": ["gepa", "opro", "ace"],
                        },
                        "edit_budget": {"type": "int", "min": 1, "max": 5, "default": 3},
                        "max_parallel_arms": {"type": "int", "min": 1, "max": 3, "default": 3},
                    },
                    "verification": {
                        "executions_per_version": {"const": 1},
                        "judgments_per_version": {"const": 1},
                    },
                },
                "flashrsi_task_patch_v1": {
                    "available": True,
                    "parameters": {
                        "max_attempts": {"const": 1},
                        "candidate_limit": {"const": 1},
                        "edit_budget": {"const": 1},
                    },
                    "verification": {
                        "executions_per_version": {"const": 1},
                        "judgments_per_version": {"const": 1},
                    },
                },
            },
            "checks": [
                "executions_complete",
                "conditions_comparable",
                "scope_valid",
                "source_unchanged",
                "output_valid",
                "evidence_complete",
            ],
        }

    def _installed_plugins(self) -> list[dict[str, Any]]:
        try:
            from jiuwenswarm.server.runtime.extension_package_manager import get_local_root

            root = get_local_root("plugin_packages")
            if not root.is_dir():
                return []
            items: list[dict[str, Any]] = []
            for entry in sorted(root.iterdir()):
                if not entry.is_dir() or entry.is_symlink():
                    continue
                manifest_path = entry / "manifest.json"
                if not manifest_path.is_file() or manifest_path.is_symlink():
                    continue
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
                except (OSError, json.JSONDecodeError):
                    continue
                if not isinstance(manifest, dict) or not isinstance(manifest.get("id"), str):
                    continue
                skills = [
                    Path(s["dir"]).name
                    for s in (manifest.get("skills") or [])
                    if isinstance(s, dict) and isinstance(s.get("dir"), str)
                ]
                items.append({
                    "id": manifest["id"],
                    "name": str(manifest.get("name") or manifest["id"]),
                    "version": str(manifest.get("version") or ""),
                    "skills": skills,
                    "has_prompt_sections": bool(manifest.get("prompt_sections")),
                    "has_mcps": bool(manifest.get("mcps")),
                })
            return items
        except Exception:
            return []

    def _source_options(self) -> list[dict[str, str]]:
        root = self.data_root
        base = root / "sources" if root else None
        if base is None or not base.is_dir() or base.is_symlink():
            return []
        return [
            {"id": item.name, "label": item.name}
            for item in sorted(base.iterdir())
            if item.is_dir() and not item.is_symlink() and item.resolve().parent == base.resolve()
        ]

    def resolve_role_configs(self, model_refs: dict[str, Any]) -> dict[str, Any]:
        """Resolve private credentials in memory only immediately before process startup."""
        LabError = self._load_api().LabError
        models = (self._load_config_from_yaml() or {}).get("models") or {}
        resolved: dict[str, Any] = {}
        sid = self._current_auth_session_id()
        host_entries = self._host_model_entries(auth_session_id=sid)
        for role in ("target", "optimizer", "judge"):
            reference = model_refs.get(role)
            if isinstance(reference, str) and reference.startswith("workswarm:"):
                identifier = reference.removeprefix("workswarm:")
                matches = [
                    item for item in host_entries
                    if isinstance(item, dict) and item.get("model_id") == identifier
                ]
                if not identifier or len(matches) != 1:
                    raise LabError("MODEL_REQUIRED", f"宿主模型已删除或引用不唯一：{role}")
                host_entry = matches[0]
                if not self._host_model_supported(host_entry):
                    raise LabError("MODEL_BACKEND_UNSUPPORTED", f"角色模型后端不受支持：{role}")
                client = host_entry.get("model_client_config") or {}
                private = {"endpoint_profile": "openai_compatible", "provider": "OpenAI"}
                if self._is_login_model_entry(host_entry):
                    for key, host_key in (("model_name", "model_name"), ("base_url", "api_base")):
                        value = client.get(host_key)
                        if not isinstance(value, str) or not value.strip():
                            raise LabError("MODEL_REQUIRED", f"角色模型缺少必要配置：{role}.{key}")
                        private[key] = value
                    token = self._resolve_login_token(sid, allow_refresh=True)
                    if not token:
                        raise LabError("MODEL_REQUIRED", "灵感账号登录已失效，请重新登录")
                    private["api_key"] = token
                else:
                    for key, host_key in (
                        ("model_name", "model_name"),
                        ("base_url", "api_base"),
                        ("api_key", "api_key"),
                    ):
                        value = client.get(host_key)
                        if not isinstance(value, str) or not value.strip():
                            raise LabError("MODEL_REQUIRED", f"角色模型缺少必要配置：{role}.{key}")
                        private[key] = value
                resolved[role] = private
                continue

            entry = models.get(reference) if isinstance(models, dict) and isinstance(reference, str) else None
            if not isinstance(entry, dict) or entry.get("configured") is not True:
                raise LabError("MODEL_REQUIRED", f"缺少已配置的角色模型：{role}")
            if entry.get("endpoint_profile") != "openai_compatible":
                raise LabError("MODEL_BACKEND_UNSUPPORTED", f"角色模型后端不受支持：{role}")
            private = {"endpoint_profile": "openai_compatible", "provider": "OpenAI"}
            for key in ("model_name", "base_url", "api_key"):
                environment = entry.get(key + "_env")
                value = (
                    os.environ.get(environment)
                    if isinstance(environment, str) and environment
                    else entry.get(key)
                )
                if not isinstance(value, str) or not value.strip():
                    raise LabError("MODEL_REQUIRED", f"角色模型缺少必要配置：{role}.{key}")
                private[key] = value
            resolved[role] = private
        return resolved

    def rubric_llm_parser(
        self,
        *,
        raw_text: str,
        model_ref: str,
        plugin_skills: list[str] | None = None,
        revision_prompt: str | None = None,
        current_rubric_ir: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Controlled read-only L2 LLM normalizer and second-pass reviser for rubric documents."""
        import urllib.error
        import urllib.request

        LabError = self._load_api().LabError
        cfg = self.resolve_role_configs(
            {"target": model_ref, "optimizer": model_ref, "judge": model_ref}
        )["judge"]
        base_url = cfg["base_url"].rstrip("/")
        url = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
        system_prompt = (
            "You convert or revise an evaluation rubric document into a single strict JSON object matching "
            "schema_version='workswarm.task-rubric.v2'. Output JSON ONLY (no prose, no markdown). "
            "All rubrics MUST use a unified 100-point category-split scale: "
            "aggregation={'kind':'sum','max_total':100,'scale_min':0,'scale_max':100}, where the sum of "
            "dimensions[].max_score across all active dimensions equals EXACTLY 100, and each dimension has "
            "min_score=0, max_score>0, weight=round(max_score/100, 4). Never give every category max_score=100 "
            "when there are multiple categories; split the 100 total points across categories cleanly. "
            "Required keys: schema_version, rubric_id, revision, aggregation({kind:'sum',max_total:100,scale_min:0,scale_max:100}), "
            "dimensions([{id,name,definition,min_score,max_score,weight,applicability:'always'|'report_only'|'optional',requires_trace:bool,applicable_skills:[],scoring_rules:[]}]), "
            "excluded_dimensions([]), gates([]), forbidden_terms([]), programmatic_checks([]), skill_mappings({}), major_error_rules([])."
        )
        skills_note = f"Installed plugin skills: {json.dumps(list(plugin_skills or []), ensure_ascii=False)}\n\n"
        rev_text = str(revision_prompt or "").strip()
        if rev_text:
            cur_json = json.dumps(current_rubric_ir or {}, ensure_ascii=False, indent=2)
            user_content = (
                f"{skills_note}"
                f"=== Current 100-Point Category-Split Rubric IR ===\n{cur_json[:32768]}\n\n"
                f"=== Original Rubric Text ===\n{str(raw_text or '')[:32768]}\n\n"
                f"=== Business User Revision Instruction ===\n{rev_text}\n\n"
                "Apply the user's requested changes to categories, scores, definitions, scoring_rules, gates, "
                "or major_error_rules while keeping total max_score across all categories strictly equal to 100."
            )
        else:
            user_content = skills_note + str(raw_text or "")[:65536]
        body_bytes = json.dumps(
            {
                "model": cfg["model_name"],
                "temperature": 0,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content},
                ],
            },
            ensure_ascii=False,
        ).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body_bytes,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {cfg['api_key']}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                raw_resp = response.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LabError("RUBRIC_PARSE_FAILED", f"评价标准 LLM 归一化请求失败: {type(exc).__name__}") from None
        try:
            envelope = json.loads(raw_resp)
            content = envelope["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("empty content")
            text = content.strip()
            if text.startswith("```"):
                lines = text.splitlines()
                if len(lines) >= 3 and lines[-1].strip().startswith("```"):
                    text = "\n".join(lines[1:-1]).strip()
            start = text.find("{")
            end = text.rfind("}")
            if start < 0 or end <= start:
                raise ValueError("missing json object")
            parsed = json.loads(text[start : end + 1])
            if not isinstance(parsed, dict):
                raise ValueError("not a json object")
            return parsed
        except (ValueError, KeyError, IndexError, TypeError):
            raise LabError("RUBRIC_PARSE_FAILED", "模型返回内容无法解析为合法 Rubric IR v2 JSON") from None

    def _ensure_native_source_template(self) -> Path | None:
        """Lazily materialize a clean native-template under writable data_root (never plugin dir)."""
        root = self.data_root
        if root is None:
            return None
        template = root / "native-template"
        stamp_path = template / ".template-meta.json"
        spec_js = importlib.util.find_spec("jiuwenswarm")
        spec_oj = importlib.util.find_spec("openjiuwen")
        if not (spec_js and spec_js.origin and spec_oj and spec_oj.origin):
            return template if (template / "config.yaml").is_file() else None
        js_pkg = Path(spec_js.origin).resolve().parent
        oj_pkg = Path(spec_oj.origin).resolve().parent
        if not (js_pkg / "__init__.py").is_file() or not (oj_pkg / "__init__.py").is_file():
            return template if (template / "config.yaml").is_file() else None

        bundled_components = (
            self._plugin_dir()
            / "flashrsi_vendor"
            / "flashrsi"
            / "agents"
            / "jiuwenswarm"
            / "components.yaml"
        )
        expected_stamp = {
            "jiuwenswarm": str(js_pkg),
            "openjiuwen": str(oj_pkg),
            "components_sha256": self._file_sha256_short(bundled_components, length=16)
            if bundled_components.is_file() and not bundled_components.is_symlink()
            else "",
        }
        if (
            stamp_path.is_file()
            and (template / "config.yaml").is_file()
            and (template / "runtime" / "jiuwenswarm" / "__init__.py").is_file()
            and (template / "runtime" / "openjiuwen" / "__init__.py").is_file()
        ):
            try:
                if json.loads(stamp_path.read_text(encoding="utf-8")) == expected_stamp:
                    return template
            except (OSError, ValueError):
                pass

        pfs = self._load_runtime_module("platform_fs")
        staging = root / f".native-template-staging-{secrets.token_hex(6)}"
        try:
            staging.mkdir(parents=True, exist_ok=True)
            runtime_dst = staging / "runtime"
            runtime_dst.mkdir(parents=True, exist_ok=True)

            def _ignore(_src: str, names: list[str]) -> set[str]:
                ignored: set[str] = set()
                src_p = Path(_src)
                for name in names:
                    if name in _TEMPLATE_IGNORE_DIRS or name == ".env" or name.startswith(".env."):
                        ignored.add(name)
                        continue
                    candidate = src_p / name
                    if candidate.is_symlink():
                        ignored.add(name)
                        continue
                    if candidate.suffix.lower() in _TEMPLATE_IGNORE_EXTS:
                        ignored.add(name)
                return ignored

            shutil.copytree(js_pkg, runtime_dst / "jiuwenswarm", ignore=_ignore, symlinks=False)
            shutil.copytree(oj_pkg, runtime_dst / "openjiuwen", ignore=_ignore, symlinks=False)

            import yaml

            base_cfg: dict[str, Any] = {
                "permissions": {
                    "enabled": True,
                    "schema": "tiered_policy",
                    "mode": "manual",
                },
                "models": {"defaults": [], "groups": [], "agentos": []},
            }
            try:
                from jiuwenswarm.common.utils import get_config_file

                host_cfg_path = Path(get_config_file())
                if host_cfg_path.is_file():
                    loaded = yaml.safe_load(host_cfg_path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        loaded = dict(loaded)
                        if not isinstance(loaded.get("permissions"), dict) or not isinstance(
                            loaded["permissions"].get("enabled"), bool
                        ):
                            loaded["permissions"] = base_cfg["permissions"]
                        loaded["models"] = {"defaults": [], "groups": [], "agentos": []}
                        base_cfg = loaded
            except Exception:
                pass
            pfs.write_utf8_lf(
                staging / "config.yaml",
                yaml.safe_dump(base_cfg, allow_unicode=True, sort_keys=False),
            )
            bundled_components = (
                self._plugin_dir()
                / "flashrsi_vendor"
                / "flashrsi"
                / "agents"
                / "jiuwenswarm"
                / "components.yaml"
            )
            if bundled_components.is_file() and not bundled_components.is_symlink():
                pfs.write_utf8_lf(
                    staging / "components.yaml",
                    bundled_components.read_text(encoding="utf-8"),
                )
            pfs.write_utf8_lf(
                staging / ".template-meta.json",
                json.dumps(expected_stamp, ensure_ascii=False, sort_keys=True),
            )
            pfs.atomic_replace_dir_retry(staging, template)
            return template
        except Exception:
            pfs.rmtree_robust(staging, ignore_errors=True)
            return template if (template / "config.yaml").is_file() else None

    def _auto_runtime_manifest(self) -> dict[str, Any]:
        pproc = self._load_runtime_module("platform_proc")
        plugin_dir = self._plugin_dir()
        python = str(sys.executable)
        bootstrap = plugin_dir / "runtime" / "bootstrap_entry.py"
        if pproc.is_frozen_executable(python):
            if bootstrap.is_file():
                native_cmd = [python, str(bootstrap), "--mode", "native_adapter"]
            else:
                native_cmd = [python, "--_flashrsi-native"]
        else:
            native_cmd = [python, "-X", "utf8", "-m", "flashrsi.agents.jiuwenswarm.native_adapter"]
        manifest: dict[str, Any] = {
            "schema_version": 1,
            "auto_derived": True,
            "python": python,
            "native_command": native_cmd,
            "native_runtime": {"runtime_python": python},
        }
        return manifest

    def _runtime_manifest_data(self) -> dict[str, Any]:
        candidates: list[Path] = []
        if self._runtime_manifest:
            candidates.append(Path(self._runtime_manifest).expanduser())
        bundled_manifest = self._plugin_dir() / "runtime" / "runtime-manifest.json"
        candidates.append(bundled_manifest)
        for path in candidates:
            if path.is_file():
                try:
                    value = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(value, dict) and value.get("python"):
                        return value
                except (OSError, json.JSONDecodeError):
                    if self._runtime_manifest and path == candidates[0]:
                        return {}
        return self._auto_runtime_manifest()

    def runtime_configuration(self) -> dict[str, Any]:
        """Return only the host-owned native command and public runtime settings."""
        LabError = self._load_api().LabError
        manifest = self._runtime_manifest_data()
        command = manifest.get("native_command")
        if (
            not isinstance(command, list)
            or not command
            or any(not isinstance(item, str) or not item for item in command)
            or not Path(command[0]).is_absolute()
            or not Path(command[0]).is_file()
        ):
            raise LabError("RUNTIME_NOT_READY", "runtime manifest 缺少有效 native_command")
        runtime = manifest.get("native_runtime") or {}
        if not isinstance(runtime, dict) or set(runtime) - {"runtime_python"}:
            raise LabError("RUNTIME_NOT_READY", "native_runtime 包含不受支持的字段")
        python = runtime.get("runtime_python")
        if not isinstance(python, str) or not Path(python).is_absolute() or not Path(python).is_file():
            raise LabError("RUNTIME_NOT_READY", "native_runtime 缺少有效 runtime_python")
        result: dict[str, Any] = {"native_command": list(command), "native_runtime": dict(runtime)}
        template = manifest.get("native_source_template")
        if template is None and manifest.get("auto_derived"):
            mat = self._ensure_native_source_template()
            if mat is not None:
                template = str(mat)
        if template is not None:
            if not isinstance(template, str) or not Path(template).is_absolute() or not Path(template).is_dir():
                raise LabError("RUNTIME_NOT_READY", "native_source_template 必须是宿主配置的绝对目录")
            result["native_source_template"] = template
        return result

    def resolve_source(self, ref: Any) -> Path:
        data_root = self.data_root
        if data_root is None:
            raise LookupError("未配置 lab_data_root")
        base = data_root / "sources"
        if not isinstance(ref, str) or not ref.strip():
            raise LookupError("缺少 source_ref")
        candidate = Path(ref).expanduser()
        root = candidate if candidate.is_absolute() else base / candidate
        resolved = root.resolve()
        if not resolved.is_relative_to(base.resolve()) or not resolved.is_dir():
            raise LookupError(f"source_ref 未登记或不存在: {ref}")
        return resolved

    def readiness(self) -> dict[str, Any]:
        missing: list[str] = []
        data_root = self.data_root
        if data_root is None or not data_root.is_dir():
            missing.append("lab_data_root")
        manifest = self._runtime_manifest_data()
        if not manifest:
            missing.append("runtime_manifest")
        else:
            python = manifest.get("python")
            if not isinstance(python, str) or not Path(python).is_file():
                missing.append("runtime.python")
        plugin_dir = self._plugin_dir()
        if not (plugin_dir / "runner" / "workswarm_rsi_flash" / "__init__.py").is_file():
            missing.append("runner")
        if not (plugin_dir / "flashrsi_vendor" / "flashrsi" / "__init__.py").is_file():
            missing.append("flashrsi_vendor")
        return {
            "ready": not missing,
            "missing": missing,
            "auto_derived": bool(manifest.get("auto_derived")),
        }

    async def handle_reload(self, ws: Any, req_id: Any, params: Any, session_id: Any) -> None:
        del session_id
        try:
            force = True if not isinstance(params, dict) else bool(params.get("force", True))
            result = await asyncio.to_thread(self.reload, force=force)
            payload = {"success": True, **result}
        except Exception as error:  # noqa: BLE001 - host RPC must never raise
            payload = self._failure(error)
        await self._respond(ws, req_id, payload)

    async def handle_meta(self, ws: Any, req_id: Any, params: Any, session_id: Any) -> None:
        self._ensure_fresh()
        if self._delegate is not None and not self._is_delegate:
            self._sync_delegate_bindings()
            await self._delegate.handle_meta(ws, req_id, params, session_id)
            return
        del params, session_id
        try:
            pproc = self._load_runtime_module("platform_proc")
            doctor = self._load_runtime_module("doctor")
            doc_res = await asyncio.to_thread(doctor.run_doctor)
            payload = {
                "success": True,
                "schema_version": CONTRACT_VERSION,
                "plugin": PLUGIN_ID,
                "display_name": DISPLAY_NAME,
                "version": getattr(self.metadata, "version", "0.2.0"),
                "asset_revision": self._asset_revision(),
                "reload_count": self._reload_count,
                "platform": pproc.platform_display_label(),
                "routes": [{"method": method, "path": path} for method, path in ROUTES],
                "readiness": self.readiness(),
                "doctor_status": doc_res.get("status", "UNKNOWN"),
                "host_capabilities": doc_res.get("host_capabilities", {}),
                "capabilities": {
                    "local_only": True,
                    "docker": False,
                    "page": "iframe",
                    "pause": False,
                    "resume": False,
                    "hot_reload": True,
                },
            }
        except Exception as error:  # noqa: BLE001 - host RPC must never raise
            payload = self._failure(error)
        await self._respond(ws, req_id, payload)

    async def handle_http(self, ws: Any, req_id: Any, params: Any, session_id: Any) -> None:
        self._ensure_fresh()
        request = params if isinstance(params, dict) else {}
        method = str(request.get("method") or "GET").upper()
        path = str(request.get("path") or "")
        if method == "POST" and path == "/api/plugin/reload":
            await self.handle_reload(ws, req_id, request.get("body"), session_id)
            return
        if self._delegate is not None and not self._is_delegate:
            self._sync_delegate_bindings()
            await self._delegate.handle_http(ws, req_id, params, session_id)
            return
        del session_id
        token = None
        try:
            if method not in ALLOWED_METHODS:
                payload: dict[str, Any] = {
                    "success": False,
                    "code": "METHOD_INVALID",
                    "error": f"不支持的请求方法：{method}",
                }
            else:
                self._event_loop = asyncio.get_running_loop()
                auth_sid = self._extract_auth_session_id(ws, request)
                token = _AUTH_SESSION_VAR.set(auth_sid)
                api = self._load_api()
                query = request.get("query") if isinstance(request.get("query"), dict) else {}
                body = request.get("body") if isinstance(request.get("body"), dict) else {}
                payload = await asyncio.to_thread(
                    api.dispatch, method, path, query, body, services=self
                )
        except Exception as error:  # noqa: BLE001 - host RPC must never raise
            payload = self._failure(error)
        finally:
            if token is not None:
                _AUTH_SESSION_VAR.reset(token)
        await self._respond(ws, req_id, payload)

    def _load_api(self) -> Any:
        with self._reload_lock:
            if self._api is not None:
                return self._api
            root = self._plugin_dir()
            path = root / "tools" / "flash_lab_api.py"
            if not path.is_file():
                raise LookupError("flash_lab_api 尚未实现")
            spec = importlib.util.spec_from_file_location("flash_lab_api", path)
            if spec is None or spec.loader is None:
                raise RuntimeError(f"无法加载 {path}")
            tools = str(root / "tools")
            prev_in_path = tools in sys.path
            if prev_in_path:
                sys.path.remove(tools)
            sys.path.insert(0, tools)
            try:
                module = importlib.util.module_from_spec(spec)
                sys.modules["flash_lab_api"] = module
                spec.loader.exec_module(module)
            finally:
                if not prev_in_path:
                    try:
                        sys.path.remove(tools)
                    except ValueError:
                        pass
            self._api = module
            return module

    def _failure(self, error: Exception) -> dict[str, Any]:
        if self._logger is not None:
            self._logger.warning("FlashRSI request failed: %s", type(error).__name__)
        return {
            "success": False,
            "code": getattr(error, "code", "PLUGIN_UNAVAILABLE"),
            "error": str(error) or error.__class__.__name__,
        }

    async def _respond(self, ws: Any, req_id: Any, payload: dict[str, Any]) -> None:
        if self._channel is None:
            return
        await self._channel.send_response(ws, req_id, ok=True, payload=payload)


async def register_extensions(registry: Any) -> list[FlashRsiLabPlugin]:
    plugin = FlashRsiLabPlugin()
    registry.register_application_plugin(plugin)
    return [plugin]
