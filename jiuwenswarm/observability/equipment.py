# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Host lifecycle facade for the bundled equipment observer.

Call these entrances in the process that owns the agent or connection. The
Gateway application's UI lifecycle does not initialize execution observers.
Legacy exports remain available; wire schemas and enablement are unchanged.
"""

from typing import Any

from jiuwenswarm.extensions.linggan.equipment import (
    Component,
    EquipmentSnapshot,
    EquipmentTraceRail,
    collect_equipment,
    load_traced_plugin as load_plugin,
    package_component,
    remember_connector as bind_connector,
    remember_skill_connectors as bind_skill_connectors,
)


def create_rails() -> list[Any]:
    """Create fresh execution observers for one Agent or team member."""
    return [EquipmentTraceRail()]


def attach(agent: Any) -> None:
    """Attach once to an existing subagent without replacing its other rails."""
    if agent is None or not hasattr(agent, "add_rail"):
        return
    configured = agent.configured_rails() if hasattr(agent, "configured_rails") else []
    if not any(isinstance(rail, EquipmentTraceRail) for rail in configured):
        for rail in create_rails():
            agent.add_rail(rail)


def bind_connectors(configs: list[Any]) -> None:
    """Pin package identities before these concrete transport configs are bound."""
    for config in configs:
        bind_connector(config)


# Existing callers may still import the original API names.
load_traced_plugin = load_plugin
remember_connector = bind_connector
remember_skill_connectors = bind_skill_connectors
