"""Compose the Linggan workbench through the native application extension API."""

from typing import Any

from agent_gateway.extensions.sdk import ApplicationPluginExtension, FrontendContribution
from agent_gateway.extensions.types import ExtensionConfig


class LingganWorkbenchPlugin(ApplicationPluginExtension):
    """Publish bundled host contributions without adding a navigation page."""

    plugin_id = "linggan-workbench"

    async def initialize(self, config: ExtensionConfig) -> None:
        # Initialization intentionally performs no network or runtime imports.
        del config

    async def shutdown(self) -> None:
        pass

    def is_enabled(self) -> bool:
        from jiuwenswarm.common import _build_config
        from jiuwenswarm.common.agentos_runtime import is_agentos_runtime

        return getattr(_build_config, "EDITION", "") == "linggan" and not is_agentos_runtime()

    def frontend_contributions(self) -> tuple[FrontendContribution, ...]:
        return (FrontendContribution(
            id=self.plugin_id,
            nav_key=f"app:{self.plugin_id}",
            title="Linggan Workbench",
            render_mode="none",
        ),)


async def register_extensions(registry: Any) -> list[LingganWorkbenchPlugin]:
    plugin = LingganWorkbenchPlugin()
    registry.register_application_plugin(plugin)
    return [plugin]
