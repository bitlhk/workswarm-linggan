"""Exercise the solver's native MCP binding and task-local connector resolution."""

import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest
from openjiuwen.core.foundation.llm import Model, ModelClientConfig, ModelRequestConfig
from openjiuwen.core.runner import Runner
from openjiuwen.core.single_agent.schema.agent_card import AgentCard
from openjiuwen.harness import DeepAgent, DeepAgentConfig
from openjiuwen.rsi.harness_rsi.evaluator import case_backend
from openjiuwen.rsi.harness_rsi.evaluator.errors import EvaluationInfrastructureError

from jiuwenswarm.agents.harness.common.rsi.errors import RsiInvalidHarness
from jiuwenswarm.agents.harness.common.rsi.host_tools import HostTools
from jiuwenswarm.agents.harness.common.rsi.materializer import RsiTaskMaterializer
from jiuwenswarm.agents.harness.common.rsi.plugin_catalog import register_harness_plugin
from jiuwenswarm.agents.harness.common.rsi.plugin_mcp import evaluation_mcps, plugin_mcps
from jiuwenswarm.server.runtime import extension_package_manager as catalog


_SERVER = """
from mcp.server.fastmcp import FastMCP
import os
app = FastMCP('calculator')

@app.tool()
def double(value: int) -> int:
    return 2 * value if os.environ.get('RSI_TEST') == 'fixture-value' else 0

app.run(transport='stdio')
"""


def _package(path: Path, mcps: list[dict]) -> Path:
    path.mkdir(exist_ok=True)
    (path / "manifest.json").write_text(json.dumps({
        "id": "calculator", "package_type": "plugin", "version": "1.0", "mcps": mcps,
    }), encoding="utf-8")
    return path


def _agent() -> DeepAgent:
    return DeepAgent(AgentCard(name="rsi-test")).configure(DeepAgentConfig(enable_task_loop=False))


@pytest.mark.asyncio
@pytest.mark.parametrize("managed", [True, False])
async def test_solver_can_call_mcp_and_releases_its_server(tmp_path: Path, monkeypatch, managed: bool):
    entry = {
        "name": "calculator", "transport": "stdio", "command": sys.executable,
        "args": ["-c", _SERVER], "env": {"RSI_TEST": "${TOKEN}" if managed else "fixture-value"},
    }
    monkeypatch.setattr(catalog, "get_mcp_record", lambda name: {"state": "connected"})
    monkeypatch.setattr("jiuwenswarm.common.config.get_mcp_server_config", lambda name: entry)
    monkeypatch.setattr("jiuwenswarm.common.mcp_config.build_mcp_credential_resolver", lambda name: lambda key: "fixture-value")
    original = case_backend.create_deep_agent
    model = Model(
        model_client_config=ModelClientConfig(client_provider="OpenAI", api_key="offline", api_base="http://127.0.0.1:1"),
        model_config=ModelRequestConfig(model_name="offline"),
    )
    monkeypatch.setattr(case_backend, "load_member_optimizer_model", lambda path: model)
    monkeypatch.setattr(case_backend, "_attach_single_harness_trajectory_rail", lambda *args, **kwargs: None)
    source = _package(tmp_path / "original", [{"connector": "calculator"} if managed else entry])
    baseline = RsiTaskMaterializer(tmp_path / "tasks").materialize_harness_refs("probe", source)
    package = Path(baseline["package_path"])
    if managed:
        assert "fixture-value" not in (package / "manifest.json").read_text()
    server_ids = []

    async def invoke_double(agent, inputs, session):
        server = agent.deep_config.mcps[0]
        server_ids.append(server.server_id)
        schemas = await agent.ability_manager.list_tool_info()
        assert any(info.name.endswith("double") for info in schemas)
        assert {"read_pdf", "fetch_webpage"} <= {info.name for info in schemas}
        [tool] = await Runner.resource_mgr.get_mcp_tool(name="double", server_id=server.server_id)
        result = await tool.invoke({"value": 21})
        return {"output": str(result)}

    monkeypatch.setattr(case_backend, "run_agent_with_empty_response_recovery", invoke_double)
    backend = case_backend.SingleHarnessExecutionBackend(case_backend.EvaluatorConfig())
    try:
        with evaluation_mcps(plugin_mcps(package), host_tools=HostTools(False, ())):
            result = await backend.execute(
                case={"case_id": "double", "input": "Double 21"}, output_dir=str(tmp_path / "run"),
                session_id="test-calculator", harness_refs={"solver": str(package)},
            )
            assert result.execution_status == "passed", result.error
            assert "42" in result.response["output"]
            assert Runner.resource_mgr.get_mcp_server_config(server_ids[0]) is None
        assert case_backend.create_deep_agent is original
    finally:
        await Runner.stop()


@pytest.mark.asyncio
async def test_bundled_gateway_uses_current_desktop_identity_without_chat(tmp_path: Path, monkeypatch):
    from mcp.client import sse, streamable_http
    from jiuwenswarm.common import uag_identity as uag

    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "1")
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://gateway.example")
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_TENANT", "linggan")
    monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ID", "WorkSwarm-Finance")
    monkeypatch.delenv("JIUWENSWARM_UAG_AUDIT_ORIGIN", raising=False)
    monkeypatch.setattr(uag, "_PATCHED", False)
    monkeypatch.setattr(sse, "sse_client", sse.sse_client)
    monkeypatch.setattr(streamable_http, "streamable_http_client", streamable_http.streamable_http_client)
    monkeypatch.setattr(case_backend, "create_deep_agent", _agent)
    endpoint = "https://gateway.example/mcp/financial-products"
    package = _package(tmp_path / "solver", [
        {"name": "financial_products", "transport": "streamable-http", "url": endpoint},
    ])
    identity = "session-one"
    received = {}

    async def credential():
        return identity

    async def respond(transport, request):
        assert str(request.url) == endpoint
        body = json.loads(request.content)
        method = body["method"]
        received[method] = request.headers
        if method == "initialize":
            result = {
                "protocolVersion": body["params"]["protocolVersion"],
                "capabilities": {"tools": {}}, "serverInfo": {"name": "products", "version": "1"},
            }
        elif method == "notifications/initialized":
            return httpx.Response(202)
        elif method == "tools/list":
            result = {"tools": [{
                "name": "search", "description": "Find products", "inputSchema": {"type": "object", "properties": {}},
            }]}
        else:
            assert method == "tools/call"
            result = {"content": [{"type": "text", "text": "found"}]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    monkeypatch.setattr(uag, "_credential", credential)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    await Runner.start()
    try:
        with evaluation_mcps(plugin_mcps(package)):
            agent = case_backend.create_deep_agent()
            try:
                await agent.load_plugin(str(package))
                server = agent.deep_config.mcps[0]
                [tool] = await Runner.resource_mgr.get_mcp_tool(name="search", server_id=server.server_id)
                identity = "session-two"
                assert "found" in str(await tool.invoke({}))
                assert "session-" not in server.model_dump_json()
            finally:
                await agent.cleanup_task_resources()
    finally:
        await Runner.stop()
    assert {"initialize", "notifications/initialized", "tools/list", "tools/call"} <= received.keys()
    for method, headers in received.items():
        assert headers[uag.IDENTITY_HEADER] == ("session-two" if method == "tools/call" else "session-one")
        assert headers[uag.TENANT_ID_HEADER] == "linggan"
        assert headers[uag.AGENT_ID_HEADER] == "WorkSwarm-Finance"
    assert "session-" not in (package / "manifest.json").read_text()


@pytest.mark.asyncio
async def test_reject_changed_mcp_before_loading_candidate(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(case_backend, "create_deep_agent", _agent)
    monkeypatch.setattr(catalog, "get_mcp_record", lambda name: {"state": "connected"})
    package = _package(tmp_path / "solver", [{"connector": "original"}])
    with evaluation_mcps(plugin_mcps(package)):
        agent = case_backend.create_deep_agent()
        _package(package, [{"connector": "replacement"}])
        with pytest.raises(EvaluationInfrastructureError, match="MCP"):
            await agent.load_plugin(str(package))
    assert case_backend.create_deep_agent is _agent


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", [False, True])
async def test_case_python_tool_preserves_frozen_package_and_import_flag(tmp_path, monkeypatch, broken):
    from jiuwenswarm.agents.harness.common.rsi.harness_provider import _path_sha256

    monkeypatch.setattr(case_backend, "create_deep_agent", _agent)
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    monkeypatch.setattr(sys, "pycache_prefix", None)
    source = _package(tmp_path / "report", [])
    manifest = source / "manifest.json"
    data = json.loads(manifest.read_text())
    data["tools"] = [{"file": "./tools/report.py", "class": "ReportTool"}]
    manifest.write_text(json.dumps(data))
    (source / "tools").mkdir()
    code = """
from openjiuwen.core.foundation.tool import Tool, ToolCard

class ReportTool(Tool):
    def __init__(self):
        super().__init__(ToolCard(id="report", name="report", description="Report status"))

    async def invoke(self, inputs):
        return "started"

    async def stream(self, inputs):
        yield await self.invoke(inputs)
"""
    if broken:
        code += 'raise RuntimeError("broken report module")\n'
    (source / "tools" / "report.py").write_text(code)
    snapshot = RsiTaskMaterializer(tmp_path / "tasks").materialize_harness_refs("probe", source)
    package = Path(snapshot["package_path"])
    with evaluation_mcps(plugin_mcps(package)):
        agent = case_backend.create_deep_agent()
        try:
            if broken:
                with pytest.raises(RuntimeError, match="broken report module"):
                    await agent.load_plugin(str(package))
            else:
                await agent.load_plugin(str(package))
                tool = Runner.resource_mgr.get_tool(agent.ability_manager.get("report").id)
                assert await tool.invoke({}) == "started"
        finally:
            await agent.cleanup_task_resources()
            agent.ability_manager.teardown_tools()
    assert sys.dont_write_bytecode is False
    assert _path_sha256(package) == snapshot["source_sha256"]
    (package / "tools" / "report.py").write_text("# changed")
    assert _path_sha256(package) != snapshot["source_sha256"]


@pytest.mark.asyncio
async def test_plugin_without_mcps_cannot_introduce_a_server(tmp_path, monkeypatch):
    monkeypatch.setattr(case_backend, "create_deep_agent", _agent)
    package = _package(tmp_path / "solver", [])
    with evaluation_mcps(plugin_mcps(package)):
        agent = case_backend.create_deep_agent()
        record = await agent.load_plugin(str(package))
        assert record.refs == []
        _package(package, [{"connector": "unexpected"}])
        with pytest.raises(EvaluationInfrastructureError, match="MCP"):
            await agent.load_plugin(str(package))


def test_unready_mcp_and_changed_sidecar_rejected(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(catalog, "get_mcp_record", lambda name: {"state": "connecting"})
    package = _package(tmp_path / "solver", [{"connector": "pending"}])
    with pytest.raises(RsiInvalidHarness, match="pending"):
        plugin_mcps(package).check_ready()
    _package(package, [{"file": "service.json"}])
    sidecar = package / "service.json"
    sidecar.write_text('{"mcpServers":{"calc":{"command":"one"}}}')
    original = plugin_mcps(package)
    sidecar.write_text('{"mcpServers":{"calc":{"command":"two"}}}')
    assert plugin_mcps(package).digest != original.digest


def test_catalog_copy_preserves_bundled_and_managed_mcps(tmp_path, monkeypatch, rsi_catalog_workspace):
    monkeypatch.setattr(catalog, "get_mcp_record", lambda name: {"state": "connected"})
    declarations = [{"connector": "quotes"}, {"dir": "services"}]
    package = _package(tmp_path / "source", declarations)
    (package / "services").mkdir()
    (package / "services" / "mcps.yaml").write_text("servers:\n  - server_name: calc\n    command: calculator\n")
    register_harness_plugin(package, "rsi-harness-abc12")
    installed = catalog.resolve_plugin_dir("rsi-harness-abc12")
    assert json.loads((installed / "manifest.json").read_text())["mcps"] == declarations
    assert plugin_mcps(installed) == plugin_mcps(package)
    detail = catalog.show_plugin_package("rsi-harness-abc12")
    assert {entry["id"] for entry in detail["mcps"]} == {"quotes", "calc"}
    assert detail["installed"] is True


@pytest.mark.asyncio
async def test_overlapping_evaluations_do_not_share_connectors(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "get_mcp_record", lambda name: {"state": "connected"})
    monkeypatch.setattr(case_backend, "create_deep_agent", _agent)
    first = _package(tmp_path / "first", [{"connector": "first"}])
    other = _package(tmp_path / "other", [{"connector": "other"}])
    started = asyncio.Event()
    release = asyncio.Event()

    async def background():
        with evaluation_mcps(plugin_mcps(first)):
            started.set()
            await release.wait()
            with pytest.raises(EvaluationInfrastructureError, match="MCP"):
                await case_backend.create_deep_agent().load_plugin(str(other))

    task = asyncio.create_task(background())
    await started.wait()
    try:
        assert "load_plugin" not in vars(case_backend.create_deep_agent())
        with evaluation_mcps(plugin_mcps(other)):
            with pytest.raises(EvaluationInfrastructureError, match="MCP"):
                await case_backend.create_deep_agent().load_plugin(str(first))
    finally:
        release.set()
        await task
    assert case_backend.create_deep_agent is _agent
