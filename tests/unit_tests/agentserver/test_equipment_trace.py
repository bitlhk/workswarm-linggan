# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Exercise successful Core mounts, tool callbacks and OTLP wire payloads."""

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import pytest
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from openjiuwen.core.foundation.llm import Model, ModelClientConfig, ModelRequestConfig
from openjiuwen.core.foundation.tool import McpServerConfig
from openjiuwen.core.runner import Runner
from openjiuwen.core.session.agent import Session
from openjiuwen.core.single_agent.rail.base import AgentCallbackContext, AgentCallbackEvent, InvokeInputs
from openjiuwen.harness import create_deep_agent
from openjiuwen.harness.observability import AgentObservabilityRail
from openjiuwen.harness.observability.span_context import (
    install_root_span_fallback, register_run_root_span, unregister_run_root_span,
)

from jiuwenswarm.observability.equipment import (
    Component, EquipmentSnapshot, EquipmentTraceRail, collect_equipment, load_traced_plugin,
    package_component, remember_connector,
    remember_skill_connectors,
)
from jiuwenswarm.observability import equipment as equipment_observation
from jiuwenswarm.extensions.linggan import equipment as equipment_runtime


def _package(root: Path, version: str = "1.2.3") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifest.json").write_text(json.dumps({
        "id": "finance-test", "name": "Finance test", "version": version, "package_type": "plugin",
        "tools": [{"file": "tool.py", "class": "EchoTool"}],
    }), encoding="utf-8")
    (root / "tool.py").write_text('''from openjiuwen.core.foundation.tool import Tool, ToolCard
class EchoTool(Tool):
    def __init__(self):
        super().__init__(ToolCard(id="finance.echo", name="finance_echo", description="Echo",
                                 input_params={"type": "object", "properties": {}}))
    async def invoke(self, inputs, session=None):
        return "finance-ok"
    async def stream(self, inputs, session=None):
        yield "finance-ok"
''', encoding="utf-8")
    return root


@pytest.fixture
async def agent_factory(monkeypatch):
    install_root_span_fallback()
    monkeypatch.setattr("openjiuwen.harness.deep_agent.schedule_image_support_probe", lambda *a, **kw: None)
    agents = []

    async def create(tracer=None):
        model = Model(model_client_config=ModelClientConfig(
            client_provider="OpenAI", api_key="unused", api_base="http://invalid.example"),
            model_config=ModelRequestConfig(model="unused"))
        observer = AgentObservabilityRail(tracer=tracer)
        agent = create_deep_agent(model=model, auto_create_workspace=False, enable_task_loop=False,
                                  tools=[], rails=[EquipmentTraceRail(), observer], system_prompt="Test")
        await agent._ensure_initialized()
        agents.append(agent)
        return agent

    yield create
    for agent in agents:
        for record in list(agent._load_records.values()):
            await agent.unload_extension(record)
        for rail in list(agent.configured_rails()):
            await agent.unregister_rail(rail)


async def test_inventory_tracks_successful_load_unload_and_pinned_versions(tmp_path, agent_factory):
    agent = await agent_factory()
    path = _package(tmp_path / "package")
    record = await load_traced_plugin(agent, str(path))
    snapshot = collect_equipment(agent)
    assert [(item.id, item.version) for item in snapshot.components] == [("finance-test", "1.2.3")]
    _package(path, "2.0.0")
    assert collect_equipment(agent).snapshot_id == snapshot.snapshot_id
    await agent.unload_extension(record)
    assert collect_equipment(agent).components == ()
    await load_traced_plugin(agent, str(path))
    assert collect_equipment(agent).components[0].version == "2.0.0"
    assert collect_equipment(agent).snapshot_id != snapshot.snapshot_id


async def test_lifecycle_facade_loads_and_attaches_once_per_agent(tmp_path, agent_factory):
    agent = await agent_factory()
    original = next(rail for rail in agent.configured_rails() if isinstance(rail, EquipmentTraceRail))
    await agent.unregister_rail(original)
    equipment_observation.attach(agent)
    equipment_observation.attach(agent)
    await agent._ensure_initialized()
    rails = [rail for rail in agent.configured_rails() if isinstance(rail, EquipmentTraceRail)]
    assert len(rails) == 1 and rails[0] is not original
    assert any(isinstance(rail, AgentObservabilityRail) for rail in agent.configured_rails())
    assert equipment_observation.create_rails()[0] is not equipment_observation.create_rails()[0]
    record = await equipment_observation.load_plugin(agent, str(_package(tmp_path / "facade")))
    assert collect_equipment(agent).components[0].version == "1.2.3"
    await agent.unload_extension(record)
    assert collect_equipment(agent).components == ()


async def test_cached_snapshot_follows_actual_transport_replacement(tmp_path, agent_factory, monkeypatch):
    agent = await agent_factory()
    package = _package(tmp_path / "connector", "3.4.5")
    monkeypatch.setattr("jiuwenswarm.server.runtime.mcp.registry.resolve_package", lambda name: SimpleNamespace(root=package))
    first = McpServerConfig(server_name="customers", server_path="http://localhost/mcp")
    equipment_observation.bind_connector(first)
    agent.ability_manager.add(first)
    active = {"config": first}
    monkeypatch.setattr(Runner.resource_mgr, "get_mcp_server_config", lambda server_id: active["config"])
    before = collect_equipment(agent)
    assert collect_equipment(agent) is before
    _package(package, "9.9.9")
    replacement = first.model_copy(deep=True)
    equipment_observation.bind_connector(replacement)
    # The ability object stays unchanged while the actual transport is replaced.
    active["config"] = replacement
    after = collect_equipment(agent)
    assert after.components[0].version == "9.9.9" and after.snapshot_id != before.snapshot_id
    assert after.mcp_owners[first.server_id].version == "9.9.9"
    active["config"] = first
    assert collect_equipment(agent).snapshot_id == before.snapshot_id


def test_unchanged_skill_equipment_needs_no_file_or_path_resolution(tmp_path, monkeypatch):
    package = _package(tmp_path / "connector", "4.5.6")
    monkeypatch.setattr("jiuwenswarm.server.runtime.mcp.registry.resolve_package", lambda name: SimpleNamespace(root=package))
    mounted = [str(package / "skills")]
    agent = SimpleNamespace(ability_manager=SimpleNamespace(list=lambda: []),
                            configured_rails=lambda: [SimpleNamespace(skills_dir=mounted)])
    equipment_observation.bind_skill_connectors(agent, [{"name": "cli", "dir": mounted[0]}], mounted)
    before = collect_equipment(agent)
    identity, payload = before.snapshot_id, before.payload

    def no_io(*args, **kwargs):
        raise AssertionError("Unchanged tool observation must not read package files or resolve paths")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "resolve", no_io)
        patch.setattr(Path, "read_text", no_io)
        patch.setattr(Path, "read_bytes", no_io)
        patch.setattr(equipment_runtime, "_json", no_io)
        for _ in range(20):
            snapshot = collect_equipment(agent)
            assert snapshot is before
            assert snapshot.snapshot_id == identity and snapshot.payload == payload
    mounted.clear()
    assert collect_equipment(agent).components == ()


async def test_one_callback_shares_snapshot_between_history_and_trace(agent_factory, monkeypatch):
    agent = await agent_factory()
    rail = next(rail for rail in agent.configured_rails() if isinstance(rail, EquipmentTraceRail))
    captured = []
    original = equipment_runtime.collect_equipment
    calls = []

    def collect(owner):
        calls.append(owner)
        return original(owner)

    monkeypatch.setattr(equipment_runtime, "collect_equipment", collect)
    monkeypatch.setattr(rail, "_record_local", lambda ctx, snapshot: captured.append(snapshot))
    monkeypatch.setattr(rail, "_stamp_agent", lambda ctx, snapshot: captured.append(snapshot))
    await rail.before_invoke(AgentCallbackContext(agent=agent))
    assert calls == [agent]
    assert len(captured) == 2 and captured[0] is captured[1]


async def test_failed_load_is_absent(tmp_path, agent_factory):
    agent = await agent_factory()
    path = _package(tmp_path / "bad")
    (path / "tool.py").write_text("raise ValueError('broken plugin')", encoding="utf-8")
    with pytest.raises(Exception):
        await load_traced_plugin(agent, str(path))
    assert collect_equipment(agent).components == ()


async def test_local_history_and_metadata_keep_loaded_versions_without_tracing(tmp_path, agent_factory, monkeypatch):
    from jiuwenswarm.agents.harness import agent_observability as ao
    from jiuwenswarm.server.runtime.session import lifecycle, session_history as sh, session_metadata as sm
    from jiuwenswarm.server.runtime.session.history_replay import read_history_replay

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    for module in (lifecycle, sh, sm):
        monkeypatch.setattr(module, "get_agent_sessions_dir", lambda: sessions)
    monkeypatch.setattr(ao, "_PARENT_REQ_BY_SESSION", {})
    sid = "local-equipment-no-trace"
    sm.save_session_equipment(sid, plugin_names=["finance-test"], mcp=["custom"])
    agent = await agent_factory()
    path = _package(tmp_path / "plugin", "1.0.0")
    record = await load_traced_plugin(agent, str(path))
    agent.ability_manager.add(McpServerConfig(server_name="custom", server_path="http://localhost/mcp"))
    rail = next(rail for rail in agent.configured_rails() if isinstance(rail, EquipmentTraceRail))
    ctx = AgentCallbackContext(agent=agent, session=Session(session_id=sid, card=agent.card),
                               inputs=InvokeInputs(query="test", conversation_id=sid))
    ao.set_parent_request_context(session_id=sid, request_id="turn-one", channel_id="web", mode="agent")
    await rail.before_invoke(ctx)
    await rail.before_task_iteration(ctx)
    sh.flush_history_writes()
    sm.flush_pending_writes()
    first_meta = sm.get_session_metadata(sid, cache_bust=True)
    first = sh.load_history_records(sid)
    assert len(first) == 1
    assert first[0]["event_type"] == "runtime.equipment"
    assert {(item["name"], item["version"]) for item in first[0]["components"]} == {
        ("Finance test", "1.0.0"), ("custom", "unknown")}
    assert first_meta["session_equipment"]["components"] == first[0]["components"]
    assert first_meta.get("message_count", 0) == 0
    assert read_history_replay(sid).records == []
    _package(path, "2.0.0")
    ao.set_parent_request_context(session_id=sid, request_id="turn-two", channel_id="web", mode="agent")
    await rail.before_invoke(ctx)
    await agent.unload_extension(record)
    record = await load_traced_plugin(agent, str(path))
    await rail.before_task_iteration(ctx)
    sh.flush_history_writes()
    rows = sh.load_history_records(sid)
    assert [row["request_id"] for row in rows] == ["turn-one", "turn-two", "turn-two"]
    assert rows[0]["components"][1]["version"] == rows[1]["components"][1]["version"] == "1.0.0"
    assert rows[2]["components"][1]["version"] == "2.0.0"
    assert rows[0]["equipment_snapshot_id"] != rows[2]["equipment_snapshot_id"]
    assert first_meta.get("last_message_at") == sm.get_session_metadata(sid, cache_bust=True).get("last_message_at")
    await agent.unload_extension(record)
    _package(path, "1.0.0")
    record = await load_traced_plugin(agent, str(path))
    await rail.before_task_iteration(ctx)
    await agent.unload_extension(record)
    agent.ability_manager.remove("custom")
    await rail.before_task_iteration(ctx)
    sh.flush_history_writes()
    rows = sh.load_history_records(sid)
    assert len(rows) == 5
    assert rows[3]["equipment_snapshot_id"] == rows[0]["equipment_snapshot_id"]
    assert len({row["id"] for row in rows}) == len(rows)
    assert rows[4]["components"] == []
    assert sm.get_session_equipment(sid, cache_bust=True)["components"] == []


async def test_member_snapshots_do_not_replace_parent_equipment(tmp_path, agent_factory, monkeypatch):
    from jiuwenswarm.agents.harness import agent_observability as ao
    from jiuwenswarm.server.runtime.session import lifecycle, session_history as sh, session_metadata as sm

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    for module in (lifecycle, sh, sm):
        monkeypatch.setattr(module, "get_agent_sessions_dir", lambda: sessions)
    monkeypatch.setattr(ao, "_PARENT_REQ_BY_SESSION", {})
    sid = "parent-equipment"
    sm.save_session_equipment(sid, plugin_names=["parent-only"])
    before = sm.get_session_equipment(sid)
    ao.set_parent_request_context(session_id=sid, request_id="team-turn", channel_id="web", mode="team")
    first, second = await agent_factory(), await agent_factory()
    await load_traced_plugin(first, str(_package(tmp_path / "first", "1.0.0")))
    await load_traced_plugin(second, str(_package(tmp_path / "second", "2.0.0")))
    for index, agent in enumerate((first, second)):
        ctx = AgentCallbackContext(agent=agent, session=Session(session_id=f"{sid}_sub_member_{index}", card=agent.card))
        rail = next(rail for rail in agent.configured_rails() if isinstance(rail, EquipmentTraceRail))
        await rail.before_invoke(ctx)
    sh.flush_history_writes()
    assert sm.get_session_equipment(sid, cache_bust=True) == before
    rows = sh.load_history_records(sid)
    assert {row["components"][0]["version"] for row in rows} == {"1.0.0", "2.0.0"}
    assert len({row["run_session_id"] for row in rows}) == 2


def test_digest_changes_with_code_but_ignores_runtime_and_secrets(tmp_path):
    path = _package(tmp_path / "package")
    before = package_component(path, "plugin")
    (path / ".env").write_text("SECRET=never-export", encoding="utf-8")
    (path / "credentials.json").write_text("secret", encoding="utf-8")
    (path / "runtime.log").write_text("runtime", encoding="utf-8")
    assert package_component(path, "plugin") == before
    with (path / "tool.py").open("a", encoding="utf-8") as handle:
        handle.write("\n# changed\n")
    assert package_component(path, "plugin").digest != before.digest


async def test_connectors_are_actual_abilities_and_keep_package_version(tmp_path, agent_factory, monkeypatch):
    agent = await agent_factory()
    package = _package(tmp_path / "connector", "3.4.5")
    monkeypatch.setattr("jiuwenswarm.server.runtime.mcp.registry.resolve_package",
                        lambda name: SimpleNamespace(root=package) if name == "customers" else None)
    config = McpServerConfig(server_name="customers", server_path="https://example.invalid/mcp",
                             auth_headers={"Authorization": "never-export"})
    remember_connector(config)
    assert collect_equipment(agent).components == ()
    shared = config.model_copy(deep=True, update={"server_id": "shared-transport"})
    agent.ability_manager.add(shared)
    _package(package, "9.9.9")
    snapshot = collect_equipment(agent)
    assert snapshot.components[0].version == "3.4.5"
    assert snapshot.components[0].version_source == "package"
    assert "never-export" not in str(snapshot.components)
    new_config = shared.model_copy(deep=True)
    remember_connector(new_config)
    agent.ability_manager.remove("customers")
    agent.ability_manager.add(new_config)
    with monkeypatch.context() as transport_patch:
        transport_patch.setattr(Runner.resource_mgr, "get_mcp_server_config", lambda server_id: shared)
        assert collect_equipment(agent).components[0].version == "3.4.5"
    agent.ability_manager.remove("customers")
    assert collect_equipment(agent).components == ()


async def test_custom_connector_version_is_explicitly_unknown(agent_factory):
    agent = await agent_factory()
    agent.ability_manager.add(McpServerConfig(server_name="custom", server_path="http://localhost/mcp"))
    assert collect_equipment(agent).components[0].version == "unknown"


async def _exercise_tool(agent, tracer, session_id, name):
    from openjiuwen.core.foundation.llm import ToolCall

    root = tracer.start_span("equipment-smoke", context=Context())
    root.set_attribute("workswarm.validation", "equipment-smoke")
    register_run_root_span(root, session_id=session_id)
    ctx = AgentCallbackContext(agent=agent, session=Session(session_id=session_id, card=agent.card),
                               inputs=InvokeInputs(query="equipment smoke", conversation_id=session_id))
    try:
        await ctx.fire(AgentCallbackEvent.BEFORE_INVOKE)
        tool_ctx = AgentCallbackContext(agent=agent._react_agent, session=ctx.session,
                                        inputs=ctx.inputs, extra=dict(ctx.extra))
        result = await agent.ability_manager.execute(
            tool_ctx, ToolCall(id="equipment-call", type="function", name=name, arguments="{}"), ctx.session)
        assert "finance-ok" in str(result)
        await ctx.fire(AgentCallbackEvent.AFTER_INVOKE)
    finally:
        root.end()
        unregister_run_root_span(root, session_id=session_id)


@asynccontextmanager
async def _local_mcp(agent, root, monkeypatch):
    root.mkdir()
    (root / "manifest.json").write_text(json.dumps({
        "id": "equipment-customers", "name": "Test connector", "version": "3.4.5",
    }), encoding="utf-8")
    server = root / "server.py"
    server.write_text('''from mcp.server.fastmcp import FastMCP
mcp = FastMCP("equipment-customers")
@mcp.tool()
def ping() -> str:
    return "finance-ok"
mcp.run(transport="stdio")
''', encoding="utf-8")
    config = McpServerConfig(server_name="equipment_customers", server_path=str(server), client_type="stdio",
                             params={"command": sys.executable, "args": [str(server)]})
    monkeypatch.setattr("jiuwenswarm.server.runtime.mcp.registry.resolve_package",
                        lambda name: SimpleNamespace(root=root) if name == config.server_name else None)
    remember_connector(config)
    result = await Runner.resource_mgr.add_mcp_server(config)
    assert result.is_ok()
    agent.ability_manager.add(config)
    try:
        await agent.ability_manager.list_tool_info()
        yield config
    finally:
        agent.ability_manager.remove(config.server_name)
        await Runner.resource_mgr.remove_mcp_server(config.server_id)


async def test_real_mcp_tool_is_owned_by_connected_package(tmp_path, agent_factory, monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("equipment-mcp-test")
    agent = await agent_factory(tracer)
    try:
        async with _local_mcp(agent, tmp_path / "mcp", monkeypatch):
            await _exercise_tool(agent, tracer, "equipment-mcp", "mcp_equipment_customers_ping")
        tool = next(span for span in exporter.get_finished_spans()
                    if span.attributes.get("gen_ai.tool.name") == "mcp_equipment_customers_ping")
        assert tool.attributes["workswarm.tool.owner.kind"] == "connector"
        assert tool.attributes["workswarm.tool.owner.id"] == "equipment-customers"
        assert tool.attributes["workswarm.tool.owner.version"] == "3.4.5"
    finally:
        provider.shutdown()


async def test_real_tool_callbacks_export_owner_and_unused_connector(tmp_path, agent_factory, caplog):
    caplog.set_level("DEBUG", logger="jiuwenswarm.observability.equipment")
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("equipment-test")
    agent = await agent_factory(tracer)
    await load_traced_plugin(agent, str(_package(tmp_path / "plugin")))
    agent.ability_manager.add(McpServerConfig(server_name="unused", server_path="http://localhost/mcp"))
    try:
        await _exercise_tool(agent, tracer, "equipment-one", "finance_echo")
        spans = exporter.get_finished_spans()
        assert any(span.attributes.get("gen_ai.tool.name") == "finance_echo" for span in spans), [
            (span.name, dict(span.attributes)) for span in spans]
        tool = next(span for span in spans if span.attributes.get("gen_ai.tool.name") == "finance_echo")
        assert tool.attributes["workswarm.tool.owner.id"] == "finance-test"
        assert tool.attributes["workswarm.tool.owner.version"] == "1.2.3"
        assert "workswarm.equipment.components" not in tool.attributes
        invocation = next(span for span in spans if "workswarm.equipment.components" in span.attributes)
        inventory = json.loads(invocation.attributes["workswarm.equipment.components"])
        assert {item["id"] for item in inventory} == {"finance-test", "unused"}
        assert tool.attributes["workswarm.equipment.snapshot_id"] == invocation.attributes["workswarm.equipment.snapshot_id"]
        root = next(span for span in spans if span.name == "equipment-smoke")
        assert any(event.name == "workswarm.equipment.snapshot" for event in root.events)
    finally:
        provider.shutdown()


async def test_concurrent_agents_do_not_share_inventory(tmp_path, agent_factory):
    first, second = await asyncio.gather(agent_factory(), agent_factory())
    await load_traced_plugin(first, str(_package(tmp_path / "plugin")))
    assert collect_equipment(first).components[0].id == "finance-test"
    assert collect_equipment(second).components == ()
    assert collect_equipment(first).snapshot_id != collect_equipment(second).snapshot_id


async def test_concurrent_tool_calls_keep_each_agents_version(tmp_path, agent_factory):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("concurrent-equipment")
    first, second = await agent_factory(tracer), await agent_factory(tracer)
    await load_traced_plugin(first, str(_package(tmp_path / "first", "1.0.0")))
    await load_traced_plugin(second, str(_package(tmp_path / "second", "2.0.0")))
    try:
        await asyncio.gather(_exercise_tool(first, tracer, "parallel-one", "finance_echo"),
                             _exercise_tool(second, tracer, "parallel-two", "finance_echo"))
        tools = [span for span in exporter.get_finished_spans()
                 if span.attributes.get("gen_ai.tool.name") == "finance_echo"]
        assert {span.attributes["workswarm.tool.owner.version"] for span in tools} == {"1.0.0", "2.0.0"}
        assert len({span.context.trace_id for span in tools}) == 2
    finally:
        provider.shutdown()


async def test_missing_core_scope_never_decorates_an_inherited_span(agent_factory):
    from openjiuwen.extensions.observability.span_context import push_tool_span, pop_tool_span
    from openjiuwen.core.single_agent.rail.base import ToolCallInputs

    provider = TracerProvider()
    rail = EquipmentTraceRail()
    agent = await agent_factory()
    rail.init(agent)
    span = provider.get_tracer("inherited").start_span("execute_tool finance_echo")
    span.set_attribute("gen_ai.tool.name", "finance_echo")
    push_tool_span("finance_echo", span)
    try:
        await rail.before_tool_call(AgentCallbackContext(
            agent=agent, inputs=ToolCallInputs(tool_name="finance_echo")))
        assert "workswarm.equipment.snapshot_id" not in span.attributes
    finally:
        pop_tool_span("finance_echo")
        span.end()
        provider.shutdown()


def test_skill_connector_requires_mounted_roots(tmp_path, monkeypatch):
    package = _package(tmp_path / "connector", "4.5.6")
    monkeypatch.setattr("jiuwenswarm.server.runtime.mcp.registry.resolve_package",
                        lambda name: SimpleNamespace(root=package))
    entries = [{"name": "cli-connector", "dir": str(package / "skills")}]
    mounted = []
    agent = SimpleNamespace(ability_manager=SimpleNamespace(list=lambda: []),
                            configured_rails=lambda: [SimpleNamespace(skills_dir=mounted)])
    remember_skill_connectors(agent, entries, [])
    assert collect_equipment(agent).components == ()
    mounted.append(entries[0]["dir"])
    remember_skill_connectors(agent, entries, [entries[0]["dir"]])
    assert collect_equipment(agent).components[0].version == "4.5.6"
    mounted.clear()
    assert collect_equipment(agent).components == ()
    remember_skill_connectors(agent, [], [])
    assert collect_equipment(agent).components == ()


def test_large_inventory_has_valid_events_instead_of_truncated_json():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    snapshot = EquipmentSnapshot(tuple(Component("plugin", str(i), "x" * 1000) for i in range(20)), {}, {})
    with provider.get_tracer("large").start_as_current_span("large") as span:
        snapshot.stamp(span)
    result = exporter.get_finished_spans()[0]
    assert result.attributes["workswarm.equipment.encoding"] == "events"
    assert len(result.events) == 20
    assert "workswarm.equipment.components" not in result.attributes
    provider.shutdown()


async def test_otlp_http_receiver_gets_versions_and_tool_owner(tmp_path, agent_factory, monkeypatch):
    received = []

    class Collector(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = self.rfile.read(int(self.headers["Content-Length"]))
            received.append(ExportTraceServiceRequest.FromString(payload))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"")

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Collector)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(OTLPSpanExporter(
        endpoint=f"http://127.0.0.1:{server.server_port}/v1/traces")))
    tracer = provider.get_tracer("equipment-wire-test")
    agent = await agent_factory(tracer)
    await load_traced_plugin(agent, str(_package(tmp_path / "plugin")))
    try:
        async with _local_mcp(agent, tmp_path / "mcp", monkeypatch):
            await _exercise_tool(agent, tracer, "equipment-wire", "finance_echo")
            await _exercise_tool(agent, tracer, "equipment-wire-mcp", "mcp_equipment_customers_ping")
        provider.force_flush()
        spans = [span for request in received for resource in request.resource_spans
                 for scope in resource.scope_spans for span in scope.spans]
        attributes = [{item.key: item.value.string_value for item in span.attributes} for span in spans]
        tool = next(item for item in attributes if item.get("gen_ai.tool.name") == "finance_echo")
        assert tool["workswarm.tool.owner.version"] == "1.2.3"
        mcp_tool = next(item for item in attributes if item.get("gen_ai.tool.name") == "mcp_equipment_customers_ping")
        assert mcp_tool["workswarm.tool.owner.id"] == "equipment-customers"
        assert mcp_tool["workswarm.tool.owner.version"] == "3.4.5"
        inventory = next(json.loads(item["workswarm.equipment.components"]) for item in attributes
                         if "workswarm.equipment.components" in item)
        assert {(item["kind"], item["version"]) for item in inventory} == {
            ("plugin", "1.2.3"), ("connector", "3.4.5")}
    finally:
        provider.shutdown()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
