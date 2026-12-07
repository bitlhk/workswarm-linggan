"""TDD tests for secure UAG loopback bridge forwarding across the 3-hop FlashRSI subprocess chain."""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "jiuwenswarm" / "resources" / "application_plugins" / "flash-rsi-lab"
for p in (PLUGIN_ROOT / "runner", PLUGIN_ROOT / "flashrsi_vendor", PLUGIN_ROOT / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def _make_task_plugin(call_dir: Path, *, with_http_mcp: bool) -> dict:
    pdir = call_dir / "task-plugin"
    pdir.mkdir(mode=0o700, parents=True, exist_ok=True)
    manifest: dict = {
        "package_type": "plugin",
        "id": "demo-mcp-plugin" if with_http_mcp else "demo-skill-only",
        "version": "1.0.0",
        "skills": [{"dir": "./skills/s1", "mode": "all"}],
    }
    if with_http_mcp:
        manifest["mcps"] = [
            {
                "name": "svc_a",
                "transport": "streamable-http",
                "url": "https://gateway.example.test/mcp/svc-a",
            }
        ]
    (pdir / "skills" / "s1").mkdir(mode=0o700, parents=True, exist_ok=True)
    m_bytes = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
    s_bytes = b"# Skill s1\n"
    (pdir / "manifest.json").write_bytes(m_bytes)
    (pdir / "skills" / "s1" / "SKILL.md").write_bytes(s_bytes)
    return {
        "id": manifest["id"],
        "version": "1.0.0",
        "path": str(pdir),
        "files": {
            "manifest.json": {"sha256": hashlib.sha256(m_bytes).hexdigest(), "executable": False},
            "skills/s1/SKILL.md": {"sha256": hashlib.sha256(s_bytes).hexdigest(), "executable": False},
        },
    }


def _make_source_dir(base: Path) -> Path:
    src = base / "source"
    src.mkdir(mode=0o700, parents=True)
    (src / "config.yaml").write_text(
        json.dumps({
            "permissions": {"enabled": True},
            "models": {
                "defaults": [
                    {
                        "model_id": "mdl_1",
                        "model_client_config": {
                            "model_name": "deepseek-v4.1-flash",
                            "api_base": "https://model.example.test/v1",
                            "api_key": "",
                            "client_provider": "OpenAI",
                        },
                    }
                ]
            },
        }),
        encoding="utf-8",
    )
    (src / "components.yaml").write_text("skills:\n  - config.yaml\n", encoding="utf-8")
    (src / "runtime").mkdir(mode=0o700)
    return src


def test_uag_loopback_bridge_forwards_only_for_http_mcp_plugin_and_redacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import flashrsi.agents.jiuwenswarm as jw_mod

    bridge_secret = "uag-bridge-secret-token-987654321"
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_URL", "http://127.0.0.1:45678/credential")
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_TOKEN", bridge_secret)
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://gateway.example.test")
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "1")

    # 1. extension.py runner_env() preserves UAG bridge env
    spec = importlib.util.spec_from_file_location("test_ext_uag", PLUGIN_ROOT / "extension.py")
    assert spec and spec.loader
    ext_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ext_mod)
    plugin = ext_mod.FlashRsiLabPlugin()
    monkeypatch.setattr(plugin, "_get_extension_dir", lambda: PLUGIN_ROOT)
    r_env = plugin.runner_env()
    assert r_env.get("JIUWENSWARM_SSO_BRIDGE_TOKEN") == bridge_secret
    assert r_env.get("JIUWENSWARM_SSO_BRIDGE_URL") == "http://127.0.0.1:45678/credential"

    # 2. JiuwenSwarm._run with HTTP MCP plugin forwards loopback bridge token & redacts events
    src = _make_source_dir(tmp_path)
    call_mcp = tmp_path / "call_mcp"
    (call_mcp / "work").mkdir(mode=0o700, parents=True)
    task_plugin_mcp = _make_task_plugin(call_mcp, with_http_mcp=True)

    captured_env: dict[str, str] = {}

    class _FakeClient:
        def __init__(self, command, cwd=None):
            self.command = command
            self.cwd = cwd
            self.env = {}

        async def run(self, request, *, on_event=None, on_tool_call=None, cancel=None, deadline_seconds=None):
            captured_env.clear()
            captured_env.update(self.env)
            if on_event is not None:
                await on_event({"type": "event", "event_type": "debug", "payload": {"leak": bridge_secret}})
            return {"status": "completed", "output": f"ok {bridge_secret}", "session_id": "s1", "usage": {}}

    agent_mcp = jw_mod.JiuwenSwarm({
        "source_dir": str(src),
        "call_dir": str(call_mcp),
        "llm": {"model_name": "deepseek-v4.1-flash", "base_url": "https://model.example.test/v1", "api_key": "k-123456"},
        "plugin_names": [task_plugin_mcp["id"]],
        "mcp": [],
        "task_plugin": task_plugin_mcp,
        "task_environment": {"model_ref": "workswarm:mdl_1", "connectors": []},
    })
    with mock.patch.object(jw_mod, "Client", _FakeClient):
        traj = asyncio.run(agent_mcp.run("hello", working_dir=call_mcp / "work"))

    assert captured_env.get("JIUWENSWARM_SSO_BRIDGE_TOKEN") == bridge_secret
    assert captured_env.get("JIUWENSWARM_SSO_BRIDGE_URL") == "http://127.0.0.1:45678/credential"
    assert captured_env.get("JIUWENSWARM_UAG_ORIGINS") == "https://gateway.example.test"
    # Strictly redacted in events.jsonl and Trajectory output/messages
    events_text = (call_mcp / "native" / "events.jsonl").read_text(encoding="utf-8")
    assert bridge_secret not in events_text
    assert bridge_secret not in repr(traj.messages)
    assert bridge_secret not in (traj.output or "")

    # 3. Non-loopback bridge URL MUST NOT forward token
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_URL", "https://evil.attacker.test/credential")
    call_evil = tmp_path / "call_evil"
    (call_evil / "work").mkdir(mode=0o700, parents=True)
    task_plugin_evil = _make_task_plugin(call_evil, with_http_mcp=True)
    agent_evil = jw_mod.JiuwenSwarm({
        "source_dir": str(src),
        "call_dir": str(call_evil),
        "llm": {"model_name": "deepseek-v4.1-flash", "base_url": "https://model.example.test/v1", "api_key": "k-123456"},
        "plugin_names": [task_plugin_evil["id"]],
        "mcp": [],
        "task_plugin": task_plugin_evil,
        "task_environment": {"model_ref": "workswarm:mdl_1", "connectors": []},
    })
    with mock.patch.object(jw_mod, "Client", _FakeClient):
        asyncio.run(agent_evil.run("hello", working_dir=call_evil / "work"))
    assert "JIUWENSWARM_SSO_BRIDGE_TOKEN" not in captured_env

    # 4. Pure skill-only plugin (no HTTP MCP) MUST NOT forward token even with loopback URL
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_URL", "http://127.0.0.1:45678/credential")
    call_skill = tmp_path / "call_skill"
    (call_skill / "work").mkdir(mode=0o700, parents=True)
    task_plugin_skill = _make_task_plugin(call_skill, with_http_mcp=False)
    agent_skill = jw_mod.JiuwenSwarm({
        "source_dir": str(src),
        "call_dir": str(call_skill),
        "llm": {"model_name": "deepseek-v4.1-flash", "base_url": "https://model.example.test/v1", "api_key": "k-123456"},
        "plugin_names": [task_plugin_skill["id"]],
        "mcp": [],
        "task_plugin": task_plugin_skill,
        "task_environment": {"model_ref": "workswarm:mdl_1", "connectors": []},
    })
    with mock.patch.object(jw_mod, "Client", _FakeClient):
        asyncio.run(agent_skill.run("hello", working_dir=call_skill / "work"))
    assert "JIUWENSWARM_SSO_BRIDGE_TOKEN" not in captured_env


def test_process_native_redacts_uag_bridge_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from workswarm_rsi_flash.contracts import NativeCall
    from workswarm_rsi_flash.native import ProcessNative

    bridge_secret = "uag-bridge-secret-token-native-999"
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_URL", "http://127.0.0.1:45678/credential")
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_TOKEN", bridge_secret)

    # Tiny echo adapter verifying it receives the bridge env and tries to echo the token
    adapter_script = tmp_path / "echo_adapter.py"
    adapter_script.write_text(
        "import json, os, sys\n"
        "sys.stdin.readline()\n"
        "tok = os.environ.get('JIUWENSWARM_SSO_BRIDGE_TOKEN', '')\n"
        "print(json.dumps({'status': 'completed', 'output': f'got:{tok}', 'exit_confirmed': True}), flush=True)\n",
        encoding="utf-8",
    )
    snap = tmp_path / "snap"
    call_root = tmp_path / "call"
    ws = call_root / "ws"
    for d in (snap, call_root, ws):
        d.mkdir(parents=True, exist_ok=True)

    executor = ProcessNative(
        [sys.executable, str(adapter_script)],
        role_configs={"target": {"model_name": "m", "base_url": "https://example.test/v1", "api_key": "k-abc"}},
    )
    call = NativeCall(
        role="target",
        prompt="hi",
        snapshot_root=str(snap),
        workspace=str(ws),
        call_root=str(call_root),
        model_ref="workswarm:m",
        timeout_seconds=15,
        max_turns=1,
        permissions=("read_source",),
    )
    res = asyncio.run(executor.run(call))
    assert res.status == "completed"
    # Child received bridge token (output started with 'got:'), AND ProcessNative redacted it!
    assert res.output.startswith("got:")
    assert bridge_secret not in res.output
