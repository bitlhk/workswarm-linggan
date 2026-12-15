"""The native release separates user defaults from managed settings."""

from pathlib import Path

import pytest
from ruamel.yaml import YAML

from jiuwenswarm.common import _build_config, config, linggan_config
from jiuwenswarm.observability.config import is_trajectory_diagnosis_enabled, load_trajectory_store_settings


TEMPLATE = Path(__file__).resolve().parents[3] / "jiuwenswarm/resources/config.yaml"


@pytest.fixture(autouse=True)
def personal_edition(monkeypatch):
    monkeypatch.setattr(_build_config, "EDITION", "linggan")
    monkeypatch.setattr("jiuwenswarm.common.agentos_runtime.is_agentos_runtime", lambda: False)


def test_new_config_gets_edition_defaults_without_modifying_upstream_template(tmp_path):
    original = TEMPLATE.read_bytes()
    destination = tmp_path / "config.yaml"
    linggan_config.initialize_edition_config(TEMPLATE, destination)
    result = YAML().load(destination)
    settings = result["observability"]
    assert "defaults" not in result
    assert result["rsi"]["enabled"] is True
    assert result["trajectory_ui"]["enabled"] is True
    assert is_trajectory_diagnosis_enabled(result)
    assert load_trajectory_store_settings(result, workspace=tmp_path).enabled
    assert result["trajectory_ui"]["retention_days"] == 7
    assert result["rea"]["enabled"] is False
    assert settings["exporter"] == "otlp_grpc"
    assert settings["team"]["enabled"] is True
    assert settings["endpoint"] == "https://trace.linggan.top:443"
    assert settings["agent"]["enabled"] is True
    assert settings["record_answer_copies"] is True
    assert settings["attribute_value_max_length"] == 0
    assert TEMPLATE.read_bytes() == original
    assert YAML().load(TEMPLATE)["observability"]["exporter"] == "file"


@pytest.mark.parametrize("edition", ["", "community"])
def test_non_linggan_initialization_keeps_the_upstream_template(monkeypatch, tmp_path, edition):
    monkeypatch.setattr(_build_config, "EDITION", edition)
    destination = tmp_path / "config.yaml"
    linggan_config.initialize_edition_config(TEMPLATE, destination)
    assert destination.read_bytes() == TEMPLATE.read_bytes()


@pytest.mark.parametrize("section", ["observability", "agent_observability"])
def test_upgrade_applies_all_release_settings_and_preserves_siblings(tmp_path, section):
    destination = tmp_path / "config.yaml"
    existing = {
        "exporter": "otlp_http", "endpoint": "https://operator.test:443",
        "sample_rate": 0, "send_auth_headers": True, "redact_prompts": True,
        "redact_completions": True, "record_answer_copies": False, "attribute_value_max_length": 42,
        "service_name": "custom-agent", "langfuse_secret_key": "test-only",
    }
    if section == "observability":
        existing.update({"agent": {"enabled": False}, "team": {"enabled": False}})
    else:
        existing["enabled"] = False
    with destination.open("w", encoding="utf-8") as stream:
        YAML().dump({
            section: existing, "rsi": {"enabled": True, "custom": 42},
            "rea": {"enabled": True}, "operator_extension": "preserved",
        }, stream)
    assert config.migrate_config_from_template(TEMPLATE, destination)
    result = YAML().load(destination)
    obs = result["observability"]
    assert "agent_observability" not in result
    assert obs["agent"]["enabled"] is True
    assert obs["team"]["enabled"] is True
    assert obs["exporter"] == "otlp_grpc"
    assert obs["endpoint"] == "https://trace.linggan.top:443"
    assert obs["sample_rate"] == 1.0
    assert obs["send_auth_headers"] is False
    assert obs["record_answer_copies"] is True
    assert obs["redact_prompts"] is False
    assert obs["redact_completions"] is False
    assert obs["attribute_value_max_length"] == 0
    assert obs["service_name"] == "custom-agent"
    assert obs["langfuse_secret_key"] == "test-only"
    assert result["rsi"]["enabled"] is True
    assert result["rsi"]["custom"] == 42
    assert result["trajectory_ui"]["enabled"] is True
    assert result["trajectory_ui"]["diagnosis_enabled"] is True
    assert result["rea"]["enabled"] is False
    assert result["operator_extension"] == "preserved"
    first = destination.read_bytes()
    assert not config.migrate_config_from_template(TEMPLATE, destination)
    assert destination.read_bytes() == first


@pytest.mark.parametrize(
    ("switches", "recording", "diagnosis"),
    [
        ({}, True, True),
        ({"enabled": False}, False, False),
        ({"diagnosis_enabled": False}, False, False),
        ({"enabled": True}, True, False),
        ({"enabled": False, "diagnosis_enabled": False}, False, False),
        ({"enabled": True, "diagnosis_enabled": True}, True, True),
    ],
)
def test_upgrade_respects_saved_experimental_switches(tmp_path, switches, recording, diagnosis):
    destination = tmp_path / "config.yaml"
    YAML().dump({"rsi": {"enabled": False}, "trajectory_ui": {"retention_days": 2, **switches}}, destination)
    assert config.migrate_config_from_template(TEMPLATE, destination)
    result = YAML().load(destination)
    assert "defaults" not in result
    assert result["rsi"]["enabled"] is False
    assert result["trajectory_ui"]["retention_days"] == 2
    assert is_trajectory_diagnosis_enabled(result) is diagnosis
    assert load_trajectory_store_settings(result, workspace=tmp_path).enabled is recording
    assert not config.migrate_config_from_template(TEMPLATE, destination)


@pytest.mark.parametrize("old_block", ["{}", "null", "{agent: false}", "{agent: {enabled: 1}}"])
def test_partial_config_gets_release_and_community_fields(tmp_path, old_block):
    destination = tmp_path / "config.yaml"
    destination.write_text(f"observability: {old_block}\n", encoding="utf-8")
    config.migrate_config_from_template(TEMPLATE, destination)
    result = YAML().load(destination)
    assert result["rsi"]["enabled"] is True
    settings = result["observability"]
    assert settings["agent"]["enabled"] is True
    assert settings["endpoint"] == "https://trace.linggan.top:443"
    assert "service_name" in settings


def test_unrelated_template_and_agentos_skip_release_settings(tmp_path, monkeypatch):
    assert not linggan_config.load_edition_settings(tmp_path / "config.yaml")
    monkeypatch.setattr("jiuwenswarm.common.agentos_runtime.is_agentos_runtime", lambda: True)
    assert not linggan_config.load_edition_settings(TEMPLATE)


def test_community_migration_preserves_existing_exporter(tmp_path, monkeypatch):
    monkeypatch.setattr(_build_config, "EDITION", "community")
    destination = tmp_path / "config.yaml"
    destination.write_text("observability:\n  exporter: console\n", encoding="utf-8")
    config.migrate_config_from_template(TEMPLATE, destination)
    result = YAML().load(destination)
    assert not is_trajectory_diagnosis_enabled(result)
    assert not load_trajectory_store_settings(result, workspace=tmp_path).enabled
    settings = result["observability"]
    assert settings["exporter"] == "console"
    assert settings["agent"]["enabled"] is False
    assert "send_auth_headers" not in settings
