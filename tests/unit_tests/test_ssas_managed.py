# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Managed observation delivery and real subprocess regression tests."""

import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
import pytest
from agent_ssas.core.framework.config.settings import AgentSSASConfig
from openjiuwen.core.foundation.llm.schema.message import AssistantMessage, SystemMessage
from openjiuwen.core.foundation.tool.schema import ToolOutput
from openjiuwen.harness.tools.tool_discovery.tool_call import RelayedToolOutput
from pydantic_core import PydanticSerializationError

from jiuwenswarm.server.runtime.agent_adapter import ssas_managed as managed


def _event(index: int) -> dict:
    return {
        "common": {"event_type": "tool_input", "timestamp": 1797239812.0 + index, "session_id": "test"},
        "payload": {"tool_name": "local_read", "tool_args": {"number": index}},
        "metadata": {},
    }


def test_reject_enforcement():
    with pytest.raises(ValueError, match="observation"):
        managed.ManagedSSASBackend(AgentSSASConfig(decision_policy="active_protection"))


def test_outbox_rejects_unknown_payload_without_partial_write(tmp_path):
    outbox = managed._Outbox(tmp_path)
    outbox.initialize()
    with pytest.raises(PydanticSerializationError):
        outbox.append({"payload": {"response": object()}})
    assert outbox.first() is None


@pytest.mark.parametrize(
    ("event_type", "field", "value", "expected"),
    [
        ("llm_input", "messages", [SystemMessage(content="核查")], {"role": "system", "content": "核查"}),
        ("llm_output", "response", AssistantMessage(content="done"), {"role": "assistant", "content": "done"}),
        ("tool_output", "tool_result", ToolOutput(success=False, error="failed"), {"success": False, "error": "failed"}),
        (
            "tool_output",
            "tool_result",
            RelayedToolOutput(success=True, data={"result": [1, True]}, rendered_text="private text"),
            {"success": True, "data": {"result": [1, True]}},
        ),
    ],
)
def test_outbox_preserves_structured_rail_payload(tmp_path, event_type, field, value, expected):
    outbox = managed._Outbox(tmp_path)
    outbox.initialize()
    event = _event(1)
    event["common"]["event_type"] = event_type
    event["payload"] = {"content": {field: value}}
    outbox.append(event)
    _, body = outbox.first()
    assert b"private text" not in body
    received = json.loads(body)["raw_event"]["payload"]["content"][field]
    if field == "messages":
        assert len(received) == 1
        received = received[0]
    for key, item in expected.items():
        assert received[key] == item


@pytest.mark.asyncio
async def test_queued_events_survive_restart_and_are_ordered(tmp_path, monkeypatch):
    config = AgentSSASConfig(ssas_home=str(tmp_path))
    first = managed.ManagedSSASBackend(config)
    blocked = asyncio.Event()

    async def slow_connect():
        await blocked.wait()
        raise AssertionError("unexpected delivery")

    monkeypatch.setattr(first, "_connect", slow_connect)
    try:
        event = _event(1)
        await asyncio.wait_for(first.report_event(event), 3)
        event["payload"]["tool_args"]["number"] = 99
        await first.report_event(_event(2))
        monkeypatch.setattr(managed, "_MAX_BYTES", 1)
        with pytest.raises(BufferError):
            await first.report_event(_event(3))
    finally:
        await first.close()

    second = managed.ManagedSSASBackend(config)
    seen = []

    async def request(req):
        if req.url.path == "/api/v1/events":
            seen.append(json.loads(req.content)["raw_event"]["payload"]["tool_args"]["number"])
        return httpx.Response(200, json={"complete": True})

    second._client = httpx.AsyncClient(transport=httpx.MockTransport(request), base_url="http://test")
    try:
        await second.initialize()
        await asyncio.wait_for(second.wait_background_tasks(), 5)
        assert seen == [1, 2]
    finally:
        await second.close()


@pytest.mark.asyncio
async def test_transport_failure_retries_head_before_next_event(tmp_path, monkeypatch):
    backend = managed.ManagedSSASBackend(AgentSSASConfig(ssas_home=str(tmp_path)))
    attempts = []

    async def request(req):
        if req.url.path == "/api/v1/events":
            attempts.append(json.loads(req.content)["raw_event"]["payload"]["tool_args"]["number"])
            if len(attempts) == 1:
                return httpx.Response(503)
        return httpx.Response(200, json={"complete": True})

    async def connect():
        if backend._client is None:
            backend._client = httpx.AsyncClient(transport=httpx.MockTransport(request), base_url="http://test")
        return backend._client

    monkeypatch.setattr(backend, "_connect", connect)
    try:
        await backend.report_event(_event(1))
        await backend.report_event(_event(2))
        await asyncio.wait_for(backend.wait_background_tasks(), 6)
        assert attempts == [1, 1, 2]
    finally:
        await backend.close()


@pytest.mark.asyncio
async def test_real_child_authenticated_delivery_and_shutdown(tmp_path):
    config = AgentSSASConfig(ssas_home=str(tmp_path))
    backend = managed.ManagedSSASBackend(config)
    try:
        await backend.report_event(_event(1))
        await backend.report_event(_event(2))
        await asyncio.wait_for(backend.wait_background_tasks(), 55)
        process = backend._process
        assert process.returncode is None
        async with httpx.AsyncClient(trust_env=False) as client:
            result = await client.post(str(backend._client.base_url.join("/drain")))
            assert result.status_code == 401
        with closing(sqlite3.connect(Path(config.storage_path) / "ssas_core.db")) as db:
            rows = db.execute("SELECT data FROM raw_events ORDER BY id").fetchall()
        assert [json.loads(row[0])["payload"]["tool_args"]["number"] for row in rows] == [1, 2]
    finally:
        await backend.close()
    assert process.returncode == 0
