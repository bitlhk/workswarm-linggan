"""Exercise RSI host abilities with the real case backend and offline HTTP."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from openjiuwen.core.foundation.llm import Model, ModelClientConfig, ModelRequestConfig
from openjiuwen.core.runner import Runner
from openjiuwen.harness.tools import WebPaidSearchTool
from openjiuwen.harness.tools.web import _http
from openjiuwen.rsi.harness_rsi.evaluator import case_backend
from openjiuwen.rsi.harness_rsi.evaluator.errors import EvaluationInfrastructureError

from jiuwenswarm.agents.harness.common.rsi.host_tools import HostTools, bind_host_tools
from jiuwenswarm.agents.harness.common.rsi.plugin_mcp import evaluation_mcps, plugin_mcps
from jiuwenswarm.agents.harness.common.tools.spreadsheet_tools import read_spreadsheet
from jiuwenswarm.common import uag_identity as uag
from jiuwenswarm.extensions.linggan import bocha


@pytest.fixture
def offline_search(monkeypatch):
    for provider in ("BOCHA", "JINA", "SERPER", "PERPLEXITY"):
        monkeypatch.delenv(f"{provider}_API_KEY", raising=False)
    monkeypatch.setenv("FREE_SEARCH_BING_ENABLED", "false")
    monkeypatch.setenv("FREE_SEARCH_DDG_ENABLED", "false")
    monkeypatch.setattr(_http, "request", AsyncMock(side_effect=pytest.fail.Exception("unexpected direct HTTP")))


@pytest.mark.asyncio
async def test_solver_search_and_files_are_case_owned(tmp_path: Path, monkeypatch, offline_search):
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "1")
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://gateway.linggan.top")
    monkeypatch.setenv("JIUWENSWARM_UAG_AUDIT_TENANT", "linggan")
    monkeypatch.setenv("JIUWENSWARM_UAG_AGENT_ID", "WorkSwarm-Finance")
    monkeypatch.delenv("JIUWENSWARM_UAG_AUDIT_ORIGIN", raising=False)
    monkeypatch.setenv("BOCHA_API_KEY", "fixture-key")
    monkeypatch.setattr(bocha, "uses_uag_bocha", lambda: True)
    monkeypatch.setattr(WebPaidSearchTool, "_bocha_search", staticmethod(WebPaidSearchTool._bocha_search))
    monkeypatch.setattr(uag, "_credential", AsyncMock(side_effect=["user-one", "user-two"]))
    requests = []

    async def respond(transport, request):
        if request.url.host == "127.0.0.1":
            # Core probes the offline model's capabilities on initialization.
            return httpx.Response(400, json={"error": {"message": "offline"}})
        requests.append(request)
        return httpx.Response(200, json={"code": 200, "data": {"webPages": {"value": [
            {"url": "https://example.test/report", "summary": "annual report"},
        ]}}})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    model = Model(
        model_client_config=ModelClientConfig(client_provider="OpenAI", api_key="offline", api_base="http://127.0.0.1:1"),
        model_config=ModelRequestConfig(model_name="offline"),
    )
    monkeypatch.setattr(case_backend, "load_member_optimizer_model", lambda path: model)
    monkeypatch.setattr(case_backend, "_attach_single_harness_trajectory_rail", lambda *args, **kwargs: None)
    package = tmp_path / "plugin"
    package.mkdir()
    manifest = package / "manifest.json"
    manifest.write_text(json.dumps({"id": "report", "package_type": "plugin", "version": "1.0"}))
    original_card = read_spreadsheet.card.model_dump()
    ids = []
    outside = tmp_path / "outside.csv"
    outside.write_text("do not read")

    async def run_case(agent, inputs, session):
        await agent.ensure_initialized()
        names = {schema.name for schema in await agent.ability_manager.list_tool_info()}
        required = {
            "read_pdf", "read_docx", "read_spreadsheet", "read_pptx", "diff_files",
            "inspect_archive", "paid_search", "fetch_webpage",
        }
        assert required <= names
        assert names.isdisjoint({"extract_archive", "free_search", "send_message"})
        tools = {name: Runner.resource_mgr.get_tool(agent.ability_manager.get(name).id) for name in required}
        ids.extend(tool.card.id for tool in tools.values())
        root = Path(agent.deep_config.workspace.root_path)
        (root / "report.csv").write_text("name,value\nincome,456")
        (root / "other.csv").write_text("name,value\nincome,123")
        sheet = tools["read_spreadsheet"]
        assert "456" in str(await sheet.invoke({"file_path": "report.csv"}, session=session))
        assert "[ERROR]" in str(await sheet.invoke({"file_path": str(outside)}))
        diff = tools["diff_files"]
        assert "123" in str(await diff.invoke({"file_a": "report.csv", "file_b": "other.csv"}))
        assert "[ERROR]" in str(await diff.invoke({"file_a": "report.csv", "file_b": str(outside)}))
        paid = tools["paid_search"]
        assert "[ERROR]" in await paid.invoke({"query": "report", "provider": "jina"})
        result = await paid.invoke({"query": "report", "provider": "bocha"})
        assert "annual report" in result
        with monkeypatch.context() as changed:
            changed.delenv("BOCHA_API_KEY")
            changed.setenv("JINA_API_KEY", "other-provider")
            assert "[ERROR]" in await paid.invoke({"query": "report", "provider": "bocha"})
        with monkeypatch.context() as untrusted:
            untrusted.setenv("JIUWENSWARM_UAG_ORIGINS", "https://unrelated.example.test")
            assert "[ERROR]" in await paid.invoke({"query": "report", "provider": "bocha"})
        return {"output": result}

    monkeypatch.setattr(case_backend, "run_agent_with_empty_response_recovery", run_case)
    backend = case_backend.SingleHarnessExecutionBackend(case_backend.EvaluatorConfig())
    try:
        with evaluation_mcps(plugin_mcps(package), host_tools=HostTools.from_runtime()):
            for name in ("baseline", "candidate"):
                result = await backend.execute(
                    case={"case_id": name, "input": "Read report"}, output_dir=str(tmp_path / name),
                    session_id=name, harness_refs={"solver": str(package)},
                )
                assert result.execution_status == "passed", result.error
                assert all(Runner.resource_mgr.get_tool(tool_id) is None for tool_id in ids)
                monkeypatch.setenv("BOCHA_API_KEY", "rotated-key")
    finally:
        await Runner.stop()
    assert len(set(ids)) == 16
    assert read_spreadsheet.card.model_dump() == original_card
    assert len(requests) == 2
    for request, key, identity in zip(requests, ("fixture-key", "rotated-key"), ("user-one", "user-two")):
        assert str(request.url) == "https://gateway.linggan.top/v1/search/bocha"
        assert request.headers["Authorization"] == f"Bearer {key}"
        assert request.headers[uag.IDENTITY_HEADER] == identity
        assert request.headers[uag.TENANT_ID_HEADER] == "linggan"
        assert request.headers[uag.AGENT_ID_HEADER] == "WorkSwarm-Finance"
        assert key not in manifest.read_text()


@pytest.mark.asyncio
async def test_host_switches_collisions_and_container_scope(monkeypatch, offline_search):
    native_load = AsyncMock(return_value="native")
    agent = SimpleNamespace(
        deep_config=SimpleNamespace(language="en", workspace=None), card=SimpleNamespace(id="test"),
        ability_manager=Mock(), load_plugin_ability=AsyncMock(), load_plugin=native_load,
    )
    agent.ability_manager.get.side_effect = lambda name: name if name == "fetch_webpage" else None
    monkeypatch.setattr(case_backend, "create_deep_agent", Mock(return_value=agent))
    assert HostTools.from_runtime() == HostTools(False, ())
    monkeypatch.setenv("FREE_SEARCH_BING_ENABLED", "true")
    with evaluation_mcps(None, host_tools=HostTools.from_runtime()):
        assert case_backend.create_deep_agent(sys_operation=object()).load_plugin is native_load
        with evaluation_mcps(None):
            assert case_backend.create_deep_agent().load_plugin is native_load
        assert await case_backend.create_deep_agent().load_plugin("legacy.yaml") == "native"
    tools = agent.load_plugin_ability.await_args.kwargs["tools"]
    assert [tool.card.name for tool in tools] == ["free_search"]
    agent.load_plugin_ability.side_effect = ValueError("private details")
    with pytest.raises(EvaluationInfrastructureError, match="宿主工具加载失败"):
        await bind_host_tools(agent, HostTools.from_runtime())
