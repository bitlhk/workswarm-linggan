# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Start the desktop Gateway with Swarm's local configuration defaults."""

import os


def main() -> None:
    # Resolve the instance before either workspace paths or Gateway config are loaded.
    from agent_gateway.dotenv_early import parse_dotenv_early

    parse_dotenv_early()

    from jiuwenswarm.common.utils import prepare_local_gateway_config

    env = os.environ.copy()
    prepare_local_gateway_config(env)
    os.environ.update(env)

    from jiuwenswarm.server.gateway_entry import configure_release_updater, configure_welink_workspace
    from jiuwenswarm.common.linggan_model_vendor import configure_model_vendor

    configure_model_vendor()
    configure_release_updater()

    from jiuwenswarm.channels.desktop.gateway_startup import configure_gateway_startup

    configure_gateway_startup()

    from agent_gateway.app_gateway import main as gateway_main

    configure_welink_workspace()
    gateway_main()


if __name__ == "__main__":
    main()
