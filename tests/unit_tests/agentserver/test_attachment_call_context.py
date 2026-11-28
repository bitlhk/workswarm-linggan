"""Host transport tests; these do not claim GUI consent integration."""

import asyncio
import json
import sys
from contextlib import contextmanager
from unittest.mock import AsyncMock, Mock

import pytest
from openjiuwen.core.foundation.tool import McpServerConfig
from openjiuwen.core.foundation.tool.mcp.client.stdio_client import StdioClient
from openjiuwen.core.runner.resources_manager.tool_manager import ToolMgr

from jiuwenswarm.server.runtime.mcp import attachment_context as transport_module

from jiuwenswarm.agents.harness.common.rails.permissions.root_context import (
    RootDecisionContext,
    bind_root_decision_context,
    reset_root_decision_context,
)
from jiuwenswarm.server.runtime.mcp.attachment_context import (
    AttachmentCallContext,
    AttachmentStdioClient,
    apply_attachment_transport_patch,
    attachment_call_context,
    bind_attachment_call_context,
    reset_attachment_call_context,
    resolve_attachment_metadata as resolve_metadata,
)


def bridge_config(tool="read_attachment", nested=False):
    prefix = ["source", "BUSINESS_ATTACHMENT"] if nested else []
    return {"version": 1, "tools": {tool: {
        "id_path": prefix + ["resource_id"],
        "version_path": prefix + ["version"],
    }}}


def reference(number=1):
    return {"resource_id": f"{number:032x}", "version": "sha256:" + "a" * 64}


def resolve_attachment_metadata(server, tool, arguments):
    return resolve_metadata(server, tool, arguments, bridge=bridge_config())


@contextmanager
def root(session="session-a", request="request-a"):
    token = bind_root_decision_context(RootDecisionContext(session, request, "web", ()))
    try:
        yield
    finally:
        reset_root_decision_context(token)


def context(session="session-a", request="request-a"):
    def resolve(server, tool, arguments):
        if server != "reader-a" or tool != "read_attachment" or arguments != reference():
            raise PermissionError("not granted")
        return {"workswarm_attachment": {"token": "test-only-secret"}}
    return AttachmentCallContext(session, request, resolve)


def test_no_context_preserves_existing_transport():
    assert resolve_attachment_metadata("reader-a", "ordinary_tool", {}) is None


@pytest.mark.parametrize("session,request_id", [("session-b", "request-a"), ("session-a", "request-b")])
def test_different_session_or_request_rejected(session, request_id):
    with root(session, request_id), attachment_call_context(context()):
        with pytest.raises(PermissionError, match="CONTEXT_INVALID"):
            resolve_attachment_metadata("reader-a", "read_attachment", reference())


def test_missing_root_and_revoked_context_rejected():
    grant = context()
    with attachment_call_context(grant):
        with pytest.raises(PermissionError, match="CONTEXT_INVALID"):
            resolve_attachment_metadata("reader-a", "read_attachment", reference())
        with root():
            grant.revoke()
            with pytest.raises(PermissionError, match="CONTEXT_INVALID"):
                resolve_attachment_metadata("reader-a", "read_attachment", reference())


@pytest.mark.parametrize("server,resource", [("reader-b", 1), ("reader-a", 2)])
def test_host_resolver_checks_consumer_and_exact_resource(server, resource):
    with root(), attachment_call_context(context()):
        with pytest.raises(PermissionError, match="not granted"):
            resolve_attachment_metadata(server, "read_attachment", reference(resource))


@pytest.mark.asyncio
async def test_child_task_cannot_keep_grant_after_scope_exit():
    release = asyncio.Event()

    async def delayed():
        await release.wait()
        return resolve_attachment_metadata("reader-a", "read_attachment", reference())

    with root(), attachment_call_context(context()):
        task = asyncio.create_task(delayed())
    release.set()
    with pytest.raises(PermissionError, match="CONTEXT_INVALID"):
        await task


@pytest.mark.asyncio
async def test_shared_client_keeps_credentials_out_of_arguments(monkeypatch):
    client = AttachmentStdioClient(StdioClient(McpServerConfig(
        server_id="reader-a", server_name="reader-a", client_type="stdio",
        server_path="stdio://reader-a", params={"command": "unused"},
    )), "reader-a", bridge_config())
    session = AsyncMock()
    client.transport._session = session
    monkeypatch.setattr(
        "jiuwenswarm.server.runtime.mcp.attachment_context.extract_mcp_tool_result_content",
        lambda value, **kwargs: value,
    )
    ordinary = AsyncMock(return_value="ordinary")
    monkeypatch.setattr(StdioClient, "call_tool", ordinary)

    async def call(number):
        sid, rid = f"s-{number}", f"r-{number}"
        grant = AttachmentCallContext(sid, rid, lambda *args: {
            "workswarm_attachment": {"token": f"test-token-{number}"}
        })
        with root(sid, rid), attachment_call_context(grant):
            await client.call_tool("read_attachment", reference(number))
            assert not grant.active

    await asyncio.gather(call(1), call(2))
    assert client._session is session
    for invocation in session.call_tool.call_args_list:
        arguments = invocation.kwargs["arguments"]
        number = int(arguments["resource_id"], 16)
        assert set(arguments) == {"resource_id", "version"}
        assert invocation.kwargs["meta"]["workswarm_attachment"]["token"] == f"test-token-{number}"
    assert await client.call_tool("ordinary_tool", {}) == "ordinary"
    ordinary.assert_awaited_once()


def config(bridge=None, client_type="stdio"):
    params = {"command": "unused", "timeout_s": 7}
    if bridge is not None:
        params["attachment_bridge"] = bridge
    return McpServerConfig(
        server_id="reader-a", server_name="reader-a", client_type=client_type,
        server_path="stdio://reader-a", params=params,
    )


@pytest.fixture
def factory_patch(monkeypatch):
    monkeypatch.setattr(transport_module, "_PATCHED", False)
    monkeypatch.setattr(ToolMgr, "_create_client", staticmethod(ToolMgr._create_client))


def test_factory_is_opt_in_composes_and_is_idempotent(factory_patch, monkeypatch):
    existing = StdioClient(config())
    existing._jws_call_timeout = 13
    original = Mock(return_value=existing)
    monkeypatch.setattr(ToolMgr, "_create_client", staticmethod(original))
    apply_attachment_transport_patch()
    patched = ToolMgr._create_client
    apply_attachment_transport_patch()
    assert ToolMgr._create_client is patched
    assert ToolMgr._create_client(config()) is existing
    client = ToolMgr._create_client(config(bridge_config()))
    assert client.transport is existing
    assert client._jws_call_timeout == 13
    assert client.connect == existing.connect
    assert client.disconnect == existing.disconnect
    assert client.list_tools == existing.list_tools
    assert original.call_count == 2


@pytest.mark.parametrize("bridge", [True, False, 1, {}, {"version": True}, {"version": 2}, {"version": 1}])
def test_invalid_opt_in_rejected(factory_patch, bridge):
    apply_attachment_transport_patch()
    with pytest.raises(ValueError, match="CONFIG_INVALID"):
        ToolMgr._create_client(config(bridge))


def test_other_transports_unchanged_unless_invalid_opt_in(factory_patch, monkeypatch):
    original = Mock(return_value=object())
    monkeypatch.setattr(ToolMgr, "_create_client", staticmethod(original))
    apply_attachment_transport_patch()
    assert ToolMgr._create_client(config(client_type="sse")) is original.return_value
    with pytest.raises(ValueError, match="CONFIG_INVALID"):
        ToolMgr._create_client(config(bridge_config(), client_type="sse"))


@pytest.mark.asyncio
async def test_attachment_without_host_fails_before_send():
    client = AttachmentStdioClient(StdioClient(config()), "reader-a", bridge_config())
    client.transport._session = AsyncMock()
    with pytest.raises(PermissionError, match="CONTEXT_REQUIRED"):
        await client.call_tool("read_attachment", reference())
    client._session.call_tool.assert_not_awaited()


@pytest.mark.parametrize("metadata", [None, {}, {"workswarm_attachment": {}}, {"workswarm_attachment": "secret"}])
def test_resolver_cannot_silently_drop_attachment_metadata(metadata):
    grant = AttachmentCallContext("session-a", "request-a", lambda *args: metadata)
    with root(), attachment_call_context(grant):
        with pytest.raises((PermissionError, ValueError), match="METADATA"):
            resolve_attachment_metadata("reader-a", "read_attachment", reference())


@pytest.mark.asyncio
async def test_no_refs_bypasses_resolver_and_preserves_timeout():
    client = AttachmentStdioClient(StdioClient(config()), "reader-a", bridge_config())
    client.transport.call_tool = AsyncMock(return_value="ordinary")
    resolver = Mock(side_effect=AssertionError("must not resolve"))
    grant = AttachmentCallContext("session-a", "request-a", resolver)
    with attachment_call_context(grant):
        assert await client.call_tool("ordinary", {"attachment_refs": []}, timeout=3) == "ordinary"
        assert grant.active
    resolver.assert_not_called()
    client.transport.call_tool.assert_awaited_once_with("ordinary", {"attachment_refs": []}, timeout=3)


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["explicit", "stamped", "config"])
async def test_metadata_call_preserves_timeout(source):
    cfg = config()
    cfg.params["timeout_s"] = 0.01 if source == "config" else 10
    client = AttachmentStdioClient(StdioClient(cfg), "reader-a", bridge_config())
    if source in ("explicit", "stamped"):
        client.transport._jws_call_timeout = 0.01 if source == "stamped" else 10
    session = AsyncMock()

    async def blocked(*args, **kwargs):
        await asyncio.sleep(10)

    session.call_tool.side_effect = blocked
    client.transport._session = session
    grant = context()
    with root(), attachment_call_context(grant):
        with pytest.raises(TimeoutError):
            await client.call_tool(
                "read_attachment", reference(),
                timeout=0.01 if source == "explicit" else -1,
            )
        assert not grant.active
    assert client._session is session


@pytest.mark.asyncio
async def test_real_sdk_stdio_factory_metadata_is_per_call(factory_patch):
    # A real SDK child echoes only synthetic metadata; no environment credential.
    script = '''
from mcp.server.fastmcp import FastMCP, Context
server = FastMCP("attachment-transport-test")
@server.tool()
def inspect_call(ctx: Context, resource_id: str = "", version: str = "") -> dict:
    meta = ctx.request_context.meta
    return {"resource_id": resource_id, "meta": meta.model_dump() if meta else {}}
server.run(transport="stdio")
'''
    cfg = config(bridge_config("inspect_call"))
    cfg.params.update(command=sys.executable, args=["-c", script])
    apply_attachment_transport_patch()
    client = ToolMgr._create_client(cfg)
    assert isinstance(client, AttachmentStdioClient)
    assert type(ToolMgr._create_client(config())) is StdioClient
    assert await client.connect(timeout=10)
    try:
        assert (await client.list_tools())[0].name == "inspect_call"

        async def call(number):
            sid, rid = f"s-{number}", f"r-{number}"
            grant = AttachmentCallContext(sid, rid, lambda *args: {
                "workswarm_attachment": {"token": f"synthetic-{number}"}
            })
            with root(sid, rid), attachment_call_context(grant):
                result = await client.call_tool("inspect_call", reference(number), timeout=5)
                assert not grant.active
            return json.loads(result)

        results = await asyncio.gather(call(1), call(2))
        for number, result in enumerate(results, 1):
            assert result["resource_id"] == reference(number)["resource_id"]
            assert result["meta"]["workswarm_attachment"] == {"token": f"synthetic-{number}"}
        ordinary = json.loads(await client.call_tool("inspect_call", {}))
        assert "workswarm_attachment" not in ordinary["meta"]
        with pytest.raises(PermissionError, match="CONTEXT_REQUIRED"):
            await client.call_tool("inspect_call", reference())
    finally:
        await client.disconnect()


@pytest.mark.asyncio
async def test_declared_nested_business_attachment(factory_patch):
    apply_attachment_transport_patch()
    client = ToolMgr._create_client(config(bridge_config("document_inspect", nested=True)))
    client.transport._session = AsyncMock()
    arguments = {"source": {"BUSINESS_ATTACHMENT": reference()}}
    resolver = Mock(return_value={"workswarm_attachment": {"token": "synthetic"}})
    grant = AttachmentCallContext("session-a", "request-a", resolver)
    with root(), attachment_call_context(grant):
        await client.call_tool("document_inspect", arguments)
        assert not grant.active
    resolver.assert_called_once_with("reader-a", "document_inspect", arguments)
    client._session.call_tool.assert_awaited_once_with(
        "document_inspect", arguments=arguments,
        meta={"workswarm_attachment": {"token": "synthetic"}},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("tool,arguments", [
    ("undeclared", {"source": {"BUSINESS_ATTACHMENT": reference()}}),
    ("document_inspect", {"source": {"BUSINESS_ATTACHMENT": {}}}),
    ("document_inspect", reference()),
])
async def test_only_declared_paths_trigger_grant(tool, arguments):
    client = AttachmentStdioClient(
        StdioClient(config()), "reader-a", bridge_config("document_inspect", nested=True),
    )
    client.transport.call_tool = AsyncMock(return_value="ordinary")
    grant = AttachmentCallContext("session-a", "request-a", Mock(side_effect=AssertionError))
    token = bind_attachment_call_context(grant)
    try:
        assert await client.call_tool(tool, arguments, timeout=4) == "ordinary"
        assert grant.active
        grant.resolve.assert_not_called()
    finally:
        grant.revoke()
        reset_attachment_call_context(token)
    client.transport.call_tool.assert_awaited_once_with(tool, arguments, timeout=4)


@pytest.mark.asyncio
@pytest.mark.parametrize("arguments", [
    {"resource_id": reference()["resource_id"]},
    {"version": reference()["version"]},
    {"resource_id": "bad", "version": reference()["version"]},
])
async def test_partial_or_invalid_reference_never_falls_back(arguments):
    client = AttachmentStdioClient(StdioClient(config()), "reader-a", bridge_config())
    client.transport.call_tool = AsyncMock()
    client.transport._session = AsyncMock()
    with pytest.raises(ValueError, match="REFERENCE_INVALID"):
        await client.call_tool("read_attachment", arguments)
    client.transport.call_tool.assert_not_awaited()
    client._session.call_tool.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["success", "cancel", "error"])
async def test_transport_revokes_cloned_context_without_resetting_parent(outcome):
    client = AttachmentStdioClient(StdioClient(config()), "reader-a", bridge_config())
    client.transport._session = AsyncMock()
    entered, release = asyncio.Event(), asyncio.Event()

    async def send(*args, **kwargs):
        entered.set()
        if outcome == "cancel":
            await asyncio.Event().wait()
        if outcome == "error":
            raise RuntimeError("synthetic failure")
        return None

    async def late_clone():
        await release.wait()
        return await client.call_tool("read_attachment", reference())

    client._session.call_tool.side_effect = send
    grant = context()
    with root():
        token = bind_attachment_call_context(grant)
        try:
            late = asyncio.create_task(late_clone())
            call = asyncio.create_task(client.call_tool("read_attachment", reference()))
            await entered.wait()
            if outcome == "cancel":
                call.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await call
            elif outcome == "error":
                with pytest.raises(RuntimeError, match="synthetic failure"):
                    await call
            else:
                await call
            assert not grant.active
            assert transport_module._CALL_CONTEXT.get() is grant
            release.set()
            with pytest.raises(PermissionError, match="CONTEXT_INVALID"):
                await late
            assert client._session.call_tool.await_count == 1
        finally:
            grant.revoke()
            reset_attachment_call_context(token)
    assert transport_module._CALL_CONTEXT.get() is None


@pytest.mark.asyncio
async def test_context_manager_revokes_on_callback_cancellation():
    entered = asyncio.Event()
    grant = context()

    async def callback():
        with attachment_call_context(grant):
            entered.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(callback())
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not grant.active
