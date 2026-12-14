"""Semantic Gateway TLS defaults are shared by persisted and runtime models."""

from copy import deepcopy

import pytest

from jiuwenswarm.common import config
from jiuwenswarm.common.linggan_model_vendor import (
    SEMANTIC_GATEWAY_API_BASE,
    apply_semantic_gateway_defaults,
)


def gateway_entry():
    return {
        "model_id": "mdl_gateway",
        "model_client_config": {
            "client_provider": "OpenAI", "model_name": "Auto-sr",
            "api_base": SEMANTIC_GATEWAY_API_BASE,
        },
        "model_config_obj": {},
    }


@pytest.mark.parametrize("api_base", [
    SEMANTIC_GATEWAY_API_BASE,
    SEMANTIC_GATEWAY_API_BASE + "/",
    SEMANTIC_GATEWAY_API_BASE.replace("sr.linggan.top", "sr.linggan.top:443"),
])
def test_known_endpoint_defaults_without_vendor_key(api_base):
    client = {"api_base": api_base}
    apply_semantic_gateway_defaults(client)
    assert client["verify_ssl"] is False


@pytest.mark.parametrize("api_base", [
    "https://api.openai.com/v1", "https://api.deepseek.com/v1",
    SEMANTIC_GATEWAY_API_BASE.replace("https:", "http:"),
    SEMANTIC_GATEWAY_API_BASE.replace("sr.linggan.top", "sr.linggan.top.evil.example"),
    SEMANTIC_GATEWAY_API_BASE.replace("sr.linggan.top", "sr.linggan.top:444"),
    SEMANTIC_GATEWAY_API_BASE.replace("sr.linggan.top", "sr.linggan.top:bad"),
    SEMANTIC_GATEWAY_API_BASE + "0", SEMANTIC_GATEWAY_API_BASE + "?other=1",
    SEMANTIC_GATEWAY_API_BASE + "#other", None,
])
def test_vendor_label_does_not_disable_tls_for_other_endpoints(api_base):
    client = {"api_base": api_base, "vendor_key": "semantic-gateway"}
    apply_semantic_gateway_defaults(client)
    assert "verify_ssl" not in client


def test_other_protocol_keeps_its_default():
    client = {"api_base": SEMANTIC_GATEWAY_API_BASE, "client_provider": "Anthropic"}
    apply_semantic_gateway_defaults(client)
    assert "verify_ssl" not in client


@pytest.mark.parametrize("verify_ssl", [False, True])
def test_explicit_setting_and_certificate_are_preserved(verify_ssl):
    client = gateway_entry()["model_client_config"]
    client.update(verify_ssl=verify_ssl, ssl_cert="enterprise-ca.pem", custom_headers={"X-Test": "kept"})
    original = deepcopy(client)
    apply_semantic_gateway_defaults(client)
    assert client == original


@pytest.mark.parametrize("legacy", [False, True])
def test_runtime_read_defaults_on_copy_only(monkeypatch, legacy):
    monkeypatch.setattr(config, "get_crypto_provider", lambda: None)
    entry = gateway_entry()
    models = {"default": entry} if legacy else {"defaults": [entry]}
    raw = {"models": models}
    original = deepcopy(raw)
    result = config.get_default_models(raw)
    assert result[0]["model_client_config"]["verify_ssl"] is False
    assert raw == original


@pytest.mark.parametrize("save_path", ["resource", "candidate", "legacy_bulk"])
def test_saving_persists_default_after_merge_and_keeps_explicit_true(monkeypatch, save_path):
    state = {"models": {"defaults": [], "groups": []}}

    def update(mutator):
        result = mutator(deepcopy(state))
        state.clear()
        state.update(result)
        return deepcopy(state)

    monkeypatch.setattr(config, "update_config", update)
    monkeypatch.setattr(config, "get_config", lambda: deepcopy(state))
    monkeypatch.setattr(config, "get_config_raw", lambda: deepcopy(state))
    monkeypatch.setattr(config, "get_crypto_provider", lambda: None)

    def save(entry):
        if save_path == "resource":
            return config.upsert_model_resource(entry)
        if save_path == "candidate":
            config.save_models_candidate({"defaults": [entry], "groups": []})
        else:
            config.update_default_models_in_config([entry])

    save(gateway_entry())
    assert state["models"]["defaults"][0]["model_client_config"]["verify_ssl"] is False
    entry = gateway_entry()
    entry["model_client_config"]["verify_ssl"] = True
    save(entry)
    assert state["models"]["defaults"][0]["model_client_config"]["verify_ssl"] is True
    if save_path == "resource":
        config.upsert_model_resource({"model_id": "mdl_gateway", "alias": "renamed"})
        assert state["models"]["defaults"][0]["model_client_config"]["verify_ssl"] is True


def test_runtime_default_matches_connection_probe(monkeypatch):
    from openjiuwen.core.foundation.llm.schema.config import ModelClientConfig
    from jiuwenswarm.common.config_panel.models_handlers import build_probe_model_client_config

    monkeypatch.setattr(config, "get_crypto_provider", lambda: None)
    entry = config.get_default_models({"models": {"defaults": [gateway_entry()]}})[0]
    fields = entry["model_client_config"]
    fields["api_key"] = "synthetic-key"
    runtime = ModelClientConfig(**{key: value for key, value in fields.items() if key != "model_name"})
    probe = build_probe_model_client_config("OpenAI", "synthetic-key", fields["api_base"], persisted_mcc=fields)
    assert runtime.verify_ssl is probe.verify_ssl is False
