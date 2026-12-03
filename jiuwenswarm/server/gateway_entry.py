"""Compose application-specific services before starting the shared gateway."""

from __future__ import annotations


def configure_release_updater() -> None:
    """Use the application release channel for Linggan gateway requests."""
    from jiuwenswarm.common.linggan_release import release_identity

    if not release_identity():
        return

    import agent_gateway.common.updater as gateway_updater
    from jiuwenswarm.common.updater import UpdaterService

    # Gateway 0.1.0 constructs this class inside its main coroutine. Keep the
    # adaptation at the composition boundary instead of editing the dependency.
    gateway_updater.UpdaterService = UpdaterService


def main() -> None:
    """Preserve gateway dotenv/bootstrap ordering before binding the updater."""
    from agent_gateway.app_gateway import main as gateway_main

    configure_release_updater()
    gateway_main()


if __name__ == "__main__":
    main()
