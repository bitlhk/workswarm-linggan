"""Edition-aware paths usable before logging or the agent runtime is initialized."""

from __future__ import annotations

import os
from pathlib import Path

from jiuwenswarm.common._build_config import WORKSPACE_DIR_NAME
from jiuwenswarm.common.agentos_runtime import is_agentos_runtime


def default_workspace(home: Path | None = None) -> Path:
    """Resolve the edition root independently of an instance override."""
    if home is None:
        home = Path(os.environ.get("JIUWENSWARM_HOME") or Path.home())
    return home / (".jiuwenswarm" if is_agentos_runtime() else WORKSPACE_DIR_NAME)


def workspace_path() -> Path:
    """Resolve the effective root without initializing the application."""
    configured = os.environ.get("JIUWENSWARM_DATA_DIR")
    return Path(configured).expanduser() if configured else default_workspace()
