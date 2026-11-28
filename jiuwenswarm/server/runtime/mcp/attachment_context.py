"""Call-scoped attachment transport; the host retains authorization ownership.

This adapter does not grant access or inspect paths. A trusted host controller
must supply a short-lived resolver after consent and revoke it at the end of
the invocation. Calls without attachment references keep the ordinary transport.
Enable explicitly with apply_attachment_transport_patch() before registration
and a validated config.params['attachment_bridge'] with version and tools.
Only references at the declared tool's configured paths request metadata.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any

import anyio

from openjiuwen.core.foundation.tool.mcp.base import (
    NO_TIMEOUT,
    extract_mcp_tool_result_content,
)
from openjiuwen.core.foundation.tool.mcp.client.stdio_client import StdioClient

from jiuwenswarm.agents.harness.common.rails.permissions.root_context import (
    current_root_decision_context,
)
from jiuwenswarm.common.mcp_attachment_contract import (
    attachment_references,
    validate_attachment_bridge,
)

__all__ = [
    "AttachmentCallContext", "AttachmentStdioClient",
    "apply_attachment_transport_patch", "attachment_call_context",
    "bind_attachment_call_context", "reset_attachment_call_context",
    "resolve_attachment_metadata",
    "check_attachment_transport_cache",
]


@dataclass
class AttachmentCallContext:
    """Host-only capability resolver, never reconstructed from tool arguments."""

    session_id: str
    request_id: str
    resolve: Callable[[str, str, dict[str, Any]], dict[str, Any] | None] = field(repr=False)
    active: bool = True

    def __post_init__(self) -> None:
        if not self.session_id or not self.request_id or not callable(self.resolve):
            raise ValueError("attachment host identity and resolver required")

    def revoke(self) -> None:
        self.active = False


_CALL_CONTEXT: ContextVar[AttachmentCallContext | None] = ContextVar(
    "workswarm_attachment_call_context", default=None
)
_PATCHED = False


def bind_attachment_call_context(
    context: AttachmentCallContext,
) -> Token[AttachmentCallContext | None]:
    """Bind in the callback task; the caller must revoke and reset in finally."""
    if not isinstance(context, AttachmentCallContext) or not context.active:
        raise ValueError("active host context required")
    return _CALL_CONTEXT.set(context)


def reset_attachment_call_context(token: Token[AttachmentCallContext | None]) -> None:
    """Reset only in the same task/context that created the token."""
    _CALL_CONTEXT.reset(token)


@contextmanager
def attachment_call_context(context: AttachmentCallContext) -> Iterator[None]:
    """Bind an authorized invocation; copied async contexts are revoked on exit."""
    token = bind_attachment_call_context(context)
    try:
        yield
    finally:
        context.revoke()
        reset_attachment_call_context(token)


def resolve_attachment_metadata(
    server_id: str, tool_name: str, arguments: dict[str, Any], *, bridge: dict
) -> dict[str, Any] | None:
    if not attachment_references(bridge, tool_name, arguments):
        return None
    context = _CALL_CONTEXT.get()
    if context is None:
        raise PermissionError("ATTACHMENT_CALL_CONTEXT_REQUIRED")
    root = current_root_decision_context()
    if (
        not context.active
        or root is None
        or root.session_id != context.session_id
        or root.request_id != context.request_id
        or not server_id
    ):
        raise PermissionError("ATTACHMENT_CALL_CONTEXT_INVALID")
    metadata = context.resolve(server_id, tool_name, arguments)
    if metadata is None:
        raise PermissionError("ATTACHMENT_METADATA_REQUIRED")
    if (
        not isinstance(metadata, dict)
        or set(metadata) != {"workswarm_attachment"}
        or not isinstance(metadata["workswarm_attachment"], dict)
        or not metadata["workswarm_attachment"]
    ):
        raise ValueError("ATTACHMENT_METADATA_INVALID")
    return metadata


class AttachmentStdioClient:
    """Use the SDK metadata API without mutating a shared session or dependency."""

    def __init__(self, transport: StdioClient, server_id: str, bridge: dict):
        # Composition avoids McpClient's automatic subclass registration, which
        # would otherwise replace stdio for every plugin as an import side effect.
        self.transport = transport
        self._attachment_server_id = server_id
        self._attachment_bridge = validate_attachment_bridge(bridge)

    def __getattr__(self, name):
        return getattr(self.transport, name)

    async def call_tool(
        self, tool_name: str, arguments: dict, *, timeout: float = NO_TIMEOUT
    ) -> Any:
        if not attachment_references(self._attachment_bridge, tool_name, arguments):
            return await self.transport.call_tool(tool_name, arguments, timeout=timeout)
        context = _CALL_CONTEXT.get()
        try:
            return await self._call_attachment_tool(tool_name, arguments, timeout=timeout)
        finally:
            # Child tasks share the capability object, but not a resettable token.
            # Revoke on every attachment exit, including cancellation and errors.
            if context is not None:
                context.revoke()

    async def _call_attachment_tool(
        self, tool_name: str, arguments: dict, *, timeout: float
    ) -> Any:
        metadata = resolve_attachment_metadata(
            self._attachment_server_id, tool_name, arguments,
            bridge=self._attachment_bridge,
        )
        if self._session is None:
            raise RuntimeError("Not connected to Stdio server")
        # Use the established session, cancellation and SDK request handling.
        # Never log metadata: it can contain a single-file read credential.
        actual_timeout = timeout
        if not isinstance(actual_timeout, (int, float)) or actual_timeout <= 0:
            actual_timeout = getattr(self, "_jws_call_timeout", None)
        if not isinstance(actual_timeout, (int, float)) or actual_timeout <= 0:
            actual_timeout = self.transport._params.get("timeout_s")
        if not isinstance(actual_timeout, (int, float)) or actual_timeout <= 0:
            actual_timeout = None
        with anyio.fail_after(actual_timeout):
            result = await self._session.call_tool(
                tool_name, arguments=arguments, meta=metadata
            )
        return extract_mcp_tool_result_content(
            result,
            include_image_content=self._include_image_content,
            tool_name=tool_name,
        )


def check_attachment_transport_cache(resource_mgr: Any, config: Any, *, required: bool = False) -> None:
    """Fail closed on legacy/stale cached clients; never close another task's session.

    Existing MCPTool objects may still reference a raw client, so replacing only
    the cached resource is unsafe. Reconnect (or restart) must rebuild those tools.
    """
    if "attachment_bridge" not in (config.params or {}):
        return
    bridge = validate_attachment_bridge(config.params["attachment_bridge"])
    registry = getattr(resource_mgr, "_resource_registry", None)
    if registry is None:
        raise RuntimeError("ATTACHMENT_TRANSPORT_CACHE_UNAVAILABLE")
    client = registry.tool().get_mcp_client(config.server_id)
    if client is None and not required:
        return
    if (
        config.client_type != "stdio"
        or not isinstance(client, AttachmentStdioClient)
        or client._attachment_server_id != config.server_id
        or client._attachment_bridge != bridge
    ):
        raise RuntimeError("ATTACHMENT_TRANSPORT_RECONNECT_REQUIRED: disconnect and reconnect, or restart")


def apply_attachment_transport_patch() -> None:
    """Opt-in factory hook, called explicitly by the adapter after other patches.

    Only newly created stdio clients with validated attachment_bridge config
    are wrapped. Importing this module never changes the client registry.
    """
    global _PATCHED
    if _PATCHED:
        return
    from openjiuwen.core.runner.resources_manager.tool_manager import ToolMgr

    original = ToolMgr._create_client

    def create_client(config):
        params = config.params or {}
        if "attachment_bridge" not in params:
            return original(config)
        bridge = validate_attachment_bridge(params["attachment_bridge"])
        if config.client_type != "stdio" or not config.server_id:
            raise ValueError("ATTACHMENT_BRIDGE_CONFIG_INVALID")
        client = original(config)
        if isinstance(client, AttachmentStdioClient):
            return client
        if not isinstance(client, StdioClient):
            raise TypeError("ATTACHMENT_BRIDGE_STDIO_REQUIRED")
        return AttachmentStdioClient(client, config.server_id, bridge)

    setattr(ToolMgr, "_create_client", staticmethod(create_client))
    _PATCHED = True
