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


def _is_linggan_template(source: Path) -> bool:
    from jiuwenswarm.common.agentos_runtime import is_agentos_runtime

    return (
        getattr(_build_config, "EDITION", "") == "linggan"
        and not is_agentos_runtime()
        and source.resolve() == (_RESOURCES / "config.yaml").resolve()
    )


def edition_template_defaults(source: Path, template: Any) -> Any:
    """Overlay only the shipped template; never interpret user values as defaults."""
    if not _is_linggan_template(source):
        return template
    yaml = YAML()
    overlay = yaml.load(_RESOURCES / "editions/linggan.yaml")
    result = deepcopy(template)
    _merge_defaults(result, overlay)
    return result


def migrate_edition_observability_defaults(source: Path, config: dict, template: dict) -> bool:
    """Repair the known upstream-template fingerprint left by older Linggan upgrades."""
    from jiuwenswarm.common.observability_config import is_legacy_observability_template

    if not _is_linggan_template(source):
        return False
    section = config.get("observability")
    defaults = template.get("observability")
    if not isinstance(section, dict) or not isinstance(defaults, dict):
        return False
    if not is_legacy_observability_template(section):
        return False
    # Copy feedback opt-outs and unrelated fields remain user choices.
    changed = False
    for key in ("agent", "team", "exporter", "endpoint", "attribute_value_max_length"):
        if key in defaults and section.get(key) != defaults[key]:
            section[key] = deepcopy(defaults[key])
            changed = True
    return changed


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
