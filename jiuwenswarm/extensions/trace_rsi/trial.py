# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Run a candidate through Swarm's normal CHAT_SEND path in a private process."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from contextlib import aclosing
from importlib.resources import files
from pathlib import Path
from typing import Any


def configure(data_dir: Path, model: dict[str, Any], max_iterations: int = 10) -> None:
    """Write trial settings with credentials supplied to this process only."""
    import yaml

    data_dir.mkdir()
    config_dir = data_dir / "config"
    config_dir.mkdir()
    os.environ["JIUWENSWARM_DATA_DIR"] = str(data_dir)
    os.environ["JIUWENSWARM_CONFIG_DIR"] = str(config_dir)
    template = files("jiuwenswarm").joinpath("resources", "config.yaml")
    config = yaml.safe_load(template.read_text(encoding="utf-8"))
    client = model["model_client_config"]
    if client.get("api_key"):
        os.environ["TRACE_RSI_MODEL_KEY"] = client["api_key"]
        client["api_key"] = "${TRACE_RSI_MODEL_KEY}"
    for index, (key, value) in enumerate((client.get("custom_headers") or {}).items()):
        if isinstance(value, str) and value:
            env_key = f"TRACE_RSI_MODEL_HEADER_{index}"
            os.environ[env_key] = value
            client["custom_headers"][key] = "${" + env_key + "}"
    model["is_default"] = True
    config["models"] = {"defaults": [model]}
    config["react"]["model_name"] = client["model_name"]
    config["react"]["enable_task_loop"] = False
    config["react"]["max_iterations"] = max_iterations
    config["progressive_tool_enabled"] = False
    config["memory"]["engine"] = "none"
    config["trajectory_ui"]["enabled"] = False
    (config_dir / "config.yaml").write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")


async def run_dialogue(workspace: Path, queries: list[str], packages: list[str],
                       timeout_seconds: int = 150) -> list[dict[str, Any]]:
    """Use the package catalog and shared Swarm dialogue runtime."""
    from jiuwenswarm.common.schema.agent import AgentRequest
    from jiuwenswarm.common.schema.message import ReqMethod
    from jiuwenswarm.runtime import AgentRuntime
    from jiuwenswarm.runtime.events import TERMINAL_ERROR_EVENT_TYPES
    from jiuwenswarm.server.runtime.extension_package_manager import import_plugin_package, install_plugin_package
    from jiuwenswarm.server.runtime.session.session_history import flush_history_writes, load_history_records

    selected = []
    for package in packages:
        installed = import_plugin_package({"path": str(Path(package).resolve())})
        install_plugin_package(installed)
        selected.append(installed["id"])

    async def turn(runtime: AgentRuntime, session_id: str, query: str) -> dict[str, Any]:
        request_id = uuid.uuid4().hex
        errors = []
        final = ""
        request = AgentRequest(
            request_id=request_id,
            channel_id="web",
            session_id=session_id,
            req_method=ReqMethod.CHAT_SEND,
            is_stream=True,
            params={
                "query": query,
                "content": query,
                "mode": "agent.work.normal",
                "work_mode": "work",
                "plugin_names": selected,
                "mcp": [],
                "project_dir": str(workspace),
                "cwd": str(workspace),
                "trusted_dirs": [str(workspace)],
            },
        )
        try:
            async with asyncio.timeout(timeout_seconds), aclosing(runtime.stream(request)) as events:
                async for event in events:
                    if not event.ok or event.event_type in TERMINAL_ERROR_EVENT_TYPES:
                        errors.append(event.event_type or "execution.error")
                    elif event.event_type == "chat.final":
                        final = (event.payload or {}).get("content", "")
                    elif event.event_type == "chat.ask_user_question":
                        errors.append(event.event_type)
                        break
        except TimeoutError:
            errors.append("trial.timeout")
        flush_history_writes()
        return {
            "session_id": session_id,
            "request_id": request_id,
            "package_ids": selected,
            "errors": errors,
            "output": final,
            "history": [row for row in load_history_records(session_id) if row.get("request_id") == request_id],
        }

    runtime = AgentRuntime()
    try:
        await runtime.start()
        session_id = await runtime.create_or_resume_session(channel_id="web", session_id=None)
        return [await turn(runtime, session_id, query) for query in queries]
    finally:
        await runtime.close()


def main() -> None:
    spec = json.load(sys.stdin)
    job = Path(sys.argv[1]).resolve(strict=True)
    run_dir = Path(sys.argv[2]).resolve(strict=True)
    if run_dir.parent != job:
        raise ValueError("The run must be inside the trial directory.")
    data_dir = run_dir / "swarm"
    configure(data_dir, spec["model"], spec.get("max_iterations", 10))
    results = asyncio.run(run_dialogue(
        run_dir / "workspace", [spec["query"]], spec["packages"], spec.get("timeout_seconds", 150),
    ))
    (run_dir / "result.json").write_text(json.dumps(results[0], ensure_ascii=False, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
