"""Validate plugin MCP declarations and bind dependencies only to RSI case agents."""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from pathlib import Path
from threading import Lock, RLock
from typing import Any
from uuid import uuid4

from jiuwenswarm.agents.harness.common.rsi.errors import RsiInvalidHarness
from jiuwenswarm.agents.harness.common.rsi.host_tools import HostTools, bind_host_tools


@dataclass(frozen=True)
class PluginMcps:
    """Stable package declarations, without resolved credentials."""

    connectors: tuple[str, ...]
    servers: tuple[str, ...]
    digest: str

    def check_ready(self) -> None:
        if self.connectors:
            from jiuwenswarm.server.runtime.extension_package_manager import unready_connectors

            pending = unready_connectors(list(self.connectors))
            if pending:
                raise RsiInvalidHarness(f"MCP 未连接: {', '.join(pending)}")


def plugin_mcps(package: Path) -> PluginMcps:
    """Compare both manifest entries and resolved file/directory MCP declarations."""
    from openjiuwen.harness.resources import load_plugin_package

    manifest = package / "manifest.json"
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise RsiInvalidHarness("插件清单格式无效")
    entries = payload.get("mcps", [])
    if not isinstance(entries, list) or any(not isinstance(item, dict) for item in entries):
        raise RsiInvalidHarness("插件 MCP 声明必须是对象列表")
    connectors = []
    for item in entries:
        if "connector" in item:
            name = item["connector"]
            if not isinstance(name, str) or not name.strip() or len(item) != 1:
                raise RsiInvalidHarness("插件 MCP 连接器声明无效")
            connectors.append(name.strip())
    try:
        spec = load_plugin_package(manifest)
    except Exception as exc:
        raise RsiInvalidHarness("插件清单或 MCP 配置无效") from exc
    servers = []
    resolved = []
    for server in spec.mcps:
        endpoint = server.command if server.type == "stdio" else server.url
        if not endpoint or not endpoint.strip():
            raise RsiInvalidHarness("插件 MCP 缺少启动命令或服务地址")
        servers.append(server.server_name or "mcp_server")
        item = server.model_dump()
        if server.cwd:
            item["cwd"] = Path(server.cwd).resolve().relative_to(package.resolve()).as_posix()
        resolved.append(item)
    if len(entries) > len(connectors) and not servers:
        raise RsiInvalidHarness("插件 MCP 配置中没有可用服务")
    unique = tuple(dict.fromkeys(connectors))
    if len(set(servers).union(unique)) != len(servers) + len(unique):
        raise RsiInvalidHarness("插件 MCP 服务名称重复")
    data = json.dumps([entries, resolved], sort_keys=True).encode()
    return PluginMcps(unique, tuple(servers), hashlib.sha256(data).hexdigest())


def _connector_config(name: str) -> Any:
    from jiuwenswarm.common.config import get_mcp_server_config
    from jiuwenswarm.common.mcp_config import build_mcp_credential_resolver, build_mcp_server_config

    entry = get_mcp_server_config(name)
    if entry:
        config = build_mcp_server_config(
            entry, credential_resolver=build_mcp_credential_resolver(name), resolve_node_launcher=True,
        )
        if config is not None:
            return config
    raise RsiInvalidHarness(f"MCP 连接器缺少可用服务配置: {name}")


_import_lock = RLock()


def _resolve_case_parts(spec: Any, context: Any) -> Any:
    """Keep Python tool and rail imports from changing the frozen package."""
    from openjiuwen.harness.resources import resolve_plugin_parts

    if not (spec.tools or spec.rails):
        return resolve_plugin_parts(spec, context)
    # The interpreter flag is process-wide. Serialize RSI imports and restore
    # it before yielding to any asynchronous binding or tool execution.
    with _import_lock:
        previous = sys.dont_write_bytecode
        try:
            sys.dont_write_bytecode = True
            return resolve_plugin_parts(spec, context)
        finally:
            sys.dont_write_bytecode = previous


async def _load_case_plugin(agent: Any, path: str, expected: PluginMcps, native_load: Any) -> Any:
    from openjiuwen.harness.extension_binder import apply_extension_hot, unapply_extension_hot
    from openjiuwen.harness.resources import (
        LoadRecord, find_plugin_manifest, load_plugin_package,
    )
    from openjiuwen.harness.schema.build_context import BuildContext
    from openjiuwen.rsi.harness_rsi.evaluator.errors import EvaluationInfrastructureError

    manifest = Path(find_plugin_manifest(path))
    try:
        if manifest.name != "manifest.json" or plugin_mcps(manifest.parent) != expected:
            raise EvaluationInfrastructureError("RSI 候选插件改变了 MCP 依赖")
        expected.check_ready()
    except RsiInvalidHarness as exc:
        raise EvaluationInfrastructureError(str(exc)) from exc
    spec = load_plugin_package(manifest)
    has_mcp = bool(expected.connectors or expected.servers)
    if not (has_mcp or spec.tools or spec.rails):
        return await native_load(path)
    context = BuildContext(
        language=agent.deep_config.language or "cn", workspace=agent.deep_config.workspace,
        member_card_id=agent.card.id, extras={"source_root": str(manifest.parent)},
    )
    parts = _resolve_case_parts(spec, context)
    if not has_mcp:
        return await agent._apply_extension_parts(parts, source_uri=str(manifest))

    from jiuwenswarm.common.uag_identity import apply_uag_mcp_patch

    try:
        # Bundled servers bypass the host connector builder. Install the same
        # per-request identity hooks before the SDK opens any case transports.
        apply_uag_mcp_patch()
        parts.mcps.extend(_connector_config(name) for name in expected.connectors)
        # Runner is process-wide. Never share a chat session's registration or
        # reuse a previous candidate's stdio working directory.
        for config in parts.mcps:
            config.server_id = uuid4().hex
        refs = await apply_extension_hot(agent, parts)
    except Exception:
        # Transport exceptions can include resolved URLs, headers or arguments.
        raise EvaluationInfrastructureError("RSI 插件 MCP 加载失败，请检查服务和连接凭据") from None

    async def cleanup() -> None:
        await unapply_extension_hot(agent, refs)
        refs.clear()

    agent.register_task_resource_cleanup(cleanup)
    return LoadRecord(source_uri=str(manifest), refs=refs)


# The pinned core case backend has no solver-factory parameter. Scope its
# imported factory to active evaluations; other contexts keep the native agent.
_case_tools: ContextVar[tuple[PluginMcps | None, HostTools | None]] = ContextVar(
    "rsi_case_tools", default=(None, None),
)
_factory_lock = Lock()
_users = 0


@contextmanager
def evaluation_mcps(expected: PluginMcps | None, *, host_tools: HostTools | None = None) -> Iterator[None]:
    """Bind only the current evaluation's solver, including concurrent cases."""
    global _users
    if expected is None and host_tools is None:
        token = _case_tools.set((None, None))
        try:
            yield
        finally:
            _case_tools.reset(token)
        return
    from openjiuwen.rsi.harness_rsi.evaluator import case_backend

    if expected is not None:
        expected.check_ready()
    with _factory_lock:
        if not _users:
            original = case_backend.create_deep_agent

            @wraps(original)
            def create_solver(*args: Any, **kwargs: Any) -> Any:
                agent = original(*args, **kwargs)
                policy, host = _case_tools.get()
                # Container-only benchmarks must not gain local host tools.
                if kwargs.get("sys_operation") is not None:
                    host = None
                if policy is not None or host is not None:
                    native_load = agent.load_plugin

                    async def load_plugin(path: str) -> Any:
                        if policy is None:
                            record = await native_load(path)
                        else:
                            record = await _load_case_plugin(agent, path, policy, native_load)
                        if host is not None:
                            await bind_host_tools(agent, host)
                        return record

                    agent.load_plugin = load_plugin
                return agent

            case_backend.create_deep_agent = create_solver
        _users += 1
    token = _case_tools.set((expected, host_tools))
    try:
        yield
    finally:
        _case_tools.reset(token)
        with _factory_lock:
            _users -= 1
            if not _users:
                case_backend.create_deep_agent = case_backend.create_deep_agent.__wrapped__
