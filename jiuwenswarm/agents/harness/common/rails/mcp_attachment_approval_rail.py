# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Native, resource-scoped consent for host-controlled MCP attachments."""

from __future__ import annotations

import json
import unicodedata
from dataclasses import asdict, is_dataclass
from typing import Any

from openjiuwen.core.single_agent.interrupt.response import InterruptRequest
from openjiuwen.core.single_agent.rail.base import AgentCallbackContext
from openjiuwen.harness.rails.interrupt.confirm_rail import ConfirmInterruptRail, ConfirmPayload

from jiuwenswarm.agents.harness.common.rails.permissions.root_context import (
    RootDecisionContext,
    bind_root_decision_context,
    current_root_decision_context,
    reset_root_decision_context,
)
from jiuwenswarm.server.runtime.mcp.attachment_context import (
    AttachmentCallContext,
    bind_attachment_call_context,
    reset_attachment_call_context,
)


def _json_value(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    raise TypeError("Attachment access must contain JSON-compatible values")


def _fingerprint(access: Any) -> str:
    # request_id belongs to the current invocation, which may change on resume.
    return json.dumps(
        {name: getattr(access, name) for name in (
            "user_id", "session_id", "server_id", "tool_name", "arguments",
            "refs", "descriptors", "plugin_name",
        )},
        sort_keys=True, ensure_ascii=True, allow_nan=False, default=_json_value,
    )


def _quote(value: Any) -> str:
    text = "".join(
        char if not unicodedata.category(char).startswith("C") else " "
        for char in str(value)
    )
    # Escape Markdown/HTML so untrusted filenames cannot become UI instructions.
    for char in "\\`*_{}[]()<>!#|":
        text = text.replace(char, "\\" + char)
    return json.dumps(text, ensure_ascii=False)


def _message(access: Any) -> str:
    files = []
    for descriptor in access.descriptors:
        data = asdict(descriptor) if is_dataclass(descriptor) else descriptor
        display = next((data.get(key) for key in (
            "fullpathdisplay", "full_path_display", "display_path", "full_path",
            "filename", "name", "resource_id",
        ) if data.get(key)), "附件")
        files.append("- " + _quote(display))
    return (
        "插件 " + _quote(access.plugin_name) + " 请求读取以下文件：\n\n"
        + "\n".join(files)
        + "\n\n仅授权本会话中的这些文件版本；文件变化后需重新确认。"
    )


class McpAttachmentApprovalRail(ConfirmInterruptRail):
    """Delegate authorization to a shared controller, never SDK tool-name grants.

    The controller implements prepare_call(ctx), is_approved(access),
    approve(access), and metadata(access, server, tool, args). prepare_call
    returns None for ordinary tools and raises PermissionError for unsupported,
    disabled, noninteractive or invalid attachment calls. No approval state is
    held here: pending fingerprints only protect interrupt/resume integrity.
    """

    def __init__(self, controller: Any) -> None:
        super().__init__()
        self.controller = controller
        self._pending: dict[tuple[str, str], str] = {}

    async def before_tool_call(self, ctx: AgentCallbackContext) -> None:
        tool_call = ctx.inputs.tool_call
        decision = await self.resolve_interrupt(
            ctx, tool_call, self._get_user_input(ctx, self._resolve_tool_call_id(tool_call)),
        )
        self._apply_decision(ctx, tool_call, ctx.inputs.tool_name, decision)

    async def resolve_interrupt(
        self, ctx: AgentCallbackContext, tool_call: Any,
        user_input: Any, auto_confirm_config: dict | None = None,
    ):
        # Deliberately never consult or mutate auto_confirm_config.
        self._reset_binding(ctx)
        try:
            access = self.controller.prepare_call(ctx)
            if access is None:
                if user_input is not None:
                    return self.reject(tool_result="BLOCKED: ATTACHMENT_ACCESS_CHANGED")
                return self.approve()
            call_id = self._resolve_tool_call_id(tool_call)
            if not call_id or not access.session_id:
                raise PermissionError("ATTACHMENT_CALL_ID_REQUIRED")
            key = (access.session_id, call_id)
            fingerprint = _fingerprint(access)
            pending = self._pending.get(key)
            if pending is not None and pending != fingerprint:
                self._pending.pop(key, None)
                return self.reject(tool_result="BLOCKED: ATTACHMENT_ACCESS_CHANGED")
            if user_input is not None:
                if pending is None:
                    return self.reject(tool_result="BLOCKED: ATTACHMENT_APPROVAL_NOT_PENDING")
                payload = (user_input.model_dump() if isinstance(user_input, ConfirmPayload)
                           else user_input)
                if (not isinstance(payload, dict) or payload.get("approved") is not True
                        or payload.get("auto_confirm") or payload.get("persist_allow")):
                    self._pending.pop(key, None)
                    return self.reject(tool_result="BLOCKED: ATTACHMENT_APPROVAL_REJECTED")
                if not self.is_carried_answer(ctx.extra, call_id):
                    self.controller.approve(access)
            elif not self.controller.is_approved(access):
                self._pending[key] = fingerprint
                while len(self._pending) > 128:
                    self._pending.pop(next(iter(self._pending)))
                request = InterruptRequest(
                    message=_message(access), payload_schema=ConfirmPayload.to_schema(),
                    ui_options=[
                        {
                            "value": "allow_once", "label": "本次允许",
                            "description": "允许此插件在本会话中使用这些文件的确切版本",
                        },
                        {"value": "reject", "label": "拒绝"},
                    ],
                )
                self.stamp_interrupt(request)
                return self.interrupt(request)
            if not self.controller.is_approved(access):
                raise PermissionError("ATTACHMENT_APPROVAL_REQUIRED")
            self._bind(ctx, access, fingerprint)
            ctx._mcp_attachment_pending_key = key
            return self.approve()
        except (PermissionError, ValueError, TypeError) as exc:
            return self.reject(tool_result=f"BLOCKED: {exc}")

    def _bind(self, ctx: AgentCallbackContext, access: Any, fingerprint: str) -> None:
        def resolve(server: str, tool: str, args: dict) -> dict | None:
            if not context.active or _fingerprint(access) != fingerprint:
                raise PermissionError("ATTACHMENT_CALL_CONTEXT_INVALID")
            if server != access.server_id or tool != access.tool_name or args != access.arguments:
                raise PermissionError("ATTACHMENT_CALL_CONTEXT_MISMATCH")
            return self.controller.metadata(access, server, tool, args)

        context = AttachmentCallContext(access.session_id, access.request_id, resolve)
        root = current_root_decision_context()
        root_token = None
        # Manual mode has no RootContextRail. Only controller-validated access
        # can supply this transport identity; never trust raw callback extras.
        if root is None or (root.session_id, root.request_id) != (access.session_id, access.request_id):
            root_token = bind_root_decision_context(
                RootDecisionContext(access.session_id, access.request_id, "web", ()),
            )
        try:
            token = bind_attachment_call_context(context)
        except BaseException:
            context.revoke()
            if root_token is not None:
                reset_root_decision_context(root_token)
            raise
        ctx._mcp_attachment_binding = (context, token)
        ctx._mcp_attachment_root_token = root_token

    async def after_tool_call(self, ctx: AgentCallbackContext) -> None:
        self._reset_binding(ctx)
        key = getattr(ctx, "_mcp_attachment_pending_key", None)
        if key is not None and not getattr(ctx, "is_paused", False):
            self._pending.pop(key, None)
            ctx._mcp_attachment_pending_key = None

    @staticmethod
    def _reset_binding(ctx: AgentCallbackContext) -> None:
        binding = getattr(ctx, "_mcp_attachment_binding", None)
        try:
            if binding is not None:
                context, token = binding
                context.revoke()
                try:
                    reset_attachment_call_context(token)
                except ValueError:
                    # Copied tasks share revocation, but cannot reset tokens.
                    pass
                else:
                    ctx._mcp_attachment_binding = None
        finally:
            root_token = getattr(ctx, "_mcp_attachment_root_token", None)
            if root_token is not None:
                try:
                    reset_root_decision_context(root_token)
                except ValueError:
                    pass
                else:
                    ctx._mcp_attachment_root_token = None


__all__ = ["McpAttachmentApprovalRail"]
