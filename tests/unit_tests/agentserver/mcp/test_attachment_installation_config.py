"""Attachment opt-in survives package installation and persisted connections."""

import json
import sys

import pytest

from jiuwenswarm.common.mcp_config import build_mcp_server_config
from jiuwenswarm.server.runtime.mcp import registry, state_store
from tests.unit_tests.agentserver.mcp.manifest_helpers import write_manifest


def bridge():
    return {"version": 1, "tools": {"document_inspect": {
        "id_path": ["source", "attachment_id"],
        "version_path": ["source", "version"],
    }}}


def stdio_entry():
    return {"transport": "stdio", "command": sys.executable, "args": ["reader.py"],
            "timeout_s": 17, "env": {"SYNTHETIC_SETTING": "unchanged"}}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "get_workspace_dir", lambda: tmp_path)
    monkeypatch.setattr(state_store, "get_workspace_dir", lambda: tmp_path)
    # No bundled skills or credentials are involved in these package fixtures.
    monkeypatch.setattr(registry, "_install_bundled_skills_safe", lambda name: [])
    from jiuwenswarm.server.runtime.mcp import credential
    monkeypatch.setattr(credential, "detect_credential_kind", lambda name: "none")
    return tmp_path


def write_package(workspace, source, root="mcp_hub", integration="stdio-mcp"):
    package = workspace / "mcp" / root / "attachment-reader"
    package.mkdir(parents=True, exist_ok=True)
    write_manifest(package, integration)
    (package / "mcp.json").write_text(
        json.dumps({"mcpServers": {"attachment-reader": source}}), encoding="utf-8",
    )
    return package


@pytest.mark.parametrize("root", ["mcp_hub", "mcp_builtins"])
@pytest.mark.parametrize("opt_in", [True, False])
def test_real_package_source_to_record_to_runtime_config(workspace, root, opt_in):
    source = {"command": sys.executable, "args": ["reader.py"], "timeout": 17,
              "env": {"SYNTHETIC_SETTING": "unchanged"}}
    if opt_in:
        source["attachment_bridge"] = bridge()
    write_package(workspace, source, root)
    converted = registry.build_config_entry("attachment-reader")
    connected = registry.connect_mcp("attachment-reader")
    record = state_store.get_mcp_record("attachment-reader")
    persisted = json.loads((workspace / "mcp" / "state.json").read_text())["mcp"]["attachment-reader"]
    entry = state_store.record_to_mcp_entry("attachment-reader", persisted)
    cfg = build_mcp_server_config(entry, server_id_scope="jiuwenswarm")
    assert cfg is not None and cfg.client_type == "stdio"
    for value in (converted, connected, record, persisted, entry, cfg.params):
        if opt_in:
            assert value["attachment_bridge"] == bridge()
        else:
            assert "attachment_bridge" not in value
    assert cfg.params["timeout_s"] == 17
    assert cfg.params["args"] == ["reader.py"]
    assert cfg.params["env"] == source["env"]
    assert record["state"] == "connecting"


def test_custom_registration_connect_and_removed_option(workspace):
    original = dict(stdio_entry(), attachment_bridge=bridge())
    registered = registry.register_custom_mcp("custom-reader", original)
    connected = registry.connect_mcp("custom-reader")
    record = state_store.get_mcp_record("custom-reader")
    entry = state_store.record_to_mcp_entry("custom-reader", record)
    cfg = build_mcp_server_config(entry, server_id_scope="jiuwenswarm")
    for value in (registered, connected, record, entry, cfg.params):
        assert value["attachment_bridge"] == bridge()
    state_store.set_mcp_state("custom-reader", state="connected")
    assert state_store.get_mcp_record("custom-reader")["attachment_bridge"] == bridge()
    updated = registry.register_custom_mcp("custom-reader", stdio_entry())
    assert updated["was_connected"]
    connected = registry.connect_mcp("custom-reader")
    record = state_store.get_mcp_record("custom-reader")
    entry = state_store.record_to_mcp_entry("custom-reader", record)
    new_cfg = build_mcp_server_config(entry, server_id_scope="jiuwenswarm")
    for value in (updated, connected, record, entry, new_cfg.params):
        assert "attachment_bridge" not in value
    assert new_cfg.server_id != cfg.server_id


def test_package_update_removes_stale_opt_in(workspace):
    source = {"command": sys.executable, "args": [], "attachment_bridge": bridge()}
    write_package(workspace, source)
    registry.connect_mcp("attachment-reader")
    del source["attachment_bridge"]
    write_package(workspace, source)
    assert "attachment_bridge" not in registry.connect_mcp("attachment-reader")
    assert "attachment_bridge" not in state_store.get_mcp_record("attachment-reader")


@pytest.mark.parametrize("value", [None, True, {"version": 1}, {"version": 1, "tools": {}}])
def test_invalid_contract_rejected_at_each_boundary(workspace, value):
    source = dict(stdio_entry(), attachment_bridge=value)
    write_package(workspace, source)
    with pytest.raises(ValueError, match="ATTACHMENT_BRIDGE_CONFIG_INVALID"):
        registry.build_config_entry("attachment-reader")
    with pytest.raises(ValueError, match="ATTACHMENT_BRIDGE_CONFIG_INVALID"):
        registry.register_custom_mcp("custom-reader", source)
    with pytest.raises(ValueError, match="ATTACHMENT_BRIDGE_CONFIG_INVALID"):
        state_store.upsert_mcp_record("custom-reader", source)
    with pytest.raises(ValueError, match="ATTACHMENT_BRIDGE_CONFIG_INVALID"):
        state_store.record_to_mcp_entry("custom-reader", source)
    assert state_store.get_mcp_record("custom-reader") is None


@pytest.mark.parametrize("transport", ["sse", "streamable-http"])
def test_remote_transport_cannot_opt_in(workspace, transport):
    source = {"type": transport, "transport": transport,
              "url": "https://example.invalid/mcp", "attachment_bridge": bridge()}
    write_package(workspace, source, integration="remote-mcp")
    with pytest.raises(ValueError, match="ATTACHMENT_BRIDGE_CONFIG_INVALID"):
        registry.build_config_entry("attachment-reader")
    with pytest.raises(ValueError, match="ATTACHMENT_BRIDGE_CONFIG_INVALID"):
        registry.register_custom_mcp("custom-reader", source)
    with pytest.raises(ValueError, match="ATTACHMENT_BRIDGE_CONFIG_INVALID"):
        state_store.upsert_mcp_record("custom-reader", source)
    with pytest.raises(ValueError, match="ATTACHMENT_BRIDGE_CONFIG_INVALID"):
        state_store.record_to_mcp_entry("custom-reader", source)


def test_invalid_update_preserves_previous_record(workspace):
    state_store.upsert_mcp_record("custom-reader", dict(stdio_entry(), attachment_bridge=bridge()))
    before = state_store.get_mcp_record("custom-reader")
    with pytest.raises(ValueError, match="ATTACHMENT_BRIDGE_CONFIG_INVALID"):
        state_store.upsert_mcp_record("custom-reader", dict(stdio_entry(), attachment_bridge=None))
    assert state_store.get_mcp_record("custom-reader") == before


@pytest.mark.parametrize("transport,contract", [("stdio", None), ("sse", bridge())])
def test_custom_connect_revalidates_persisted_contract(workspace, transport, contract):
    path = workspace / "mcp" / "state.json"
    path.parent.mkdir(parents=True)
    record = dict(stdio_entry(), state="registered", transport=transport, attachment_bridge=contract)
    path.write_text(json.dumps({"version": 1, "mcp": {"custom-reader": record}}))
    with pytest.raises(ValueError, match="ATTACHMENT_BRIDGE_CONFIG_INVALID"):
        registry.connect_mcp("custom-reader")
    assert state_store.get_mcp_record("custom-reader")["state"] == "registered"


def test_contract_copies_do_not_share_mutable_paths(workspace):
    source = dict(stdio_entry(), attachment_bridge=bridge())
    state_store.upsert_mcp_record("custom-reader", source)
    source["attachment_bridge"]["tools"].clear()
    record = state_store.get_mcp_record("custom-reader")
    entry = state_store.record_to_mcp_entry("custom-reader", record)
    entry["attachment_bridge"]["tools"].clear()
    assert record["attachment_bridge"] == bridge()
