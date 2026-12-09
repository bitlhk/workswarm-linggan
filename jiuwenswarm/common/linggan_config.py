"""Compose edition defaults without changing the upstream configuration template."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import shutil
from typing import Any

from ruamel.yaml import YAML

from jiuwenswarm.common import _build_config

_RESOURCES = Path(__file__).resolve().parents[1] / "resources"


def _merge_defaults(template: dict, overlay: dict) -> None:
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(template.get(key), dict):
            _merge_defaults(template[key], value)
        else:
            template[key] = deepcopy(value)


def edition_template_defaults(source: Path, template: Any) -> Any:
    """Overlay only the shipped template; never interpret user values as defaults."""
    from jiuwenswarm.common.agentos_runtime import is_agentos_runtime

    if (getattr(_build_config, "EDITION", "") != "linggan" or is_agentos_runtime()
            or source.resolve() != (_RESOURCES / "config.yaml").resolve()):
        return template
    yaml = YAML()
    overlay = yaml.load(_RESOURCES / "editions/linggan.yaml")
    result = deepcopy(template)
    _merge_defaults(result, overlay)
    return result


def initialize_edition_config(source: Path, destination: Path) -> None:
    """Write edition defaults during native initialization, before user settings exist."""
    yaml = YAML()
    template = yaml.load(source)
    composed = edition_template_defaults(source, template)
    if composed is template:
        shutil.copy2(source, destination)
        return
    with destination.open("w", encoding="utf-8") as stream:
        yaml.dump(composed, stream)
