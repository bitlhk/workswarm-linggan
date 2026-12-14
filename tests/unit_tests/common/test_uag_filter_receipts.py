import asyncio
import json
import sqlite3

import httpx
import pytest

from jiuwenswarm.common import uag_audit, uag_identity


@pytest.mark.parametrize("mode,expected", [
    ("counts", {"sourceFilter": {"enabled": True, "revision": 2, "candidates": 8, "returned": 6}}),
    ("status", {"filterStatus": "filtered"}),
    ("off", {}),
    ("unknown", {}),
])
def test_generic_receipt_visibility(monkeypatch, tmp_path, mode, expected):
    for key, value in (
        ("ORIGINS", "https://gateway.example.test"),
        ("AUDIT_ORIGIN", "https://gateway.example.test"),
        ("AUDIT_TENANT", "finance-lab"),
        ("AGENT_ID", "example"),
        ("FILTER_AUDIT", mode),
    ):
        monkeypatch.setenv("JIUWENSWARM_UAG_" + key, value)
    db = tmp_path / "audit.sqlite3"
    monkeypatch.setattr(uag_audit, "_database", lambda binding: sqlite3.connect(db))
    call = "037ac42e-0ac1-4048-9a81-000000000010"
    request = httpx.Request("POST", "https://gateway.example.test/other/resource")
    headers = {"x-uag-call-id": call, "x-uag-source-filter": json.dumps({
        "enabled": True, "revision": 2, "candidates": 8, "returned": 6, "extra": "discard-me",
    })}
    with uag_audit.bind_conversation("web_session_A"):
        asyncio.run(uag_audit.observe(httpx.Response(200, request=request, headers=headers)))
    assert b"discard-me" not in db.read_bytes()
    if mode != "counts":
        assert b"candidates" not in db.read_bytes()

    row = {"callId": call, "outcome": "released"}
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"rows": [row]}))
    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **opts: client(transport=transport, **opts))

    async def credential():
        return "test-session"

    monkeypatch.setattr(uag_identity, "_credential", credential)
    assert asyncio.run(uag_audit.read_conversation("web_session_A")) == [row | expected]
    assert asyncio.run(uag_audit.read_conversation("web_session_B")) == []
    row["outcome"] = "denied"
    assert asyncio.run(uag_audit.read_conversation("web_session_A")) == [row]
    row["outcome"] = "released"
    monkeypatch.setenv("JIUWENSWARM_UAG_FILTER_AUDIT", "off")
    assert asyncio.run(uag_audit.read_conversation("web_session_A")) == [row]


@pytest.mark.parametrize("value", ["bad", "[]", "x" * 1025, '{"enabled":true,"revision":1,"candidates":1,"returned":2}'])
def test_bad_metadata_does_not_change_audit(value):
    assert uag_audit._filter_receipt(httpx.Response(200, headers={"X-UAG-Source-Filter": value})) is None
