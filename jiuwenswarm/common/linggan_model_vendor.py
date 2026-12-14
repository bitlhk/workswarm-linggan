"""Register the edition's preset in the Gateway catalog at composition time."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from jiuwenswarm.common import _build_config


SEMANTIC_GATEWAY_API_BASE = "https://sr.linggan.top/auto-sr/volcengine/v1"


def apply_semantic_gateway_defaults(client_config: dict[str, Any]) -> None:
    """Apply the temporary TLS default only to the preset's exact endpoint."""
    if "verify_ssl" in client_config or client_config.get("client_provider", "OpenAI") != "OpenAI":
        return
    api_base = client_config.get("api_base")
    if not isinstance(api_base, str):
        return
    try:
        url = urlsplit(api_base)
        matches = (
            url.scheme == "https"
            and url.hostname == "sr.linggan.top"
            and url.port in (None, 443)
            and url.path.rstrip("/") == "/auto-sr/volcengine/v1"
            and url.username is None
            and url.password is None
            and not url.query
            and not url.fragment
        )
    except ValueError:
        return
    if matches:
        client_config["verify_ssl"] = False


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
        client_provider="OpenAI", api_base=SEMANTIC_GATEWAY_API_BASE,
        default_model="Auto-sr", model_options=("Auto-sr",), icon_key="openai",
    )
    # Gateway 0.1.1 has no public registration API. Keep this version-bound
    # adaptation here; native listing and lookup continue to own the protocol.
    registry._PRESETS.append(preset)
    registry._BY_PLAN[plan].append(preset)
    registry._BY_VENDOR_PLAN[(preset.vendor_key, plan)] = preset
    registry._BY_VENDOR[preset.vendor_key] = preset
