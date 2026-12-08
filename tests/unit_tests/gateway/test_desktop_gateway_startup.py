# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Exercise the desktop adapter with the native file store and migration."""

import builtins
from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from agent_gateway import cron
from agent_gateway.application.optional_channels import OptionalChannels
from agent_gateway.common import remote_model_catalog
from agent_gateway.common.model_migration import migrate_legacy_cron_selections
from agent_gateway.runtime.cron.store import FileCronJobStore
from jiuwenswarm.channels.desktop import gateway_startup


def configure_adapter(monkeypatch, store):
    factory = AsyncMock(return_value=store)
    fetch = AsyncMock(return_value=[{"model_id": "m1", "model_name": "Auto-sr"}])
    monkeypatch.setattr(cron, "create_gateway_cron_store", factory)
    monkeypatch.setattr(remote_model_catalog, "fetch_agent_model_rows", fetch)
    monkeypatch.setattr(OptionalChannels, "_should_restart_channel", OptionalChannels._should_restart_channel)
    monkeypatch.setattr(gateway_startup, "_configured", False)
    assert gateway_startup.version("openjiuwen-agent-gateway") == "0.1.1"
    gateway_startup.configure_gateway_startup()
    return factory, fetch


@pytest.mark.asyncio
async def test_empty_store_does_not_wait_for_runtime(monkeypatch, tmp_path):
    store = FileCronJobStore(path=tmp_path / "jobs.json")
    factory, fetch = configure_adapter(monkeypatch, store)
    assert await cron.create_gateway_cron_store() is store
    rows = await remote_model_catalog.fetch_agent_model_rows(
        agent_client=object(), channel_id="gateway-cron-migration",
    )
    assert rows == []
    assert await migrate_legacy_cron_selections(
        store, catalog=remote_model_catalog.RemoteModelCatalog(rows), user_id=None, remote_validated=True,
    ) == 0
    factory.assert_awaited_once_with(None)
    fetch.assert_not_awaited()
    assert not store.path.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("needs_migration", [True, False])
async def test_only_legacy_references_fetch_models(monkeypatch, tmp_path, needs_migration):
    store = FileCronJobStore(path=tmp_path / "jobs.json")
    store.path.write_text(json.dumps({"jobs": [{
        "id": "job1", "name": "test", "cron_expr": "0 9 * * *", "description": "test",
        "timezone": "Asia/Shanghai", "targets": "web", "work_mode": "react",
        "model_name": "Auto-sr",
        "model_selection": None if needs_migration else {"type": "model", "id": "m1"},
    }]}), encoding="utf-8")
    _, fetch = configure_adapter(monkeypatch, store)
    await cron.create_gateway_cron_store()
    rows = await remote_model_catalog.fetch_agent_model_rows(
        agent_client=object(), channel_id="gateway-cron-migration",
    )
    assert bool(rows) is needs_migration
    assert fetch.await_count == int(needs_migration)
    if needs_migration:
        assert await migrate_legacy_cron_selections(
            store, catalog=remote_model_catalog.RemoteModelCatalog(rows), user_id=None, remote_validated=True,
        ) == 1
        selection = (await store.list_jobs(strict=True))[0].model_selection
        assert selection["type"] == "model"
        assert selection["id"] == "m1"


@pytest.mark.asyncio
async def test_public_model_queries_still_use_native_catalog(monkeypatch, tmp_path):
    _, fetch = configure_adapter(monkeypatch, FileCronJobStore(path=tmp_path / "jobs.json"))
    await cron.create_gateway_cron_store()
    client = object()
    rows = await remote_model_catalog.fetch_agent_model_rows(
        agent_client=client, user_id="u1", auth_session="session", metadata={"test": True},
    )
    assert rows[0]["model_id"] == "m1"
    fetch.assert_awaited_once_with(
        agent_client=client, session_id=None, user_id="u1", auth_session="session",
        metadata={"test": True}, channel_id="web",
    )


@pytest.mark.asyncio
async def test_unreadable_store_keeps_native_behavior(monkeypatch, tmp_path):
    store = FileCronJobStore(path=tmp_path / "jobs.json")
    store.path.write_text("invalid-json", encoding="utf-8")
    _, fetch = configure_adapter(monkeypatch, store)
    await cron.create_gateway_cron_store()
    await remote_model_catalog.fetch_agent_model_rows(agent_client=object(), channel_id="gateway-cron-migration")
    fetch.assert_awaited_once()


@pytest.mark.asyncio
async def test_non_file_store_is_untouched(monkeypatch):
    _, fetch = configure_adapter(monkeypatch, SimpleNamespace())
    await cron.create_gateway_cron_store()
    await remote_model_catalog.fetch_agent_model_rows(agent_client=object(), channel_id="gateway-cron-migration")
    fetch.assert_awaited_once()


def test_newer_gateway_is_untouched(monkeypatch):
    monkeypatch.setattr(gateway_startup, "_configured", False)
    monkeypatch.setattr(gateway_startup, "version", lambda _name: "0.1.2")
    original = remote_model_catalog.fetch_agent_model_rows
    gateway_startup.configure_gateway_startup()
    assert remote_model_catalog.fetch_agent_model_rows is original


def test_composition_is_idempotent(monkeypatch, tmp_path):
    configure_adapter(monkeypatch, FileCronJobStore(path=tmp_path / "jobs.json"))
    configured = remote_model_catalog.fetch_agent_model_rows
    gateway_startup.configure_gateway_startup()
    assert remote_model_catalog.fetch_agent_model_rows is configured


def test_missing_metadata_keeps_native_startup(monkeypatch):
    def missing_version(_name):
        raise gateway_startup.PackageNotFoundError

    monkeypatch.setattr(gateway_startup, "_configured", False)
    monkeypatch.setattr(gateway_startup, "version", missing_version)
    original = remote_model_catalog.fetch_agent_model_rows
    gateway_startup.configure_gateway_startup()
    assert remote_model_catalog.fetch_agent_model_rows is original


@pytest.mark.asyncio
async def test_disabled_channels_never_enter_sdk_imports(monkeypatch, tmp_path):
    configure_adapter(monkeypatch, FileCronJobStore(path=tmp_path / "jobs.json"))
    host = OptionalChannels.__new__(OptionalChannels)
    host._last_channels_conf = {}
    host._channel_manager = SimpleNamespace(pop_channel_restart_pending=lambda: set())
    host._schedule_agent_prewarm_sync = Mock()
    config = {name: {"enabled": False} for name in gateway_startup._MESSAGE_CHANNELS}
    config["feishu"] = {"apps": [{"enabled": False, "app_id": "test", "app_secret": "test"}]}
    config["xiaoyi"] = {"apps": [{"enabled": False}]}
    config["dingtalk"] = {"apps": []}
    config["feishu_enterprise"] = {"bot1": {"enabled": False}}
    saved = deepcopy(config)
    original_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name.startswith("agent_gateway.channel_manager.im_platforms.") or name == "lark_oapi":
            raise AssertionError(f"Unused SDK imported: {name}")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    await host._apply_channel_config(deepcopy(config))
    assert config == saved
    # Editing another setting on a disabled channel must not load its SDK either.
    updated = deepcopy(config)
    updated["feishu"]["apps"][0]["app_id"] = "changed"
    await host._apply_channel_config(updated)


@pytest.mark.parametrize("channel", sorted(gateway_startup._MESSAGE_CHANNELS))
def test_channel_enable_and_disable_keep_native_lifecycle(monkeypatch, tmp_path, channel):
    configure_adapter(monkeypatch, FileCronJobStore(path=tmp_path / "jobs.json"))
    host = OptionalChannels.__new__(OptionalChannels)
    enabled = {"enabled": True}
    disabled = {"enabled": False}
    if channel == "feishu_enterprise":
        enabled = {"bot1": enabled}
        disabled = {"bot1": disabled}
    assert host._should_restart_channel(channel, {channel: disabled}, {channel: enabled})
    assert host._should_restart_channel(channel, {channel: enabled}, {channel: disabled})
    assert host._should_restart_channel(channel, {channel: enabled}, {})
    assert not host._should_restart_channel(channel, {}, {channel: disabled})


def test_protocol_channels_are_untouched(monkeypatch, tmp_path):
    configure_adapter(monkeypatch, FileCronJobStore(path=tmp_path / "jobs.json"))
    host = OptionalChannels.__new__(OptionalChannels)
    for channel in ("ssh", "web_proxy"):
        assert host._should_restart_channel(channel, {}, {channel: {"enabled": False}})


@pytest.mark.parametrize("channel", ["feishu", "xiaoyi", "dingtalk"])
def test_enabled_app_overrides_legacy_parent_switch(monkeypatch, tmp_path, channel):
    configure_adapter(monkeypatch, FileCronJobStore(path=tmp_path / "jobs.json"))
    host = OptionalChannels.__new__(OptionalChannels)
    config = {channel: {"enabled": False, "apps": [{"enabled": True}]}}
    assert host._should_restart_channel(channel, {}, config)
