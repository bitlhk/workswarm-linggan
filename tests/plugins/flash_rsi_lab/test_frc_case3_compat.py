"""TDD tests for generalized multi-column table rubrics, tool-bearing plugins, and Markdown report capture."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "jiuwenswarm" / "resources" / "application_plugins" / "flash-rsi-lab"
for extra in (
    PLUGIN_ROOT / "tools",
    PLUGIN_ROOT / "runner",
    PLUGIN_ROOT,
):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import flash_lab_materials as materials  # noqa: E402
from flash_lab_rubric_parse import parse_rubric_deterministic  # noqa: E402
from vendor_host_helpers.rsi_capture_export_policy import classify_export  # noqa: E402
from vendor_host_helpers.skill_snapshot_poc import snapshot_skill_only  # noqa: E402
from workswarm_rsi_flash.rubric import load_rubric  # noqa: E402
from workswarm_rsi_flash.snapshots import _manifest  # noqa: E402
from workswarm_rsi_flash.task_environment import verify_environment  # noqa: E402


def test_generic_multicolumn_score_table_rubric_l1_and_runner() -> None:
    md = (
        "# 行业研究报告快评标准\n\n"
        "## 一 评价四项业务价值\n\n"
        "| 评价项 | 满分 | 满分标准 |\n"
        "|---|---:|---|\n"
        "| 事实可信 | 25 | 关键数字正确、可复算，来源清楚。 |\n"
        "| 信用逻辑成立 | 25 | 行业变化与现金流及还款形成清楚传导。 |\n"
        "| 建议可以执行 | 25 | 明确优先审慎对象、融资条件与下一步动作。 |\n"
        "| 风险与边界清楚 | 25 | 讲清反证、观察信号与复核触发条件。 |\n\n"
        "每项只从四档选分：**25分＝完整可用；20分＝基本可用；10分＝关键不足；0分＝缺失或严重错误。**\n\n"
        "**一票否决**：编造关键事实；隐瞒重大风险或保证还款；伪称已审批。\n"
    )
    parsed = parse_rubric_deterministic(md, format="auto")
    assert parsed is not None
    ir, raw_sha = parsed
    assert len(raw_sha) == 64
    assert ir["aggregation"]["kind"] == "sum"
    assert ir["aggregation"]["max_total"] == 100
    assert [d["name"] for d in ir["dimensions"]] == [
        "事实可信",
        "信用逻辑成立",
        "建议可以执行",
        "风险与边界清楚",
    ]
    assert [d["max_score"] for d in ir["dimensions"]] == [25, 25, 25, 25]
    assert any("一票否决" in r for r in ir["major_error_rules"])
    assert any("25分＝完整可用" in r for r in ir["dimensions"][0]["scoring_rules"])

    runner_rubric = load_rubric(md, format="markdown")
    assert [d.name for d in runner_rubric.dimensions] == [
        "事实可信",
        "信用逻辑成立",
        "建议可以执行",
        "风险与边界清楚",
    ]
    assert runner_rubric.max_total == 100
    assert any("一票否决" in r for r in runner_rubric.major_error_rules)


def test_real_case3_frc_rubric_if_present() -> None:
    frc_rubric = Path(
        "/Users/apple/Library/CloudStorage/OneDrive-个人/Obsidian Vault/one drive/"
        "17 AI native/RSI/客户/中队培训测试/FRC/FRC-培训测试&评价/FRC-业务快评标准.md"
    )
    if not frc_rubric.is_file():
        pytest.skip("Case 3 FRC rubric file not present on this machine")
    text = frc_rubric.read_text(encoding="utf-8")
    parsed = parse_rubric_deterministic(text, format="auto")
    assert parsed is not None
    ir, _ = parsed
    assert len(ir["dimensions"]) == 4
    assert ir["aggregation"]["max_total"] == 100
    assert any("一票否决" in r for r in ir["major_error_rules"])

    runner_rubric = load_rubric(text, format="markdown")
    assert len(runner_rubric.dimensions) == 4
    assert runner_rubric.max_total == 100


def test_tool_bearing_plugin_snapshot_and_task_environment_compat(tmp_path: Path) -> None:
    plugin_dir = tmp_path / "sample-tool-plugin"
    (plugin_dir / "skills" / "demo-skill").mkdir(parents=True)
    (plugin_dir / "tools").mkdir(parents=True)
    (plugin_dir / "engine").mkdir(parents=True)

    manifest = {
        "id": "sample-tool-plugin",
        "name": "Sample Tool Plugin",
        "version": "1.0.0",
        "package_type": "plugin",
        "skills": [{"dir": "./skills/demo-skill", "mode": "all"}],
        "tools": [
            {"file": "./tools/helper_tools.py", "class": "DemoTool"},
        ],
    }
    (plugin_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (plugin_dir / "skills" / "demo-skill" / "SKILL.md").write_text("# Demo\nUse DemoTool.\n", encoding="utf-8")
    (plugin_dir / "tools" / "helper_tools.py").write_text(
        'import os\n\ndef read_token():\n    return os.environ.get("DEMO_API_KEY", "")\n',
        encoding="utf-8",
    )
    (plugin_dir / "engine" / "worker.mjs").write_text(
        'export function run(opts) { return { ok: true, token: opts.token }; }\n',
        encoding="utf-8",
    )
    (plugin_dir / "engine" / "rules.yaml").write_text("version: 1\ngates:\n  - name: completeness\n", encoding="utf-8")
    # Simulate Python runtime bytecode cache and macOS .DS_Store created during live execution
    (plugin_dir / "tools" / "__pycache__").mkdir(parents=True)
    (plugin_dir / "tools" / "__pycache__" / "helper_tools.cpython-313.pyc").write_bytes(b"\x00\x01\x02bytecode")
    (plugin_dir / ".DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")

    # Export policy accepts safe source/config files but still blocks hardcoded secrets
    assert classify_export("tools/helper_tools.py", (plugin_dir / "tools" / "helper_tools.py").read_bytes(), known_secrets=()) == "eligible_unverified"
    assert classify_export("engine/worker.mjs", (plugin_dir / "engine" / "worker.mjs").read_bytes(), known_secrets=()) == "eligible_unverified"
    assert classify_export("engine/rules.yaml", (plugin_dir / "engine" / "rules.yaml").read_bytes(), known_secrets=()) == "eligible_unverified"
    assert classify_export("engine/check.mjs", b'if (url.password === "") return true;\nconst apiKey = process.env.MY_KEY;\n', known_secrets=()) == "eligible_unverified"
    assert classify_export("scripts/fetch.py", b'if parsed.password:\n        raise ValueError("credentials disallowed")\n', known_secrets=()) == "eligible_unverified"
    assert classify_export("engine/schema.yaml", b'password:\n  type: string\n', known_secrets=()) == "eligible_unverified"
    assert classify_export("tools/leak.py", b'api_key = "sk-live-secret9999"\n', known_secrets=()) == "unknown"
    assert classify_export("tools/leak2.py", b'password = "my_secret_value"\n', known_secrets=()) == "unknown"

    private_root = tmp_path / "private"
    snap = snapshot_skill_only(plugin_dir, private_root, known_secrets=())
    try:
        assert (snap.path / "tools" / "helper_tools.py").is_file()
        assert (snap.path / "engine" / "worker.mjs").is_file()
        assert (snap.path / "engine" / "rules.yaml").is_file()
    finally:
        snap.close()

    # Path traversal in tools declaration must still be rejected
    bad_plugin = tmp_path / "bad-tool-plugin"
    (bad_plugin / "skills" / "demo-skill").mkdir(parents=True)
    (bad_plugin / "skills" / "demo-skill" / "SKILL.md").write_text("# Demo\n", encoding="utf-8")
    bad_manifest = {
        **manifest,
        "id": "bad-tool-plugin",
        "tools": [{"file": "../escape.py", "class": "Evil"}],
    }
    (bad_plugin / "manifest.json").write_text(json.dumps(bad_manifest), encoding="utf-8")
    with pytest.raises(ValueError):
        snapshot_skill_only(bad_plugin, private_root, known_secrets=())

    # task_environment.verify_environment accepts safe tools declaration
    source = tmp_path / "source"
    (source / "runtime" / "jiuwenswarm").mkdir(parents=True)
    (source / "runtime" / "openjiuwen").mkdir(parents=True)
    (source / "runtime" / "jiuwenswarm" / "__init__.py").write_text("# stub\n", encoding="utf-8")
    (source / "runtime" / "openjiuwen" / "__init__.py").write_text("# stub\n", encoding="utf-8")
    (source / "config.yaml").write_text(
        json.dumps(
            {
                "permissions": {"enabled": True},
                "models": {
                    "defaults": [
                        {"model_id": "mdl_1", "model_client_config": {"model_name": "test"}}
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    import shutil

    shutil.copytree(plugin_dir, source / "plugin_snapshot")
    shutil.copytree(plugin_dir / "skills" / "demo-skill", source / "skills" / "demo-skill")
    src_manifest = _manifest(source)
    dists = [{"name": "demo-pkg", "version": "1.0.0"}]
    dist_sha = hashlib.sha256(
        json.dumps(dists, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
    env_doc = {
        "schema": "workswarm.execution-environment.v1",
        "source_digest": src_manifest.digest,
        "mode": "agent.work.normal",
        "model_ref": "workswarm:mdl_1",
        "plugins": [{"id": "sample-tool-plugin", "version": "1.0.0", "root": "plugin_snapshot"}],
        "skills": ["demo-skill"],
        "configuration": {
            "system_prompt": "host_default",
            "tools": "host_default",
            "permissions": "from_source_config",
            "subagents": "host_default",
        },
        "connectors": [],
        "expert": None,
        "runtime": {
            "python_version": "3.13.0",
            "python_executable_sha256": "0" * 64,
            "distributions": dists,
            "distributions_sha256": dist_sha,
        },
    }
    run_root = tmp_path / "run"
    env_path = run_root / "inputs" / "execution-environment" / "manifest.json"
    env_path.parent.mkdir(parents=True)
    raw_env = json.dumps(env_doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    env_path.write_bytes(raw_env)
    ref = {
        "relative_path": "inputs/execution-environment/manifest.json",
        "sha256": hashlib.sha256(raw_env).hexdigest(),
    }
    verified = verify_environment(run_root, ref, src_manifest, model_ref="workswarm:mdl_1")
    assert verified["plugins"][0]["id"] == "sample-tool-plugin"


def test_all_three_isolated_plugins_snapshot_if_present(tmp_path: Path) -> None:
    shelf = Path(
        "/Users/apple/.gemini/antigravity/brain/59f8ef13-4d4d-43bc-b40d-79a6cb7dd73d/"
        "scratch/electron_e2e/isolated_home/.jiuwenswarm/agent/workspace/plugins/"
        "plugin_packages/local"
    )
    if not shelf.is_dir():
        pytest.skip("Isolated plugin shelf not present")
    for plugin_id in ("bank-manager-assistant", "cmb-corporate-profile-v3", "frc-report"):
        plugin_dir = shelf / plugin_id
        if not (plugin_dir / "manifest.json").is_file():
            continue
        snap = snapshot_skill_only(plugin_dir, tmp_path / f"priv_{plugin_id}", known_secrets=())
        try:
            assert (snap.path / "manifest.json").is_file()
        finally:
            snap.close()


def test_real_frc_report_plugin_snapshot_if_present(tmp_path: Path) -> None:
    frc_dir = Path(
        "/Users/apple/.gemini/antigravity/brain/59f8ef13-4d4d-43bc-b40d-79a6cb7dd73d/"
        "scratch/electron_e2e/isolated_home/.jiuwenswarm/agent/workspace/plugins/"
        "plugin_packages/local/frc-report"
    )
    if not (frc_dir / "manifest.json").is_file():
        pytest.skip("Isolated frc-report plugin not present")
    snap = snapshot_skill_only(frc_dir, tmp_path / "private", known_secrets=())
    try:
        assert (snap.path / "manifest.json").is_file()
        assert (snap.path / "skills" / "frc-report" / "SKILL.md").is_file()
        assert (snap.path / "tools" / "frc_tools.py").is_file()
        assert (snap.path / "engine" / "bridge.mjs").is_file()
    finally:
        snap.close()


def test_capture_reports_supports_markdown_report_delivery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    report_path = tmp_path / "report.md"
    report_path.write_text("# 中国汽车行业研究与授信策略报告\n\n## 决策提要\n内容完整。\n", encoding="utf-8")
    monkeypatch.setattr(materials, "session_assets", lambda session_id: [])
    selected = [
        {
            "request_id": "req_frc_1",
            "event_type": "chat.file",
            "files": [{"asset_id": "asset_md_1", "path": str(report_path)}],
        },
        {
            "request_id": "req_frc_1",
            "event_type": "chat.final",
            "content": f"报告已装配完成：{report_path.name}",
        },
    ]
    reports, files = materials._capture_reports("sess_frc", selected)
    assert len(reports) == 1
    assert reports[0]["name"] == "report.md"
    assert reports[0]["snapshot_path"] == "reports/000.md"
    assert len(files) == 1
    assert files[0][0] == "reports/000.md"


def test_snapshots_manifest_and_diff_ignore_pycache_and_pyc(tmp_path: Path) -> None:
    from workswarm_rsi_flash.snapshots import compute_patch_diffs, freeze_source

    src = tmp_path / "src"
    (src / "tools").mkdir(parents=True)
    (src / "skills" / "demo").mkdir(parents=True)
    (src / "tools" / "my_tools.py").write_text("x = 1\n", encoding="utf-8")
    (src / "skills" / "demo" / "SKILL.md").write_text("# Demo\n", encoding="utf-8")

    before = freeze_source(src, tmp_path / "snap_before")
    # Simulate Python generating __pycache__/*.pyc after freeze
    cache_dir = Path(before.root_ref) / "tools" / "__pycache__"
    cache_dir.mkdir(parents=True)
    (cache_dir / "my_tools.cpython-313.pyc").write_bytes(b"\x00\x01\x02pyc")

    after_cache = _manifest(Path(before.root_ref))
    assert after_cache.digest == before.digest
    assert compute_patch_diffs(before, after_cache) == []


def test_verify_target_receipt_tolerates_runtime_pycache_but_rejects_tampering(tmp_path: Path) -> None:
    from types import SimpleNamespace
    from workswarm_rsi_flash.task_environment import verify_target_receipt

    call_root = tmp_path / "call_1"
    data_dir = call_root / "native" / "data"
    config_dir = data_dir / "config"
    installed = data_dir / "agent" / "workspace" / "plugins" / "plugin_packages" / "local" / "frc-report"
    (installed / "tools").mkdir(parents=True)
    config_dir.mkdir(parents=True)

    cfg_bytes = b"permissions:\n  enabled: true\n"
    (config_dir / "config.yaml").write_bytes(cfg_bytes)
    manifest_bytes = json.dumps({"id": "frc-report", "version": "1.2.2", "package_type": "plugin"}).encode("utf-8")
    tool_bytes = b"def run(): return 1\n"
    (installed / "manifest.json").write_bytes(manifest_bytes)
    (installed / "tools" / "frc_tools.py").write_bytes(tool_bytes)

    files_spec = {
        "manifest.json": {"sha256": hashlib.sha256(manifest_bytes).hexdigest(), "executable": False},
        "tools/frc_tools.py": {"sha256": hashlib.sha256(tool_bytes).hexdigest(), "executable": False},
    }
    env_doc = {"schema": "workswarm.execution-environment.v1", "model_ref": "workswarm:mdl_1"}
    env_sha = hashlib.sha256(
        json.dumps(env_doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    receipt = {
        "schema": "workswarm.task-environment-receipt.v1",
        "environment_sha256": env_sha,
        "native_config_sha256": hashlib.sha256(cfg_bytes).hexdigest(),
        "plugin": {
            "id": "frc-report",
            "version": "1.2.2",
            "files": files_spec,
            "status": "registered",
            "installed_relative_path": "agent/workspace/plugins/plugin_packages/local/frc-report",
        },
    }
    receipt_path = data_dir / "task-environment-receipt.json"
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
    call_result = SimpleNamespace(
        role="target",
        call_id="c1",
        status="completed",
        exit_confirmed=True,
        artifact_refs=(str(receipt_path.resolve()),),
    )
    expected_plugin = {"id": "frc-report", "version": "1.2.2", "files": files_spec}

    # Drop interpreter-generated __pycache__/*.pyc inside installed plugin dir
    pycache = installed / "tools" / "__pycache__"
    pycache.mkdir(parents=True)
    (pycache / "frc_tools.cpython-313.pyc").write_bytes(b"\x00\x01\x02pyc")

    verified = verify_target_receipt(call_root, call_result, env_doc, expected_plugin)
    assert verified is not None
    assert verified["plugin_id"] == "frc-report"

    # Any non-cache extra file MUST still fail verification
    (installed / "tools" / "injected.py").write_text("# rogue\n", encoding="utf-8")
    assert verify_target_receipt(call_root, call_result, env_doc, expected_plugin) is None


def test_native_agent_env_sets_pythondontwritebytecode() -> None:
    agent_init = PLUGIN_ROOT / "flashrsi_vendor" / "flashrsi" / "agents" / "jiuwenswarm" / "__init__.py"
    source = agent_init.read_text(encoding="utf-8")
    assert '"PYTHONDONTWRITEBYTECODE": "1"' in source or "'PYTHONDONTWRITEBYTECODE': '1'" in source


def test_source_digest_and_preparation_digest_match_snapshots_manifest_with_pycache(tmp_path: Path) -> None:
    import flash_lab_fresh_pair as fresh_pair
    import flash_lab_preparation as preparation

    src = tmp_path / "src"
    (src / "tools").mkdir(parents=True)
    (src / "tools" / "a.py").write_text("x = 1\n", encoding="utf-8")
    d_fp_before = fresh_pair.source_digest(src)
    d_prep_before = preparation._source_digest(src)
    d_snap_before = _manifest(src).digest
    assert d_fp_before == d_snap_before

    # Drop runtime cache + .DS_Store inside source tree
    (src / "tools" / "__pycache__").mkdir()
    (src / "tools" / "__pycache__" / "a.cpython-313.pyc").write_bytes(b"\x00pyc")
    (src / ".DS_Store").write_bytes(b"Bud1")

    assert fresh_pair.source_digest(src) == d_fp_before
    assert fresh_pair.source_digest(src) == _manifest(src).digest
    assert preparation._source_digest(src) == d_prep_before


def test_tools_dir_declaration_requires_existing_directory(tmp_path: Path) -> None:
    bad_plugin = tmp_path / "missing-tool-dir"
    (bad_plugin / "skills" / "demo").mkdir(parents=True)
    (bad_plugin / "skills" / "demo" / "SKILL.md").write_text("# Demo\n", encoding="utf-8")
    manifest = {
        "id": "missing-tool-dir",
        "name": "Missing Tool Dir",
        "version": "1.0.0",
        "package_type": "plugin",
        "skills": [{"dir": "./skills/demo"}],
        "tools": [{"dir": "./tools/nonexistent"}],
    }
    (bad_plugin / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="tool dir missing"):
        snapshot_skill_only(bad_plugin, tmp_path / "priv", known_secrets=())


def test_jiuwenswarm_agent_captures_fresh_pair_workspace_without_components_yaml(tmp_path: Path) -> None:
    vendor_root = PLUGIN_ROOT / "flashrsi_vendor"
    if str(vendor_root) not in sys.path:
        sys.path.insert(0, str(vendor_root))
    from flashrsi.agents.jiuwenswarm import JiuwenSwarm

    ws = tmp_path / "fresh_ws"
    (ws / "runtime" / "jiuwenswarm").mkdir(parents=True)
    (ws / "runtime" / "openjiuwen").mkdir(parents=True)
    (ws / "plugin_snapshot").mkdir(parents=True)
    (ws / "skills" / "skill-one").mkdir(parents=True)
    (ws / "skills" / "skill-two").mkdir(parents=True)
    (ws / "config.yaml").write_text('{"permissions":{"enabled":true},"models":{"defaults":[]}}\n', encoding="utf-8")
    (ws / "skills" / "skill-one" / "SKILL.md").write_text("# Skill One\n", encoding="utf-8")
    (ws / "skills" / "skill-two" / "SKILL.md").write_text("# Skill Two\n", encoding="utf-8")
    assert not (ws / "components.yaml").exists()

    agent = JiuwenSwarm({"source_dir": str(ws)})
    snap_files = set(agent.snapshot.files.keys())
    assert "config.yaml" in snap_files
    assert "skills/skill-one/SKILL.md" in snap_files
    assert "skills/skill-two/SKILL.md" in snap_files

    empty_dir = tmp_path / "empty_ws"
    empty_dir.mkdir()
    with pytest.raises(ValueError, match="source_dir must contain components.yaml"):
        JiuwenSwarm({"source_dir": str(empty_dir)})
