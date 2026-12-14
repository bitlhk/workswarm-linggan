# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Ordered delivery of observe-only events outside the Agent event loop."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx
from agent_ssas.core.framework.config.settings import AgentSSASConfig
from agent_ssas.core.framework.core_types.assessment import RiskAssessment
from filelock import FileLock, Timeout
from pydantic import TypeAdapter

logger = logging.getLogger(__name__)
_SERVICE = "jiuwenswarm.server.runtime.agent_adapter.ssas_service"
_MAX_BYTES = 256 * 1024 * 1024
_EVENT_ENVELOPE = TypeAdapter(dict[str, Any])


class _Outbox:
    """Disk-backed FIFO. Only one consumer may deliver from a storage directory."""

    def __init__(self, directory: Path) -> None:
        self.path = directory / "pending_observations.db"

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS pending (id INTEGER PRIMARY KEY, body BLOB NOT NULL)")

    def append(self, event: dict[str, Any]) -> None:
        # Rail payloads contain nested OpenJiuwen messages and structured tool outputs.
        body = _EVENT_ENVELOPE.dump_json({"raw_event": event})
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            size = db.execute("SELECT coalesce(sum(length(body)), 0) FROM pending").fetchone()[0]
            if size + len(body) > _MAX_BYTES:
                raise BufferError("SSAS observation queue full")
            db.execute("INSERT INTO pending(body) VALUES (?)", (body,))

    def first(self) -> tuple[int, bytes] | None:
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT id, body FROM pending ORDER BY id LIMIT 1").fetchone()

    def has_pending(self) -> bool:
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT 1 FROM pending LIMIT 1").fetchone() is not None

    def acknowledge(self, row_id: int) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM pending WHERE id = ?", (row_id,))


class ManagedSSASBackend:
    """Queue locally, then deliver in order to an authenticated, private SDK service."""

    def __init__(self, config: AgentSSASConfig) -> None:
        if config.decision_policy != "observe_only":
            raise ValueError("Only observation reports may be deferred")
        self._config = config
        self._outbox = _Outbox(Path(config.storage_path))
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._client: httpx.AsyncClient | None = None
        self._closed = False

    async def initialize(self) -> None:
        """Start one consumer, including for events left over after shutdown."""
        async with self._lock:
            if self._closed:
                raise RuntimeError("SSAS reporter closed")
            if self._task is None or self._task.done():
                await asyncio.to_thread(self._outbox.initialize)
                self._task = asyncio.create_task(self._consume(), name="ssas-observations")
                self._wake.set()

    async def report_event(self, raw_event: dict[str, Any]) -> RiskAssessment:
        """Return after durable enqueue. The SDK maps all observation levels to allow."""
        await self.initialize()
        async with self._lock:
            if self._closed:
                raise RuntimeError("SSAS reporter closed")
            await asyncio.to_thread(self._outbox.append, raw_event)
            self._wake.set()
        return RiskAssessment()

    async def _connect(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        token = secrets.token_urlsafe(32)
        config = asdict(self._config)
        config["http_token"] = token
        config["ssas_home"] = str(self._outbox.path.parent.parent.resolve())
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", _SERVICE,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        self._process = process
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write(json.dumps(config).encode() + b"\n")
        await process.stdin.drain()
        async with asyncio.timeout(45):
            while True:
                line = await process.stdout.readline()
                if not line:
                    raise RuntimeError("SSAS service exited during initialization")
                if line.startswith(b"SSAS_READY "):
                    port = int(line.split()[1])
                    break
        self._client = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            timeout=httpx.Timeout(180, connect=5), trust_env=False,
        )
        response = await self._client.get("/health")
        response.raise_for_status()
        return self._client

    async def _disconnect(self) -> None:
        client, self._client = self._client, None
        process, self._process = self._process, None
        if client is not None:
            await client.aclose()
        if process is not None:
            if process.stdin is not None:
                process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), timeout=2)
            except TimeoutError:
                if process.returncode is None:
                    process.kill()
                await process.wait()

    async def _consume(self) -> None:
        owner = FileLock(str(self._outbox.path) + ".lock", thread_local=False)
        delay = 1
        try:
            while True:
                # Another loop or a reloaded backend can enqueue into the same
                # directory. Only the owner has the SDK's in-memory history.
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=5)
                except TimeoutError:
                    if not owner.is_locked:
                        continue
                self._wake.clear()
                try:
                    if not owner.is_locked:
                        if not await asyncio.to_thread(self._outbox.has_pending):
                            continue
                        await asyncio.to_thread(owner.acquire, timeout=0)
                    while True:
                        row = await asyncio.to_thread(self._outbox.first)
                        if row is None:
                            break
                        row_id, body = row
                        client = await self._connect()
                        response = await client.post("/api/v1/events", content=body)
                        response.raise_for_status()
                        # The SDK acknowledges receipt before its notify tasks finish.
                        response = await client.post("/drain")
                        response.raise_for_status()
                        await asyncio.to_thread(self._outbox.acknowledge, row_id)
                        delay = 1
                except Timeout:
                    await asyncio.sleep(1)
                    self._wake.set()
                except Exception as exc:
                    logger.warning("SSAS delivery failed (%s), retry in %ds", type(exc).__name__, delay)
                    await self._disconnect()
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 60)
                    self._wake.set()
        finally:
            try:
                await self._disconnect()
            finally:
                owner.release()

    async def wait_background_tasks(self) -> None:
        """Wait for all accepted observations, including the current delivery."""
        while await asyncio.to_thread(self._outbox.has_pending):
            await asyncio.sleep(0.05)

    async def close(self) -> None:
        """Stop the child. Unacknowledged events remain available for restart."""
        async with self._lock:
            self._closed = True
            task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
