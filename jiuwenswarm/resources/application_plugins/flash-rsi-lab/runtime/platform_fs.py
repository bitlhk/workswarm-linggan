"""Cross-platform filesystem security, locking, CRLF normalization, and NTFS retry primitives.

POSIX (macOS/Linux): preserves strict kernel-enforced O_NOFOLLOW, O_DIRECTORY,
dir_fd traversal, st_uid == os.getuid(), and 0o077 permission checks.
Windows (os.name == 'nt'): replaces POSIX-only calls with equivalent containment,
symlink/reparse rejection, O_BINARY raw reads, LF normalization, Win32 LockFileEx
via portalocker/filelock, short %TEMP%\\frsi paths (avoiding 260-char MAX_PATH),
and exponential-backoff directory replace/cleanup for Defender/SQLite handle locks.
"""

from __future__ import annotations

import contextlib
import errno
import os
import secrets
import shutil
import stat
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

_RETRY_DELAYS_S = (0.05, 0.1, 0.2, 0.3, 0.4)
_WIN_RETRY_ERRNOS = {errno.EACCES, errno.EBUSY, errno.EPERM}
_WIN_RETRY_WINERRORS = {5, 32, 33, 145}


def is_windows() -> bool:
    return os.name == "nt"


def win_long_path(path: Path | str) -> str:
    """Return Windows extended-length path prefix when approaching MAX_PATH."""
    text = os.fspath(path)
    if not is_windows():
        return text
    abs_text = os.path.abspath(text)
    if abs_text.startswith("\\\\?\\") or len(abs_text) < 240:
        return abs_text
    if abs_text.startswith("\\\\"):
        return "\\\\?\\UNC\\" + abs_text[2:]
    return "\\\\?\\" + abs_text


def _is_win_transient_lock_error(exc: OSError) -> bool:
    if not is_windows():
        return False
    winerr = getattr(exc, "winerror", None)
    return winerr in _WIN_RETRY_WINERRORS or exc.errno in _WIN_RETRY_ERRNOS


def _has_symlink_component(path: Path, stop_at: Path | None = None) -> bool:
    """Check whether *path* or any parent up to *stop_at* is a symlink/reparse point."""
    cur = path
    stop = stop_at.resolve() if stop_at is not None else None
    while True:
        try:
            if cur.is_symlink():
                return True
        except OSError:
            return True
        if stop is not None:
            try:
                if cur.resolve() == stop:
                    break
            except OSError:
                pass
        parent = cur.parent
        if parent == cur:
            break
        cur = parent
    return False


def is_private_dir(path: Path, *, allow_root: Path | None = None) -> bool:
    """Verify *path* is an existing private, non-symlink directory."""
    try:
        info = os.lstat(win_long_path(path))
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        return False
    if is_windows():
        if _has_symlink_component(path, stop_at=allow_root):
            return False
        if allow_root is not None:
            try:
                if not path.resolve(strict=True).is_relative_to(allow_root.resolve()):
                    return False
            except OSError:
                return False
        return True
    return info.st_uid == os.getuid() and not (stat.S_IMODE(info.st_mode) & 0o077)


def check_private_dir(path: Path, *, error_message: str = "private directory required", allow_root: Path | None = None) -> None:
    """Raise ValueError unless *path* satisfies is_private_dir."""
    if not is_private_dir(path, allow_root=allow_root):
        raise ValueError(error_message)


def is_executable_mode(path: Path | None = None, st_mode: int | None = None) -> bool:
    """Cross-platform executable bit normalized for deterministic manifests.

    On Windows NTFS, st_mode & 0o111 is synthetic (always True for .exe/.bat/.cmd
    or inconsistent for scripts), so normalize to False for non-Windows-binary
    assets unless POSIX.
    """
    if is_windows():
        if path is not None:
            return path.suffix.lower() in {".exe", ".bat", ".cmd", ".com"}
        return False
    if st_mode is not None:
        return bool(st_mode & 0o111)
    if path is not None:
        return bool(path.stat().st_mode & 0o111)
    return False


def open_nofollow_read(path: Path, *, root: Path | None = None, require_private: bool = False) -> int:
    """Open an existing regular file read-only without following symlinks (binary on Windows)."""
    target = Path(path)
    if root is not None:
        resolved_root = Path(root).resolve()
        if _has_symlink_component(target, stop_at=resolved_root):
            raise ValueError("symlink component forbidden")
        resolved = target.resolve(strict=True)
        if not resolved.is_relative_to(resolved_root):
            raise ValueError("path escapes root")
    elif target.is_symlink():
        raise ValueError("symlink forbidden")

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(win_long_path(target), flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("regular file required")
        if require_private and not is_windows():
            if info.st_uid != os.getuid() or (stat.S_IMODE(info.st_mode) & 0o077):
                raise ValueError("private file required")
        return fd
    except Exception:
        os.close(fd)
        raise


def open_private_create_excl(
    path: Path,
    *,
    executable: bool = False,
    append: bool = False,
) -> int:
    """Create (or append) a private file without following symlinks, using O_BINARY on Windows."""
    target = Path(path)
    if target.is_symlink():
        raise ValueError("symlink target forbidden")
    flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    if append:
        flags |= os.O_APPEND
    else:
        flags |= os.O_EXCL
    mode = 0o700 if executable else 0o600
    return os.open(win_long_path(target), flags, mode)


def safe_read_under(
    root: Path,
    relative: str,
    *,
    max_bytes: int = 8 * 1024 * 1024,
    require_private: bool = True,
) -> bytes:
    """Read *relative* strictly under *root*, rejecting traversal, symlinks, and oversized files."""
    if not isinstance(relative, str) or not relative or "\0" in relative or "\\" in relative:
        raise ValueError("invalid relative path")
    parts = [part for part in relative.split("/") if part]
    if not parts or any(part in (".", "..") for part in parts) or relative.startswith("/"):
        raise ValueError("invalid relative path")

    root_path = Path(root)
    if not is_windows() and hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW"):
        fds: list[int] = []
        try:
            dir_fd = os.open(root_path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            fds.append(dir_fd)
            info = os.fstat(dir_fd)
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError("root must be a directory")
            if require_private and (info.st_uid != os.getuid() or (stat.S_IMODE(info.st_mode) & 0o077)):
                raise ValueError("private root required")
            for part in parts[:-1]:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
                fds.append(child)
                cinfo = os.fstat(child)
                if not stat.S_ISDIR(cinfo.st_mode):
                    raise ValueError("directory component required")
                if require_private and (cinfo.st_uid != os.getuid() or (stat.S_IMODE(cinfo.st_mode) & 0o077)):
                    raise ValueError("private directory required")
                dir_fd = child
            item_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
            try:
                finfo = os.fstat(item_fd)
                if not stat.S_ISREG(finfo.st_mode) or finfo.st_size > max_bytes:
                    raise ValueError("invalid or oversized file")
                if require_private and (finfo.st_uid != os.getuid() or (stat.S_IMODE(finfo.st_mode) & 0o077)):
                    raise ValueError("private file required")
                with os.fdopen(item_fd, "rb") as handle:
                    item_fd = -1
                    data = handle.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise ValueError("file exceeds limit")
                return data
            finally:
                if item_fd >= 0:
                    os.close(item_fd)
        finally:
            for fd in reversed(fds):
                with contextlib.suppress(OSError):
                    os.close(fd)

    # Windows (or POSIX lacking dir_fd): component-by-component symlink & containment validation.
    check_private_dir(root_path, error_message="private root required")
    resolved_root = root_path.resolve(strict=True)
    current = resolved_root
    for part in parts[:-1]:
        current = current / part
        if current.is_symlink() or not current.is_dir():
            raise ValueError("private directory required")
        if not current.resolve(strict=True).is_relative_to(resolved_root):
            raise ValueError("path escapes root")
    target = current / parts[-1]
    fd = open_nofollow_read(target, root=resolved_root, require_private=require_private)
    with os.fdopen(fd, "rb") as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("file exceeds limit")
    return data


def normalize_lf(text: str) -> str:
    """Normalize CRLF/CR line endings to LF so diffs and SHA-256 stay deterministic across OSes."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def read_utf8_lf(path: Path) -> str:
    """Read a UTF-8 file and normalize CRLF to LF."""
    return normalize_lf(Path(path).read_text(encoding="utf-8"))


def write_utf8_lf(path: Path, text: str) -> None:
    """Write UTF-8 text strictly with LF newlines (newline='\\n') on all platforms."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    normalized = normalize_lf(text)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(normalized)


def _clear_readonly_and_retry(func: Any, path: str, _exc: Any) -> None:
    with contextlib.suppress(OSError):
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    func(path)


def rmtree_robust(path: Path | str, *, ignore_errors: bool = False) -> None:
    """Remove a directory tree with readonly clearing and NTFS transient lock backoff."""
    target = Path(path)
    if not target.exists() and not target.is_symlink():
        return
    last_exc: OSError | None = None
    for attempt in range(len(_RETRY_DELAYS_S) + 1):
        try:
            if target.is_symlink() or target.is_file():
                with contextlib.suppress(OSError):
                    os.chmod(win_long_path(target), stat.S_IWRITE | stat.S_IREAD)
                target.unlink()
            else:
                shutil.rmtree(win_long_path(target), onexc=_clear_readonly_and_retry)
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            last_exc = exc
            if attempt < len(_RETRY_DELAYS_S) and (_is_win_transient_lock_error(exc) or exc.errno in (errno.ENOTEMPTY, errno.EACCES, errno.EPERM)):
                time.sleep(_RETRY_DELAYS_S[attempt])
                continue
            if ignore_errors:
                return
            raise
    if last_exc is not None and not ignore_errors:
        raise last_exc


def _replace_with_retry(src: Path, dst: Path) -> None:
    last_exc: OSError | None = None
    for attempt in range(len(_RETRY_DELAYS_S) + 1):
        try:
            os.replace(win_long_path(src), win_long_path(dst))
            return
        except OSError as exc:
            last_exc = exc
            if attempt < len(_RETRY_DELAYS_S) and (_is_win_transient_lock_error(exc) or exc.errno in (errno.EACCES, errno.EPERM, errno.EBUSY)):
                time.sleep(_RETRY_DELAYS_S[attempt])
                continue
            raise
    if last_exc is not None:
        raise last_exc


def atomic_replace_dir_retry(src: Path, dst: Path) -> None:
    """Atomically swap directory *dst* with a copy of *src*, with rollback and NTFS backoff."""
    src_path = Path(src)
    dst_path = Path(dst)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    suffix = f"{os.getpid()}.{secrets.token_hex(4)}"
    staging = dst_path.parent / f".{dst_path.name}.staging.{suffix}"
    if staging.exists():
        rmtree_robust(staging)
    shutil.copytree(win_long_path(src_path), win_long_path(staging))
    if dst_path.exists():
        old_tmp = dst_path.parent / f".{dst_path.name}.old.{suffix}"
        if old_tmp.exists():
            rmtree_robust(old_tmp)
        try:
            _replace_with_retry(dst_path, old_tmp)
        except Exception:
            rmtree_robust(staging, ignore_errors=True)
            raise
        try:
            _replace_with_retry(staging, dst_path)
        except Exception:
            with contextlib.suppress(OSError):
                _replace_with_retry(old_tmp, dst_path)
            rmtree_robust(staging, ignore_errors=True)
            raise
        rmtree_robust(old_tmp, ignore_errors=True)
    else:
        try:
            _replace_with_retry(staging, dst_path)
        except Exception:
            rmtree_robust(staging, ignore_errors=True)
            raise


@contextlib.contextmanager
def run_file_lock(lock_path: Path, *, timeout_seconds: float = 30.0) -> Iterator[None]:
    """Cross-platform exclusive inter-process file lock (portalocker -> filelock -> fcntl).

    Replaces defective Windows msvcrt.locking + read(1) mandatory byte locks
    that caused WinError 33 (ERROR_LOCK_VIOLATION) and 10s EDEADLK failures.
    """
    target = Path(lock_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        import portalocker

        with portalocker.Lock(str(target), mode="a+", timeout=timeout_seconds):
            yield
            return
    except ImportError:
        pass
    try:
        from filelock import FileLock

        lock = FileLock(str(target), timeout=timeout_seconds)
        with lock:
            yield
            return
    except ImportError:
        pass

    if not is_windows():
        import fcntl

        with target.open("a+b") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        return

    # Pure-stdlib Windows fallback using atomic O_CREAT|O_EXCL lockfile with backoff
    deadline = time.monotonic() + max(timeout_seconds, 0.1)
    lock_file = target.with_suffix(target.suffix + ".excl")
    fd = -1
    while True:
        try:
            fd = os.open(win_long_path(lock_file), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for lock {target}") from None
            time.sleep(0.05)
    try:
        yield
    finally:
        if fd >= 0:
            with contextlib.suppress(OSError):
                os.close(fd)
        with contextlib.suppress(OSError):
            lock_file.unlink()


def copy_back_native_receipts(short_native_root: Path, canonical_native_root: Path) -> None:
    """Copy sanitized native receipts, config, installed plugin, and events back into call_dir/native/."""
    if short_native_root.resolve() == canonical_native_root.resolve():
        return
    canonical_native_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for rel in (
        "events.jsonl",
        "data/config/config.yaml",
        "data/task-environment-receipt.json",
        "data/rsi-experimental-registration.json",
    ):
        src = short_native_root / rel
        if src.is_file() and not src.is_symlink():
            dst = canonical_native_root / rel
            dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copy2(win_long_path(src), win_long_path(dst))
    receipt_file = short_native_root / "data/task-environment-receipt.json"
    if receipt_file.is_file() and not receipt_file.is_symlink():
        try:
            import json
            doc = json.loads(receipt_file.read_text(encoding="utf-8"))
            rel_plugin = (doc.get("plugin") or {}).get("installed_relative_path")
            if (
                isinstance(rel_plugin, str)
                and rel_plugin
                and "\\" not in rel_plugin
                and not rel_plugin.startswith("/")
                and not any(p in ("", ".", "..") for p in rel_plugin.split("/"))
            ):
                src_dir = short_native_root / "data" / rel_plugin
                dst_dir = canonical_native_root / "data" / rel_plugin
                if src_dir.is_dir() and not src_dir.is_symlink():
                    dst_dir.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    shutil.copytree(win_long_path(src_dir), win_long_path(dst_dir), dirs_exist_ok=True)
        except Exception:
            pass


@contextlib.contextmanager
def short_native_call_root(call_dir: Path | None, *, force_short: bool = False) -> Iterator[Path]:
    """Yield a short native execution root on Windows (avoiding 260-char MAX_PATH).

    Before cleaning up the short root under %TEMP%\\frsi\\<short_id>, copies
    events.jsonl and task-environment-receipt.json back to call_dir/native/ so
    native_adapter.py verifies receipts transparently without path changes.
    """
    use_short = force_short or (is_windows() and call_dir is not None)
    if not use_short:
        if call_dir is not None:
            native = Path(call_dir) / "native"
            native.mkdir(mode=0o700, parents=True, exist_ok=True)
            yield native
            return
        tmp = Path(tempfile.mkdtemp(prefix="frsi-"))
        try:
            yield tmp
        finally:
            rmtree_robust(tmp, ignore_errors=True)
        return

    short_base = Path(tempfile.gettempdir()) / "frsi"
    short_base.mkdir(parents=True, exist_ok=True)
    short_dir = short_base / secrets.token_hex(6)
    short_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
    canonical = Path(call_dir) / "native" if call_dir is not None else None
    try:
        yield short_dir
    finally:
        if canonical is not None:
            copy_back_native_receipts(short_dir, canonical)
        rmtree_robust(short_dir, ignore_errors=True)
