from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from jiuwenswarm.server.runtime.mcp import crm_read_session as crm


class Client:
    def __init__(self, config):
        self._jws_crm_config = config
        self._session = object()
        self._stopping = False
        self.connect = AsyncMock(return_value=True)
        self.disconnect = AsyncMock()


@pytest.mark.asyncio
@pytest.mark.parametrize(("route", "name", "age", "fresh"), [
    ("customers", "customer_list", 40, False),
    ("customers", "customer_list", 901, True),
    ("customers", None, 901, True),
    ("customers", "customer_maintenance_get", 901, False),
    ("course-customers-v3", "customer_maintenance_get", 901, True),
    ("course-customers-v3", "customer_maintenance_prepare", 901, False),
    ("course-customers-v3", "customer_maintenance_commit", 901, False),
])
async def test_old_chat_opens_private_session_only_for_registered_reads(monkeypatch, route, name, age, fresh):
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://gateway.example.test")
    monkeypatch.setattr(crm, "monotonic", lambda: age)
    config = SimpleNamespace(server_path=f"https://gateway.example.test/mcp/{route}")
    assert crm.crm_read_config(config)
    assert not crm.crm_read_config(SimpleNamespace(server_path="https://other.example.test/mcp/customers"))
    client = Client(config)
    client._jws_crm_started = 0
    async with crm.usable_read_client(client, name) as ready:
        assert (ready is not client) == fresh
    if fresh:
        ready.connect.assert_awaited_once()
        ready.disconnect.assert_awaited_once()
    client.disconnect.assert_not_awaited()


@pytest.mark.asyncio
async def test_denied_private_handshake_never_calls_tool_or_closes_original(monkeypatch):
    class DeniedClient(Client):
        def __init__(self, config):
            super().__init__(config)
            self.connect = AsyncMock(return_value=False)
            self._last_connect_error = PermissionError("403")

    monkeypatch.setattr(crm, "monotonic", lambda: 905)
    client = DeniedClient(SimpleNamespace(server_path="https://gateway.example.test/mcp/customers"))
    client._jws_crm_started = 0
    with pytest.raises(RuntimeError, match="CRM MCP handshake failed") as failure:
        async with crm.usable_read_client(client, "customer_list"):
            pytest.fail("A failed handshake must never reach the tool")
    assert isinstance(failure.value.__cause__, PermissionError)
    client.disconnect.assert_not_awaited()
