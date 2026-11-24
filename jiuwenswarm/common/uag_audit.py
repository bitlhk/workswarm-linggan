"""Per-conversation receipt IDs observed at the isolated desktop transport."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import time

import httpx

_SESSION = ContextVar("uag_audit_session", default="")
_SESSION_ID = re.compile(r"web_[a-zA-Z0-9_]{8,96}")
_CALL_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_TENANT = "fac26ba0-52d6-4534-b535-ade6bb17e9dd"
_READER = "https://localhost:24443/workswarm/audit/receipts"
_TTL_SECONDS = 1800
_LOGGER = logging.getLogger(__name__)


def enabled() -> bool:
    return os.environ.get("JIUWENSWARM_WORKSWARM_UAT_AUDIT") == "1"


@contextmanager
def bind_conversation(session_id: str):
    token = _SESSION.set(session_id if enabled() and _SESSION_ID.fullmatch(session_id or "") else "")
    try:
        yield
    finally:
        _SESSION.reset(token)

def current_conversation() -> str:
    return _SESSION.get()


def bind_sdk_tool_execution() -> None:
    """Carry the host's per-tool callback scope into the pinned SDK transport."""
    from functools import wraps

    from openjiuwen.core.single_agent.ability_manager import AbilityManager

    original = AbilityManager._execute_single_tool_call

    @wraps(original)
    async def execute(manager, tool_call, session, tag=None, callback_context=None):
        extra = getattr(callback_context, "extra", None)
        conversation = extra.get("__jiuwenswarm_session_id__") if isinstance(extra, dict) else None
        if isinstance(conversation, str) and _SESSION_ID.fullmatch(conversation):
            with bind_conversation(conversation):
                return await original(manager, tool_call, session, tag, callback_context)
        return await original(manager, tool_call, session, tag, callback_context)

    AbilityManager._execute_single_tool_call = execute


def _database():
    from jiuwenswarm.common.utils import get_user_workspace_dir

    profile = Path(get_user_workspace_dir()).resolve(strict=True)
    return sqlite3.connect(profile / "uag-uat-receipts.sqlite3", timeout=1)


async def observe(response: httpx.Response) -> None:
    request = response.request
    session = request.extensions.get("workswarm_audit_session", "") if request.method == "POST" else _SESSION.get()
    call_id = response.headers.get("x-uag-call-id", "")
    if (not _CALL_ID.fullmatch(call_id) or request.url.scheme != "https"
            or request.url.host != "localhost" or request.url.port != 24443
            or not request.url.path.startswith(f"/gateway/{_TENANT}/")):
        return
    if request.method == "POST":
        try:
            payload = json.loads(request.content)
        except (ValueError, httpx.RequestNotRead):
            return
        if not isinstance(payload, dict) or payload.get("method") != "tools/call":
            return
    elif request.method != "GET" or request.url.path.endswith("/mcp"):
        return
    if not session:
        _LOGGER.warning("Gateway tool receipt could not be associated with the active WorkSwarm conversation")
        return
    now = int(time.time())
    try:
        with closing(_database()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS receipts (session TEXT, call TEXT, seen INTEGER, PRIMARY KEY(session,call))")
            db.execute("DELETE FROM receipts WHERE seen < ?", (now - _TTL_SECONDS,))
            db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?,?)", (session, call_id, now))
    except sqlite3.Error:
        # Read-side display is independent of delivery of the business response.
        return


async def read_conversation(session_id: str) -> list[dict]:
    from jiuwenswarm.common.uag_identity import protect_client, is_uag_url
    import ssl

    if not enabled() or not _SESSION_ID.fullmatch(session_id) or not is_uag_url(httpx.URL(_READER)):
        raise ValueError("Audit unavailable")
    try:
        with closing(_database()) as db:
            calls = [row[0] for row in db.execute(
                "SELECT call FROM receipts WHERE session=? AND seen>=? ORDER BY seen DESC LIMIT 32",
                (session_id, int(time.time()) - _TTL_SECONDS))]
    except sqlite3.OperationalError as error:
        if "no such table" in str(error):
            return []
        raise
    if not calls:
        return []
    from jiuwenswarm.common.utils import get_user_workspace_dir

    profile = Path(get_user_workspace_dir())
    ca = ssl.create_default_context(cafile=str(profile / "workswarm-uat-ca.pem"))
    async with protect_client(httpx.AsyncClient(
        verify=ca, trust_env=False, timeout=12, follow_redirects=False
    )) as client:
        response = await client.post(_READER, json={"tenantId": _TENANT, "callIds": calls})
        response.raise_for_status()
        rows = response.json()["rows"]
        if not isinstance(rows, list) or len(rows) > len(calls):
            raise ValueError("Invalid gateway audit projection")
        return rows
