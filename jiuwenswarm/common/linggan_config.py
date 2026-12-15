"""Apply settings managed by the Linggan release to the native configuration."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import shutil

from ruamel.yaml import YAML

from jiuwenswarm.common import _build_config

_RESOURCES = Path(__file__).resolve().parents[1] / "resources"


def apply_edition_settings(config: dict, settings: dict) -> bool:
    """Apply release-owned keys recursively while preserving sibling settings."""
    changed = False
    for key, value in settings.items():
        current = config.get(key)
        if isinstance(value, dict) and isinstance(current, dict):
            if apply_edition_settings(current, value):
                changed = True
        elif key not in config or current != value or isinstance(current, bool) != isinstance(value, bool):
            config[key] = deepcopy(value)
            changed = True
    return changed


def apply_edition_template(template: dict, settings: dict, existing: dict | None = None) -> dict:
    """Prepare template defaults and return only the settings enforced on every startup."""
    managed = {key: value for key, value in settings.items() if key != "defaults"}
    defaults = dict(settings.get("defaults", {}))
    # Legacy configs may have only one switch. Either one can enable recording.
    trajectory = (existing or {}).get("trajectory_ui")
    if isinstance(trajectory, dict) and ("enabled" in trajectory or "diagnosis_enabled" in trajectory):
        defaults.pop("trajectory_ui", None)
    apply_edition_settings(template, defaults)
    apply_edition_settings(template, managed)
    return managed


def load_edition_settings(source: Path) -> dict:
    """Return the release-owned settings for the native product template."""
    from jiuwenswarm.common.agentos_runtime import is_agentos_runtime

    if (
        getattr(_build_config, "EDITION", "") == "linggan"
        and not is_agentos_runtime()
        and source.resolve() == (_RESOURCES / "config.yaml").resolve()
    ):
        return YAML().load(_RESOURCES / "editions/linggan.yaml")
    return {}


def initialize_edition_config(source: Path, destination: Path) -> None:
    """Write the packaged template with the release settings applied."""
    settings = load_edition_settings(source)
    if not settings:
        shutil.copy2(source, destination)
        return
    yaml = YAML()
    template = yaml.load(source)
    apply_edition_template(template, settings)
    with destination.open("w", encoding="utf-8") as stream:
        yaml.dump(template, stream)
