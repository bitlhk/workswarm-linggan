"""Native attachment consent and per-call capability isolation."""

import asyncio
from dataclasses import asdict, dataclass, field, replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from openjiuwen.core.common.run_context import RunContext
from openjiuwen.core.foundation.llm.schema.tool_call import ToolCall
from openjiuwen.core.runner.callback import AbortError
from openjiuwen.core.single_agent.rail.base import AgentCallbackContext, ToolCallInputs
from openjiuwen.core.single_agent.interrupt.state import RESUME_INTERRUPT_ANSWERS_KEY, InterruptAnswer
from openjiuwen.harness.rails.interrupt.interrupt_base import (
    ApproveResult, InterruptResult, RejectResult,
)

from jiuwenswarm.agents.harness.common.rails.mcp_attachment_approval_rail import (
    McpAttachmentApprovalRail,
)
from jiuwenswarm.server.runtime.mcp import attachment_context as transport
from jiuwenswarm.agents.harness.common.rails.permissions.root_context import (
    ROOT_CONTEXT_KEY, RootDecisionContext, bind_root_decision_context,
    current_root_decision_context, reset_root_decision_context,
)


@dataclass
class AttachmentAccess:
    user_id: str = "owner"
    session_id: str = "session"
    request_id: str = "request"
    server_id: str = "real-server"
    tool_name: str = "read_attachment"
    arguments: dict = field(default_factory=lambda: {"resource_id": "file", "version": "v1"})
    refs: list = field(default_factory=lambda: [{"resource_id": "file", "version": "v1"}])
    descriptors: list = field(default_factory=lambda: [{"display_path": "/reports/report.csv"}])
    plugin_name: str = "Document reader"


class Controller:
    def __init__(self):
        self.approvals = set()
        self.error = None
        self.approve_count = 0

    def prepare_call(self, ctx):
        if self.error:
            raise PermissionError(self.error)
        return ctx.access

    @staticmethod
    def key(access):
        return (access.user_id, access.session_id, access.server_id,
                tuple((ref["resource_id"], ref["version"]) for ref in access.refs))

    def is_approved(self, access):
        return self.key(access) in self.approvals

    def approve(self, access):
        self.approve_count += 1
        self.approvals.add(self.key(access))

    def metadata(self, access, server, tool, args):
        if not self.is_approved(access):
            raise PermissionError("REVOKED")
        assert (server, tool, args) == (access.server_id, access.tool_name, access.arguments)
        return {"workswarm_attachment": {"token": access.request_id}}


def context(access=None, call_id="call"):
    call = ToolCall(id=call_id, type="function", name="visible_alias", arguments="{}")
    return SimpleNamespace(
        access=access or AttachmentAccess(), extra={},
        inputs=SimpleNamespace(tool_call=call, tool_name=call.name),
        session=Mock(),
    )


async def decision(rail, ctx, answer=None, config=None):
    return await rail.resolve_interrupt(ctx, ctx.inputs.tool_call, answer, config)


async def authorize(rail, ctx):
    assert isinstance(await decision(rail, ctx), InterruptResult)
    assert isinstance(await decision(rail, ctx, {"approved": True}), ApproveResult)


@pytest.mark.asyncio
async def test_native_card_ignores_all_sdk_auto_confirmation():
    rail = McpAttachmentApprovalRail(Controller())
    ctx = context()
    result = await decision(rail, ctx, config={"visible_alias": True, "read_attachment": True, "*": True})
    assert isinstance(result, InterruptResult)
    request = result.request
    assert request.interrupt_owner == rail.interrupt_owner
    assert request.interrupt_kind == rail.interrupt_kind
    assert not request.auto_confirm_key
    assert [item["value"] for item in request.ui_options] == ["allow_once", "reject"]
    from jiuwenswarm.agents.harness.common.rails.interrupt.permission_options import resolve_permission_action

    assert request.ui_options[0]["label"] == "本次允许"
    assert resolve_permission_action(request.ui_options[0]["label"]) == "allow_once"
    assert "本会话" in request.ui_options[0]["description"]
    assert "确切版本" in request.ui_options[0]["description"]
    assert '"Document reader"' in request.message
    assert '"/reports/report.csv"' in request.message
    assert request.payload_schema["properties"]["approved"]["type"] == "boolean"


@pytest.mark.asyncio
async def test_only_own_answer_on_exact_call_is_used():
    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    ctx = context()
    await decision(rail, ctx)
    answer = SimpleNamespace(value={"approved": True}, carried=False)
    ctx.extra = {
        "user_input": {"approved": True},
        RESUME_INTERRUPT_ANSWERS_KEY: {
            "call": {"another.rail": answer}, "other-call": {rail.interrupt_owner: answer},
        },
    }
    rail._apply_decision = Mock()
    await rail.before_tool_call(ctx)
    assert isinstance(rail._apply_decision.call_args.args[-1], InterruptResult)
    assert not controller.approvals
    ctx.extra[RESUME_INTERRUPT_ANSWERS_KEY]["call"][rail.interrupt_owner] = answer
    await rail.before_tool_call(ctx)
    assert isinstance(rail._apply_decision.call_args.args[-1], ApproveResult)
    assert controller.approve_count == 1
    ctx.session.get_state.assert_not_called()
    await rail.after_tool_call(ctx)


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [
    ("user_id", "other-owner"), ("session_id", "other-session"),
    ("server_id", "other-server"), ("tool_name", "other-tool"),
    ("plugin_name", "Changed plugin"),
    ("arguments", {"resource_id": "file", "version": "v2"}),
    ("refs", [{"resource_id": "file", "version": "v2"}]),
    ("refs", [{"resource_id": "other-file", "version": "v1"}]),
    ("descriptors", [{"display_path": "/other/file.csv"}]),
])
async def test_changed_access_on_resume_is_rejected(field, value):
    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    ctx = context()
    await decision(rail, ctx)
    ctx.access = replace(ctx.access, **{field: value})
    result = await decision(rail, ctx, {"approved": True})
    assert isinstance(result, RejectResult)
    assert "BLOCKED" in result.tool_result
    assert not controller.approvals


@pytest.mark.asyncio
async def test_in_place_mutation_cannot_change_pending_fingerprint():
    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    ctx = context()
    await decision(rail, ctx)
    ctx.access.refs[0]["version"] = "v2"
    assert isinstance(await decision(rail, ctx, {"approved": True}), RejectResult)
    assert not controller.approvals


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [
    {"approved": False}, {"approved": "true"}, {}, "allow_once",
    {"approved": True, "auto_confirm": True}, {"approved": True, "persist_allow": True},
])
async def test_deny_and_broad_grants_never_authorize(answer):
    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    ctx = context()
    await decision(rail, ctx)
    assert isinstance(await decision(rail, ctx, answer), RejectResult)
    assert not controller.approvals
    assert getattr(ctx, "_mcp_attachment_binding", None) is None


@pytest.mark.asyncio
async def test_unprompted_or_different_call_approval_is_rejected():
    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    ctx = context()
    assert isinstance(await decision(rail, ctx, {"approved": True}), RejectResult)
    await decision(rail, ctx)
    assert isinstance(await decision(rail, context(call_id="other"), {"approved": True}), RejectResult)
    assert not controller.approvals


@pytest.mark.asyncio
async def test_ordinary_tools_pass_and_controller_blocks_unsupported_calls():
    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    ctx = context()
    ctx.access = None
    assert isinstance(await decision(rail, ctx), ApproveResult)
    for reason in ("DISABLED", "NONINTERACTIVE", "INVALID", "UNSUPPORTED"):
        controller.error = reason
        result = await decision(rail, ctx)
        assert isinstance(result, RejectResult)
        assert result.tool_result == "BLOCKED: " + reason


@pytest.mark.asyncio
async def test_approval_shared_by_controller_not_by_rail():
    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    ctx = context()
    await authorize(rail, ctx)
    await rail.after_tool_call(ctx)
    other = McpAttachmentApprovalRail(controller)
    next_ctx = context(replace(ctx.access, request_id="next-request"), "next-call")
    assert isinstance(await decision(other, next_ctx), ApproveResult)
    await other.after_tool_call(next_ctx)
    for number, change in enumerate((
        {"session_id": "other"}, {"user_id": "other"}, {"server_id": "other"},
        {"refs": [{"resource_id": "file", "version": "v2"}]},
    )):
        changed = context(replace(ctx.access, **change), call_id=f"changed-{number}")
        assert isinstance(await decision(other, changed), InterruptResult)
    assert controller.approve_count == 1


@pytest.mark.asyncio
async def test_exact_binding_revoke_and_cleanup():
    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    ctx = context()
    await authorize(rail, ctx)
    grant = transport._CALL_CONTEXT.get()
    access = ctx.access
    assert grant.resolve(access.server_id, access.tool_name, access.arguments)
    for server, tool, args in (("alias", access.tool_name, access.arguments),
                               (access.server_id, "other", access.arguments),
                               (access.server_id, access.tool_name, {})):
        with pytest.raises(PermissionError, match="MISMATCH"):
            grant.resolve(server, tool, args)
    controller.approvals.clear()
    with pytest.raises(PermissionError, match="REVOKED"):
        grant.resolve(access.server_id, access.tool_name, access.arguments)
    grant.revoke()  # The transport's finally revokes before the after callback.
    with pytest.raises(PermissionError, match="INVALID"):
        grant.resolve(access.server_id, access.tool_name, access.arguments)
    await rail.after_tool_call(ctx)
    assert transport._CALL_CONTEXT.get() is None
    await rail.after_tool_call(ctx)


@pytest.mark.asyncio
async def test_parallel_bindings_and_copied_context_cleanup():
    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    ready = asyncio.Event()
    grants = []

    async def run(number):
        ctx = context(AttachmentAccess(session_id=f"session-{number}", request_id=f"request-{number}"),
                      call_id="same-call-id")
        await authorize(rail, ctx)
        grant = transport._CALL_CONTEXT.get()
        grants.append(grant)
        if len(grants) == 2:
            ready.set()
        await ready.wait()
        assert transport._CALL_CONTEXT.get() is grant
        assert current_root_decision_context().session_id == f"session-{number}"
        assert grant.resolve(ctx.access.server_id, ctx.access.tool_name, ctx.access.arguments)[
            "workswarm_attachment"]["token"] == f"request-{number}"
        await asyncio.create_task(rail.after_tool_call(ctx))
        assert not grant.active
        await rail.after_tool_call(ctx)
        assert transport._CALL_CONTEXT.get() is None
        assert current_root_decision_context() is None

    await asyncio.gather(run(1), run(2))
    assert grants[0] is not grants[1]
    assert transport._CALL_CONTEXT.get() is None


@pytest.mark.asyncio
async def test_untrusted_display_is_quoted_and_sanitized():
    access = AttachmentAccess(plugin_name="Reader\n<script>", descriptors=[{
        "full_path_display": "/full/[report](evil)\u202e.csv", "name": "short.csv",
    }])
    result = await decision(McpAttachmentApprovalRail(Controller()), context(access))
    assert "short.csv" not in result.request.message
    assert "/full/" in result.request.message
    assert "\u202e" not in result.request.message
    assert "<script>" not in result.request.message
    assert "[report](evil)" not in result.request.message


@pytest.mark.asyncio
@pytest.mark.parametrize("approved", [True, False])
async def test_native_callback_with_real_access_and_answer(approved):
    from jiuwenswarm.server.runtime.attachments.mcp_attachment_controller import (
        AttachmentAccess as RealAccess,
    )

    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    access = RealAccess(**asdict(AttachmentAccess()))
    call = context().inputs.tool_call
    ctx = AgentCallbackContext(
        agent=Mock(), session=Mock(),
        inputs=ToolCallInputs(tool_call=call, tool_name=call.name, tool_args=access.arguments),
    )
    ctx.access = access
    with pytest.raises(AbortError) as interrupted:
        await rail.before_tool_call(ctx)
    request = interrupted.value.cause.request
    assert request.interrupt_owner == rail.interrupt_owner
    await rail.after_tool_call(ctx)
    ctx.access = replace(access, request_id="resume-request")
    ctx.extra[RESUME_INTERRUPT_ANSWERS_KEY] = {call.id: {
        rail.interrupt_owner: InterruptAnswer(
            owner=rail.interrupt_owner, kind=rail.interrupt_kind,
            value={"approved": approved}, request=request,
        ),
    }}
    await rail.before_tool_call(ctx)
    if approved:
        assert not ctx.extra.get("_skip_tool")
        assert transport._CALL_CONTEXT.get().request_id == "resume-request"
    else:
        assert ctx.extra["_skip_tool"]
        assert "BLOCKED" in ctx.inputs.tool_result
        assert ctx.inputs.tool_msg.tool_call_id == call.id
        assert not controller.approvals
    await rail.after_tool_call(ctx)
    assert transport._CALL_CONTEXT.get() is None


@pytest.mark.asyncio
async def test_carried_owned_answer_does_not_regrant_revoked_access():
    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    ctx = context()
    await authorize(rail, ctx)
    ctx.is_paused = True
    await rail.after_tool_call(ctx)
    ctx.extra[RESUME_INTERRUPT_ANSWERS_KEY] = {"call": {
        rail.interrupt_owner: SimpleNamespace(value={"approved": True}, carried=True),
    }}
    rail._apply_decision = Mock()
    await rail.before_tool_call(ctx)
    assert isinstance(rail._apply_decision.call_args.args[-1], ApproveResult)
    assert controller.approve_count == 1
    await rail.after_tool_call(ctx)
    controller.approvals.clear()
    await rail.before_tool_call(ctx)
    assert isinstance(rail._apply_decision.call_args.args[-1], RejectResult)
    assert controller.approve_count == 1


@pytest.mark.asyncio
async def test_first_read_of_another_file_needs_separate_consent():
    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    ctx = context()
    await authorize(rail, ctx)
    await rail.after_tool_call(ctx)
    other = context(replace(ctx.access,
        arguments={"resource_id": "second", "version": "v1"},
        refs=[{"resource_id": "second", "version": "v1"}],
        descriptors=[{"display_path": "/reports/second.csv"}],
    ), call_id="second-call")
    result = await decision(rail, other)
    assert isinstance(result, InterruptResult)
    assert "/reports/second.csv" in result.request.message
    assert "/reports/report.csv" not in result.request.message
    assert not controller.is_approved(other.access)


@pytest.mark.asyncio
async def test_pending_cache_is_bounded_and_evicted_answer_fails_closed():
    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    for number in range(129):
        assert isinstance(await decision(rail, context(call_id=str(number))), InterruptResult)
        assert len(rail._pending) <= 128
    assert ("session", "0") not in rail._pending
    assert isinstance(await decision(rail, context(call_id="0"), {"approved": True}), RejectResult)
    assert not controller.approvals


@pytest.mark.asyncio
async def test_plugin_consent_shared_across_tools_but_binding_is_exact():
    controller = Controller()
    rail = McpAttachmentApprovalRail(controller)
    ctx = context()
    await authorize(rail, ctx)
    await rail.after_tool_call(ctx)
    other = context(replace(ctx.access, tool_name="inspect_attachment"), call_id="inspect")
    assert isinstance(await decision(rail, other), ApproveResult)
    grant = transport._CALL_CONTEXT.get()
    with pytest.raises(PermissionError, match="MISMATCH"):
        grant.resolve(ctx.access.server_id, ctx.access.tool_name, ctx.access.arguments)
    assert grant.resolve(other.access.server_id, other.access.tool_name, other.access.arguments)
    assert controller.approve_count == 1
    await rail.after_tool_call(other)


@pytest.mark.asyncio
@pytest.mark.parametrize("matching", [True, False])
async def test_existing_root_is_preserved_or_restored_even_after_tool_error(matching):
    original = RootDecisionContext("session" if matching else "previous", "request", "desktop", ())
    token = bind_root_decision_context(original)
    rail = McpAttachmentApprovalRail(Controller())
    ctx = context()
    try:
        await authorize(rail, ctx)
        bound = current_root_decision_context()
        assert (bound.session_id, bound.request_id) == ("session", "request")
        assert (bound is original) is matching
        ctx.exception = RuntimeError("tool failed")
        await rail.after_tool_call(ctx)
        assert current_root_decision_context() is original
        assert transport._CALL_CONTEXT.get() is None
    finally:
        await rail.after_tool_call(ctx)
        reset_root_decision_context(token)


@pytest.mark.asyncio
async def test_attachment_binding_failure_restores_root(monkeypatch):
    from jiuwenswarm.agents.harness.common.rails import mcp_attachment_approval_rail as module

    rail = McpAttachmentApprovalRail(Controller())
    ctx = context()
    await decision(rail, ctx)
    original = current_root_decision_context()
    monkeypatch.setattr(module, "bind_attachment_call_context", Mock(side_effect=ValueError("bind failed")))
    result = await decision(rail, ctx, {"approved": True})
    assert isinstance(result, RejectResult)
    assert current_root_decision_context() is original
    assert transport._CALL_CONTEXT.get() is None


@pytest.fixture
def manual_host(monkeypatch):
    from jiuwenswarm.server.runtime.attachments.mcp_attachment_controller import McpAttachmentController

    ref = {"resource_id": "a" * 32, "version": "sha256:" + "b" * 64}
    bridge = {"version": 1, "tools": {"read_attachment": {
        "id_path": ["resource_id"], "version_path": ["version"],
    }}}
    config = SimpleNamespace(server_name="Document reader", params={"attachment_bridge": bridge})
    store = Mock()
    store.register.return_value = {**ref, "filename": "chosen.csv"}
    store.is_approved.return_value = False
    store.approve.side_effect = lambda *args: setattr(store.is_approved, "return_value", True)
    store.mint.return_value = {"workswarm_attachment": {"token": "test-token"}}
    controller = McpAttachmentController(lambda: {"real-server": config}, store=store)
    monkeypatch.setattr(controller, "_owner", lambda request: "host-owner")
    root = RootDecisionContext("manual-session", "manual-request", "web", ())
    controller.prepare_inputs(SimpleNamespace(params={"files": {"uploaded_documents": [
        {"path": "/host/chosen.csv"},
    ]}}), {"query": "read file"}, root, external=True)
    call = context().inputs.tool_call
    ctx = AgentCallbackContext(
        agent=SimpleNamespace(ability_manager=SimpleNamespace(
            _resolve_mcp_tool_scope=lambda name: ("real-server", "read_attachment"),
        )),
        session=SimpleNamespace(get_session_id=lambda: "manual-session"),
        inputs=ToolCallInputs(tool_call=call, tool_name=call.name, tool_args=ref),
        extra={"run_context": RunContext(extra={ROOT_CONTEXT_KEY: root.to_mapping()})},
    )
    return McpAttachmentApprovalRail(controller), ctx, store, bridge


@pytest.mark.asyncio
@pytest.mark.parametrize("envelope", ["extra", "inputs"])
async def test_manual_host_envelope_binds_root_for_transport_and_restores(manual_host, envelope):
    rail, ctx, store, bridge = manual_host
    assert current_root_decision_context() is None
    if envelope == "inputs":
        ctx.inputs.run_context = ctx.extra.pop("run_context")
    with pytest.raises(AbortError) as interrupted:
        await rail.before_tool_call(ctx)
    assert current_root_decision_context() is None
    request = interrupted.value.cause.request
    assert "/host/chosen.csv" in request.message
    ctx.extra[RESUME_INTERRUPT_ANSWERS_KEY] = {ctx.inputs.tool_call.id: {
        rail.interrupt_owner: InterruptAnswer(
            owner=rail.interrupt_owner, kind=rail.interrupt_kind,
            value={"approved": True}, request=request,
        ),
    }}
    try:
        await rail.before_tool_call(ctx)
        assert not ctx.extra.get("_skip_tool")
        root = current_root_decision_context()
        assert (root.session_id, root.request_id) == ("manual-session", "manual-request")
        assert transport.resolve_attachment_metadata(
            "real-server", "read_attachment", ctx.inputs.tool_args, bridge=bridge,
        ) == store.mint.return_value
        store.approve.assert_called_once_with(
            "host-owner", "manual-session", "real-server", [ctx.inputs.tool_args],
        )
    finally:
        await rail.after_tool_call(ctx)
    assert current_root_decision_context() is None
    assert transport._CALL_CONTEXT.get() is None


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", ["unadmitted", "session", "missing", "malformed"])
async def test_manual_root_binding_never_bypasses_controller_validation(manual_host, invalid):
    rail, ctx, store, bridge = manual_host
    if invalid == "unadmitted":
        rail.controller._requests.clear()
    elif invalid == "session":
        ctx.session = SimpleNamespace(get_session_id=lambda: "other-session")
    elif invalid == "missing":
        ctx.extra.clear()
    else:
        ctx.extra["run_context"] = RunContext(extra={ROOT_CONTEXT_KEY: {}})
    await rail.before_tool_call(ctx)
    assert ctx.extra["_skip_tool"]
    assert "BLOCKED" in ctx.inputs.tool_result
    store.approve.assert_not_called()
    store.mint.assert_not_called()
    assert current_root_decision_context() is None
    assert transport._CALL_CONTEXT.get() is None
