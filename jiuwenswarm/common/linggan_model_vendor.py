"""Register the edition's preset in the Gateway catalog at composition time."""

from __future__ import annotations

from jiuwenswarm.common import _build_config


def configure_model_vendor() -> None:
    """Make native vendor listing, lookup and model validation share one preset."""
    if getattr(_build_config, "EDITION", "") != "linggan":
        return
    from agent_gateway.common import model_vendor_registry as registry

    plan = registry.PlanKind.CUSTOM_API
    if registry.get_preset("semantic-gateway", plan) is not None:
        return
    preset = registry.VendorPreset(
        vendor_key="semantic-gateway", display_name="Semantic Gateway", plan=plan,
        client_provider="OpenAI", api_base="https://sr.linggan.top/auto-sr/volcengine/v1",
        default_model="Auto-sr", model_options=("Auto-sr",), icon_key="openai",
    )
    # Gateway 0.1.1 has no public registration API. Keep this version-bound
    # adaptation here; native listing and lookup continue to own the protocol.
    registry._PRESETS.append(preset)
    registry._BY_PLAN[plan].append(preset)
    registry._BY_VENDOR_PLAN[(preset.vendor_key, plan)] = preset
    registry._BY_VENDOR[preset.vendor_key] = preset
