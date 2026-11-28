"""Minimal second consumer for the host bridge; never accepts local paths."""

import hashlib
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from mcp.server.fastmcp import Context, FastMCP

mcp = FastMCP("host-attachment-reader")


@mcp.tool()
def read_attachment(resource_id: str, version: str, ctx: Context) -> dict:
    """Read a host attachment reference after the host has confirmed consent."""
    meta = ctx.request_context.meta
    payload = meta.model_dump() if hasattr(meta, "model_dump") else meta
    grant = payload.get("workswarm_attachment") if isinstance(payload, dict) else None
    if not isinstance(grant, dict):
        raise ValueError("HOST_ATTACHMENT_CONSENT_REQUIRED")
    descriptor = next((item for item in grant["resources"] if item["resource_id"] == resource_id and item["version"] == version), None)
    if descriptor is None or not 0 <= descriptor["size_bytes"] <= 1024 * 1024:
        raise ValueError("HOST_ATTACHMENT_REFERENCE_INVALID")
    endpoint = urlsplit(grant["url"])
    if endpoint.scheme != "http" or endpoint.hostname != "127.0.0.1" or endpoint.path != "/read":
        raise ValueError("HOST_ATTACHMENT_ENDPOINT_INVALID")
    data = bytearray()
    opener = build_opener(ProxyHandler({}))
    while len(data) < descriptor["size_bytes"]:
        count = min(65536, descriptor["size_bytes"] - len(data))
        query = urlencode({"resource_id": resource_id, "version": version, "offset": len(data), "length": count})
        request = Request(grant["url"] + "&" + query, headers={"Authorization": "Bearer " + grant["token"]})
        with opener.open(request, timeout=5) as response:
            chunk = response.read(count + 1)
        if len(chunk) != count:
            raise ValueError("HOST_ATTACHMENT_CHUNK_INVALID")
        data.extend(chunk)
    if "sha256:" + hashlib.sha256(data).hexdigest() != version:
        raise ValueError("HOST_ATTACHMENT_DIGEST_MISMATCH")
    return {"filename": descriptor["filename"], "version": version,
            "size_bytes": len(data), "text": data.decode("utf-8")}


if __name__ == "__main__":
    mcp.run(transport="stdio")
