"""Compose application-specific services before starting the shared gateway."""

from __future__ import annotations


def configure_release_updater() -> None:
    """Use the application release channel for Linggan gateway requests."""
    from jiuwenswarm.common.linggan_release import release_identity

    if not release_identity():
        return

    import agent_gateway.common.updater as gateway_updater
    from jiuwenswarm.common.linggan_updater import UpdaterService

    # Gateway constructs this class inside its main coroutine. Keep the
    # adaptation at the composition boundary instead of editing the dependency.
    gateway_updater.UpdaterService = UpdaterService


def configure_welink_workspace() -> None:
    """Align local Gateway 0.1.1 WeLink paths and inbound payloads with Swarm."""
    from importlib.metadata import PackageNotFoundError, version

    from jiuwenswarm.common.agentos_runtime import is_agentos_runtime
    from jiuwenswarm.common.linggan_release import release_identity

    if is_agentos_runtime() or not release_identity():
        return
    try:
        gateway_version = version("openjiuwen-agent-gateway")
    except PackageNotFoundError:
        return
    if gateway_version != "0.1.1":
        return

    from agent_gateway.channel_manager.im_platforms.welink import facts
    from jiuwenswarm.server.jiuwenmate.welink_inbound import WelinkInboundEvent, credential_dir_for

    # The login handlers look this up when staging and saving QR credentials.
    facts.credential_dir_for = credential_dir_for
    # Both event models have the same fields on this pin. Share the wire format
    # so the native message handler forwards the paths downloaded by WeLink.
    facts.WelinkInboundEvent.to_payload = WelinkInboundEvent.to_payload


def main() -> None:
    """Preserve gateway dotenv/bootstrap ordering before binding the updater."""
    from agent_gateway.app_gateway import main as gateway_main
    from jiuwenswarm.common.linggan_model_vendor import configure_model_vendor

    configure_model_vendor()
    configure_release_updater()
    configure_welink_workspace()
    gateway_main()


if __name__ == "__main__":
    main()
