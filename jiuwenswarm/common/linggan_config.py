"""Compose edition defaults without changing the upstream configuration template."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
import shutil
from typing import Any

from ruamel.yaml import YAML

from jiuwenswarm.common import _build_config

_RESOURCES = Path(__file__).resolve().parents[1] / "resources"


# A historical template fingerprint, not defaults for the current shared resolver.
_OLD_OBSERVABILITY_DEFAULTS = {
    "exporter": "file", "endpoint": "http://localhost:4317", "sample_rate": 1.0,
    "redact_prompts": False, "redact_completions": False,
    "attribute_value_max_length": 10240, "langfuse_public_key": "", "langfuse_secret_key": "",
    "traces_dir": "", "file_retention_days": 7,
}


def _is_old_observability_template(section: Mapping[str, Any]) -> bool:
    if section.get("exporter") != "file" or section.get("endpoint") != "http://localhost:4317":
        return False
    for scope, default in (("team", True), ("agent", False)):
        switch = section.get(scope)
        if not isinstance(switch, Mapping) or set(switch) != {"enabled"} or switch["enabled"] is not default:
            return False
    for key, default in _OLD_OBSERVABILITY_DEFAULTS.items():
        if key in section and section[key] != default:
            return False
    return section.get("service_name") in (None, "jiuwenswarm", "jiuwenswarm-agent")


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
    from jiuwenswarm.common.observability_config import migrate_legacy_observability_config

    if not _is_linggan_template(source):
        return False
    section = config.get("observability")
    defaults = template.get("observability")
    if not isinstance(section, dict) or not isinstance(defaults, dict):
        return False
    if not _is_old_observability_template(section):
        return False
    legacy = {key: deepcopy(config[key]) for key in ("team_observability", "agent_observability")
              if isinstance(config.get(key), Mapping)}
    if legacy:
        # Resolve the old sections with the upstream converter, without the copied template.
        migrate_legacy_observability_config(legacy)
        defaults = legacy["observability"]
        keys = ("agent", "team", *_OLD_OBSERVABILITY_DEFAULTS, "service_name")
    else:
        keys = ("agent", "team", "exporter", "endpoint", "attribute_value_max_length")
    # Copy feedback opt-outs and unrelated fields remain user choices.
    changed = False
    for key in keys:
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
