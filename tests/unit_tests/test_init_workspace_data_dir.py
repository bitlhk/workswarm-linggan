"""jiuwenswarm-init 必须遵循 JIUWENSWARM_DATA_DIR（命名实例）。"""

from pathlib import Path

from jiuwenswarm import init_workspace
from jiuwenswarm.common import utils


def test_run_init_force_with_data_dir_skips_default_instance_check(monkeypatch, tmp_path: Path) -> None:
    target = tmp_path / "instance-workspace"
    monkeypatch.setenv("JIUWENSWARM_DATA_DIR", str(target))
    monkeypatch.setattr(utils, "_workspace_base_dir", None)
    monkeypatch.setattr(utils, "_user_home", tmp_path / "home")
    monkeypatch.setattr(utils, "_initialized", False)

    def fail_default_status():
        raise AssertionError("default instance status must not be checked for DATA_DIR init")

    monkeypatch.setattr(init_workspace, "get_default_instance_status", fail_default_status)
    monkeypatch.setattr(
        init_workspace,
        "init_user_workspace",
        lambda *, overwrite, workspace_dir: str(workspace_dir),
    )

    assert init_workspace.run_init(force=True) == 0


def test_run_init_uses_data_dir_for_default_workspace(monkeypatch, tmp_path: Path) -> None:
    target = tmp_path / "instance-workspace"
    monkeypatch.setenv("JIUWENSWARM_DATA_DIR", str(target))
    monkeypatch.setattr(utils, "_workspace_base_dir", None)
    monkeypatch.setattr(utils, "_user_home", tmp_path / "home")
    monkeypatch.setattr(utils, "_initialized", False)

    captured: dict[str, object] = {}

    def fake_init_user_workspace(*, overwrite: bool, workspace_dir: Path):
        captured["workspace_dir"] = Path(workspace_dir)
        captured["overwrite"] = overwrite
        return str(workspace_dir)

    monkeypatch.setattr(init_workspace, "init_user_workspace", fake_init_user_workspace)

    assert init_workspace.run_init(force=False) == 0
    assert captured["workspace_dir"] == target
    assert captured["overwrite"] is False

def test_first_linggan_start_creates_separate_config_without_importing_community_data(monkeypatch, tmp_path):
    from jiuwenswarm.common.linggan_config import initialize_edition_config
    from ruamel.yaml import YAML

    old = tmp_path / ".jiuwenswarm" / "config" / "config.yaml"
    old.parent.mkdir(parents=True)
    original = b"community_only: true\n"
    old.write_bytes(original)
    monkeypatch.delenv("JIUWENSWARM_DATA_DIR", raising=False)
    monkeypatch.delenv("JIUWENSWARM_RUNTIME_PROFILE", raising=False)
    monkeypatch.setattr(utils, "_user_home", tmp_path)
    monkeypatch.setattr(utils, "_workspace_base_dir", None)
    workspace = utils.get_user_workspace_dir()
    assert workspace == tmp_path / ".jiuwenswarm-linggan"
    destination = workspace / "config" / "config.yaml"
    destination.parent.mkdir(parents=True)
    initialize_edition_config(utils._find_config_template_path(), destination)
    loaded = YAML().load(destination)
    assert "community_only" not in loaded
    assert loaded["observability"]["endpoint"] == "https://trace.linggan.top:443"
    assert old.read_bytes() == original
