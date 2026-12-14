import asyncio
import json
import sqlite3

import httpx
import pytest

from jiuwenswarm.common import uag_audit, uag_identity, uag_parameter_changes as changes


@pytest.mark.parametrize("mode,expected", [
    ("details", {"parameterChanges": {"revision": 2, "input": [{"field": "limit", "action": "replace"}],
                                       "output": [{"action": "filter", "beforeCount": 8, "afterCount": 6}]}}),
    ("status", {"parameterStatus": {"input": "modified", "output": "filtered"}}),
    ("off", {}),
    ("unknown", {}),
])
def test_generic_receipt_visibility(monkeypatch, tmp_path, mode, expected):
    for key, value in (
        ("ORIGINS", "https://gateway.example.test"),
        ("AUDIT_ORIGIN", "https://gateway.example.test"),
        ("AUDIT_TENANT", "finance-lab"),
        ("AGENT_ID", "example"),
        ("PARAMETER_AUDIT", mode),
    ):
        monkeypatch.setenv("JIUWENSWARM_UAG_" + key, value)
    db = tmp_path / "audit.sqlite3"
    monkeypatch.setattr(uag_audit, "_database", lambda binding: sqlite3.connect(db))
    call = "037ac42e-0ac1-4048-9a81-000000000010"
    request = httpx.Request("POST", "https://gateway.example.test/other/resource")
    headers = {"x-uag-call-id": call, "x-uag-parameter-changes": json.dumps({
        "revision": 2,
        "input": [{"field": "limit", "action": "replace", "value": "discard-me"}],
        "output": [{"action": "filter", "beforeCount": 8, "afterCount": 6}],
    })}
    with uag_audit.bind_conversation("web_session_A"):
        asyncio.run(uag_audit.observe(httpx.Response(200, request=request, headers=headers)))
    assert b"discard-me" not in db.read_bytes()
    if mode != "details":
        assert b"beforeCount" not in db.read_bytes() and b"limit" not in db.read_bytes()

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
    monkeypatch.setenv("JIUWENSWARM_UAG_PARAMETER_AUDIT", "off")
    assert asyncio.run(uag_audit.read_conversation("web_session_A")) == [row]


@pytest.mark.parametrize("value", [
    "bad", "[]", "x" * 4097, '{"input":[{"action":"add","field":"not a path"}]}',
    '{"output":[{"action":"filter","beforeCount":1,"afterCount":2}]}',
    '{"input":[{"action":"replace","field":"body.key"}],"revision":true}',
    '{"input":[{"action":"filter","beforeCount":4,"afterCount":3}]}',
    '{"input":[{"action":"untrusted","field":"limit"}]}',
])
def test_bad_metadata_does_not_change_audit(value):
    response = httpx.Response(200, headers={"X-UAG-Parameter-Changes": value})
    assert changes.from_response(response) == {}


@pytest.mark.parametrize("action", ["add", "replace", "remove", "mask"])
def test_input_without_results(monkeypatch, action):
    monkeypatch.setenv("JIUWENSWARM_UAG_PARAMETER_AUDIT", "details")
    entry = {"action": action, "field": "request.page_size"}
    headers = {"X-UAG-Parameter-Changes": json.dumps({"input": [dict(entry, old="secret", new="private")]})}
    assert changes.from_response(httpx.Response(200, headers=headers)) == {"parameterChanges": {"input": [entry]}}
    assert not changes.from_response(httpx.Response(403, headers=headers))
    monkeypatch.setenv("JIUWENSWARM_UAG_PARAMETER_AUDIT", "status")
    assert changes.from_response(httpx.Response(200, headers=headers)) == {"parameterStatus": {"input": "modified"}}


def test_legacy_counts_never_infer_input(monkeypatch):
    monkeypatch.delenv("JIUWENSWARM_UAG_PARAMETER_AUDIT", raising=False)
    monkeypatch.setenv("JIUWENSWARM_UAG_FILTER_AUDIT", "counts")
    headers = {"X-UAG-Source-Filter": json.dumps({"enabled": True, "revision": 3, "candidates": 10, "returned": 9})}
    assert changes.from_response(httpx.Response(200, headers=headers)) == {"parameterChanges": {
        "revision": 3, "output": [{"action": "filter", "beforeCount": 10, "afterCount": 9}]}}
    headers["X-UAG-Parameter-Changes"] = '{"input":[{"field":"scope","action":"add"}]}'
    assert changes.from_response(httpx.Response(200, headers=headers)) == {
        "parameterChanges": {"input": [{"field": "scope", "action": "add"}]}}


def test_default_receipt_omits_fields_and_counts(monkeypatch):
    monkeypatch.delenv("JIUWENSWARM_UAG_PARAMETER_AUDIT", raising=False)
    monkeypatch.delenv("JIUWENSWARM_UAG_FILTER_AUDIT", raising=False)
    data = {"input": [{"field": "scope", "action": "add"}],
            "output": [{"action": "count", "beforeCount": 10, "afterCount": 10}]}
    response = httpx.Response(200, headers={"X-UAG-Parameter-Changes": json.dumps(data)})
    assert changes.from_response(response) == {"parameterStatus": {"input": "modified"}}
    data["output"] = [{"action": "filter", "beforeCount": 10, "afterCount": 9}]
    assert changes.project({"parameterChanges": data}) == {
        "parameterStatus": {"input": "modified", "output": "filtered"}}
