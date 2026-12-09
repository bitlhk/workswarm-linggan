# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Capture effective equipment and decorate the existing agent/tool spans."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any
from weakref import WeakKeyDictionary, ref

from openjiuwen.harness.rails.base import DeepAgentRail

from .equipment_history import EquipmentHistoryRecorder

logger = logging.getLogger(__name__)
_EXTENSIONS = "_workswarm_trace_extensions"
_CONNECTOR = "_workswarm_trace_connector"
_PREFIX = "workswarm.equipment."


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class Component:
    kind: str
    id: str
    name: str
    version: str = "unknown"
    digest: str = "unknown"
    version_source: str = "unknown"

    def attributes(self) -> dict[str, str]:
        return {"kind": self.kind, "id": self.id, "name": self.name,
                "version": self.version, "digest": self.digest, "version_source": self.version_source}


def package_component(path: Path, kind: str) -> Component:
    """Hash package material once at load time, without exporting file contents."""
    root = path if path.is_dir() else path.parent
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    digest = hashlib.sha256()
    for item in sorted(root.rglob("*")):
        relative = item.relative_to(root)
        if (item.is_symlink() or not item.is_file()
                or any(part in {".git", "__pycache__", "node_modules", ".venv"} for part in relative.parts)
                or item.name.startswith(".env") or item.suffix in {".pyc", ".db", ".log"}
                or "credential" in item.name.lower()):
            continue
        name = relative.as_posix().encode()
        digest.update(len(name).to_bytes(8, "big"))
        digest.update(name)
        digest.update(hashlib.sha256(item.read_bytes()).digest())
    identity = str(manifest.get("id") or root.name)
    version = str(manifest.get("version") or "unknown")
    name = manifest.get("name")
    return Component(kind, identity, name if isinstance(name, str) else identity,
                     version, digest.hexdigest(), "package" if version != "unknown" else "unknown")


def _cards(agent: Any) -> dict[str, Any]:
    return {str(card.name): card for card in agent.ability_manager.list() if getattr(card, "name", None)}


async def load_traced_plugin(agent: Any, path: str, *, context: Any = None) -> Any:
    """Remember successful mounts; the Core ledger remains authoritative on unload."""
    component = None
    try:
        component = await asyncio.to_thread(package_component, Path(path), "plugin")
    except Exception:
        logger.debug("Unable to read plugin trace metadata", exc_info=True)
    try:
        before = _cards(agent)
    except Exception:
        before = None
    if context is None:
        record = await agent.load_plugin(path)
    else:
        record = await agent.load_plugin(path, context=context)
    try:
        owned = {str(card.id) for name, card in _cards(agent).items()
                 if before is not None and before.get(name) is not card and getattr(card, "id", None)}
        metadata = getattr(agent, _EXTENSIONS, None)
        if metadata is None:
            metadata = {}
            setattr(agent, _EXTENSIONS, metadata)
        metadata[record.load_id] = (component, frozenset(owned))
    except Exception:
        logger.debug("Unable to pin plugin trace metadata", exc_info=True)
    return record


def remember_connector(config: Any) -> None:
    """Pin a connector package's version to this concrete connection config."""
    from jiuwenswarm.common.external_providers import provider

    component = Component("connector", config.server_name, config.server_name)
    try:
        package = provider("mcp_registry").resolve_package(config.server_name)
        if package is not None:
            component = package_component(package.root, "connector")
    except Exception:
        logger.debug("Unable to read connector trace metadata", exc_info=True)
    # Kept on the config so SDK model_copy(deep=True) preserves the identity of
    # a shared transport. It is not a serialized credential/config field.
    object.__setattr__(config, _CONNECTOR, component)


def remember_skill_connectors(agent: Any, entries: list[dict[str, str]], roots: list[str]) -> None:
    """Pin CLI/skill connector packages only after their skill roots are mounted."""
    from jiuwenswarm.common.external_providers import provider

    mounted = {str(Path(root).resolve()) for root in roots}
    current = {}
    for entry in entries:
        name, directory = entry.get("name", ""), entry.get("dir", "")
        if not directory or str(Path(directory).resolve()) not in mounted:
            continue
        try:
            package = provider("mcp_registry").resolve_package(name)
            if package is not None:
                current[name] = (package_component(package.root, "connector"), str(Path(directory).resolve()))
        except Exception:
            logger.debug("Unable to pin skill connector metadata", exc_info=True)
    setattr(agent, "_workswarm_trace_skill_connectors", current)


@dataclass(frozen=True)
class EquipmentSnapshot:
    components: tuple[Component, ...]
    tool_owners: dict[str, Component]
    mcp_owners: dict[str, Component]

    @cached_property
    def snapshot_id(self) -> str:
        return hashlib.sha256(self.payload.encode()).hexdigest()

    @cached_property
    def payload(self) -> str:
        return _json([item.attributes() for item in self.components])

    def as_dict(self) -> dict[str, Any]:
        """Return the same public snapshot for history, metadata and traces."""
        return {"equipment_snapshot_id": self.snapshot_id,
                "components": [item.attributes() for item in self.components]}

    def stamp(self, span: Any) -> None:
        span.set_attribute(_PREFIX + "schema_version", "1")
        span.set_attribute(_PREFIX + "snapshot_id", self.snapshot_id)
        span.set_attribute(_PREFIX + "component_count", len(self.components))
        payload = self.payload
        # Do not let SDK value limits silently turn a JSON document into invalid
        # JSON. Large inventories use bounded per-component events instead.
        if len(payload) <= 12000:
            span.set_attribute(_PREFIX + "components", payload)
            span.set_attribute(_PREFIX + "encoding", "json")
        else:
            span.set_attribute(_PREFIX + "encoding", "events")
            for item in self.components:
                span.add_event("workswarm.equipment.component", {
                    **item.attributes(), _PREFIX + "snapshot_id": self.snapshot_id,
                })


def _mounted_skill_roots(agent: Any) -> frozenset[str]:
    roots = []
    for rail in agent.configured_rails():
        values = getattr(rail, "skills_dir", []) or []
        values = [values] if isinstance(values, (str, Path)) else values
        roots.extend(str(value) for value in values)
    key = tuple(roots)
    cached = getattr(agent, "_workswarm_equipment_roots", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    resolved = frozenset(str(Path(root).resolve()) for root in roots)
    setattr(agent, "_workswarm_equipment_roots", (key, resolved))
    return resolved


def collect_equipment(agent: Any) -> EquipmentSnapshot:
    """Reuse snapshots until actual mounts, abilities or transports change.

    Checking the Core ledger also detects native unloads that bypass our load
    entrance. Never use a time-based cache or re-read a package on the hot path.
    """
    metadata = getattr(agent, _EXTENSIONS, {})
    records = getattr(agent, "_load_records", {})
    # Prune obsolete load IDs so repeated hot reloads do not retain history.
    for load_id in list(metadata):
        if load_id not in records:
            metadata.pop(load_id, None)
    cards = agent.ability_manager.list()
    connectors = []
    for card in cards:
        if not all(hasattr(card, key) for key in ("server_id", "server_name", "server_path")):
            continue
        from openjiuwen.core.runner import Runner

        active_config = Runner.resource_mgr.get_mcp_server_config(card.server_id)
        source = active_config if active_config is not None else card
        component = getattr(source, _CONNECTOR, None)
        if component is None:
            component = Component("connector", card.server_name, card.server_name)
        connectors.append((card.server_id, component))
    skill_connectors = getattr(agent, "_workswarm_trace_skill_connectors", {})
    mounted_roots = _mounted_skill_roots(agent) if skill_connectors else frozenset()
    signature = (
        tuple((load_id, record.source_uri,
               tuple((getattr(item.kind, "value", item.kind), item.identity) for item in record.refs),
               metadata.get(load_id)) for load_id, record in records.items()),
        tuple((id(card), getattr(card, "id", None)) for card in cards),
        tuple(connectors), tuple(skill_connectors.items()), mounted_roots,
    )
    cached = getattr(agent, "_workswarm_equipment_snapshot", None)
    if cached is not None and cached[0] == signature:
        return cached[1]
    components: dict[tuple[str, str], Component] = {}
    owners: dict[str, Component] = {}
    mcp_owners: dict[str, Component] = {}
    for load_id, record in records.items():
        component, tool_ids = metadata.get(load_id, (None, ()))
        if component is None:
            # A Core/provider-owned mount without pinned package metadata must
            # not borrow a newer on-disk version or another agent's inventory.
            source = getattr(record, "source_uri", None)
            if not source:
                continue
            root = Path(source)
            identity = root.parent.name if root.suffix else root.name
            component = Component("extension", identity, identity)
        components[(component.kind, component.id)] = component
        for identity in tool_ids:
            owners[identity] = component
        for ref in record.refs:
            kind = getattr(ref.kind, "value", ref.kind)
            if kind == "tool":
                owners[ref.identity] = component
            elif kind == "mcp":
                mcp_owners[ref.identity] = component
    # A rebuilt config can reuse a running transport pinned to an older package.
    for server_id, component in connectors:
        components[(component.kind, component.id)] = component
        mcp_owners.setdefault(server_id, component)
    for component, directory in skill_connectors.values():
        if directory in mounted_roots:
            components[(component.kind, component.id)] = component
    snapshot = EquipmentSnapshot(tuple(sorted(components.values(), key=lambda item: (item.kind, item.id))),
                                 owners, mcp_owners)
    setattr(agent, "_workswarm_equipment_snapshot", (signature, snapshot))
    return snapshot


class EquipmentTraceRail(DeepAgentRail):
    """Run after Core's priority-10 observer, decorating its authoritative spans."""

    priority = 9

    def __init__(self) -> None:
        super().__init__()
        self._published: WeakKeyDictionary[Any, set[str]] = WeakKeyDictionary()
        self._agent_ref: Any = None
        self._history = EquipmentHistoryRecorder()

    def init(self, agent: Any) -> None:
        # Tool hooks are routed to the inner ReActAgent. Its load ledger is
        # not the DeepAgent ledger that owns this rail's mounted packages.
        self._agent_ref = ref(agent)

    def _owner_agent(self, ctx: Any) -> Any:
        agent = self._agent_ref() if self._agent_ref is not None else None
        return agent if agent is not None else ctx.agent

    def fork_for_agent(self) -> EquipmentTraceRail:
        return EquipmentTraceRail()

    async def before_invoke(self, ctx: Any) -> None:
        self._observe(ctx)

    async def before_task_iteration(self, ctx: Any) -> None:
        self._observe(ctx)

    def _observe(self, ctx: Any) -> None:
        try:
            snapshot = collect_equipment(self._owner_agent(ctx))
        except Exception:
            logger.debug("Unable to capture equipment snapshot", exc_info=True)
            return
        self._record_local(ctx, snapshot)
        self._stamp_agent(ctx, snapshot)

    def _record_local(self, ctx: Any, snapshot: EquipmentSnapshot) -> None:
        self._history.record(ctx, self._owner_agent(ctx), snapshot)

    def _stamp_agent(self, ctx: Any, snapshot: EquipmentSnapshot) -> None:
        try:
            from openjiuwen.extensions.observability.span_context import get_root_span
            from openjiuwen.harness.observability.rail import AgentSpanScope

            scope = AgentSpanScope.current(ctx)
            span = scope.span if scope is not None else None
            if span is None or not span.is_recording():
                return
            agent = self._owner_agent(ctx)
            self._publish(span, snapshot, str(agent.card.id))
            session = getattr(ctx, "session", None)
            session_id = session.get_session_id() if session is not None else None
            root = get_root_span(session_id=session_id)
            if root is not None and root.is_recording():
                # Root events preserve individual members instead of presenting
                # the first member's equipment as a team-wide configuration.
                self._publish(root, snapshot, str(agent.card.id), as_event=True)
        except Exception:
            logger.debug("Unable to decorate agent equipment span", exc_info=True)

    def _publish(self, span: Any, snapshot: EquipmentSnapshot, agent_id: str, *, as_event: bool = False) -> None:
        published = self._published.setdefault(span, set())
        key = agent_id + ":" + snapshot.snapshot_id
        if key in published:
            return
        if not as_event and not published:
            snapshot.stamp(span)
        else:
            attributes = {"gen_ai.agent.id": agent_id, _PREFIX + "snapshot_id": snapshot.snapshot_id,
                          _PREFIX + "component_count": len(snapshot.components)}
            payload = snapshot.payload
            if len(payload) <= 12000:
                attributes[_PREFIX + "components"] = payload
                attributes[_PREFIX + "encoding"] = "json"
            else:
                attributes[_PREFIX + "encoding"] = "events"
                for item in snapshot.components:
                    span.add_event("workswarm.equipment.component", {
                        **item.attributes(), "gen_ai.agent.id": agent_id,
                        _PREFIX + "snapshot_id": snapshot.snapshot_id,
                    })
            span.add_event("workswarm.equipment.snapshot", attributes)
        published.add(key)

    async def before_tool_call(self, ctx: Any) -> None:
        try:
            agent = self._owner_agent(ctx)
            snapshot = collect_equipment(agent)
            self._record_local(ctx, snapshot)
            from openjiuwen.extensions.observability.span_context import get_current_agent_span
            from openjiuwen.harness.observability.rail import AgentSpanScope, ToolSpanScope

            # The SDK's callback executor may isolate ContextVar mutations.
            # Read its context-owned scope without detaching or closing it.
            scopes = ctx.extra.get(ToolSpanScope._CTX_KEY, {})
            scope = scopes.get(id(ctx)) if isinstance(scopes, dict) else None
            span = scope.span if scope is not None else None
            if span is None or not span.is_recording():
                return
            name = str(ctx.inputs.tool_name)
            if span.attributes.get("gen_ai.tool.name") != name:
                return
            span.set_attribute(_PREFIX + "snapshot_id", snapshot.snapshot_id)
            agent_scope = AgentSpanScope.current(ctx)
            agent_span = agent_scope.span if agent_scope is not None else get_current_agent_span()
            if (agent_span is not None and agent_span.is_recording()
                    and agent_span.context.trace_id == span.context.trace_id
                    and agent_span.attributes.get("gen_ai.agent.id") == str(agent.card.id)):
                self._publish(agent_span, snapshot, str(agent.card.id))
            else:
                snapshot.stamp(span)
            card = ctx.agent.ability_manager.get(name)
            resource_id = str(getattr(card, "id", "") or "")
            owner = snapshot.tool_owners.get(resource_id)
            resolver = getattr(ctx.agent.ability_manager, "_resolve_mcp_tool_scope", None)
            scope = resolver(name) if callable(resolver) else None
            if owner is None and scope is not None:
                owner = snapshot.mcp_owners.get(scope[0])
            if owner is not None:
                for key, value in owner.attributes().items():
                    span.set_attribute("workswarm.tool.owner." + key, value)
            else:
                # Absence of an ownership record is not proof of a builtin.
                span.set_attribute("workswarm.tool.owner.kind", "unknown")
        except Exception:
            logger.debug("Unable to decorate tool equipment span", exc_info=True)
