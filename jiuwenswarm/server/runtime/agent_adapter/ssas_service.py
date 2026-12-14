# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Private loopback AgentSSAS service owned by a single platform Worker."""

import asyncio
import json
import os
import socket
import threading

import uvicorn
from agent_ssas.core.framework.access_adapter.http_server import create_app, initialize_app
from agent_ssas.core.framework.config.settings import AgentSSASConfig, AgentSSASMode

from jiuwenswarm.server.runtime.agent_adapter.ssas_moss_patch import apply_ssas_moss_patch


async def serve() -> None:
    """Bind before advertising the port and exit when the parent closes its pipe."""
    with os.fdopen(0, "rb", closefd=False) as control:
        settings = json.loads(control.readline())
        config = AgentSSASConfig(**settings)
        config.mode = AgentSSASMode.INPROCESS
        if not config.http_token or config.decision_policy != "observe_only":
            raise ValueError("Invalid managed observation configuration")
        apply_ssas_moss_patch()
        app = create_app(config)

        @app.post("/drain")
        async def drain() -> dict[str, bool]:
            await app.state.ssas_backend.wait_background_tasks()
            return {"complete": True}

        server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=0, access_log=False, log_level="warning",
        ))

        def watch_parent() -> None:
            try:
                control.read(1)
            finally:
                server.should_exit = True

        threading.Thread(target=watch_parent, daemon=True).start()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            listener.setblocking(False)
            await initialize_app(app, config)
            os.write(1, f"SSAS_READY {listener.getsockname()[1]}\n".encode("ascii"))
            await server.serve(sockets=[listener])


if __name__ == "__main__":
    asyncio.run(serve())
