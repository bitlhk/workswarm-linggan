"""Keep a long-lived desktop chat usable across UAG's 15-minute CRM session lease."""
from contextlib import asynccontextmanager
from time import monotonic

import httpx
from anyio import CancelScope
from jiuwenswarm.common.uag_identity import is_uag_url


def crm_read_config(config):
    path = getattr(config, "server_path", None)
    if not isinstance(path, str) or not path.startswith("https://"):
        return False
    try:
        url = httpx.URL(path)
    except httpx.InvalidURL:
        return False
    return is_uag_url(url) and url.path in {"/mcp/customers", "/mcp/course-customers-v3"}


@asynccontextmanager
async def usable_read_client(client, tool=None):
    config = getattr(client, "_jws_crm_config", None)
    started = getattr(client, "_jws_crm_started", None)
    names = {None, "customer_list", "customer_context_probe", "customer_profile_get"}
    if config and httpx.URL(config.server_path).path == "/mcp/course-customers-v3":
        names.add("customer_maintenance_get")
    if (not config or started is None or tool not in names or monotonic() - started < 14 * 60
            or client._session is None or client._stopping):
        yield client
        return
    # A private, short-lived SDK client avoids tearing down a concurrent call. Its
    # normal handshake and tools/call each use the desktop's current identity.
    fresh = type(client)(config)
    timeout = getattr(client, "_jws_call_timeout", 30.0)
    try:
        if not await fresh.connect(timeout=timeout):
            raise RuntimeError("CRM MCP handshake failed") from fresh._last_connect_error
        yield fresh
    finally:
        with CancelScope(shield=True):
            await fresh.disconnect(timeout=timeout)
