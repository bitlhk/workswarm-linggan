"""Native vendor lookup and payload formatting share the edition's preset."""

import pytest
from agent_gateway.common import model_vendor_registry as registry

from jiuwenswarm.common import _build_config
from jiuwenswarm.common.linggan_model_vendor import configure_model_vendor


@pytest.fixture(autouse=True)
def isolated_registry(monkeypatch):
    monkeypatch.setattr(registry, "_PRESETS", [p for p in registry._PRESETS if p.vendor_key != "semantic-gateway"])
    monkeypatch.setattr(registry, "_BY_PLAN", {
        key: [p for p in value if p.vendor_key != "semantic-gateway"]
        for key, value in registry._BY_PLAN.items()
    })
    monkeypatch.setattr(registry, "_BY_VENDOR_PLAN", {
        key: value for key, value in registry._BY_VENDOR_PLAN.items() if key[0] != "semantic-gateway"
    })
    monkeypatch.setattr(registry, "_BY_VENDOR", {
        key: value for key, value in registry._BY_VENDOR.items() if key != "semantic-gateway"
    })
    monkeypatch.setattr(_build_config, "EDITION", "linggan")


def test_native_vendor_lookup_and_list_share_one_idempotent_preset():
    original = registry.get_all_presets()
    configure_model_vendor()
    configure_model_vendor()
    preset = registry.get_preset("semantic-gateway", "custom_api")
    assert preset is registry.get_preset_by_vendor_key("semantic-gateway")
    assert registry.get_all_presets() == [*original, preset]
    payload = registry.to_frontend_payload()
    entries = [p for p in payload["custom_api"] if p["vendor_key"] == "semantic-gateway"]
    assert len(entries) == 1
    assert entries[0]["api_base"] == "https://sr.linggan.top/auto-sr/volcengine/v1"
    assert entries[0]["default_model"] == "Auto-sr"
    assert entries[0]["model_options"] == ["Auto-sr"]
    assert entries[0]["client_provider"] == "OpenAI"
    assert entries[0]["supports_anthropic"] is False


def test_non_linggan_keeps_native_vendor_catalog(monkeypatch):
    monkeypatch.setattr(_build_config, "EDITION", "")
    original = registry.to_frontend_payload()
    configure_model_vendor()
    assert registry.to_frontend_payload() == original


@pytest.mark.parametrize("desktop", [False, True])
def test_gateway_composition_registers_vendor_before_native_main(monkeypatch, desktop):
    import agent_gateway.app_gateway
    import agent_gateway.dotenv_early
    from jiuwenswarm.common import utils
    from jiuwenswarm.server import gateway_entry
    from jiuwenswarm.channels.desktop import gateway_entry as desktop_entry

    seen = []
    monkeypatch.setattr(agent_gateway.app_gateway, "main", lambda: seen.append(
        registry.get_preset("semantic-gateway", "custom_api"),
    ))
    monkeypatch.setattr(agent_gateway.dotenv_early, "parse_dotenv_early", lambda: None)
    monkeypatch.setattr(utils, "prepare_local_gateway_config", lambda env: None)
    monkeypatch.setattr(gateway_entry, "configure_release_updater", lambda: None)
    (desktop_entry if desktop else gateway_entry).main()
    assert len(seen) == 1
    assert seen[0].default_model == "Auto-sr"
