"""Per-conversation receipt IDs observed by the desktop transport."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import time

import httpx

from jiuwenswarm.common import uag_parameter_changes

_SESSION = ContextVar("uag_audit_session", default="")
_SESSION_ID = re.compile(r"web_[a-zA-Z0-9_]{8,96}")
_CALL_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_AUDIT_PATH = "/v1/audit/receipts"
MCP_REQUEST_EXTENSION = "workswarm_audit_mcp"
MCP_SESSION_EXTENSION = "workswarm_audit_session"
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class AuditBinding:
    reader: httpx.URL
    tenant: str
    agent_id: str

    def owns(self, url: httpx.URL) -> bool:
        """Accept receipt IDs only from a configured trusted gateway origin."""
        from jiuwenswarm.common.uag_identity import is_uag_url

        return is_uag_url(url)


def audit_binding() -> AuditBinding | None:
    from jiuwenswarm.common.uag_identity import (
        configured_uag_tenant, configured_uag_agent_id, is_uag_url, parse_trusted_origin,
    )

    try:
        reader = parse_trusted_origin(os.environ.get("JIUWENSWARM_UAG_AUDIT_ORIGIN", ""))
        tenant = configured_uag_tenant()
        if tenant is None or not is_uag_url(reader):
            return None
        code = configured_uag_agent_id()
        return AuditBinding(reader.copy_with(path=_AUDIT_PATH), tenant, code)
    except (ValueError, httpx.InvalidURL):
        return None


@contextmanager
def bind_conversation(session_id: str):
    token = _SESSION.set(session_id if _SESSION_ID.fullmatch(session_id or "") else "")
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


def _database(binding: AuditBinding):
    from jiuwenswarm.common.utils import get_user_workspace_dir

    profile = Path(get_user_workspace_dir()).resolve(strict=True)
    scope = sha256(f"{binding.reader}\n{binding.tenant}\n{binding.agent_id}".encode()).hexdigest()[:24]
    return sqlite3.connect(profile / f"uag-audit-{scope}.sqlite3", timeout=1)


async def observe(response: httpx.Response) -> None:
    request = response.request
    call_id = response.headers.get("x-uag-call-id", "")
    binding = audit_binding()
    if binding is None or not _CALL_ID.fullmatch(call_id) or not binding.owns(request.url):
        return
    if request.extensions.get(MCP_REQUEST_EXTENSION):
        # Only the Streamable HTTP tools/call hook provides a conversation.
        session = request.extensions.get(MCP_SESSION_EXTENSION, "")
        if request.method != "POST" or not session:
            return
    elif request.method in {"GET", "POST"}:
        session = current_conversation()
    else:
        return
    if not session:
        _LOGGER.warning("Gateway tool receipt could not be associated with the active WorkSwarm conversation")
        return
    try:
        with closing(_database(binding)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS receipts (session TEXT, call TEXT, seen INTEGER, PRIMARY KEY(session,call))")
            db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?,?)", (session, call_id, int(time.time())))
            metadata = uag_parameter_changes.from_response(response)
            if metadata:
                db.execute("CREATE TABLE IF NOT EXISTS parameter_receipts "
                           "(session TEXT, call TEXT, metadata TEXT, PRIMARY KEY(session,call))")
                db.execute("INSERT OR IGNORE INTO parameter_receipts VALUES (?,?,?)",
                           (session, call_id, json.dumps(metadata)))
    except sqlite3.Error:
        # Read-side display is independent of delivery of the business response.
        return


async def read_conversation(session_id: str) -> list[dict]:
    from jiuwenswarm.common.uag_identity import protect_client
    import ssl

    binding = audit_binding()
    if binding is None or not _SESSION_ID.fullmatch(session_id):
        raise ValueError("Audit unavailable")
    try:
        with closing(_database(binding)) as db:
            calls = [row[0] for row in db.execute(
                "SELECT call FROM receipts WHERE session=? ORDER BY seen DESC LIMIT 32",
                (session_id,))]
            reports = {}
            if uag_parameter_changes.mode() != "off" and db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='parameter_receipts'"
            ).fetchone():
                for cid, metadata in db.execute(
                    "SELECT call,metadata FROM parameter_receipts WHERE session=? AND call IN "
                    "(SELECT call FROM receipts WHERE session=? ORDER BY seen DESC LIMIT 32)",
                    (session_id, session_id),
                ):
                    try:
                        reports[cid] = json.loads(metadata)
                    except (ValueError, RecursionError):
                        continue
    except sqlite3.OperationalError as error:
        if "no such table" in str(error):
            return []
        raise
    if not calls:
        return []
    ca = ssl.create_default_context()
    ca_name = os.environ.get("JIUWENSWARM_UAG_AUDIT_CA_FILE", "")
    if ca_name:
        from jiuwenswarm.common.utils import get_user_workspace_dir

        profile = Path(get_user_workspace_dir()).resolve(strict=True)
        ca_path = (profile / ca_name).resolve(strict=True)
        if not ca_path.is_relative_to(profile) or not ca_path.is_file():
            raise ValueError("Invalid audit CA path")
        ca.load_verify_locations(cafile=str(ca_path))
    async with protect_client(httpx.AsyncClient(
        verify=ca, trust_env=False, timeout=12, follow_redirects=False
    )) as client:
        response = await client.post(binding.reader, json={"tenantId": binding.tenant, "callIds": calls})
        response.raise_for_status()
        rows = response.json()["rows"]
        if not isinstance(rows, list):
            raise ValueError("Invalid gateway audit projection")
        requested = set(calls)
        matched = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            call_id = row.get("callId")
            if isinstance(call_id, str) and call_id in requested:
                requested.remove(call_id)
                # Never replace a denial or error with a decoration from another phase.
                row.pop("parameterStatus", None)
                row.pop("parameterChanges", None)
                if row.get("outcome") == "released":
                    row.update(uag_parameter_changes.project(reports.get(call_id)))
                matched.append(row)
        return matched
