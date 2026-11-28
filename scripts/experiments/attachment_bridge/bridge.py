"""Local-only attachment bridge experiment; not registered by the application.

The caller is a trusted host test driver, not an MCP tool or model. It supplies
the selected file and the already-authorized (user, session, server) tuple.
This exercises transport, not automatic user-consent or desktop integration.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import stat
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from jiuwenswarm.common.verified_download_assets import (
    VerifiedDownloadAsset,
    VerifiedDownloadAssetOwner,
)

MAX_CHUNK = 64 * 1024
MAX_FILE = 8 * 1024 * 1024
MAX_FILES = 8


@dataclass(frozen=True)
class HostIdentity:
    user: str
    session: str
    server: str

    def __post_init__(self) -> None:
        if any(not isinstance(value, str) or not value for value in (
            self.user, self.session, self.server,
        )):
            raise ValueError("trusted identity required")


@dataclass
class _Grant:
    identity: HostIdentity
    expires: float
    resources: set[str] = field(default_factory=set)


class AttachmentBridge:
    """Bounded experimental reader backed by the existing sealed asset owner."""

    def __init__(self, root: Path, *, ttl: float = 120) -> None:
        if not 0 < ttl <= 300:
            raise ValueError("invalid lifetime")
        self._owner = VerifiedDownloadAssetOwner(root=root, start_sweeper=False)
        self._ttl = ttl
        self._assets: dict[str, tuple[HostIdentity, str, VerifiedDownloadAsset]] = {}
        self._grants: dict[str, _Grant] = {}
        self._lock = threading.RLock()
        self._closed = False
        self.audit: list[dict] = []
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                # Do not write bearer credentials or request identifiers to logs.
                return

            def do_GET(self):
                if self.headers.get("Origin") is not None:
                    self._reply(403, {"error": "ACCESS_DENIED"})
                    return
                try:
                    parsed = urlsplit(self.path)
                    prefix = "/v1/attachments/"
                    if not parsed.path.startswith(prefix):
                        raise ValueError("invalid resource route")
                    resource_id = parsed.path[len(prefix):]
                    if len(resource_id) != 32 or any(c not in "0123456789abcdef" for c in resource_id):
                        raise ValueError("invalid resource identifier")
                    query = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=3)
                    if set(query) != {"offset", "limit", "version"} or any(len(v) != 1 for v in query.values()):
                        raise ValueError("invalid query")
                    authorization = self.headers.get("Authorization", "")
                    token = authorization.removeprefix("Bearer ") if authorization.startswith("Bearer ") else ""
                    result = bridge.read(
                        token, resource_id, query["version"][0],
                        int(query["offset"][0]), int(query["limit"][0]),
                    )
                except PermissionError:
                    self._reply(403, {"error": "ACCESS_DENIED"})
                except (ValueError, OSError):
                    self._reply(400, {"error": "INVALID_OR_CHANGED_RESOURCE"})
                else:
                    self._reply(200, result)

            def _reply(self, code: int, payload: dict):
                data = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def register_selected_file(self, identity: HostIdentity, path: Path) -> dict:
        """Called only after host selection/authorization, never from model input."""
        with self._lock:
            if self._closed or len(self._assets) >= MAX_FILES:
                raise ValueError("bridge closed or capacity exhausted")
            info = path.stat(follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FILE:
                raise ValueError("unsupported source")
            asset = self._owner.stage(path, file_name=path.name, expires_at=time.time() + self._ttl)
            try:
                if asset.size_bytes > MAX_FILE:
                    raise ValueError("source grew beyond limit")
                self._owner.commit(asset)
                self._assets[asset.asset_id] = (identity, path.name, asset)
            except BaseException:
                self._owner.revoke(asset)
                raise
            self._audit("REGISTER", identity, asset.asset_id)
            return {"resource_id": asset.asset_id, "version": asset.content_digest,
                    "filename": path.name, "size_bytes": asset.size_bytes}

    def launch_environment(self, identity: HostIdentity, resources: list[str]) -> dict[str, str]:
        """Host-only channel credentials, passed to a dedicated MCP child env."""
        with self._lock:
            if self._closed or not resources or len(self._grants) >= 16:
                raise PermissionError("channel unavailable")
            for resource_id in resources:
                entry = self._assets.get(resource_id)
                if entry is None or entry[0] != identity:
                    raise PermissionError("resource not authorized for this channel")
            token = secrets.token_urlsafe(32)
            self._grants[hashlib.sha256(token.encode()).hexdigest()] = _Grant(
                identity, time.time() + self._ttl, set(resources),
            )
            return {"WORKSWARM_ATTACHMENT_URL": self.url, "WORKSWARM_ATTACHMENT_TOKEN": token}

    def revoke(self, identity: HostIdentity, resource_id: str) -> None:
        with self._lock:
            entry = self._assets.get(resource_id)
            if entry is None or entry[0] != identity:
                raise PermissionError("resource not owned")
            for grant in self._grants.values():
                if grant.identity == identity:
                    grant.resources.discard(resource_id)
            self._audit("REVOKE", identity, resource_id)

    def read(self, token: str, resource_id: str, version: str, offset: int, limit: int) -> dict:
        # Revocation and a bounded read share a lock: an in-flight chunk can finish
        # before revoke returns; no subsequent read is allowed after that point.
        with self._lock:
            grant = self._grants.get(hashlib.sha256(token.encode()).hexdigest())
            entry = self._assets.get(resource_id)
            if (self._closed or grant is None or time.time() >= grant.expires
                    or resource_id not in grant.resources or entry is None or entry[0] != grant.identity):
                self._audit("DENY", grant.identity if grant else None, resource_id)
                raise PermissionError("access denied")
            identity, filename, asset = entry
            if version != asset.content_digest or type(offset) is not int or type(limit) is not int:
                raise ValueError("invalid version or range")
            if offset < 0 or offset > asset.size_bytes or not 0 < limit <= MAX_CHUNK:
                raise ValueError("invalid range")
            if not self._owner.is_active(
                asset_id=asset.asset_id, sealed_path=asset.sealed_path,
                expires_at=asset.expires_at, size_bytes=asset.size_bytes,
                content_digest=asset.content_digest,
            ):
                raise PermissionError("inactive resource")
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            fd = os.open(asset.sealed_path, flags)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != asset.size_bytes:
                    raise ValueError("changed resource")
                with os.fdopen(os.dup(fd), "rb") as stream:
                    data = stream.read(MAX_FILE + 1)
            finally:
                os.close(fd)
            if f"sha256:{hashlib.sha256(data).hexdigest()}" != version:
                raise ValueError("changed resource")
            chunk = data[offset:offset + limit]
            self._audit("READ", identity, resource_id)
            return {"resource_id": resource_id, "version": version, "filename": filename,
                    "size_bytes": len(data), "offset": offset, "chunk_size": len(chunk),
                    "eof": offset + len(chunk) == len(data),
                    "data_base64": base64.b64encode(chunk).decode("ascii")}

    def _audit(self, action: str, identity: HostIdentity | None, resource_id: str) -> None:
        self.audit.append({"action": action, "user": identity.user if identity else None,
                           "session": identity.session if identity else None,
                           "server": identity.server if identity else None, "resource_id": resource_id})
        del self.audit[:-256]

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._grants.clear()
            for _, _, asset in self._assets.values():
                self._owner.revoke(asset)
            self._assets.clear()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)
        self._owner.close()
