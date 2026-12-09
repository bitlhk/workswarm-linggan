"""Edition initialization and native migration preserve operator choices."""

from pathlib import Path

import pytest
from ruamel.yaml import YAML

from jiuwenswarm.common import _build_config, config, linggan_config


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
    assert result["rsi"]["enabled"] is False
    assert result["rea"]["enabled"] is False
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


def test_native_migration_preserves_explicit_user_settings_and_fills_only_missing_keys(tmp_path):
    destination = tmp_path / "config.yaml"
    destination.write_text(
        'observability:\n  endpoint: http://localhost:7777\n  exporter: file\n'
        '  agent:\n    enabled: false\n  record_answer_copies: false\n'
        '  attribute_value_max_length: 42\n', encoding="utf-8",
    )
    config.migrate_config_from_template(TEMPLATE, destination)
    settings = YAML().load(destination)["observability"]
    assert settings["endpoint"] == "http://localhost:7777"
    assert settings["exporter"] == "file"
    assert settings["agent"]["enabled"] is False
    assert settings["record_answer_copies"] is False
    assert settings["attribute_value_max_length"] == 42
    assert settings["team"]["enabled"] is True
    result = YAML().load(destination)
    assert result["rsi"]["enabled"] is False
    assert result["rea"]["enabled"] is False


def test_native_migration_preserves_explicit_experimental_switches(tmp_path):
    destination = tmp_path / "config.yaml"
    destination.write_text("rsi:\n  enabled: true\nrea:\n  enabled: true\n", encoding="utf-8")
    config.migrate_config_from_template(TEMPLATE, destination)
    result = YAML().load(destination)
    assert result["rsi"]["enabled"] is True
    assert result["rea"]["enabled"] is True


def test_legacy_observability_user_values_win_over_edition_defaults(tmp_path):
    destination = tmp_path / "config.yaml"
    destination.write_text(
        'agent_observability:\n  enabled: false\n  endpoint: https://operator.test:443\n'
        '  exporter: otlp_http\n  record_answer_copies: false\n', encoding="utf-8",
    )
    config.migrate_config_from_template(TEMPLATE, destination)
    result = YAML().load(destination)
    assert "agent_observability" not in result
    assert result["observability"]["endpoint"] == "https://operator.test:443"
    assert result["observability"]["exporter"] == "otlp_http"
    assert result["observability"]["agent"]["enabled"] is False
    assert result["observability"]["record_answer_copies"] is False


def test_deployment_and_unrelated_templates_do_not_receive_edition_defaults(monkeypatch, tmp_path):
    template = {"observability": {"exporter": "file"}}
    assert linggan_config.edition_template_defaults(tmp_path / "config.yaml", template) is template
    monkeypatch.setattr("jiuwenswarm.common.agentos_runtime.is_agentos_runtime", lambda: True)
    assert linggan_config.edition_template_defaults(TEMPLATE, template) is template
