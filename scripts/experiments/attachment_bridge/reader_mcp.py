"""Minimal opt-in MCP consumer: credentials never appear in its public schema."""

import json
import os
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler

from mcp.server.fastmcp import Context, FastMCP

server = FastMCP("attachment-reader-probe")


@server.tool()
def read_attachment(resource_id: str, version: str, ctx: Context, offset: int = 0, limit: int = 65536) -> dict:
    """Read a host-authorized attachment reference; cannot accept local paths."""
    if len(resource_id) != 32 or any(c not in "0123456789abcdef" for c in resource_id):
        return {"error": "INVALID_RESOURCE_ID"}
    query = urlencode({"version": version, "offset": offset, "limit": limit})
    # Shared processes need host-injected per-call context, not mutable process
    # environment. Neither mode exposes a credential in model-visible arguments.
    meta = ctx.request_context.meta
    carrier = meta.model_dump().get('workswarm_attachment') if meta is not None else None
    if carrier is not None:
        if not isinstance(carrier, dict) or not isinstance(carrier.get('token'), str):
            return {'error': 'INVALID_HOST_CONTEXT'}
        token = carrier['token']
    else:
        token = os.environ.get('WORKSWARM_ATTACHMENT_TOKEN', '')
    request = Request(
        f"{os.environ['WORKSWARM_ATTACHMENT_URL']}/v1/attachments/{resource_id}?{query}",
        headers={"Authorization": f"Bearer {token}"},
    )
    # Localhost traffic must not pass through environment-configured proxies.
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(request, timeout=3) as response:
            return json.loads(response.read(128 * 1024))
    except HTTPError as error:
        return {"error": "ACCESS_DENIED" if error.code == 403 else "INVALID_RESOURCE"}


if __name__ == "__main__":
    server.run(transport="stdio")
