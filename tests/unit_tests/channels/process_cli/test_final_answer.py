"""TDD unit tests for H1: Process CLI final_answer exposure & FlashRSI vendor alignment."""

from __future__ import annotations

import importlib
import io
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from jiuwenswarm.channels.process_cli.machine import run_machine
from jiuwenswarm.channels.process_cli.machine_io import OneShotWriter
from jiuwenswarm.channels.process_cli.machine_result import RunSummary
from jiuwenswarm.channels.process_cli.protocol.model import OneShotRunInput, OneShotRunResult
from jiuwenswarm.channels.process_cli.protocol.schema import protocol_schema
from jiuwenswarm.runtime.events import RuntimeEvent


def _validate_result_schema(record: dict[str, Any]) -> list[str]:
    schema = protocol_schema()
    validator = Draft202012Validator({"$ref": "#/$defs/result", "$defs": schema["$defs"]})
    return [error.message for error in validator.iter_errors(record)]


def _load_vendor_adapter_module():
    repo_root = Path(__file__).resolve().parents[4]
    vendor_root = (
        repo_root
        / "jiuwenswarm"
        / "resources"
        / "application_plugins"
        / "flash-rsi-lab"
        / "flashrsi_vendor"
    )
    if str(vendor_root) not in sys.path:
        sys.path.insert(0, str(vendor_root))
    return importlib.import_module("flashrsi.agents.jiuwenswarm")


def _make_stub_client_factory(events_to_emit: list[RuntimeEvent]):
    @dataclass
    class _ModeDesc:
        mode: str = "agent.work.normal"
        work_mode: str = "work"

    class _StubClient:
        async def start(self) -> None:
            return None

        async def describe_session(self, *, session_id: str):
            return None

        def resolve_mode_capability(self, _mode: object) -> _ModeDesc:
            return _ModeDesc()

        async def create_or_resume_session(self, *, channel_id: str, session_id: str | None) -> str:
            return session_id or "sess-final-answer"

        async def stream(self, request):
            for event in events_to_emit:
                yield RuntimeEvent(
                    request_id=request.request_id,
                    channel_id=request.channel_id,
                    session_id=request.session_id,
                    payload=event.payload,
                    is_complete=event.is_complete,
                    ok=event.ok,
                )

        async def cleanup_session(self, *, channel_id: str, session_id: str) -> bool:
            return True

        async def close(self) -> None:
            return None

    return _StubClient


def _patch_machine_session_io(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jiuwenswarm.channels.process_cli.machine.SessionLease.acquire", lambda self: None)
    monkeypatch.setattr("jiuwenswarm.channels.process_cli.machine.SessionLease.release", lambda self: None)
    monkeypatch.setattr("jiuwenswarm.channels.process_cli.machine.bind_agent", lambda *a, **kw: None)

    async def _noop_flush() -> None:
        return None

    monkeypatch.setattr("jiuwenswarm.channels.process_cli.machine._flush_session_writes", _noop_flush)


def _ev(event_type: str, extra: dict[str, Any] | None = None, *, is_complete: bool = False) -> RuntimeEvent:
    payload: dict[str, Any] = {"event_type": event_type}
    if extra:
        payload.update(extra)
    return RuntimeEvent(
        request_id="req-1",
        channel_id="process_cli",
        session_id="sess-1",
        payload=payload,
        is_complete=is_complete,
        ok=True,
    )


@pytest.mark.asyncio
async def test_plain_chat_without_tools_sets_identical_output_and_final_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Plain chat without tools populates both output and final_answer identically."""
    _patch_machine_session_io(monkeypatch)
    events = [
        _ev("chat.delta", {"delta": "普通对话"}),
        _ev("chat.delta", {"delta": "最终回复"}),
        _ev("chat.final", {"content": "普通对话最终回复"}, is_complete=True),
    ]
    writer = OneShotWriter(io.StringIO(), request_id="req-plain")
    result = await run_machine(
        OneShotRunInput(schema_version="0.2", input="你好"),
        writer,
        client_factory=_make_stub_client_factory(events),
    )

    assert result.output == "普通对话最终回复"
    assert result.final_answer == "普通对话最终回复"
    encoded = result.to_dict()
    assert encoded["final_answer"] == "普通对话最终回复"
    assert _validate_result_schema(encoded) == []
    assert OneShotRunResult.from_dict(encoded).final_answer == "普通对话最终回复"


@pytest.mark.asyncio
async def test_tool_preamble_excluded_from_final_answer_while_output_preserved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ReAct tool preamble is excluded from final_answer while output remains backward-compatible."""
    _patch_machine_session_io(monkeypatch)
    preamble = "我会先加载 first-impression 技能并查询客户画像。"
    clean_reply = "林明澈（模拟），32岁，风险偏好稳健偏积极，核心持仓以固收+为主。"
    events = [
        _ev("chat.delta", {"delta": preamble}),
        _ev("chat.tool_call", {"tool": {"name": "skill_tool", "call_id": "tc-1", "arguments": {"skill_name": "first-impression"}}}),
        _ev("chat.tool_result", {"tool": {"name": "skill_tool", "call_id": "tc-1", "result": "loaded"}}),
        _ev("chat.delta", {"delta": clean_reply}),
        _ev("chat.final", {"content": clean_reply}, is_complete=True),
    ]
    writer = OneShotWriter(io.StringIO(), request_id="req-preamble")
    result = await run_machine(
        OneShotRunInput(schema_version="0.2", input="请介绍林明澈"),
        writer,
        client_factory=_make_stub_client_factory(events),
    )

    # Backward compatibility: output keeps full delta stream
    assert result.output == preamble + clean_reply
    # H1: final_answer strips the pre-tool narration completely
    assert result.final_answer == clean_reply
    encoded = result.to_dict()
    assert encoded["final_answer"] == clean_reply
    assert _validate_result_schema(encoded) == []

    vendor = _load_vendor_adapter_module()
    assert hasattr(vendor, "_extract_user_facing_output")
    assert vendor._extract_user_facing_output(encoded) == clean_reply


@pytest.mark.asyncio
async def test_multi_round_tool_calls_strip_all_preambles_and_match_chat_final(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Multi-round ReAct narration across multiple tool calls is stripped cleanly."""
    _patch_machine_session_io(monkeypatch)
    final_text = "综合持仓与交易记录分析：建议维持现有股债均衡比例。"
    events = [
        _ev("chat.delta", {"delta": "搜索返回无关结果。"}),
        _ev("chat.tool_call", {"tool": {"name": "mcp_search", "call_id": "tc-1"}}),
        _ev("chat.delta", {"delta": "我改为直接搜索客户编号。"}),
        _ev("chat.tool_call", {"tool": {"name": "mcp_customer", "call_id": "tc-2"}}),
        _ev("chat.delta", {"delta": "现在读取客户画像。"}),
        _ev("host_tool.requested", {"name": "read_task_evidence", "call_id": "ht-1"}),
        _ev("chat.delta", {"delta": final_text}),
        _ev("chat.final", {"content": final_text}, is_complete=True),
    ]
    writer = OneShotWriter(io.StringIO(), request_id="req-multi-tool")
    result = await run_machine(
        OneShotRunInput(schema_version="0.2", input="分析持仓"),
        writer,
        client_factory=_make_stub_client_factory(events),
    )

    assert result.final_answer == final_text
    assert "搜索返回无关结果" not in (result.final_answer or "")
    assert "现在读取客户画像" not in (result.final_answer or "")
    vendor = _load_vendor_adapter_module()
    assert vendor._extract_user_facing_output(result.to_dict()) == final_text


@pytest.mark.asyncio
async def test_trailing_side_effect_tool_call_falls_back_safely_to_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When the last step is a side-effect tool call with no trailing text, fallback never returns empty."""
    _patch_machine_session_io(monkeypatch)
    pre_tool_summary = "已完成核心结论整理，即将写入输出文件。"
    events = [
        _ev("chat.delta", {"delta": pre_tool_summary}),
        _ev("chat.tool_call", {"tool": {"name": "write_file", "call_id": "tc-write"}}),
        _ev("chat.tool_result", {"tool": {"name": "write_file", "call_id": "tc-write", "result": "ok"}}),
        _ev("chat.final", {"content": ""}, is_complete=True),
    ]
    writer = OneShotWriter(io.StringIO(), request_id="req-trailing-tool")
    result = await run_machine(
        OneShotRunInput(schema_version="0.2", input="写入报告"),
        writer,
        client_factory=_make_stub_client_factory(events),
    )

    assert result.output == pre_tool_summary
    assert result.final_answer is None
    encoded = result.to_dict()
    assert _validate_result_schema(encoded) == []

    vendor = _load_vendor_adapter_module()
    assert vendor._extract_user_facing_output(encoded) == pre_tool_summary
    # Whitespace-only final_answer must also fall back to output safely
    assert vendor._extract_user_facing_output({"output": pre_tool_summary, "final_answer": "  \n\t "}) == pre_tool_summary


def test_run_summary_final_answer_resets_on_host_tool_requested() -> None:
    """RunSummary.final_answer resets on both chat.tool_call and host_tool.requested."""
    summary = RunSummary()
    summary.observe(_ev("chat.delta", {"delta": "先调用宿主工具读取证据。"}))
    summary.observe(_ev("host_tool.requested", {"name": "read_task_evidence", "call_id": "ht-1"}))
    summary.observe(_ev("chat.delta", {"delta": '{"schema":"workswarm.a2-judgment.v1"}'}))
    summary.observe(_ev("chat.final", {"content": '{"schema":"workswarm.a2-judgment.v1"}'}, is_complete=True))

    assert summary.final_answer == '{"schema":"workswarm.a2-judgment.v1"}'
    assert "先调用宿主工具读取证据" in (summary.output or "")
