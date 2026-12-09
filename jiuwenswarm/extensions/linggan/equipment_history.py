# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Persist equipment facts through host session storage without owning its lifecycle."""

import logging
import time
from typing import Any
import uuid

logger = logging.getLogger(__name__)


class EquipmentHistoryRecorder:
    """One recorder per agent rail; members never replace parent selections."""

    def record(self, ctx: Any, agent: Any, snapshot: Any) -> None:
        """Persist effective equipment even when OTLP tracing is disabled."""
        try:
            from agent_gateway.common.mode_matrix import is_team_mode
            from jiuwenswarm.agents.harness.agent_observability import get_parent_request_context
            from jiuwenswarm.server.runtime.session.session_history import append_history_record
            from jiuwenswarm.server.runtime.session.session_metadata import get_session_equipment, save_session_equipment

            session = getattr(ctx, "session", None)
            run_session_id = session.get_session_id() if session is not None else ""
            binding = get_parent_request_context(run_session_id)
            if binding is None:
                from openjiuwen.agent_teams.context import get_session_id

                binding = get_parent_request_context(get_session_id())
            if binding is None:
                return
            sid, rid, cid, mode = binding
            agent_id = str(agent.card.id)
            key = (sid, rid, run_session_id, agent_id, snapshot.snapshot_id)
            if getattr(self, "_last_local_snapshot", None) == key:
                return
            append_history_record(
                session_id=sid, request_id=rid, channel_id=cid, role="assistant",
                content="", timestamp=time.time(), event_type="runtime.equipment", mode=mode,
                extra={"id": f"{rid}:equipment:{uuid.uuid4().hex}",
                       "agent_id": agent_id, "run_session_id": run_session_id,
                       **snapshot.as_dict()},
            )
            # Member/sub-agent inventories belong to their own audit records;
            # a member must never replace the product Session's current setup.
            if run_session_id == sid and not is_team_mode(mode):
                current = get_session_equipment(sid, cache_bust=True)
                if current and current.get("equipment_snapshot_id") != snapshot.snapshot_id:
                    save_session_equipment(
                        sid, agent_template_name=current.get("agent_template_name"),
                        plugin_names=current.get("plugin_names"), mcp=current.get("mcp"),
                        components=snapshot.as_dict()["components"],
                    )
            self._last_local_snapshot = key
        except Exception:
            logger.warning("Unable to persist local equipment snapshot", exc_info=True)
