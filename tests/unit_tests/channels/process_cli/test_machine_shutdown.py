"""TDD unit tests for Process CLI shutdown & remote MCP HTTP teardown resilience."""

from __future__ import annotations

import asyncio
import io
import time
import types
from dataclasses import dataclass

import httpx
import pytest

from jiuwenswarm.channels.process_cli.machine import run_machine
from jiuwenswarm.channels.process_cli.machine_entry import _run_async
from jiuwenswarm.channels.process_cli.machine_io import OneShotWriter
from jiuwenswarm.channels.process_cli.machine_signals import CommandSignals
from jiuwenswarm.channels.process_cli.protocol import OneShotRunInput, OneShotRunResult, RunStatus
from jiuwenswarm.runtime.events import RuntimeEvent
from jiuwenswarm.server.runtime.mcp import call_timeout_patch


@pytest.mark.asyncio
async def test_terminate_session_hang_is_bounded_by_timeout_patch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hung remote MCP DELETE on close must time out quickly instead of stalling 60s+."""
    from mcp.client.streamable_http import StreamableHTTPTransport

    call_timeout_patch.apply_mcp_call_timeout_patch()
    assert hasattr(call_timeout_patch, "DEFAULT_TERMINATE_SESSION_TIMEOUT")
    assert 0 < call_timeout_patch.DEFAULT_TERMINATE_SESSION_TIMEOUT <= 2.0

    monkeypatch.setattr(call_timeout_patch, "DEFAULT_TERMINATE_SESSION_TIMEOUT", 0.15)

    async def _slow_delete(request: httpx.Request) -> httpx.Response:
        assert request.method == "DELETE"
        await asyncio.sleep(30.0)
        return httpx.Response(204)

    transport = StreamableHTTPTransport("https://gateway.example.invalid/mcp/customers")
    transport.session_id = "sess-hang-test"

    started = time.monotonic()
    async with httpx.AsyncClient(transport=httpx.MockTransport(_slow_delete)) as client:
        await asyncio.wait_for(transport.terminate_session(client), timeout=1.0)
    elapsed = time.monotonic() - started
    assert elapsed < 0.8


@pytest.mark.asyncio
async def test_disconnect_uses_bounded_default_timeout_and_cancels_owner_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """StreamableHttpClient.disconnect must default to bounded timeout and never leak owner task."""
    from openjiuwen.core.foundation.tool.mcp.client.streamable_http_client import (
        StreamableHttpClient,
    )

    call_timeout_patch.apply_mcp_call_timeout_patch()
    assert hasattr(call_timeout_patch, "DEFAULT_DISCONNECT_TIMEOUT")
    assert 0 < call_timeout_patch.DEFAULT_DISCONNECT_TIMEOUT <= 3.0

    client = StreamableHttpClient("https://gateway.example.invalid/mcp/customers", name="customers")
    observed_timeouts: list[float] = []

    async def _fake_do_disconnect(*, timeout: float) -> bool:
        observed_timeouts.append(timeout)
        return True

    monkeypatch.setattr(client, "_do_disconnect", _fake_do_disconnect)
    ok = await client.disconnect()
    assert ok is True
    assert observed_timeouts == [call_timeout_patch.DEFAULT_DISCONNECT_TIMEOUT]

    # External cancellation while awaiting _submit must still cancel & clear _owner_task.
    client2 = StreamableHttpClient("https://gateway.example.invalid/mcp/products", name="products")
    owner_task = asyncio.create_task(asyncio.sleep(30.0))
    client2._owner_task = owner_task
    client2._lazy_reconnect = True

    async def _stuck_submit(_cmd):
        await asyncio.sleep(30.0)

    monkeypatch.setattr(client2, "_submit", _stuck_submit)
    disconnect_task = asyncio.create_task(client2.disconnect())
    await asyncio.sleep(0.05)
    disconnect_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await disconnect_task
    await asyncio.sleep(0)
    assert owner_task.cancelled() or owner_task.done()
    assert client2._owner_task is None
    assert client2._stopping is True
    assert client2._lazy_reconnect is False


@pytest.mark.asyncio
async def test_tool_mgr_release_disconnects_mcp_clients_concurrently() -> None:
    """ToolMgr.release must disconnect multiple MCP clients concurrently and tolerate errors."""
    from openjiuwen.core.runner.resources_manager.tool_manager import ToolMgr

    call_timeout_patch.apply_mcp_call_timeout_patch()

    mgr = ToolMgr()
    calls: list[str] = []

    class _SlowClient:
        def __init__(self, name: str, *, fail: bool = False) -> None:
            self._name = name
            self._fail = fail

        async def disconnect(self) -> bool:
            calls.append(self._name)
            await asyncio.sleep(0.35)
            if self._fail:
                raise RuntimeError("remote 405")
            return True

    for idx in range(4):
        name = f"srv-{idx}"
        mgr._mcp_server_resources[name] = types.SimpleNamespace(
            config=types.SimpleNamespace(server_name=name),
            client=_SlowClient(name),
        )
    mgr._mcp_server_resources["srv-fail"] = types.SimpleNamespace(
        config=types.SimpleNamespace(server_name="srv-fail"),
        client=_SlowClient("srv-fail", fail=True),
    )

    started = time.monotonic()
    await mgr.release()
    elapsed = time.monotonic() - started

    assert set(calls) == {"srv-0", "srv-1", "srv-2", "srv-3", "srv-fail"}
    # 5 clients * 0.35s sequentially would take >= 1.75s; concurrent should be ~0.35s.
    assert elapsed < 0.9


def test_run_async_ignores_nonfatal_mcp_transport_asyncgen_shutdown_noise() -> None:
    """Non-fatal MCP HTTP asyncgen/anyio cancel-scope teardown noise must not fail a completed run."""
    signals = CommandSignals()

    class _FakeMcpAsyncGen:
        __qualname__ = "streamable_http_client"
        ag_code = types.SimpleNamespace(
            co_filename="/site-packages/mcp/client/streamable_http.py"
        )

    async def _completed_op() -> OneShotRunResult:
        loop = asyncio.get_running_loop()
        # Simulate shutdown_asyncgens() reporting an anyio cross-task cancel-scope
        # teardown error from an MCP streamable_http_client async generator after
        # signals.cleaning is entered.
        def _emit_mcp_shutdown_noise() -> None:
            signals.cleaning = True
            loop.call_exception_handler(
                {
                    "message": "an error occurred during closing of asynchronous generator <async_generator object streamable_http_client>",
                    "exception": RuntimeError(
                        "Attempted to exit cancel scope in a different task than it was entered in"
                    ),
                    "asyncgen": _FakeMcpAsyncGen(),
                }
            )

        _emit_mcp_shutdown_noise()
        return OneShotRunResult(
            sequence=1,
            request_id="req-mcp-ok",
            session_id="sess-mcp-ok",
            status=RunStatus.COMPLETED,
            exit_code=0,
            output="done",
        )

    result = _run_async(_completed_op(), signals)
    assert result.status == RunStatus.COMPLETED
    assert result.exit_code == 0
    assert result.error is None


def test_run_async_still_fails_closed_on_core_asyncio_shutdown_error() -> None:
    """Genuine non-transport asyncio shutdown failures must still fail closed with SHUTDOWN_FAILED."""
    signals = CommandSignals()

    async def _op_with_core_shutdown_error() -> OneShotRunResult:
        loop = asyncio.get_running_loop()
        signals.cleaning = True
        loop.call_exception_handler(
            {
                "message": "Task exception was never retrieved",
                "exception": RuntimeError("checkpointer flush failed"),
            }
        )
        return OneShotRunResult(
            sequence=1,
            request_id="req-core-fail",
            session_id="sess-core-fail",
            status=RunStatus.COMPLETED,
            exit_code=0,
            output="done",
        )

    result = _run_async(_op_with_core_shutdown_error(), signals)
    assert result.status == RunStatus.FAILED
    assert result.exit_code == 1
    assert result.error is not None
    assert result.error.code == "SHUTDOWN_FAILED"
    assert "asyncio_shutdown" in result.error.details.get("cleanup_errors", ())


@pytest.mark.asyncio
async def test_machine_cleanup_still_fails_closed_on_runtime_close_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Core client.close() failure must still surface SHUTDOWN_FAILED with runtime_close."""

    @dataclass
    class _ModeDesc:
        mode: str = "agent.fast"
        work_mode: str = "work"

    class _FailingCloseClient:
        async def start(self) -> None:
            return None

        async def describe_session(self, *, session_id: str):
            return None

        def resolve_mode_capability(self, _mode: object) -> _ModeDesc:
            return _ModeDesc()

        async def create_or_resume_session(self, *, channel_id: str, session_id: str | None) -> str:
            return session_id or "sess-close-fail"

        async def stream(self, request):
            yield RuntimeEvent(
                request_id=request.request_id,
                channel_id=request.channel_id,
                session_id=request.session_id,
                payload={"event_type": "chat.final", "content": "answer"},
                is_complete=True,
                ok=True,
            )

        async def cleanup_session(self, *, channel_id: str, session_id: str) -> bool:
            return True

        async def close(self) -> None:
            raise RuntimeError("core runtime close failure")

    monkeypatch.setattr(
        "jiuwenswarm.channels.process_cli.machine.SessionLease.acquire",
        lambda self: None,
    )
    monkeypatch.setattr(
        "jiuwenswarm.channels.process_cli.machine.SessionLease.release",
        lambda self: None,
    )
    monkeypatch.setattr(
        "jiuwenswarm.channels.process_cli.machine.bind_agent",
        lambda *args, **kwargs: None,
    )
    async def _noop_flush() -> None:
        return None

    monkeypatch.setattr(
        "jiuwenswarm.channels.process_cli.machine._flush_session_writes",
        _noop_flush,
    )

    writer = OneShotWriter(io.StringIO(), request_id="req-close-fail")
    run_input = OneShotRunInput(schema_version="0.2", input="hello")
    result = await run_machine(run_input, writer, client_factory=_FailingCloseClient)

    assert result.status == RunStatus.FAILED
    assert result.exit_code == 1
    assert result.error is not None
    assert result.error.code == "SHUTDOWN_FAILED"
    assert "runtime_close" in result.error.details.get("cleanup_errors", ())
