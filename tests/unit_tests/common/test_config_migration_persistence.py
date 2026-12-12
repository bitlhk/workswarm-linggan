"""Regression coverage for upgrades with no unrelated template changes."""

from copy import deepcopy

import pytest
from ruamel.yaml import YAML

from jiuwenswarm.common import config
from jiuwenswarm.common.version import get_runtime_version_label


@pytest.mark.parametrize("scope", ["memory", "kv"])
@pytest.mark.parametrize("enabled", [False, True])
def test_structural_migration_is_saved_without_version_or_template_changes(tmp_path, scope, enabled):
    yaml = YAML()
    template = {"modes": {"agent": {"memory": {"enabled": False}}},
                "kv_cache_affinity_config": {"enable_kv_cache_affinity": False}, "react": {"answer_chunk_size": 500}}
    template_path = tmp_path / "template.yaml"
    user_path = tmp_path / "config.yaml"
    with template_path.open("w", encoding="utf-8") as stream:
        yaml.dump(template, stream)
    user = deepcopy(template)
    user["config_version"] = get_runtime_version_label()
    user["operator_settings"] = {"keep": "unchanged"}
    if scope == "memory":
        del user["modes"]["agent"]["memory"]
        user["modes"]["agent"]["plan"] = {"memory": {"enabled": enabled}}
    else:
        del user["kv_cache_affinity_config"]
        user["react"]["kv_cache_affinity_config"] = {"enable_kv_cache_affinity": enabled}
    with user_path.open("w", encoding="utf-8") as stream:
        yaml.dump(user, stream)

    assert config.migrate_config_from_template(template_path, user_path) is True
    saved = yaml.load(user_path)
    if scope == "memory":
        assert saved["modes"]["agent"]["memory"]["enabled"] is enabled
    else:
        assert saved["kv_cache_affinity_config"]["enable_kv_cache_affinity"] is enabled
        assert "kv_cache_affinity_config" not in saved["react"]
    assert saved["operator_settings"] == {"keep": "unchanged"}
    first = user_path.read_bytes()
    assert config.migrate_config_from_template(template_path, user_path) is False
    assert user_path.read_bytes() == first


def test_kv_legacy_cleanup_is_saved_when_canonical_choice_already_exists(tmp_path):
    template_path = tmp_path / "template.yaml"
    user_path = tmp_path / "config.yaml"
    template_path.write_text("kv_cache_affinity_config:\n  enable_kv_cache_affinity: false\nreact: {}\n", encoding="utf-8")
    user_path.write_text(
        "kv_cache_affinity_config:\n  enable_kv_cache_affinity: false\n"
        "react:\n  kv_cache_affinity_config:\n    enable_kv_cache_affinity: true\n"
        f"config_version: {get_runtime_version_label()}\n", encoding="utf-8",
    )
    assert config.migrate_config_from_template(template_path, user_path) is True
    saved = YAML().load(user_path)
    assert saved["kv_cache_affinity_config"]["enable_kv_cache_affinity"] is False
    assert "kv_cache_affinity_config" not in saved["react"]
    assert config.migrate_config_from_template(template_path, user_path) is False


def test_agentos_write_remains_available_without_posix_fchmod(tmp_path, monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_RUNTIME_PROFILE", "agentos")
    monkeypatch.delattr(config.os, "fchmod", raising=False)
    path = tmp_path / "config.yaml"
    path.write_text("models: {}\n", encoding="utf-8")
    config.dump_yaml_round_trip(path, {"models": {"defaults": []}})
    assert YAML().load(path) == {"models": {"defaults": []}}


@pytest.mark.parametrize("legacy_key", ["plan", "fast", "agent.plan", "agent.fast"])
def test_memory_migration_retires_only_old_switch_and_keeps_explicit_choice(tmp_path, legacy_key):
    template_path = tmp_path / "template.yaml"
    user_path = tmp_path / "config.yaml"
    template_path.write_text("modes:\n  agent:\n    memory:\n      enabled: false\n", encoding="utf-8")
    data = {"config_version": get_runtime_version_label(), "modes": {"agent": {
        "memory": {"enabled": False}, legacy_key: {
            "memory": {"enabled": True, "operator_option": "keep"}, "operator_sibling": "keep"}}}}
    with user_path.open("w", encoding="utf-8") as stream:
        YAML().dump(data, stream)
    assert config.migrate_config_from_template(template_path, user_path) is True
    saved = YAML().load(user_path)["modes"]["agent"]
    assert saved["memory"]["enabled"] is False
    assert saved[legacy_key] == {"memory": {"operator_option": "keep"}, "operator_sibling": "keep"}
    assert config.migrate_config_from_template(template_path, user_path) is False


def test_memory_retirement_preserves_canonical_yaml_alias(tmp_path):
    template_path = tmp_path / "template.yaml"
    user_path = tmp_path / "config.yaml"
    template_path.write_text("modes:\n  agent:\n    memory:\n      enabled: false\n", encoding="utf-8")
    user_path.write_text(
        "modes:\n  agent:\n    memory: &shared\n      enabled: true\n      operator_option: keep\n"
        "    plan:\n      memory: *shared\n"
        f"config_version: {get_runtime_version_label()}\n", encoding="utf-8",
    )
    assert config.migrate_config_from_template(template_path, user_path) is True
    saved = YAML().load(user_path)["modes"]["agent"]
    assert saved["memory"] == {"enabled": True, "operator_option": "keep"}
    assert saved["plan"]["memory"] == {"operator_option": "keep"}
    assert config.migrate_config_from_template(template_path, user_path) is False
