"""Package-owned MCP identities participate in the same attachment boundary."""
from types import SimpleNamespace
import pytest
from jiuwenswarm.server.runtime.agent_adapter.interface_deep import JiuWenSwarmDeepAdapter


def adapter():
    value = object.__new__(JiuWenSwarmDeepAdapter)
    value._registered_mcp_servers = {}
    value._instance = SimpleNamespace(deep_config=SimpleNamespace(mcps=[]))
    return value


def test_package_config_tracks_load_unload_without_mutating_registry():
    value = adapter()
    server = SimpleNamespace(server_id="plugin-reader", params={"attachment_bridge": {"version": 1}})
    value._instance.deep_config.mcps.append(server)
    assert value._attachment_mcp_configs() == {"plugin-reader": server}
    assert value._registered_mcp_servers == {}
    value._instance.deep_config.mcps.clear()
    assert value._attachment_mcp_configs() == {}


def test_conflicting_package_identity_fails_closed():
    value = adapter()
    value._registered_mcp_servers["same"] = SimpleNamespace(server_id="same", params={"command": "a"})
    value._instance.deep_config.mcps = [SimpleNamespace(server_id="same", params={"command": "b"})]
    with pytest.raises(ValueError, match="IDENTITY_CONFLICT"):
        value._attachment_mcp_configs()


def test_package_bridge_enables_trusted_dispatch_context():
    value = adapter()
    value._enable_auto_permission = False
    value._instance.deep_config.mcps = [SimpleNamespace(server_id="reader", params={"attachment_bridge": {"version": 1}})]
    value._with_root_context = lambda request, inputs, **kwargs: {**inputs, "host_context": True}
    assert value._permission_inputs_for_dispatch(None, {}, None) == {"host_context": True}
    value._instance.deep_config.mcps.clear()
    assert value._permission_inputs_for_dispatch(None, {}, None) == {}
