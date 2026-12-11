"""Bound shutdown on the pinned MCP SDK without owning its connection lifecycle."""

from __future__ import annotations

import asyncio
from typing import Any

import anyio
from openjiuwen.core.common.logging import logger


def install_shutdown_guards(
    client_types: tuple[type, ...],
    tool_manager: type,
    wrapped_methods: set[tuple[type, str]],
    *,
    disconnect_timeout: float,
    terminate_timeout: float,
) -> None:
    """Install teardown guards using the caller's existing idempotency registry."""
    def _wrap_disconnect_with_timeout(cls: type) -> None:
        """Bound disconnect() teardown and ensure owner tasks never leak on cancel."""
        key = (cls, "disconnect")
        if key in wrapped_methods:
            return
        wrapped_methods.add(key)
        orig = getattr(cls, "disconnect")

        async def wrapped(self, *args, **kwargs):
            explicit = kwargs.get("timeout")
            if not isinstance(explicit, (int, float)) or explicit <= 0:
                kwargs["timeout"] = disconnect_timeout
            try:
                return await orig(self, *args, **kwargs)
            except asyncio.CancelledError:
                # If an outer shutdown timeout cancels disconnect() while waiting
                # on the owner task, still stop the owner task so it cannot leak
                # into asyncio.run() teardown and stall loop shutdown.
                if hasattr(self, "_lazy_reconnect"):
                    setattr(self, "_lazy_reconnect", False)
                if hasattr(self, "_stopping"):
                    setattr(self, "_stopping", True)
                owner_task = getattr(self, "_owner_task", None)
                if owner_task is not None and not owner_task.done():
                    owner_task.cancel()
                    setattr(self, "_owner_task", None)
                raise

        setattr(cls, "disconnect", wrapped)

    def _wrap_terminate_session_with_timeout() -> None:
        """Bound StreamableHTTP best-effort DELETE session termination on close."""
        try:
            from mcp.client.streamable_http import StreamableHTTPTransport
        except ImportError:
            return
        key = (StreamableHTTPTransport, "terminate_session")
        if key in wrapped_methods:
            return
        wrapped_methods.add(key)
        orig = getattr(StreamableHTTPTransport, "terminate_session")

        async def wrapped(self, client, *args, **kwargs):
            limit = terminate_timeout
            result = None
            with anyio.move_on_after(limit) as cancel_scope:
                result = await orig(self, client, *args, **kwargs)
            if cancel_scope.cancelled_caught:
                logger.warning(
                    "[mcp-timeout] StreamableHTTPTransport.terminate_session "
                    "timed out after %.1fs (skipping): %s",
                    limit,
                    getattr(self, "url", "?"),
                )
                return None
            return result

        setattr(StreamableHTTPTransport, "terminate_session", wrapped)

    def _wrap_tool_mgr_release(tool_mgr_cls: type) -> None:
        """Disconnect registered MCP clients concurrently on Runner.stop()."""
        key = (tool_mgr_cls, "release")
        if key in wrapped_methods:
            return
        wrapped_methods.add(key)

        async def wrapped_release(self) -> None:
            resources = list(getattr(self, "_mcp_server_resources", {}).values())
            if not resources:
                return

            async def _disconnect_one(res: Any) -> None:
                try:
                    await res.client.disconnect()
                except Exception as exc:
                    logger.debug(
                        "[mcp-timeout] ToolMgr.release ignored disconnect error for %s: %r",
                        getattr(getattr(res, "config", None), "server_name", "?"),
                        exc,
                    )

            await asyncio.gather(*(_disconnect_one(res) for res in resources))

        setattr(tool_mgr_cls, "release", wrapped_release)

    for client_type in client_types:
        _wrap_disconnect_with_timeout(client_type)
    _wrap_terminate_session_with_timeout()
    _wrap_tool_mgr_release(tool_manager)
