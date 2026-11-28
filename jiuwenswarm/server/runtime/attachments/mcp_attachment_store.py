"""Host-owned consent and bounded loopback reads of frozen file snapshots.

Only trusted host code may call register/approve/mint; none is an MCP tool or
HTTP route. Tokens are bearer capabilities: the host must deliver metadata only
to the approved server (a local process holding a token can delegate it).
GET the minted URL with resource_id, version, offset and length query parameters
and Authorization: Bearer <token>. Responses contain raw bytes, never paths.
"""

from __future__ import annotations

import hashlib
import math
import os
import secrets
import socketserver
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from jiuwenswarm.common.verified_download_assets import (
    VerifiedDownloadAsset,
    VerifiedDownloadAssetOwner,
    _open_bounded_source,
)


@dataclass(frozen=True)
class _Resource:
    user: str
    session: str
    filename: str
    asset: VerifiedDownloadAsset

    def public(self) -> dict:
        return {"resource_id": self.asset.asset_id, "version": self.asset.content_digest,
                "filename": self.filename, "size_bytes": self.asset.size_bytes}


@dataclass(frozen=True)
class _Grant:
    scope: tuple[str, str, str]
    refs: frozenset[tuple[str, str]]
    expires: float


class _Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = False
    block_on_close = True
    request_queue_size = 8
    allow_reuse_address = False

    def service_actions(self):
        if self.store._lock.acquire(blocking=False):
            try:
                if not self.store._closed:
                    self.store._expire()
            finally:
                self.store._lock.release()

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.store._audit("deny", "concurrency")
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        store = self.server.store
        deadline = time.monotonic() + store.request_timeout
        try:
            raw = bytearray()
            while not raw.endswith(b"\r\n\r\n"):
                remaining = deadline - time.monotonic()
                if remaining <= 0 or len(raw) >= 8192:
                    raise ValueError("request_limit")
                self.request.settimeout(remaining)
                chunk = self.request.recv(1)
                if not chunk:
                    return
                raw.extend(chunk)
            lines = raw.decode("ascii").split("\r\n")
            method, target, protocol = lines[0].split(" ")
            if method != "GET" or protocol not in {"HTTP/1.0", "HTTP/1.1"}:
                raise ValueError("read_only")
            headers = {}
            for line in lines[1:-2]:
                key, value = line.split(":", 1)
                key = key.lower()
                if key in headers:
                    raise ValueError("duplicate_header")
                headers[key] = value.strip()
            if "transfer-encoding" in headers or headers.get("content-length", "0") != "0":
                raise ValueError("body_not_allowed")
            if "origin" in headers:
                raise PermissionError("browser_not_allowed")
            url = urlsplit(target)
            if url.path != "/read" or url.scheme or url.netloc or url.fragment:
                raise ValueError("read_only")
            query = parse_qs(url.query, strict_parsing=True, max_num_fields=7)
            if set(query) != {"user", "session", "server", "resource_id", "version", "offset", "length"}:
                raise ValueError("query_invalid")
            if any(len(values) != 1 for values in query.values()):
                raise ValueError("query_invalid")
            args = {key: values[0] for key, values in query.items()}
            authorization = headers.get("authorization", "")
            if not authorization.startswith("Bearer "):
                raise PermissionError("token_required")
            body = store._read(authorization[7:], args)
            status = "200 OK"
        except (PermissionError, RuntimeError):
            store._audit("deny", "http")
            status, body = "403 Forbidden", b"access denied"
        except (OSError, ValueError, KeyError, UnicodeError):
            store._audit("deny", "http")
            status, body = "400 Bad Request", b"invalid read"
        try:
            self.request.settimeout(store.request_timeout)
            self.request.sendall(
                (f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\n"
                 "Content-Type: application/octet-stream\r\nCache-Control: no-store\r\n"
                 "X-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n").encode("ascii") + body
            )
        except OSError:
            pass


class HostAttachmentStore:
    """Process-local, bounded registrations and explicit host-managed consent.

    approve() is the trusted confirmation boundary, not an IAM check. Public
    descriptors are inert. Snapshots expire after 30 minutes. The total byte
    quota covers snapshot content (including an in-progress copy), not sidecars.
    close_session() removes snapshots, never the original files. No authority
    or token is recovered after a restart. The caller owns the private root's
    lifetime, including removal after process crashes.
    """

    def __init__(
        self, root: Path | str, *, max_bytes: int = 64 * 1024 * 1024,
        max_total_bytes: int = 256 * 1024 * 1024,
        max_resources: int = 256, max_tokens: int = 256, max_approvals: int = 1024,
        max_chunk_bytes: int = 256 * 1024, max_concurrency: int = 8,
        token_ttl: float = 60, request_timeout: float = 5,
        now_fn: Callable[[], float] = time.monotonic,
        wall_time_fn: Callable[[], float] = time.time,
        max_audit_events: int = 1024,
    ) -> None:
        if os.name != "posix":
            raise ValueError("attachment_platform_unsupported")
        for value in (max_bytes, max_total_bytes, max_resources, max_tokens, max_approvals,
                      max_chunk_bytes, max_concurrency, max_audit_events):
            if type(value) is not int or value <= 0:
                raise ValueError("attachment_limit_invalid")
        if not math.isfinite(token_ttl) or not 0 < token_ttl <= 300:
            raise ValueError("attachment_ttl_invalid")
        if not math.isfinite(request_timeout) or not 0 < request_timeout <= 30:
            raise ValueError("attachment_timeout_invalid")
        root = Path(root).absolute()
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Validate all root components without resolving symlinks away.
        asset_root = root / ("assets-" + uuid.uuid4().hex)
        directory = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
        try:
            for part in root.parts[1:]:
                if part == "..":
                    raise ValueError("attachment_root_invalid")
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                os.close(directory)
                directory = child
            info = os.fstat(directory)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError("attachment_root_not_private")
        finally:
            os.close(directory)
        self._wall_time = wall_time_fn
        self._owner = VerifiedDownloadAssetOwner(root=asset_root, start_sweeper=False, now_fn=wall_time_fn)
        self.max_total_bytes, self._total_bytes = max_total_bytes, 0
        self._audit_log: deque[dict] = deque(maxlen=max_audit_events)
        self._audit_lock = threading.Lock()
        self.max_bytes, self.max_resources = max_bytes, max_resources
        self.max_tokens, self.max_approvals = max_tokens, max_approvals
        self.max_chunk_bytes, self.request_timeout = max_chunk_bytes, request_timeout
        self.token_ttl, self._now = token_ttl, now_fn
        self._resources: dict[str, _Resource] = {}
        self._approvals: set[tuple[str, str, str, str, str]] = set()
        self._tokens: dict[str, _Grant] = {}
        self._lock = threading.RLock()
        self._closed = False
        self._server = _Server(("127.0.0.1", 0), _Handler)
        self._server.store = self
        self._server.slots = threading.BoundedSemaphore(max_concurrency)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def _audit(self, event: str, operation: str) -> None:
        # Fixed labels only: never retain caller inputs, exception text or paths.
        with self._audit_lock:
            self._audit_log.append({"event": event, "operation": operation, "time": self._wall_time()})

    def audit_events(self) -> list[dict]:
        """Return a detached, bounded host-only audit history."""
        with self._audit_lock:
            return [dict(event) for event in self._audit_log]

    @contextmanager
    def _operation(self, operation: str):
        try:
            yield
        except Exception:
            self._audit("deny", operation)
            raise
        else:
            self._audit(operation, operation)

    def _drop(self, resource: _Resource) -> None:
        rid = resource.asset.asset_id
        self._owner.revoke(resource.asset)
        del self._resources[rid]
        self._total_bytes -= resource.asset.size_bytes
        self._approvals = {a for a in self._approvals if a[3] != rid}
        self._tokens = {key: g for key, g in self._tokens.items() if not any(r == rid for r, _ in g.refs)}

    def _expire(self) -> None:
        for resource in list(self._resources.values()):
            if resource.asset.expires_at <= self._wall_time():
                self._drop(resource)
                self._audit("revoke", "expire")

    def _check(self, *identities: str) -> None:
        if self._closed:
            raise RuntimeError("attachment_store_closed")
        if any(not isinstance(value, str) or not value or len(value.encode("utf-8")) > 256 for value in identities):
            raise ValueError("attachment_identity_invalid")

    def register(self, user_id: str, session_id: str, path: Path | str, filename: str | None = None) -> dict:
        with self._lock, self._operation("register"):
            self._check(user_id, session_id)
            self._expire()
            if len(self._resources) >= self.max_resources:
                raise ValueError("attachment_resource_limit")
            source = Path(path).absolute()
            name = source.name if filename is None else filename
            if not isinstance(name, str) or not name or len(name.encode("utf-8")) > 1024 or any(c in name for c in ("/", "\\", "\x00", "\r", "\n")):
                raise ValueError("attachment_filename_invalid")
            # A fixed internal suffix keeps JSON uploads out of the owner's
            # sidecar namespace; the original Unicode name remains public.
            asset = self._owner.stage(
                source, file_name="attachment.bin", expires_at=self._wall_time() + 1800,
                reference_only=False,
                max_bytes=min(self.max_bytes, self.max_total_bytes - self._total_bytes),
            )
            try:
                self._verified_chunk(asset, 0, 0)
                self._owner.commit(asset)
            except BaseException:
                self._owner.revoke(asset)
                raise
            resource = _Resource(user_id, session_id, name, asset)
            self._resources[asset.asset_id] = resource
            self._total_bytes += asset.size_bytes
            return resource.public()

    def descriptors(self, user: str, session: str) -> list[dict]:
        with self._lock:
            self._check(user, session)
            self._expire()
            return [r.public() for r in self._resources.values() if (r.user, r.session) == (user, session)]

    def _refs(self, user: str, session: str, refs: list[dict]) -> frozenset[tuple[str, str]]:
        self._expire()
        if not isinstance(refs, list) or not 0 < len(refs) <= self.max_resources:
            raise ValueError("attachment_refs_invalid")
        result = set()
        for ref in refs:
            if not isinstance(ref, dict) or set(ref) != {"resource_id", "version"}:
                raise ValueError("attachment_refs_invalid")
            self._check(ref["resource_id"], ref["version"])
            resource = self._resources.get(ref["resource_id"])
            if resource is None or (resource.user, resource.session, resource.asset.content_digest) != (user, session, ref["version"]):
                raise PermissionError("attachment_ref_denied")
            result.add((ref["resource_id"], ref["version"]))
        if len(result) != len(refs):
            raise ValueError("attachment_duplicate_ref")
        return frozenset(result)

    def approve(self, user: str, session: str, server: str, refs: list[dict]) -> None:
        """Record explicit host confirmation for these exact versions only."""
        with self._lock, self._operation("approve"):
            self._check(user, session, server)
            additions = {(user, session, server, rid, version) for rid, version in self._refs(user, session, refs)}
            if len(self._approvals | additions) > self.max_approvals:
                raise ValueError("attachment_approval_limit")
            self._approvals.update(additions)

    def is_approved(self, user: str, session: str, server: str, refs: list[dict]) -> bool:
        with self._lock:
            self._check(user, session, server)
            try:
                selected = self._refs(user, session, refs)
            except (ValueError, PermissionError):
                return False
            return all((user, session, server, rid, version) in self._approvals for rid, version in selected)

    def mint(self, user: str, session: str, server: str, refs: list[dict]) -> dict:
        with self._lock, self._operation("mint"):
            self._check(user, session, server)
            selected = self._refs(user, session, refs)
            if not self.is_approved(user, session, server, refs):
                raise PermissionError("attachment_consent_required")
            now = self._now()
            self._tokens = {key: grant for key, grant in self._tokens.items() if grant.expires > now}
            if len(self._tokens) >= self.max_tokens:
                raise ValueError("attachment_token_limit")
            token = secrets.token_urlsafe(32)
            self._tokens[token] = _Grant((user, session, server), selected, now + self.token_ttl)
            query = urlencode({"user": user, "session": session, "server": server})
            return {"workswarm_attachment": {
                "url": f"http://127.0.0.1:{self._server.server_address[1]}/read?{query}",
                "token": token,
                "resources": [self._resources[ref["resource_id"]].public() for ref in refs],
            }}

    def _verified_chunk(self, asset: VerifiedDownloadAsset, offset: int, length: int) -> bytes:
        now = self._wall_time()
        if asset.expires_at <= now or not self._owner.is_active(
            asset_id=asset.asset_id, sealed_path=asset.sealed_path,
            expires_at=asset.expires_at, size_bytes=asset.size_bytes,
            content_digest=asset.content_digest, now=now,
        ):
            raise PermissionError("attachment_asset_inactive")
        fd = _open_bounded_source(asset.sealed_path)
        try:
            before = os.fstat(fd)
            if before.st_size != asset.size_bytes or before.st_size > self.max_bytes:
                raise PermissionError("attachment_changed")
            digest = hashlib.sha256()
            position, output = 0, bytearray()
            # Fixed initial length, never read until EOF on a growing file.
            while position < before.st_size:
                chunk = os.read(fd, min(65536, before.st_size - position))
                if not chunk:
                    raise PermissionError("attachment_changed")
                digest.update(chunk)
                start, end = max(offset - position, 0), min(offset + length - position, len(chunk))
                if end > start:
                    output.extend(chunk[start:end])
                position += len(chunk)
            after = os.fstat(fd)
            if any(getattr(before, key) != getattr(after, key) for key in ("st_size", "st_mtime_ns", "st_ctime_ns", "st_nlink")) or "sha256:" + digest.hexdigest() != asset.content_digest:
                raise PermissionError("attachment_changed")
            return bytes(output)
        finally:
            os.close(fd)

    def _read(self, token: str, args: dict[str, str]) -> bytes:
        with self._lock, self._operation("read"):
            scope = (args["user"], args["session"], args["server"])
            self._check(*scope)
            self._expire()
            grant = self._tokens.get(token)
            ref = (args["resource_id"], args["version"])
            if grant is None or grant.scope != scope or grant.expires <= self._now() or ref not in grant.refs or (*scope, *ref) not in self._approvals:
                raise PermissionError("attachment_token_denied")
            offset, length = int(args["offset"]), int(args["length"])
            resource = self._resources[ref[0]]
            if offset < 0 or offset > resource.asset.size_bytes or not 0 < length <= self.max_chunk_bytes:
                raise ValueError("attachment_chunk_limit")
            return self._verified_chunk(resource.asset, offset, length)

    def revoke(self, user: str, session: str, server: str, resource: str) -> None:
        with self._lock, self._operation("revoke"):
            self._check(user, session, server, resource)
            self._approvals = {a for a in self._approvals if a[:4] != (user, session, server, resource)}
            self._tokens = {key: g for key, g in self._tokens.items() if not (g.scope == (user, session, server) and any(rid == resource for rid, _ in g.refs))}

    def discard(self, user: str, session: str, resource_id: str) -> None:
        """Roll back one host registration without discarding older resources.

        Missing resources are a no-op so failed batches can retry cleanup.
        An existing resource owned by another user or session is denied.
        """
        with self._lock, self._operation("discard"):
            self._check(user, session, resource_id)
            resource = self._resources.get(resource_id)
            if resource is None:
                return
            if (resource.user, resource.session) != (user, session):
                raise PermissionError("attachment_resource_denied")
            self._drop(resource)

    def close_session(self, user: str, session: str) -> None:
        with self._lock, self._operation("close_session"):
            self._check(user, session)
            self._approvals = {a for a in self._approvals if a[:2] != (user, session)}
            self._tokens = {key: g for key, g in self._tokens.items() if g.scope[:2] != (user, session)}
            for rid, resource in list(self._resources.items()):
                if (resource.user, resource.session) == (user, session):
                    self._drop(resource)

    def close(self) -> None:
        with self._lock, self._operation("close"):
            if self._closed:
                return
            for resource in list(self._resources.values()):
                self.close_session(resource.user, resource.session)
            self._closed = True
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()
        if self._owner.root.exists():
            self._owner.root.rmdir()
