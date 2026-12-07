"""TDD tests for generalized multi-plugin target narrowing in fresh_pair preparation."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "jiuwenswarm" / "resources" / "application_plugins" / "flash-rsi-lab"
TOOLS_DIR = PLUGIN_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import flash_lab_equipment as equipment  # noqa: E402
import flash_lab_fresh_pair as fresh_pair  # noqa: E402
import flash_lab_preparation as preparation  # noqa: E402
from flash_lab_models import LabError  # noqa: E402


def _make_plugin_dir(root: Path, plugin_id: str, skills: list[str], *, version: str = "1.0.0") -> Path:
    plugin_dir = root / plugin_id
    plugin_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "id": plugin_id,
        "name": plugin_id,
        "version": version,
        "package_type": "plugin",
        "skills": [{"dir": f"skills/{name}"} for name in skills],
    }
    (plugin_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    for name in skills:
        skill_dir = plugin_dir / "skills" / name
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(f"# {name}\nUse this skill.\n", encoding="utf-8")
    return plugin_dir


def _patch_host_plugin_env(
    monkeypatch: pytest.MonkeyPatch,
    *,
    plugins_root: Path,
    equipped_names: list[str],
    records: list[dict[str, Any]] | None = None,
) -> None:
    monkeypatch.setattr(
        equipment,
        "_session_equipment",
        lambda session_id: {"plugin_names": list(equipped_names), "mcp": []},
    )
    monkeypatch.setattr(
        equipment,
        "_plugin_dir",
        lambda name: plugins_root / name,
    )

    class _Policy:
        @staticmethod
        def read_host_sensitive_values() -> list[str]:
            return []

    monkeypatch.setattr(fresh_pair, "load_capture_export_policy", lambda: _Policy())
    if records is not None:
        import flash_lab_tasks

        monkeypatch.setattr(flash_lab_tasks, "session_records", lambda session_id: list(records))


def _write_frozen_material(
    data_root: Path,
    *,
    submission_id: str,
    session_id: str,
    turns: list[tuple[str, str]],
    equipment_payload: dict[str, Any],
    model_name: str = "test-model",
) -> Path:
    root = data_root / "material-submissions" / submission_id
    root.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    request_ids: list[str] = []
    execution_models: list[dict[str, Any]] = []
    for rid, prompt in turns:
        request_ids.append(rid)
        records.append({"request_id": rid, "role": "user", "content": prompt})
        records.append({"request_id": rid, "event_type": "chat.final", "content": f"reply:{rid}"})
        execution_models.append({"request_id": rid, "name": model_name})
    records_bytes = (json.dumps(records, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    records_sha = hashlib.sha256(records_bytes).hexdigest()
    (root / "records.json").write_bytes(records_bytes)

    rubric_text = (
        "# 评价标准\n\n"
        "| 维度 | 分值 | 说明 |\n"
        "| --- | --- | --- |\n"
        "| 准确性 / 50 | 50 | 回答准确 |\n"
        "| 完整性 / 50 | 50 | 回答完整 |\n"
    )
    from flash_lab_rubric_parse import parse_rubric_deterministic

    parsed = parse_rubric_deterministic(rubric_text, format="auto")
    assert parsed is not None
    rubric_ir, rubric_sha = parsed
    supp_bytes = rubric_text.encode("utf-8")
    (root / "supplements").mkdir(exist_ok=True)
    (root / "supplements" / "000").write_bytes(supp_bytes)
    supplements = [
        {
            "name": "rubric.md",
            "size": len(supp_bytes),
            "sha256": hashlib.sha256(supp_bytes).hexdigest(),
            "snapshot_path": "supplements/000",
        }
    ]
    rubric = {
        "status": "found",
        "format": "json",
        "sha256": rubric_sha,
        "value": rubric_ir,
        "source": {"request_id": "rubric.md", "role": "user", "event_type": None, "kind": "supplement"},
    }
    binding = {
        "session_id": session_id,
        "request_ids": request_ids,
        "records_sha256": records_sha,
        "equipment": equipment_payload,
        "rubric": rubric,
        "supplements": supplements,
        "execution_models": execution_models,
        "reports": [],
    }
    digest = hashlib.sha256(
        json.dumps(binding, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    manifest = {
        "schema_version": 1,
        "submission_id": submission_id,
        "records_file": "records.json",
        "digest": digest,
        **binding,
    }
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return root


def test_stage_current_plugin_auto_narrows_when_only_one_equipped_plugin_is_active(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugins_root = tmp_path / "plugins"
    _make_plugin_dir(plugins_root, "plugin-alpha", ["skill-a1", "skill-a2"], version="0.1.2")
    _make_plugin_dir(plugins_root, "plugin-beta", ["skill-b1"], version="2.0.0")
    _patch_host_plugin_env(
        monkeypatch,
        plugins_root=plugins_root,
        equipped_names=["plugin-alpha", "plugin-beta"],
    )

    ref_equipment = {
        "plugins": [
            {"name": "plugin-alpha", "skills": ["skill-a1", "skill-a2"], "observed_skills": ["skill-a1"]},
            {"name": "plugin-beta", "skills": ["skill-b1"], "observed_skills": []},
        ]
    }
    staged = fresh_pair.stage_current_plugin(
        tmp_path / "lab",
        "sess_multi_1",
        reference_equipment=ref_equipment,
    )
    try:
        assert staged["plugin_id"] == "plugin-alpha"
        assert staged["version"] == "0.1.2"
        assert staged["skills"] == ["skill-a1", "skill-a2"]
        sel = staged["plugin_selection"]
        assert sel["mode"] == "auto_narrowed_from_trace"
        assert sel["equipped_plugins"] == ["plugin-alpha", "plugin-beta"]
        assert sel["active_plugins"] == ["plugin-alpha"]
        assert sel["observed_skills"] == ["skill-a1"]
    finally:
        if staged.get("snapshot_root") and Path(staged["snapshot_root"]).exists():
            import shutil

            shutil.rmtree(staged["snapshot_root"], ignore_errors=True)


def test_stage_current_plugin_rejects_ambiguous_multi_plugin_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugins_root = tmp_path / "plugins"
    _make_plugin_dir(plugins_root, "plugin-alpha", ["skill-a1"])
    _make_plugin_dir(plugins_root, "plugin-beta", ["skill-b1"])
    _patch_host_plugin_env(
        monkeypatch,
        plugins_root=plugins_root,
        equipped_names=["plugin-alpha", "plugin-beta"],
    )

    # Case 1: 0 active plugins observed
    with pytest.raises(LabError) as exc_zero:
        fresh_pair.stage_current_plugin(
            tmp_path / "lab",
            "sess_multi_zero",
            reference_equipment={
                "plugins": [
                    {"name": "plugin-alpha", "skills": ["skill-a1"], "observed_skills": []},
                    {"name": "plugin-beta", "skills": ["skill-b1"], "observed_skills": []},
                ]
            },
        )
    assert exc_zero.value.code == "PLUGIN_SELECTION_REQUIRED"

    # Case 2: 2 active plugins observed simultaneously
    with pytest.raises(LabError) as exc_both:
        fresh_pair.stage_current_plugin(
            tmp_path / "lab",
            "sess_multi_both",
            reference_equipment={
                "plugins": [
                    {"name": "plugin-alpha", "skills": ["skill-a1"], "observed_skills": ["skill-a1"]},
                    {"name": "plugin-beta", "skills": ["skill-b1"], "observed_skills": ["skill-b1"]},
                ]
            },
        )
    assert exc_both.value.code == "PLUGIN_SELECTION_REQUIRED"


def test_stage_current_plugin_honors_explicit_target_plugin_id_and_rejects_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugins_root = tmp_path / "plugins"
    _make_plugin_dir(plugins_root, "plugin-alpha", ["skill-a1"])
    _make_plugin_dir(plugins_root, "plugin-beta", ["skill-b1"])
    _patch_host_plugin_env(
        monkeypatch,
        plugins_root=plugins_root,
        equipped_names=["plugin-alpha", "plugin-beta"],
    )

    staged = fresh_pair.stage_current_plugin(
        tmp_path / "lab",
        "sess_explicit",
        reference_equipment={
            "plugins": [
                {"name": "plugin-alpha", "skills": ["skill-a1"], "observed_skills": ["skill-a1"]},
                {"name": "plugin-beta", "skills": ["skill-b1"], "observed_skills": ["skill-b1"]},
            ]
        },
        target_plugin_id="plugin-beta",
    )
    try:
        assert staged["plugin_id"] == "plugin-beta"
        assert staged["plugin_selection"]["mode"] == "explicit_target"
    finally:
        if staged.get("snapshot_root") and Path(staged["snapshot_root"]).exists():
            import shutil

            shutil.rmtree(staged["snapshot_root"], ignore_errors=True)

    with pytest.raises(LabError) as exc_unknown:
        fresh_pair.stage_current_plugin(
            tmp_path / "lab",
            "sess_explicit",
            target_plugin_id="plugin-nonexistent",
        )
    assert exc_unknown.value.code == "EQUIPMENT_UNSUPPORTED"


def test_fresh_pair_preview_multi_turn_and_multi_plugin_narrowing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_root = tmp_path / "lab"
    plugins_root = tmp_path / "plugins"
    _make_plugin_dir(plugins_root, "plugin-alpha", ["skill-a1", "skill-a2"], version="0.1.2")
    _make_plugin_dir(plugins_root, "plugin-beta", ["skill-b1"], version="2.0.0")
    _patch_host_plugin_env(
        monkeypatch,
        plugins_root=plugins_root,
        equipped_names=["plugin-alpha", "plugin-beta"],
    )

    turns = [(f"req_{i}", f"第{i}轮用户输入") for i in range(1, 6)]
    equipment_payload = {
        "plugins": [
            {"name": "plugin-alpha", "skills": ["skill-a1", "skill-a2"], "observed_skills": ["skill-a1", "skill-a2"]},
            {"name": "plugin-beta", "skills": ["skill-b1"], "observed_skills": []},
        ],
        "connectors": [],
    }
    _write_frozen_material(
        data_root,
        submission_id="material_multiturn_01",
        session_id="sess_multiturn_01",
        turns=turns,
        equipment_payload=equipment_payload,
        model_name="deepseek-v4.1-flash",
    )

    # Confirm 5-turn preservation in load_fresh_reference
    ref = fresh_pair.load_fresh_reference(data_root, "material_multiturn_01")
    assert ref["task_input"]["turns"] == [f"第{i}轮用户输入" for i in range(1, 6)]
    assert ref["task_input"]["output"] == {"mode": "chat_response", "kind": "multi_turn"}

    # Confirm preview() wires reference_equipment -> stage_current_plugin and reports narrowing transparently
    class _StubServices:
        def __init__(self, root: Path) -> None:
            self.data_root = root
            self.runner_python = Path(sys.executable)

        def catalog(self) -> dict[str, Any]:
            return {
                "models": {
                    "workswarm:mdl_1": {
                        "configured": True,
                        "model_name": "deepseek-v4.1-flash",
                    }
                }
            }

        def _host_model_entries(self) -> list[dict[str, Any]]:
            return [{"model_id": "mdl_1", "model_name": "deepseek-v4.1-flash"}]

        def runtime_configuration(self) -> dict[str, Any]:
            return {}

    result = preparation.preview(
        {
            "action": "preview",
            "baseline_strategy": "fresh_pair",
            "material_submission_id": "material_multiturn_01",
            "model_refs": {
                "target": "workswarm:mdl_1",
                "optimizer": "workswarm:mdl_1",
                "judge": "workswarm:mdl_1",
            },
        },
        services=_StubServices(data_root),
    )
    # Runtime template is intentionally omitted in this unit test, so preview stops at
    # FRESH_ENVIRONMENT_NOT_READY *after* successfully staging the narrowed plugin.
    assert result["code"] == "FRESH_ENVIRONMENT_NOT_READY"
    assert result["current_plugin"]["id"] == "plugin-alpha"
    assert result["current_plugin"]["skills"] == ["skill-a1", "skill-a2"]
    assert result["plugin_selection"]["mode"] == "auto_narrowed_from_trace"


def test_stage_current_plugin_infers_from_unmatched_observed_skills_when_session_switched_plugins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugins_root = tmp_path / "plugins"
    alpha_dir = _make_plugin_dir(plugins_root, "plugin-alpha", ["skill-a1", "skill-a2"], version="0.1.2")
    beta_dir = _make_plugin_dir(plugins_root, "plugin-beta", ["skill-b1"], version="2.0.0")
    _patch_host_plugin_env(
        monkeypatch,
        plugins_root=plugins_root,
        equipped_names=["plugin-beta"],
    )
    monkeypatch.setattr(
        equipment,
        "_list_installed_plugin_dirs",
        lambda: [("plugin-alpha", alpha_dir), ("plugin-beta", beta_dir)],
        raising=False,
    )

    ref_equipment = {
        "plugins": [
            {"name": "plugin-beta", "skills": ["skill-b1"], "observed_skills": []},
        ],
        "unmatched_observed_skills": ["skill-a1", "skill-a2"],
    }
    staged = fresh_pair.stage_current_plugin(
        tmp_path / "lab",
        "sess_switched_1",
        reference_equipment=ref_equipment,
    )
    try:
        assert staged["plugin_id"] == "plugin-alpha"
        assert staged["version"] == "0.1.2"
        sel = staged["plugin_selection"]
        assert sel["mode"] == "inferred_from_observed_skills"
        assert sel["equipped_plugins"] == ["plugin-beta"]
        assert sel["active_plugins"] == ["plugin-alpha"]
        assert sel["observed_skills"] == ["skill-a1", "skill-a2"]
    finally:
        if staged.get("snapshot_root") and Path(staged["snapshot_root"]).exists():
            import shutil

            shutil.rmtree(staged["snapshot_root"], ignore_errors=True)


def test_stage_current_plugin_rejects_ambiguous_or_missing_unmatched_observed_skills(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugins_root = tmp_path / "plugins"
    alpha_dir = _make_plugin_dir(plugins_root, "plugin-alpha", ["shared-skill"])
    gamma_dir = _make_plugin_dir(plugins_root, "plugin-gamma", ["shared-skill"])
    beta_dir = _make_plugin_dir(plugins_root, "plugin-beta", ["skill-b1"])
    _patch_host_plugin_env(
        monkeypatch,
        plugins_root=plugins_root,
        equipped_names=["plugin-beta"],
    )
    monkeypatch.setattr(
        equipment,
        "_list_installed_plugin_dirs",
        lambda: [("plugin-alpha", alpha_dir), ("plugin-gamma", gamma_dir), ("plugin-beta", beta_dir)],
        raising=False,
    )

    # Ambiguous: 2 installed plugins declare "shared-skill"
    with pytest.raises(LabError) as exc_amb:
        fresh_pair.stage_current_plugin(
            tmp_path / "lab",
            "sess_switched_amb",
            reference_equipment={
                "plugins": [{"name": "plugin-beta", "skills": ["skill-b1"], "observed_skills": []}],
                "unmatched_observed_skills": ["shared-skill"],
            },
        )
    assert exc_amb.value.code == "PLUGIN_SELECTION_REQUIRED"

    # Uninstalled: 0 installed plugins declare "ghost-skill"
    with pytest.raises(LabError) as exc_none:
        fresh_pair.stage_current_plugin(
            tmp_path / "lab",
            "sess_switched_none",
            reference_equipment={
                "plugins": [{"name": "plugin-beta", "skills": ["skill-b1"], "observed_skills": []}],
                "unmatched_observed_skills": ["ghost-skill"],
            },
        )
    assert exc_none.value.code == "PLUGIN_SELECTION_REQUIRED"


def test_stage_current_plugin_fails_closed_when_both_equipped_and_unmatched_skills_observed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugins_root = tmp_path / "plugins"
    alpha_dir = _make_plugin_dir(plugins_root, "plugin-alpha", ["skill-a1"])
    beta_dir = _make_plugin_dir(plugins_root, "plugin-beta", ["skill-b1"])
    _patch_host_plugin_env(
        monkeypatch,
        plugins_root=plugins_root,
        equipped_names=["plugin-alpha"],
    )
    monkeypatch.setattr(
        equipment,
        "_list_installed_plugin_dirs",
        lambda: [("plugin-alpha", alpha_dir), ("plugin-beta", beta_dir)],
        raising=False,
    )

    with pytest.raises(LabError) as exc_mixed:
        fresh_pair.stage_current_plugin(
            tmp_path / "lab",
            "sess_mixed_active_unmatched",
            reference_equipment={
                "plugins": [{"name": "plugin-alpha", "skills": ["skill-a1"], "observed_skills": ["skill-a1"]}],
                "unmatched_observed_skills": ["skill-b1"],
            },
        )
    assert exc_mixed.value.code == "PLUGIN_SELECTION_REQUIRED"
