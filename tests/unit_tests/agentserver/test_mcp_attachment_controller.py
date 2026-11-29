"""Host ingress tests: no model path or inherited plugin permission is a grant."""

from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from jiuwenswarm.common.mcp_attachment_contract import validate_attachment_bridge, attachment_references
from jiuwenswarm.agents.harness.common.rails.permissions.root_context import (
    RootDecisionContext, bind_root_decision_context, reset_root_decision_context,
)
from jiuwenswarm.server.runtime.attachments.mcp_attachment_controller import McpAttachmentController
from jiuwenswarm.server.runtime.attachments.mcp_attachment_store import HostAttachmentStore


CONFIG = {"version": 1, "tools": {"read": {"id_path": ["resource_id"], "version_path": ["version"]}}}


@contextmanager
def root(session="session", request="request"):
    value = RootDecisionContext(session, request, "web", ())
    token = bind_root_decision_context(value)
    try:
        yield value
    finally:
        reset_root_decision_context(token)


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setattr("jiuwenswarm.enterprise.is_enterprise", lambda: False)
    monkeypatch.setattr("jiuwenswarm.server.runtime.attachments.mcp_attachment_controller.get_user_workspace_dir", lambda: tmp_path)
    configs = {key: SimpleNamespace(server_id=key, server_name=key, params={"attachment_bridge": deepcopy(CONFIG)}) for key in ("reader-a", "reader-b")}
    store = HostAttachmentStore(tmp_path / "sealed")
    controller = McpAttachmentController(lambda: configs, store=store)
    try:
        yield controller, store, configs
    finally:
        controller.close()


def request_for(paths=(), *, user="alice", session="session", query="read my files"):
    return SimpleNamespace(user_id=user, session_id=session, channel_id="web", params={
        "query": query, "files": {"uploaded_documents": [{"path": str(p)} for p in paths]},
    })


def context(ref, server="reader-a", session="session"):
    return SimpleNamespace(
        agent=SimpleNamespace(ability_manager=SimpleNamespace(_resolve_mcp_tool_scope=lambda name: (server, "read"))),
        inputs=SimpleNamespace(tool_name="mcp_reader_read", tool_args={"resource_id": ref["resource_id"], "version": ref["version"]}),
        session=SimpleNamespace(get_session_id=lambda: session),
    )


@pytest.mark.parametrize("serialized", [False, True])
def test_runtime_arguments_preserve_consent_and_transport_binding(host, tmp_path, serialized, caplog):
    controller, store, configs = host
    path = tmp_path / "selected.csv"
    path.write_text("id,value\n1,7\n")
    caplog.set_level("INFO", logger="jiuwenswarm.server.runtime.attachments.mcp_attachment_controller")
    with root() as binding:
        controller.prepare_inputs(request_for([path]), {"query": "read"}, binding, external=True)
        ref = store.descriptors(controller._owners["session"], "session")[0]
        ctx = context(ref)
        original = deepcopy(ctx.inputs.tool_args)
        if serialized:
            ctx.inputs.tool_args = json.dumps(original)
        access = controller.prepare_call(ctx)
        assert access.arguments == original
        assert not controller.is_approved(access)
        with pytest.raises(PermissionError, match="consent_required"):
            controller.metadata(access, access.server_id, access.tool_name, original)
        controller.approve(access)
        assert controller.metadata(access, access.server_id, access.tool_name, original)
        with pytest.raises(PermissionError, match="APPROVED_CALL_MISMATCH"):
            controller.metadata(access, access.server_id, access.tool_name, {**original, "extra": True})
        other = context(ref, server="reader-b")
        other.inputs.tool_args = json.dumps(original) if serialized else original
        assert not controller.is_approved(controller.prepare_call(other))
        with root("other", "other") as other_binding:
            controller.prepare_inputs(request_for(session="other"), {"query": "read"}, other_binding, external=True)
            other_ctx = context(ref, session="other")
            other_ctx.inputs.tool_args = json.dumps(original) if serialized else original
            with pytest.raises(PermissionError, match="NOT_IN_SESSION"):
                controller.prepare_call(other_ctx)
        controller.revoke_session("session")
        with pytest.raises(PermissionError):
            controller.metadata(access, access.server_id, access.tool_name, original)
        stage_logs = "\n".join(record.message for record in caplog.records if record.name.endswith("mcp_attachment_controller"))
        assert "stage=transport outcome=metadata_issued" in stage_logs
        assert path.name not in stage_logs and ref["resource_id"] not in stage_logs
        assert ref["version"] not in stage_logs and path.read_text() not in stage_logs


@pytest.mark.parametrize("arguments", ["not-json", "[]", "null", '"text"', "1", None, [], 0])
def test_invalid_runtime_arguments_are_diagnostic_without_echo(host, arguments):
    controller, _, _ = host
    ctx = context({"resource_id": "a" * 32, "version": "sha256:" + "b" * 64})
    ctx.inputs.tool_args = arguments
    with pytest.raises(ValueError, match="ATTACHMENT_ARGUMENTS_INVALID: stage=decode field=\\$"):
        controller.prepare_call(ctx)


def test_trace_shaped_nested_source_and_workspace_routing(host, tmp_path):
    controller, store, configs = host
    for cfg in configs.values():
        cfg.params["attachment_bridge"] = {"version": 1, "tools": {"read": {
            "id_path": ["source", "attachment_id"], "version_path": ["source", "version"],
        }}}
    path = tmp_path / "selected.csv"
    path.write_text("id,value\n1,7\n")
    with root() as binding:
        controller.prepare_inputs(request_for([path]), {"query": "read"}, binding, external=True)
        ref = store.descriptors(controller._owners["session"], "session")[0]
        ctx = context(ref)
        args = {"request_key": "inspect-01", "format_hint": "CSV", "source": {
            "type": "BUSINESS_ATTACHMENT", "provider_id": "workswarm-attachment-v1",
            "attachment_id": ref["resource_id"], "version": ref["version"],
        }}
        ctx.inputs.tool_args = json.dumps(args)
        assert controller.prepare_call(ctx).arguments == args
        for version in (ref["version"][7:], "UNKNOWN"):
            args["source"]["version"] = version
            ctx.inputs.tool_args = json.dumps(args)
            with pytest.raises(ValueError, match="field=source.version"):
                controller.prepare_call(ctx)
        args["source"]["version"] = "sha256:" + "f" * 64
        ctx.inputs.tool_args = json.dumps(args)
        with pytest.raises(PermissionError, match="VERSION_MISMATCH"):
            controller.prepare_call(ctx)
        args["source"]["version"] = ref["version"]
        args["source"]["attachment_id"] = path.name
        ctx.inputs.tool_args = json.dumps(args)
        with pytest.raises(ValueError, match="field=source.attachment_id"):
            controller.prepare_call(ctx)
        args["source"] = {"type": "WORKSPACE_FILE", "path": path.name,
                          "media_type": "text/csv", "digest_mode": "COMPUTE_AT_INGEST"}
        ctx.inputs.tool_args = json.dumps(args)
        assert controller.prepare_call(ctx) is None
        # Passing this rail does not create a file grant or call metadata.
        assert not store.is_approved(controller._owners["session"], "session", "reader-a", [ref])


def test_multi_directory_upload_does_not_authorize_other_files_or_plugins(host, tmp_path):
    controller, store, configs = host
    files = []
    for folder in ("first", "second"):
        directory = tmp_path / folder
        directory.mkdir()
        path = directory / "report.csv"
        path.write_text(folder)
        files.append(path)
    with root() as binding:
        result = controller.prepare_inputs(request_for(files), {"query": "read"}, binding, external=True)
        user = controller._owners["session"]
        refs = store.descriptors(user, "session")
        assert len(refs) == 2 and refs[0]["resource_id"] != refs[1]["resource_id"]
        assert all(r["filename"] == "report.csv" for r in refs)
        assert "token" not in result["query"] and str(tmp_path) not in result["query"]
        first = controller.prepare_call(context(refs[0]))
        assert not controller.is_approved(first)
        with pytest.raises(PermissionError, match="consent_required"):
            controller.metadata(first, first.server_id, first.tool_name, first.arguments)
        controller.approve(first)
        assert controller.is_approved(first)
        assert not controller.is_approved(controller.prepare_call(context(refs[1])))
        assert not controller.is_approved(controller.prepare_call(context(refs[0], server="reader-b")))
        assert controller.metadata(first, first.server_id, first.tool_name, first.arguments)["workswarm_attachment"]["resources"] == [refs[0]]
        configs.pop("reader-a")
        with pytest.raises(PermissionError, match="PLUGIN_REMOVED"):
            controller.metadata(first, first.server_id, first.tool_name, first.arguments)


def test_cross_user_session_and_model_path_rejected(host, tmp_path):
    controller, store, _ = host
    path = tmp_path / "data.csv"
    path.write_text("one")
    with root() as binding:
        controller.prepare_inputs(request_for([path]), {"query": "read"}, binding, external=True)
        refs = store.descriptors(controller._owners["session"], "session")
        with pytest.raises(PermissionError, match="OWNER_MISMATCH"):
            controller.prepare_inputs(request_for(user="bob"), {"query": "read"}, binding, external=True)
        with pytest.raises(PermissionError, match="SESSION_MISMATCH"):
            controller.prepare_call(context(refs[0], session="other"))
        bad = context(refs[0])
        bad.inputs.tool_args = {"resource_id": str(path), "version": refs[0]["version"]}
        with pytest.raises(ValueError, match="REFERENCE_INVALID"):
            controller.prepare_call(bad)
    with root("other", "other") as binding:
        controller.prepare_inputs(request_for(session="other"), {"query": "read"}, binding, external=True)
        with pytest.raises(PermissionError, match="NOT_IN_SESSION"):
            controller.prepare_call(context(refs[0], session="other"))


def test_internal_dispatch_cannot_register_and_native_revoke_blocks_old_ref(host, tmp_path):
    controller, store, _ = host
    path = tmp_path / "data.csv"
    path.write_text("one")
    with root() as binding:
        controller.prepare_inputs(request_for([path]), {"query": "read"}, binding, external=False)
        assert not store.descriptors(controller._owners["session"], "session")
        controller.prepare_inputs(request_for([path]), {"query": "read"}, binding, external=True)
        refs = store.descriptors(controller._owners["session"], "session")
        access = controller.prepare_call(context(refs[0]))
        controller.approve(access)
        revoked = controller.prepare_inputs(request_for(query="/mcp-files revoke"), {"query": "revoke"}, binding, external=True)
        assert "revoked" in revoked["query"]
        with pytest.raises(PermissionError):
            controller.metadata(access, access.server_id, access.tool_name, access.arguments)
        assert path.read_text() == "one"


def test_first_turn_base64_uses_existing_document_ingress(host, tmp_path, monkeypatch):
    import base64
    from jiuwenswarm.server.runtime.attachments import document_attachments

    monkeypatch.setattr(document_attachments, "get_agent_sessions_dir", lambda: tmp_path / "sessions")
    controller, store, _ = host
    request = request_for()
    request.params = {"media_items": [{"type": "document", "filename": "original.csv", "base64Data": base64.b64encode(b"x,y\n1,2").decode()}]}
    with root() as binding:
        result = controller.prepare_inputs(request, {"query": "read"}, binding, external=True)
        assert "original.csv" in result["query"]
        assert len(store.descriptors(controller._owners["session"], "session")) == 1


def test_no_opt_in_preserves_inputs(host):
    controller, _, configs = host
    configs.clear()
    inputs = {"query": "unchanged"}
    with root() as binding:
        assert controller.prepare_inputs(request_for(), inputs, binding, external=True) is inputs


@pytest.mark.parametrize("channel,enterprise", [
    ("tui", False), ("cron", False), ("heartbeat", False), ("web", True),
])
@pytest.mark.parametrize("external", [True, False])
def test_unsupported_dispatch_preserves_inputs_without_attachment_authority(
    host, tmp_path, monkeypatch, channel, enterprise, external,
):
    controller, store, _ = host
    path = tmp_path / "selected.csv"
    path.write_text("one")
    with root() as binding:
        controller.prepare_inputs(request_for([path]), {"query": "read"}, binding, external=True)
        ref = store.descriptors(controller._owners["session"], "session")[0]
        monkeypatch.setattr("jiuwenswarm.enterprise.is_enterprise", lambda: enterprise)
        request = request_for()
        request.channel_id = channel
        inputs = {"query": "ordinary request"}
        assert controller.prepare_inputs(request, inputs, binding, external=external) is inputs
        with pytest.raises(PermissionError, match="TRUSTED_CONTEXT_REQUIRED"):
            controller.prepare_call(context(ref))
        assert len(store.descriptors(controller._owners["session"], "session")) == 1


def _read_metadata(store, metadata):
    from urllib.parse import parse_qs, urlsplit

    payload = metadata["workswarm_attachment"]
    args = {key: values[0] for key, values in parse_qs(urlsplit(payload["url"]).query).items()}
    ref = payload["resources"][0]
    args.update(resource_id=ref["resource_id"], version=ref["version"], offset="0", length="16")
    return store._read(payload["token"], args)


@pytest.mark.parametrize("operation", ["approve", "is_approved", "metadata"])
@pytest.mark.parametrize("change", ["command", "args", "env", "cwd", "bridge", "replace", "remove"])
def test_plugin_binding_change_denies_stale_access_and_revokes_tokens(host, tmp_path, operation, change):
    controller, store, configs = host
    path = tmp_path / "selected.csv"
    path.write_text("one")
    with root() as binding:
        controller.prepare_inputs(request_for([path]), {"query": "read"}, binding, external=True)
        ref = store.descriptors(controller._owners["session"], "session")[0]
        access = controller.prepare_call(context(ref))
        other = controller.prepare_call(context(ref, server="reader-b"))
        controller.approve(access)
        controller.approve(other)
        token = controller.metadata(access, access.server_id, access.tool_name, access.arguments)
        other_token = controller.metadata(other, other.server_id, other.tool_name, other.arguments)
        assert _read_metadata(store, token) == b"one"
        cfg = configs["reader-a"]
        if change == "remove":
            configs.pop("reader-a")
        elif change == "replace":
            configs["reader-a"] = deepcopy(cfg)
        elif change == "bridge":
            cfg.params["attachment_bridge"]["tools"]["another"] = deepcopy(CONFIG["tools"]["read"])
        else:
            cfg.params[change] = {"command": "replacement", "args": ["new"],
                                  "env": {"MODE": "new"}, "cwd": "/new"}[change]
        with pytest.raises(PermissionError, match="PLUGIN_(CHANGED|REMOVED)"):
            if operation == "metadata":
                controller.metadata(access, access.server_id, access.tool_name, access.arguments)
            else:
                getattr(controller, operation)(access)
        with pytest.raises(PermissionError, match="token_denied"):
            _read_metadata(store, token)
        assert _read_metadata(store, other_token) == b"one"
        if change == "remove":
            configs["reader-a"] = cfg
        fresh = controller.prepare_call(context(ref))
        assert fresh.server_id == access.server_id == "reader-a"
        assert fresh.config_identity != access.config_identity
        assert not controller.is_approved(fresh)
        controller.approve(fresh)
        assert _read_metadata(store, controller.metadata(
            fresh, fresh.server_id, fresh.tool_name, fresh.arguments,
        )) == b"one"
        with pytest.raises(PermissionError, match="token_denied"):
            _read_metadata(store, token)


@pytest.mark.parametrize("entrypoint", ["prepare_inputs", "prepare_call"])
def test_dispatch_observes_removal_and_revokes_existing_token(host, tmp_path, entrypoint):
    controller, store, configs = host
    path = tmp_path / "selected.csv"
    path.write_text("one")
    with root() as binding:
        controller.prepare_inputs(request_for([path]), {"query": "read"}, binding, external=True)
        ref = store.descriptors(controller._owners["session"], "session")[0]
        access = controller.prepare_call(context(ref))
        controller.approve(access)
        token = controller.metadata(access, access.server_id, access.tool_name, access.arguments)
        configs.clear()
        if entrypoint == "prepare_inputs":
            inputs = {"query": "ordinary"}
            assert controller.prepare_inputs(request_for(), inputs, binding, external=True) is inputs
        else:
            assert controller.prepare_call(context(ref)) is None
        with pytest.raises(PermissionError, match="token_denied"):
            _read_metadata(store, token)


@pytest.mark.asyncio
async def test_plugin_change_during_native_confirmation_rejects_old_answer(host, tmp_path):
    from openjiuwen.core.foundation.llm import ToolCall
    from openjiuwen.core.single_agent.rail.base import AgentCallbackContext, ToolCallInputs
    from jiuwenswarm.agents.harness.common.rails.mcp_attachment_approval_rail import McpAttachmentApprovalRail

    controller, store, configs = host
    path = tmp_path / "selected.csv"
    path.write_text("one")
    with root() as binding:
        controller.prepare_inputs(request_for([path]), {"query": "read"}, binding, external=True)
        ref = store.descriptors(controller._owners["session"], "session")[0]
        stub = context(ref)
        call = ToolCall(id="pending", type="function", name=stub.inputs.tool_name, arguments="{}")
        ctx = AgentCallbackContext(agent=stub.agent, session=stub.session, inputs=ToolCallInputs(
            tool_call=call, tool_name=call.name, tool_args=stub.inputs.tool_args,
        ))
        rail = McpAttachmentApprovalRail(controller)
        await rail.resolve_interrupt(ctx, call, None)
        old = rail._pending[("session", "pending")]
        configs["reader-a"].params["command"] = "replacement"
        from jiuwenswarm.agents.harness.common.rails.mcp_attachment_approval_rail import _fingerprint

        fresh = controller.prepare_call(ctx)
        assert _fingerprint(fresh) != old
        await rail.resolve_interrupt(ctx, call, {"approved": True})
        assert not controller.is_approved(fresh)
        assert ("session", "pending") not in rail._pending


@pytest.mark.parametrize("failure", ["invalid", "missing", "quota"])
def test_failed_registration_batch_rolls_back_only_new_snapshots(host, tmp_path, failure):
    controller, store, _ = host
    older, first, second = [tmp_path / name for name in ("older.csv", "first.csv", "second.csv")]
    for path in (older, first, second):
        path.write_text("one")
    with root(request="older") as binding:
        controller.prepare_inputs(request_for([older]), {"query": "read"}, binding, external=True)
        user = controller._owners["session"]
        original = store.descriptors(user, "session")
        access = controller.prepare_call(context(original[0]))
        controller.approve(access)
        token = controller.metadata(access, access.server_id, access.tool_name, access.arguments)
    before_files = set(store._owner.root.iterdir())
    before_bytes = store._total_bytes
    with root(request="batch") as binding:
        request = request_for([first, second])
        if failure == "invalid":
            request.params["files"]["uploaded_documents"][1] = {"path": "relative.csv"}
        elif failure == "missing":
            request.params["files"]["uploaded_documents"][1]["path"] = str(tmp_path / "missing.csv")
        else:
            store.max_total_bytes = before_bytes + first.stat().st_size
        with pytest.raises((ValueError, OSError)):
            controller.prepare_inputs(request, {"query": "read"}, binding, external=True)
        assert store.descriptors(user, "session") == original
        assert store._total_bytes == before_bytes
        assert set(store._owner.root.iterdir()) == before_files
        assert ("session", "batch") not in controller._ingress
        assert len(controller._resources[(user, "session")]) == 1
        assert _read_metadata(store, token) == b"one"
        assert all(path.read_text() == "one" for path in (older, first, second))
        store.max_total_bytes = 1024
        controller.prepare_inputs(request_for([first, second]), {"query": "retry"}, binding, external=True)
        assert len(store.descriptors(user, "session")) == 3


@pytest.mark.parametrize("config", [{}, {"version": True, "tools": {}}, {"version": 2, "tools": {}}, {"version": 1, "tools": {"x": {"id_path": [], "version_path": ["v"]}}}])
def test_configuration_rejects_invalid_opt_in(config):
    with pytest.raises(ValueError):
        validate_attachment_bridge(config)


def test_nested_business_attachment_config():
    config = validate_attachment_bridge({"version": 1, "tools": {"inspect": {
        "id_path": ["source", "attachment_id"], "version_path": ["source", "version"],
    }}})
    ref = {"resource_id": "a" * 32, "version": "sha256:" + "b" * 64}
    assert attachment_references(config, "inspect", {"source": {"attachment_id": ref["resource_id"], "version": ref["version"]}}) == [ref]
    assert attachment_references(config, "inspect", {"source": {"type": "HOST_WORKSPACE_FILE"}}) == []


@pytest.mark.asyncio
async def test_manual_host_dispatch_native_consent_and_real_mcp_read(host, tmp_path):
    import json
    import sys
    from openjiuwen.core.foundation.tool import McpServerConfig
    from openjiuwen.core.foundation.llm import ToolCall
    from openjiuwen.core.single_agent.ability_manager import AbilityManager
    from openjiuwen.core.single_agent.rail.base import AgentCallbackContext, ToolCallInputs, RunContext
    from openjiuwen.core.single_agent.interrupt.state import RESUME_INTERRUPT_ANSWERS_KEY, InterruptAnswer
    from openjiuwen.core.runner.callback import AbortError
    from openjiuwen.core.runner.resources_manager.tool_manager import ToolMgr
    from jiuwenswarm.common.schema.agent import AgentRequest
    from jiuwenswarm.common.schema.message import ReqMethod
    from jiuwenswarm.server.runtime.agent_adapter.interface_deep import JiuWenSwarmDeepAdapter
    from jiuwenswarm.agents.harness.common.rails.mcp_attachment_approval_rail import McpAttachmentApprovalRail
    from jiuwenswarm.server.runtime.mcp.attachment_context import apply_attachment_transport_patch

    controller, store, configs = host
    path = tmp_path / "selected.csv"
    path.write_text("name,value\nselected,7\n")
    bridge = {"version": 1, "tools": {"read_attachment": CONFIG["tools"]["read"]}}
    script = Path(__file__).resolve().parents[3] / "scripts/experiments/attachment_bridge/host_reader_mcp.py"
    cfg = McpServerConfig(server_id="reader-a", server_name="reader_a", client_type="stdio",
                          server_path="stdio://reader_a", params={"command": sys.executable,
                          "args": [str(script)], "attachment_bridge": bridge})
    configs["reader-a"] = cfg
    adapter = object.__new__(JiuWenSwarmDeepAdapter)
    adapter._registered_mcp_servers = configs
    adapter._enable_auto_permission = False
    adapter._mcp_attachment_controller = controller
    adapter._resolve_interrupt_session_id = lambda sid: sid
    adapter._permission_context_messages = lambda sid: ([], True)
    req = AgentRequest(request_id="initial", session_id="session", user_id="alice", channel_id="web",
                       req_method=ReqMethod.CHAT_SEND, params=request_for([path]).params)
    prepared = adapter._permission_inputs_for_dispatch(req, {"query": "read file"}, None)
    ref = store.descriptors(controller._owners["session"], "session")[0]
    args = {"resource_id": ref["resource_id"], "version": ref["version"]}
    manager = AbilityManager()
    manager.add(cfg)
    call = ToolCall(id="read-1", type="function", name="mcp_reader_a_read_attachment", arguments=json.dumps(args))
    ctx = AgentCallbackContext(agent=SimpleNamespace(ability_manager=manager),
        session=SimpleNamespace(get_session_id=lambda: "session"),
        inputs=ToolCallInputs(tool_call=call, tool_name=call.name, tool_args=call.arguments))
    ctx.extra["run_context"] = RunContext(extra=prepared["run"]["context"]["extra"])
    rail = McpAttachmentApprovalRail(controller)
    with pytest.raises(AbortError) as interrupted:
        await rail.before_tool_call(ctx)
    prompt = interrupted.value.cause.request
    assert "reader" in prompt.message and "selected.csv" in prompt.message
    await rail.after_tool_call(ctx)
    req.request_id = "confirmation"
    req.params = {"source": "confirm_interrupt", "request_id": call.id,
                  "answers": [{"selected_options": ["allow_once"]}]}
    prepared = adapter._permission_inputs_for_dispatch(req, {"query": "confirmed"}, None)
    ctx.extra["run_context"] = RunContext(extra=prepared["run"]["context"]["extra"])
    ctx.extra[RESUME_INTERRUPT_ANSWERS_KEY] = {call.id: {rail.interrupt_owner: InterruptAnswer(
        owner=rail.interrupt_owner, kind=rail.interrupt_kind,
        value={"approved": True}, request=prompt,
    )}}
    await rail.before_tool_call(ctx)
    assert not ctx.extra.get("_skip_tool"), ctx.inputs.tool_result
    apply_attachment_transport_patch()
    client = ToolMgr._create_client(cfg)
    assert await client.connect(timeout=10)
    try:
        result = json.loads(await client.call_tool("read_attachment", args, timeout=10))
        assert result["text"] == path.read_text()
        assert result["version"] == ref["version"]
    finally:
        await client.disconnect()
        await rail.after_tool_call(ctx)
