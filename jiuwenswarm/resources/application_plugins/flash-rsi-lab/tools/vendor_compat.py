"""Stage A / Stage B host helper compatibility shim.

Prefer the host WorkSwarm module when present (Stage B); fall back transparently
to the plugin's self-contained vendor_host_helpers/ copy on Stage A hosts that
do not ship rsi_capture_export_policy or skill_snapshot_poc.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any

_PLUGIN_ROOT = Path(__file__).resolve().parents[1]
_VENDOR_ROOT = _PLUGIN_ROOT / "vendor_host_helpers"


def _ensure_vendor_path() -> None:
    root_str = str(_PLUGIN_ROOT)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)


def load_capture_export_policy() -> Any:
    """Return host or vendored rsi_capture_export_policy module."""
    try:
        mod = importlib.import_module("jiuwenswarm.server.runtime.rsi_capture_export_policy")
        # Prefer host module when it already has placeholder exemption (#153)
        if hasattr(mod, "_PLACEHOLDER_SECRETS"):
            return mod
    except ImportError:
        pass
    _ensure_vendor_path()
    return importlib.import_module("vendor_host_helpers.rsi_capture_export_policy")


def load_skill_snapshot_poc() -> Any:
    """Return host or vendored skill_snapshot_poc module."""
    try:
        return importlib.import_module("jiuwenswarm.server.runtime.skill_snapshot_poc")
    except ImportError:
        _ensure_vendor_path()
        return importlib.import_module("vendor_host_helpers.skill_snapshot_poc")


def load_platform_fs() -> Any:
    """Return runtime.platform_fs module."""
    _ensure_vendor_path()
    return importlib.import_module("runtime.platform_fs")


def load_platform_proc() -> Any:
    """Return runtime.platform_proc module."""
    _ensure_vendor_path()
    return importlib.import_module("runtime.platform_proc")
