"""Python entry identity and per-call native data roots."""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from ._platform_compat import platform_fs


def python_entry(configured: str | None) -> str:
    if configured is None:
        return sys.executable
    entry = os.path.abspath(os.path.expanduser(str(configured)))
    if not os.path.isfile(entry) or not os.access(entry, os.X_OK):
        raise ValueError("Configured Python entry is not executable")
    return entry


@contextmanager
def execution_root(call_dir: str | Path | None = None) -> Iterator[Path]:
    if call_dir is None:
        with platform_fs.short_native_call_root(None) as temporary:
            yield temporary
        return
    base = Path(os.path.abspath(os.path.expanduser(str(call_dir))))
    native = base / "native"
    if native.exists():
        raise ValueError(f"Native call root already exists: {native}")
    with platform_fs.short_native_call_root(base) as root:
        yield root
