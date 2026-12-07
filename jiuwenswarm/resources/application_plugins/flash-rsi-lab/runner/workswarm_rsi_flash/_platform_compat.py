"""Internal shim resolving runtime.platform_fs and runtime.platform_proc from the plugin root."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

_PLUGIN_ROOT = Path(__file__).resolve().parents[2]
if str(_PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_ROOT))

platform_fs = importlib.import_module("runtime.platform_fs")
platform_proc = importlib.import_module("runtime.platform_proc")

__all__ = ["platform_fs", "platform_proc"]
