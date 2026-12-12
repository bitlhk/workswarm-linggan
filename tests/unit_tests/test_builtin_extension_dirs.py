"""Local Gateway launchers prepare the effective extension search path."""

from __future__ import annotations

import os
from pathlib import Path
import sys
from types import ModuleType

import pytest

from jiuwenswarm.common import utils


@pytest.mark.parametrize("extension_dirs", ["", "D:/custom/ext;D:/other/ext"])
def test_gateway_uses_local_instance_config_and_extension_dirs(tmp_path: Path, monkeypatch, extension_dirs):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    dotenv = config_dir / ".env"
    dotenv.write_text(f'EXTENSION_DIRS="{extension_dirs}"\nUNRELATED_SETTING=yes\n', encoding="utf-8")
    monkeypatch.setattr(utils, "get_config_dir", lambda: config_dir)
    monkeypatch.setattr(utils, "get_user_workspace_dir", lambda: tmp_path)
    monkeypatch.setattr(utils, "is_agentos_runtime", lambda: False)

    env: dict[str, str] = {}
    utils.prepare_local_gateway_config(env)
    assert env == {
        "JIUWENSWARM_DATA_DIR": str(tmp_path),
        "JIUWENSWARM_GATEWAY_CONFIG_DIR": str(config_dir),
        "EXTENSION_DIRS": extension_dirs,
    }


@pytest.mark.parametrize("gateway_config", ["explicit", "infra", "agentos"])
def test_gateway_preserves_deployment_config(tmp_path: Path, monkeypatch, gateway_config):
    config = tmp_path / "infra" / "config" / "config.yaml"
    monkeypatch.setattr(utils, "get_user_workspace_dir", lambda: tmp_path)
    monkeypatch.setattr(utils, "is_agentos_runtime", lambda: gateway_config == "agentos")
    env: dict[str, str] = {"EXTENSION_DIRS": "D:/custom/ext"}
    extension_dirs = "D:/custom/ext" if gateway_config == "infra" else "${EXTENSION_DIRS:-agent_gateway/extensions}"
    config.parent.mkdir(parents=True)
    original_config = f'extensions:\n  extension_dirs: "{extension_dirs}"\n'
    config.write_text(original_config, encoding="utf-8")
    if gateway_config == "explicit":
        env["JIUWENSWARM_GATEWAY_CONFIG_DIR"] = str(tmp_path / "gateway")

    original = env.copy()
    if gateway_config != "agentos":
        original["JIUWENSWARM_DATA_DIR"] = str(tmp_path)
    if gateway_config == "infra":
        original["JIUWENSWARM_GATEWAY_CONFIG_DIR"] = str(config.parent)
    utils.prepare_local_gateway_config(env)
    assert env == original
    assert config.read_text(encoding="utf-8") == original_config


@pytest.mark.parametrize(
    ("legacy_dirs", "expected_dirs"),
    [
        (
            "${EXTENSION_DIRS:-agent_gateway/extensions}",
            "${EXTENSION_DIRS:-agent_gateway/extensions};jiuwenswarm/extensions",
        ),
        ("${EXTENSION_DIRS:-}", "${EXTENSION_DIRS:-};jiuwenswarm/extensions"),
        (
            "${EXTENSION_DIRS:-jiuwenswarm/extensions}",
            "${EXTENSION_DIRS:-};jiuwenswarm/extensions",
        ),
    ],
)
def test_gateway_migrates_stock_infra_config(tmp_path: Path, monkeypatch, legacy_dirs, expected_dirs):
    config = tmp_path / "infra" / "config" / "config.yaml"
    config.parent.mkdir(parents=True)
    original = f'extensions:\n  extension_dirs: "{legacy_dirs}"\n  include_package_extensions: false\n'
    config.write_text(original, encoding="utf-8")
    swarm_config = tmp_path / "config" / "config.yaml"
    swarm_config.parent.mkdir()
    swarm_config.write_text(original, encoding="utf-8")
    monkeypatch.setattr(utils, "get_user_workspace_dir", lambda: tmp_path)
    monkeypatch.setattr(utils, "is_agentos_runtime", lambda: False)

    for _ in range(2):
        env: dict[str, str] = {}
        utils.prepare_local_gateway_config(env)
        assert env == {"JIUWENSWARM_GATEWAY_CONFIG_DIR": str(config.parent), "JIUWENSWARM_DATA_DIR": str(tmp_path)}
        assert config.read_text(encoding="utf-8") == original.replace(legacy_dirs, expected_dirs)
        assert swarm_config.read_text(encoding="utf-8") == original


def test_explicit_stock_gateway_config_is_migrated(tmp_path, monkeypatch):
    config = tmp_path / "infra" / "config" / "config.yaml"
    config.parent.mkdir(parents=True)
    legacy_dirs = "${EXTENSION_DIRS:-agent_gateway/extensions}"
    original = f'extensions:\n  extension_dirs: "{legacy_dirs}"\n'
    config.write_text(original, encoding="utf-8")
    monkeypatch.setattr(utils, "get_user_workspace_dir", lambda: tmp_path)
    monkeypatch.setattr(utils, "is_agentos_runtime", lambda: False)

    env = {"JIUWENSWARM_GATEWAY_CONFIG_DIR": str(config.parent)}
    utils.prepare_local_gateway_config(env)

    assert env == {"JIUWENSWARM_GATEWAY_CONFIG_DIR": str(config.parent), "JIUWENSWARM_DATA_DIR": str(tmp_path)}
    assert config.read_text(encoding="utf-8") == original.replace(
        legacy_dirs, f"{legacy_dirs};jiuwenswarm/extensions",
    )


@pytest.mark.parametrize("configured", [None, "", "explicit"])
def test_spawned_gateway_resolves_the_selected_workspace(tmp_path, monkeypatch, configured):
    import subprocess

    root = tmp_path / ".jiuwenswarm-linggan"
    env = dict(os.environ, JIUWENSWARM_HOME=str(tmp_path), JIUWENSWARM_GATEWAY_CONFIG_DIR=str(root / "config"))
    env.pop("JIUWENSWARM_DATA_DIR", None)
    expected = root
    if configured == "explicit":
        expected = tmp_path / "custom"
        env["JIUWENSWARM_DATA_DIR"] = str(expected)
    elif configured == "":
        env["JIUWENSWARM_DATA_DIR"] = ""
    monkeypatch.setattr(utils, "get_user_workspace_dir", lambda: root)
    monkeypatch.setattr(utils, "is_agentos_runtime", lambda: False)
    utils.prepare_local_gateway_config(env)
    probe = "from agent_gateway.common.paths import get_user_workspace_dir; print(get_user_workspace_dir())"
    reported = subprocess.check_output([sys.executable, "-c", probe], env=env, text=True)
    assert Path(reported.strip()) == expected


@pytest.mark.parametrize("existing_gateway_config", [False, True])
def test_desktop_gateway_prepares_config_before_import(tmp_path, monkeypatch, existing_gateway_config):
    from jiuwenswarm.channels.desktop.gateway_entry import main

    swarm_dir = tmp_path / "config"
    swarm_dir.mkdir()
    gateway_file = tmp_path / "infra" / "config" / "config.yaml"
    gateway_file.parent.mkdir(parents=True)
    legacy_dirs = "${EXTENSION_DIRS:-agent_gateway/extensions}"
    if existing_gateway_config:
        gateway_file.write_text(f'extensions:\n  extension_dirs: "{legacy_dirs}"\n', encoding="utf-8")

    monkeypatch.setattr(sys, "argv", ["gateway_entry"])
    monkeypatch.setenv("JIUWENSWARM_GATEWAY_CONFIG_DIR", "")
    monkeypatch.setattr(utils, "is_agentos_runtime", lambda: False)
    monkeypatch.setattr(utils, "get_config_dir", lambda: swarm_dir)
    monkeypatch.setattr(utils, "get_user_workspace_dir", lambda: tmp_path)
    gateway = ModuleType("agent_gateway.app_gateway")
    launches = []

    def get_gateway_main(name):
        if name != "main":
            raise AttributeError(name)
        if existing_gateway_config:
            assert f"{legacy_dirs};jiuwenswarm/extensions" in gateway_file.read_text(encoding="utf-8")
            assert os.environ["JIUWENSWARM_GATEWAY_CONFIG_DIR"] == str(gateway_file.parent)
        else:
            assert os.environ["JIUWENSWARM_GATEWAY_CONFIG_DIR"] == str(swarm_dir)
        return lambda: launches.append(True)

    gateway.__getattr__ = get_gateway_main
    monkeypatch.setitem(sys.modules, gateway.__name__, gateway)

    main()

    assert launches == [True]


@pytest.mark.parametrize("desktop", [False, True], ids=["source", "desktop"])
@pytest.mark.parametrize("custom_dir", [False, True], ids=["default", "explicit"])
def test_welink_login_uses_the_gateway_workspace(tmp_path, monkeypatch, desktop, custom_dir):
    import asyncio
    from unittest.mock import AsyncMock, Mock

    from agent_gateway.channel_manager.im_platforms.welink import facts, welink_login
    from agent_gateway.channel_manager.web.welink_bindings import register_welink_bindings
    from jiuwenswarm.channels.desktop import gateway_entry as desktop_entry
    from jiuwenswarm.server import gateway_entry
    from jiuwenswarm.server.jiuwenmate.welink_inbound import place_welink_media

    root = tmp_path / ("custom" if custom_dir else ".jiuwenswarm-linggan")
    monkeypatch.setenv("JIUWENSWARM_HOME", str(tmp_path))
    monkeypatch.setenv("JIUWENSWARM_GATEWAY_CONFIG_DIR", str(root / "config"))
    monkeypatch.delenv("JIUWENSWARM_RUNTIME_PROFILE", raising=False)
    if custom_dir:
        monkeypatch.setenv("JIUWENSWARM_DATA_DIR", str(root))
    else:
        monkeypatch.delenv("JIUWENSWARM_DATA_DIR", raising=False)
    monkeypatch.setattr(utils, "get_user_workspace_dir", lambda: root)
    monkeypatch.setattr("agent_gateway.dotenv_early.parse_dotenv_early", lambda: None)
    monkeypatch.setattr(facts, "credential_dir_for", Mock(side_effect=AssertionError("native path used")))

    channel = Mock(send_response=AsyncMock())
    register_welink_bindings(channel, None, None, None, None, None)
    handlers = {call.args[0]: call.args[1] for call in channel.register_method.call_args_list}
    start = Mock()
    monkeypatch.setattr(welink_login.LOGIN_MANAGER, "start", start)

    gateway = ModuleType("agent_gateway.app_gateway")

    def run_login():
        asyncio.run(handlers["channel.welink.login_start"](None, "req", {"config_id": "mate"}, None))

    gateway.main = run_login
    monkeypatch.setitem(sys.modules, gateway.__name__, gateway)
    (desktop_entry if desktop else gateway_entry).main()

    pending = start.call_args.kwargs["credential_dir"]
    assert pending.parent == root / "welink"
    assert pending.name.startswith("pending-")
    reader = facts.credential_dir_for("shared-reader")
    assert reader == root / "welink" / "shared-reader"
    assert facts.credential_dir_for("mate", str(tmp_path / "configured")) == tmp_path / "configured"
    image = reader / "incoming" / "image.jpg"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")
    office = root / "office"
    office.mkdir()
    assert "incoming/m1/image.jpg" in place_welink_media(office, "m1", (str(image),), str(image))
    assert (office / "incoming" / "m1" / "image.jpg").read_bytes() == b"image"
