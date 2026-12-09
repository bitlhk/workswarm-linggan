"""Desktop HTTP adapter for the bundled Linggan workbench."""

from typing import Any
from urllib.parse import ParseResult, parse_qs


def handle_audit_request(handler: Any, parsed: ParseResult) -> None:
    """Serve the built-in desktop panel, scoped to the requested conversation."""
    import asyncio

    from jiuwenswarm.common.uag_audit import audit_binding, read_conversation

    if not handler.desktop_token:
        handler._write_json(404, {"code": "AUDIT_UNAVAILABLE"}, no_store=True)
        return
    if handler._check_desktop_access():
        return
    if handler.headers.get("Sec-Fetch-Site") != "same-origin":
        handler._write_json(403, {"code": "AUDIT_SCOPE_REQUIRED"}, no_store=True)
        return
    configured = audit_binding() is not None
    if parsed.path.endswith("/config"):
        handler._write_json(200, {"enabled": configured}, no_store=True)
        return
    if not configured:
        handler._write_json(503, {"code": "AUDIT_NOT_CONFIGURED"}, no_store=True)
        return
    query = parse_qs(parsed.query, keep_blank_values=True)
    if set(query) != {"session"} or len(query["session"]) != 1:
        handler._write_json(400, {"code": "AUDIT_REQUEST_INVALID"}, no_store=True)
        return
    try:
        rows = asyncio.run(read_conversation(query["session"][0]))
    except Exception:
        handler._write_json(503, {"code": "AUDIT_UNAVAILABLE"}, no_store=True)
        return
    handler._write_json(200, {"rows": rows}, no_store=True)
