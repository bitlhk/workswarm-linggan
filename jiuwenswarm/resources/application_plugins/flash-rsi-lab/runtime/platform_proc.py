"""Cross-platform subprocess isolation, UTF-8 stdio, psutil process trees, signals, and NO_PROXY probing."""

from __future__ import annotations

import asyncio
import contextlib
import os
import platform
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_DIRECT_REACHABILITY_CACHE: dict[tuple[str, int, bool], tuple[float, bool]] = {}
_DIRECT_CACHE_LOCK = threading.Lock()
_DIRECT_CACHE_TTL_S = 300.0


def is_windows() -> bool:
    return os.name == "nt"


def is_frozen_executable(python: str | Path | None = None) -> bool:
    """Detect whether *python* (or current interpreter) is a PyInstaller frozen executable."""
    if python is None:
        return bool(getattr(sys, "frozen", False))
    candidate = Path(python)
    if getattr(sys, "frozen", False):
        try:
            if candidate.resolve() == Path(sys.executable).resolve():
                return True
        except OSError:
            pass
    name = str(python).replace("\\", "/").rsplit("/", 1)[-1].lower()
    if name in ("workswarm", "workswarm.exe", "jiuwenswarm", "jiuwenswarm.exe"):
        return True
    return False


def popen_isolated_kwargs() -> dict[str, Any]:
    """Return cross-platform subprocess kwargs for an isolated, windowless process group."""
    if is_windows():
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200) | getattr(
            subprocess, "CREATE_NO_WINDOW", 0x08000000
        )
        return {"creationflags": flags}
    return {"start_new_session": True}


def utf8_env(base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return an environment dict with UTF-8 enforced for Python child pipes."""
    env = dict(os.environ if base_env is None else base_env)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def reconfigure_utf8_stdio() -> None:
    """Force stdin/stdout/stderr to UTF-8 (critical on Chinese Windows cp936/gbk)."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            with contextlib.suppress(Exception):
                reconf(encoding="utf-8", errors="replace")


def build_python_cmd(
    python: str | Path,
    script: str | Path,
    *args: str,
    frozen: bool | None = None,
    bootstrap_entry: str | Path | None = None,
    bootstrap_mode: str = "entry",
    cwd: str | Path | None = None,
) -> list[str]:
    """Build a cross-platform Python command that preserves UTF-8 under -I and works when frozen.

    Non-frozen: ``[python, '-I', '-B', '-X', 'utf8', script, *args]`` (CLI ``-X utf8``
    bypasses ``-I`` ignoring ``PYTHONUTF8``).
    Frozen: dispatches through ``bootstrap_entry.py`` (or ``--_flashrsi-*``) without ``-I -B``.
    """
    use_frozen = is_frozen_executable(python) if frozen is None else bool(frozen)
    if use_frozen:
        if bootstrap_entry is not None:
            cmd = [str(python), str(bootstrap_entry), "--mode", bootstrap_mode]
            if cwd is not None:
                cmd.extend(["--cwd", str(cwd)])
            cmd.append("--")
            cmd.extend(str(a) for a in args)
            return cmd
        cmd = [str(python), f"--_flashrsi-{bootstrap_mode}"]
        if cwd is not None:
            cmd.extend(["--cwd", str(cwd)])
        cmd.extend(str(a) for a in args)
        return cmd
    return [str(python), "-I", "-B", "-X", "utf8", str(script), *(str(a) for a in args)]


async def observe_process_table() -> dict[int, tuple[int, str, str]]:
    """Return ``{pid: (ppid, stat, birth_id)}`` using psutil on Windows and ps (or psutil) on POSIX."""
    if is_windows():
        return _observe_process_table_psutil()
    return await _observe_process_table_posix()


def _observe_process_table_psutil() -> dict[int, tuple[int, str, str]]:
    import psutil

    table: dict[int, tuple[int, str, str]] = {}
    for proc in psutil.process_iter(["pid", "ppid", "status", "create_time"]):
        try:
            info = proc.info
            pid = int(info["pid"])
            ppid = int(info["ppid"] or 0)
            status = str(info.get("status") or "")
            stat_flag = "Z" if status in (psutil.STATUS_ZOMBIE, psutil.STATUS_DEAD) else "R"
            ctime = info.get("create_time")
            birth = f"{float(ctime):.6f}" if ctime is not None else "unknown"
            table[pid] = (ppid, stat_flag, birth)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, ValueError, TypeError):
            continue
    if not table:
        raise RuntimeError("empty process table")
    return table


async def _observe_process_table_posix() -> dict[int, tuple[int, str, str]]:
    probe = await asyncio.create_subprocess_exec(
        "ps",
        "-axo",
        "pid=,ppid=,stat=,lstart=",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await probe.communicate()
    if probe.returncode:
        raise RuntimeError("ps failed")
    table: dict[int, tuple[int, str, str]] = {}
    for raw_line in stdout.decode("utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        fields = line.split(None, 3)
        if len(fields) == 3 and fields[2].startswith("Z"):
            table[int(fields[0])] = (int(fields[1]), fields[2], "")
            continue
        if len(fields) != 4:
            continue
        table[int(fields[0])] = (int(fields[1]), fields[2], fields[3])
    if not table:
        raise RuntimeError("empty process table")
    return table


def signal_owned_tree(
    owned: Mapping[int, tuple[int, str, str]],
    current: Mapping[int, tuple[int, str, str]],
    *,
    force: bool = False,
) -> None:
    """Terminate or kill owned processes whose birth identity still matches *current*."""
    if is_windows():
        try:
            import psutil
        except ImportError:
            psutil = None
        for pid, identity in reversed(tuple(owned.items())):
            if pid not in current or current[pid][2] != identity[2]:
                continue
            if psutil is not None:
                try:
                    proc = psutil.Process(pid)
                    if f"{proc.create_time():.6f}" == identity[2] or identity[2] == "unknown":
                        if force:
                            proc.kill()
                        else:
                            proc.terminate()
                        continue
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.Error):
                    continue
            if force:
                with contextlib.suppress(OSError):
                    subprocess.run(
                        ["taskkill.exe", "/F", "/T", "/PID", str(pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                        timeout=10,
                        check=False,
                    )
        return

    sig = signal.SIGKILL if force else signal.SIGTERM
    for pid, identity in reversed(tuple(owned.items())):
        if pid in current and current[pid][2] == identity[2]:
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.kill(pid, sig)


def stop_process_group(pid: int, *, force: bool = False, grace_seconds: float = 0.75) -> None:
    """Terminate or kill a process and its entire descendant tree on Windows and POSIX."""
    if is_windows():
        try:
            import psutil

            root = psutil.Process(pid)
            children = root.children(recursive=True)
            targets = [*reversed(children), root]
            for proc in targets:
                with contextlib.suppress(psutil.NoSuchProcess, psutil.AccessDenied, psutil.Error):
                    proc.kill() if force else proc.terminate()
            if not force and grace_seconds > 0:
                _, alive = psutil.wait_procs(targets, timeout=grace_seconds)
                for proc in alive:
                    with contextlib.suppress(psutil.NoSuchProcess, psutil.AccessDenied, psutil.Error):
                        proc.kill()
            return
        except Exception:
            pass
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                ["taskkill.exe", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                timeout=10,
                check=False,
            )
        return

    sig = signal.SIGKILL if force else signal.SIGTERM
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        if os.getpgid(pid) == pid:
            os.killpg(pid, sig)
        else:
            os.kill(pid, sig)


def install_cancel_handlers(loop: asyncio.AbstractEventLoop, cancel_event: asyncio.Event) -> None:
    """Install SIGINT/SIGTERM cancellation handlers safely on both POSIX and Windows ProactorEventLoop."""
    sigs: list[signal.Signals] = [signal.SIGINT]
    if hasattr(signal, "SIGTERM"):
        sigs.append(signal.SIGTERM)
    if is_windows() and hasattr(signal, "SIGBREAK"):
        sigs.append(signal.SIGBREAK)

    for sig in sigs:
        try:
            loop.add_signal_handler(sig, cancel_event.set)
        except (NotImplementedError, RuntimeError, ValueError, OSError):
            if threading.current_thread() is threading.main_thread():
                with contextlib.suppress(ValueError, OSError):
                    signal.signal(sig, lambda *_args: loop.call_soon_threadsafe(cancel_event.set))


def _probe_direct_reachable(host: str, port: int, use_tls: bool, timeout: float = 2.0) -> bool:
    key = (host.lower(), port, use_tls)
    now = time.monotonic()
    with _DIRECT_CACHE_LOCK:
        cached = _DIRECT_REACHABILITY_CACHE.get(key)
        if cached is not None and now - cached[0] < _DIRECT_CACHE_TTL_S:
            return cached[1]
    reachable = False
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            if use_tls:
                ctx = ssl.create_default_context()
                with ctx.wrap_socket(sock, server_hostname=host):
                    reachable = True
            else:
                reachable = True
    except OSError:
        reachable = False
    with _DIRECT_CACHE_LOCK:
        _DIRECT_REACHABILITY_CACHE[key] = (now, reachable)
    return reachable


def ensure_direct_no_proxy(
    env: Mapping[str, str],
    base_urls: Sequence[str],
    *,
    probe_timeout: float = 2.0,
) -> dict[str, str]:
    """If a local proxy is active and a model endpoint is directly reachable, add it to NO_PROXY."""
    out = dict(env)
    has_proxy = any(
        out.get(k) for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
    )
    if not has_proxy or not base_urls:
        return out

    existing = [
        item.strip()
        for item in (out.get("NO_PROXY") or out.get("no_proxy") or "").replace(";", ",").split(",")
        if item.strip()
    ]
    added = False
    for url in base_urls:
        if not isinstance(url, str) or not url.strip():
            continue
        parsed = urlsplit(url.strip())
        host = (parsed.hostname or "").strip()
        if not host or host in ("localhost", "127.0.0.1", "::1") or host in existing:
            continue
        use_tls = parsed.scheme.lower() == "https"
        port = parsed.port or (443 if use_tls else 80)
        if _probe_direct_reachable(host, port, use_tls, timeout=probe_timeout):
            existing.append(host)
            added = True
    if added:
        merged = ",".join(existing)
        out["NO_PROXY"] = merged
        out["no_proxy"] = merged
    return out


def platform_display_label() -> str:
    """Return a neutral, dynamic OS/architecture label (never hardcoding Apple Silicon)."""
    sys_name = platform.system()
    machine = platform.machine() or ""
    if sys_name == "Darwin":
        arch = "Apple Silicon" if machine.lower() in ("arm64", "aarch64") else (machine or "macOS")
        return f"本机进程 · macOS ({arch}) · 无需 Docker"
    if sys_name == "Windows":
        arch = machine or "x64"
        return f"本机进程 · Windows ({arch}) · 无需 Docker"
    return f"本机进程 · {sys_name or 'Linux'} ({machine}) · 无需 Docker"
