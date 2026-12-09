# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Keep Gateway 0.1.1 desktop startup responsive during Runtime warm-up."""

from functools import wraps
from importlib.metadata import PackageNotFoundError, version
import logging
from typing import Any

logger = logging.getLogger(__name__)
_configured = False
_MESSAGE_CHANNELS = frozenset({
    "feishu", "feishu_enterprise", "xiaoyi", "dingtalk", "welink", "telegram",
    "whatsapp", "discord", "slack", "wecom", "wechat",
})


def _message_channel_disabled(channel_name: str, conf: Any) -> bool:
    """Recognize explicitly disabled or empty message-channel configuration."""
    if not isinstance(conf, dict) or not conf:
        return True
    if isinstance(conf.get("apps"), list):
        return not any(isinstance(app, dict) and app.get("enabled", True) for app in conf["apps"])
    if channel_name == "feishu_enterprise":
        return not any(
            isinstance(bot, dict) and bot and bot.get("enabled", True)
            for bot in conf.values()
        )
    if conf.get("enabled") is False:
        return True
    return False


def configure_gateway_startup() -> None:
    """Avoid loading Runtime for a migration with no legacy model references.

    Gateway 0.1.1 fetches models.list even when its file store has no jobs to
    migrate. Keep this compatibility adapter at the desktop composition root;
    ordinary model queries and migrations that need a catalog remain native.
    Disabled message channels never enter their SDK initialization paths.
    """
    global _configured
    if _configured:
        return
    try:
        gateway_version = version("openjiuwen-agent-gateway")
    except PackageNotFoundError:
        # Some frozen distributions omit metadata; retain native startup there.
        return
    if gateway_version != "0.1.1":
        return

    from agent_gateway import cron
    from agent_gateway.common import remote_model_catalog
    from agent_gateway.runtime.cron.store import FileCronJobStore
    from agent_gateway.application.optional_channels import OptionalChannels

    original_factory = cron.create_gateway_cron_store
    original_fetch = remote_model_catalog.fetch_agent_model_rows
    original_should_restart = OptionalChannels._should_restart_channel
    startup_store = None

    @wraps(original_factory)
    async def create_store(config: dict[str, Any] | None = None):
        nonlocal startup_store
        store = await original_factory(config)
        startup_store = store if isinstance(store, FileCronJobStore) else None
        return store

    @wraps(original_fetch)
    async def fetch_model_rows(
        *,
        agent_client: Any,
        session_id: str | None = None,
        user_id: str | None = None,
        auth_session: str | None = None,
        metadata: dict[str, Any] | None = None,
        channel_id: str = "web",
    ) -> list[dict[str, Any]] | None:
        if channel_id == "gateway-cron-migration" and startup_store is not None:
            try:
                jobs = await startup_store.list_jobs(strict=True)
            except Exception:
                # Preserve native error/migration behavior on unreadable stores.
                logger.warning("[Desktop] Could not inspect legacy cron references", exc_info=True)
            else:
                if not any(job.model_selection is None and job.model_name for job in jobs):
                    logger.info("[Desktop] No legacy cron model references; skipping startup catalog lookup")
                    # This catalog is consumed only by the no-op legacy migration.
                    # Never use it as the public model list or persist it.
                    return []
        return await original_fetch(
            agent_client=agent_client,
            session_id=session_id,
            user_id=user_id,
            auth_session=auth_session,
            metadata=metadata,
            channel_id=channel_id,
        )

    cron.create_gateway_cron_store = create_store
    remote_model_catalog.fetch_agent_model_rows = fetch_model_rows

    @wraps(original_should_restart)
    def should_restart(self, channel_name: str, old_conf: dict, new_conf: dict) -> bool:
        if channel_name in _MESSAGE_CHANNELS:
            old = old_conf.get(channel_name) if isinstance(old_conf, dict) else None
            new = new_conf.get(channel_name) if isinstance(new_conf, dict) else None
            if _message_channel_disabled(channel_name, old) and _message_channel_disabled(channel_name, new):
                # Do not enter SDK-importing lifecycle code for an unused channel.
                # Enabled -> disabled still runs native cleanup below.
                if old is None and new is not None:
                    logger.info("[Desktop] Skipping disabled message-channel SDK: %s", channel_name)
                return False
        return original_should_restart(self, channel_name, old_conf, new_conf)

    OptionalChannels._should_restart_channel = should_restart
    _configured = True
