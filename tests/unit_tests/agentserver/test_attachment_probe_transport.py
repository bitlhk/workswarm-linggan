"""Cold probe factory installation and fail-closed legacy cache handling."""

import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from openjiuwen.core.foundation.tool import McpServerConfig, McpToolCard
from openjiuwen.core.foundation.tool.mcp.client.stdio_client import StdioClient
from openjiuwen.core.runner import Runner
from openjiuwen.core.runner.resources_manager.tool_manager import ToolMgr

from jiuwenswarm.common import mcp_config
from jiuwenswarm.server.runtime.mcp import attachment_context as attachments


@pytest.fixture
def probe(monkeypatch):
    cfg = McpServerConfig(
        server_id="probe-reader", server_name="probe-reader", client_type="stdio",
        server_path="stdio://probe-reader", params={"command": sys.executable,
            "attachment_bridge": {"version": 1, "tools": {"read_attachment": {
                "id_path": ["id"], "version_path": ["version"],
            }}},
        },
    )
    manager = ToolMgr()

    async def add(config, *, tag):
        assert tag == "mcp.probe"
        await manager.add_tool_server(config)
        return True

    resource_mgr = SimpleNamespace(
        _resource_registry=SimpleNamespace(tool=lambda: manager),
        add_mcp_server=AsyncMock(side_effect=add),
    )
    monkeypatch.setattr(Runner, "resource_mgr", resource_mgr)
    monkeypatch.setattr(attachments, "_PATCHED", False)
    monkeypatch.setattr(ToolMgr, "_create_client", staticmethod(lambda config: StdioClient(config)))
    monkeypatch.setattr(StdioClient, "connect", AsyncMock(return_value=True))
    monkeypatch.setattr(StdioClient, "disconnect", AsyncMock(return_value=True))
    monkeypatch.setattr(StdioClient, "list_tools", AsyncMock(return_value=[
        McpToolCard(name="read_attachment", server_name="probe-reader", description="synthetic"),
    ]))
    monkeypatch.setattr(mcp_config, "get_mcp_server_config", lambda name: {"name": name})
    monkeypatch.setattr(mcp_config, "build_mcp_server_config", lambda *args, **kwargs: cfg)
    monkeypatch.setattr(mcp_config, "_credential_store", lambda: SimpleNamespace(get_all=lambda name: {}))
    monkeypatch.setattr(mcp_config, "preflight_mcp_server_reachable", AsyncMock(return_value=(True, "")))
    return cfg, manager, resource_mgr


@pytest.mark.asyncio
async def test_first_probe_installs_hook_and_reuses_wrapped_cache(probe):
    cfg, manager, resource_mgr = probe
    assert not attachments._PATCHED
    assert await mcp_config.probe_mcp_live_connection(cfg.server_name) == (True, "")
    client = manager.get_mcp_client(cfg.server_id)
    assert isinstance(client, attachments.AttachmentStdioClient)
    tool = manager._tools[manager.get_mcp_tool_ids(cfg.server_id)[0]]
    assert tool._mcp_client is client
    assert await mcp_config.probe_mcp_live_connection(cfg.server_name) == (True, "")
    assert manager.get_mcp_client(cfg.server_id) is client
    StdioClient.connect.assert_awaited_once()
    assert resource_mgr.add_mcp_server.await_count == 2


@pytest.mark.asyncio
async def test_cached_raw_client_rejected_without_cross_task_teardown(probe):
    cfg, manager, resource_mgr = probe
    await manager.add_tool_server(cfg)
    raw = manager.get_mcp_client(cfg.server_id)
    assert type(raw) is StdioClient
    ok, reason = await mcp_config.probe_mcp_live_connection(cfg.server_name)
    assert not ok and "ATTACHMENT_TRANSPORT_RECONNECT_REQUIRED" in reason
    resource_mgr.add_mcp_server.assert_not_awaited()
    StdioClient.disconnect.assert_not_awaited()
    assert manager.get_mcp_client(cfg.server_id) is raw
    # Reconnection through the existing lifecycle rebuilds both client and tools.
    await manager.remove_tool_server(cfg.server_id)
    assert await mcp_config.probe_mcp_live_connection(cfg.server_name) == (True, "")
    assert isinstance(manager.get_mcp_client(cfg.server_id), attachments.AttachmentStdioClient)


@pytest.mark.asyncio
async def test_cached_wrapper_with_old_contract_rejected(probe):
    cfg, manager, resource_mgr = probe
    attachments.apply_attachment_transport_patch()
    await manager.add_tool_server(cfg)
    cfg.params["attachment_bridge"]["tools"]["read_attachment"]["id_path"] = ["new_id"]
    ok, reason = await mcp_config.probe_mcp_live_connection(cfg.server_name)
    assert not ok and "RECONNECT_REQUIRED" in reason
    resource_mgr.add_mcp_server.assert_not_awaited()


@pytest.mark.asyncio
async def test_ordinary_cached_client_unchanged(probe):
    cfg, manager, resource_mgr = probe
    del cfg.params["attachment_bridge"]
    await manager.add_tool_server(cfg)
    raw = manager.get_mcp_client(cfg.server_id)
    assert await mcp_config.probe_mcp_live_connection(cfg.server_name) == (True, "")
    assert manager.get_mcp_client(cfg.server_id) is raw
    StdioClient.connect.assert_awaited_once()


@pytest.mark.asyncio
async def test_post_registration_check_rejects_racing_raw_client(probe):
    cfg, manager, resource_mgr = probe

    async def race(config, *, tag):
        # Model a registration which captured the old factory before installation.
        manager._mcp_server_resources[config.server_id] = SimpleNamespace(client=StdioClient(config))
        return True

    resource_mgr.add_mcp_server.side_effect = race
    ok, reason = await mcp_config.probe_mcp_live_connection(cfg.server_name)
    assert not ok and "RECONNECT_REQUIRED" in reason
    StdioClient.disconnect.assert_not_awaited()


@pytest.mark.asyncio
async def test_uninspectable_opt_in_cache_fails_closed(probe):
    cfg, manager, resource_mgr = probe
    resource_mgr._resource_registry = None
    ok, reason = await mcp_config.probe_mcp_live_connection(cfg.server_name)
    assert not ok and "CACHE_UNAVAILABLE" in reason
    resource_mgr.add_mcp_server.assert_not_awaited()
