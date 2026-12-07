"""TDD tests for generic slash-score Markdown table rubric parsing (L1 deterministic)."""

from __future__ import annotations

import importlib
import math
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_ROOT = REPO_ROOT / "jiuwenswarm" / "resources" / "application_plugins" / "flash-rsi-lab"
for p in (PLUGIN_ROOT / "tools", PLUGIN_ROOT / "runner"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from flash_lab_rubric_parse import parse_rubric, parse_rubric_deterministic
from workswarm_rsi_flash.rubric import load_rubric


def test_generic_row_slash_table_fullwidth_and_ascii() -> None:
    doc = """# 通用客服质检标准

统一选档：满分=准确清晰；半分为基本可用；0分为严重偏离。

## 一 评分项

| 评价项 | 评分说明 |
|---|---|
| **事实准确／30** | 金额、日期、名称与来源一致。 |
| **问题定位 / 40** | 抓住核心诉求与风险点。 |
| 行动建议/30分 | 给出明确下一步核实项。 |
| 总分／100 | 汇总分 |

## 二 必要底线

不能编造客户信息或承诺收益；出现上述重大问题直接判不通过。
"""
    parsed = parse_rubric_deterministic(doc, format="auto")
    assert parsed is not None
    ir, raw_sha = parsed
    assert ir["schema_version"] == "workswarm.task-rubric.v2"
    assert ir["parse_mode"] == "deterministic"
    assert ir["aggregation"]["kind"] == "sum"
    assert ir["aggregation"]["scale_max"] == 100
    assert [(d["name"], d["max_score"]) for d in ir["dimensions"]] == [
        ("事实准确", 30),
        ("问题定位", 40),
        ("行动建议", 30),
    ]
    assert ir["major_error_rules"], "must extract bottom-line / major-error rules"
    # Round-trip through runner's load_rubric
    loaded = load_rubric(ir, format="json")
    assert len(loaded.dimensions) == 3
    assert sum(d.max_score for d in loaded.dimensions) == 100
    # Also works via runner's load_rubric(format="markdown")
    loaded_md = load_rubric(doc, format="markdown")
    assert len(loaded_md.dimensions) == 3
    assert sum(d.max_score for d in loaded_md.dimensions) == 100


def test_generic_header_slash_table_with_detail_table_enrichment() -> None:
    doc = """# 通用投研报告快评

## 一 详细评分维度

| 评审问题 | 核心关注 | 核验重点 |
|---|---|---|
| **行业景气度** | 周期位置与供需格局是否清楚 | 需引用最新产销数据 |
| **财务稳健性** | 现金流与负债结构是否合理 | 区分母公司与合并口径 |
| **估值安全边际** | 估值分位与催化剂是否成立 | 注明基准日 |

出现严重财务造假遗漏或编造数据，报告直接判不可用。

## 二 评分记录表

| 标的 | 行业景气度／35 | 财务稳健性/35 | 估值安全边际／30 | 总分／100 | 结论 |
|---|---|---|---|---|---|
| 示例公司 | 待评价 | 待评价 | 待评价 | 待评价 | 待评价 |
"""
    res = parse_rubric(doc, format="auto")
    assert res["parse_mode"] == "deterministic"
    assert res["requires_confirmation"] is False
    ir = res["rubric_ir"]
    assert ir["aggregation"]["scale_max"] == 100
    assert [(d["name"], d["max_score"]) for d in ir["dimensions"]] == [
        ("行业景气度", 35),
        ("财务稳健性", 35),
        ("估值安全边际", 30),
    ]
    # Detail table content should be enriched into each dimension's definition/scoring_rules
    assert "周期位置" in ir["dimensions"][0]["definition"] or any(
        "周期位置" in r for r in ir["dimensions"][0]["scoring_rules"]
    )
    assert any("直接判不可用" in r for r in ir["major_error_rules"])
    loaded = load_rubric(ir, format="json")
    assert len(loaded.dimensions) == 3


def test_real_case1_and_case2_business_rubrics_if_present() -> None:
    case1 = Path(
        "/Users/apple/Library/CloudStorage/OneDrive-个人/Obsidian Vault/one drive/"
        "17 AI native/RSI/客户/中队培训测试/对私客户经理/对私客户经理-培训测试&评价/对私客户经理-业务评价标准.md"
    )
    case2 = Path(
        "/Users/apple/Library/CloudStorage/OneDrive-个人/Obsidian Vault/one drive/"
        "17 AI native/RSI/客户/招行/00-快速测试验证/客户经理业务评价标准.md"
    )
    if case1.is_file():
        res1 = parse_rubric(case1.read_text(encoding="utf-8"), format="auto")
        assert res1["parse_mode"] == "deterministic"
        ir1 = res1["rubric_ir"]
        assert ir1["aggregation"]["scale_max"] == 100
        assert [(d["name"], d["max_score"]) for d in ir1["dimensions"]] == [
            ("信息说对了吗", 25),
            ("需求和风险抓住了吗", 25),
            ("内容拿来能用吗", 25),
            ("下一步明确吗", 25),
        ]
        assert ir1["major_error_rules"]
        loaded1 = load_rubric(ir1, format="json")
        assert len(loaded1.dimensions) == 4
    if case2.is_file():
        res2 = parse_rubric(case2.read_text(encoding="utf-8"), format="auto")
        assert res2["parse_mode"] == "deterministic"
        ir2 = res2["rubric_ir"]
        assert ir2["aggregation"]["scale_max"] == 100
        assert [(d["name"], d["max_score"]) for d in ir2["dimensions"]] == [
            ("值不值得跟", 25),
            ("找谁", 25),
            ("谈什么", 25),
            ("下一步怎么做", 25),
        ]
        assert ir2["major_error_rules"]
        loaded2 = load_rubric(ir2, format="json")
        assert len(loaded2.dimensions) == 4


def test_weighted_avg_1_to_5_rubric_normalized_to_100_scale() -> None:
    from workswarm_rsi_flash.contracts import DimensionScore
    from workswarm_rsi_flash.rubric import _compute_total

    doc = """# 综合业务助手评价标准（1-5 分制）

## 一 维度与权重

| 维度ID | 维度名称 | 权重 | 类别 |
|---|---|---|---|
| `trigger_accuracy` | 触发准确性 | 0.10 | 核心 |
| `tool_execution_adherence` | 执行遵循性 | 0.10 | 核心 |
| `information_accuracy` | 数据准确性 | 0.15 | 核心 |
| `completeness` | 信息完整性 | 0.10 | 核心 |
| `compliance` | 金融合规性 | 0.15 | 核心 |
"""
    res = parse_rubric(doc, format="auto")
    ir = res["rubric_ir"]
    assert ir["aggregation"]["kind"] == "sum"
    assert ir["aggregation"]["max_total"] == 100
    assert ir["aggregation"]["scale_min"] == 0
    assert ir["aggregation"]["scale_max"] == 100
    assert ir["aggregation"]["original_aggregation_kind"] == "weighted_avg"
    assert ir["aggregation"]["original_scale_max"] == 5
    assert math.isclose(sum(float(dim["max_score"]) for dim in ir["dimensions"]), 100.0)
    for dim in ir["dimensions"]:
        assert dim["min_score"] == 0
        assert 0 < float(dim["max_score"]) < 100
        assert any("百分制" in r for r in dim["scoring_rules"])

    loaded = load_rubric(ir, format="json")
    assert loaded.aggregation_kind == "sum"
    assert loaded.max_total == 100
    assert math.isclose(sum(float(d.max_score) for d in loaded.dimensions), 100.0)
    assert all(d.min_score == 0 for d in loaded.dimensions)
    scored = tuple(
        DimensionScore(
            id=d.id,
            name=d.name,
            max_score=d.max_score,
            score=d.max_score if d.id == "trigger_accuracy" else round(float(d.max_score) * 0.8, 2),
            weight=d.weight,
            state="scored",
        )
        for d in loaded.dimensions
    )
    total = _compute_total(loaded, scored, tuple(d.id for d in loaded.dimensions))
    assert 83.3 <= round(float(total), 2) <= 83.4


def test_non_100_sum_rubric_proportionally_normalized_to_100() -> None:
    doc_20 = """# 简明 20 分制评价表

| 维度／5 | 说明 |
|---|---|
| 准确性／5 | 事实准确 |
| 完整性／5 | 要点齐全 |
| 合规性／5 | 无违规 |
| 清晰度／5 | 表达清晰 |
"""
    ir20 = parse_rubric(doc_20, format="auto")["rubric_ir"]
    assert ir20["aggregation"]["kind"] == "sum"
    assert ir20["aggregation"]["scale_max"] == 100
    assert ir20["aggregation"]["max_total"] == 100
    assert ir20["aggregation"]["original_scale_max"] == 20
    assert [d["max_score"] for d in ir20["dimensions"]] == [25, 25, 25, 25]

    doc_30 = """# 30 分制评价表

| 维度 | 满分 | 标准 |
|---|---|---|
| 逻辑 | 10 | 严谨 |
| 数据 | 10 | 核实 |
| 建议 | 10 | 可行 |
"""
    ir30 = parse_rubric(doc_30, format="auto")["rubric_ir"]
    assert ir30["aggregation"]["scale_max"] == 100
    assert math.isclose(sum(d["max_score"] for d in ir30["dimensions"]), 100.0)
    loaded30 = load_rubric(doc_30, format="markdown")
    assert math.isclose(float(loaded30.max_total), 100.0)


def test_projector_normalizes_legacy_5_point_weighted_run_to_100(tmp_path: Path) -> None:
    import json
    from flash_lab_projector import list_runs, project_run

    run_dir = tmp_path / "runs" / "run_legacy5"
    run_dir.mkdir(parents=True)
    rubric_ir = {
        "schema_version": "workswarm.task-rubric.v2",
        "aggregation": {"kind": "weighted_avg", "scale_min": 1, "scale_max": 5},
        "dimensions": [
            {"id": "d1", "name": "准确性", "min_score": 1, "max_score": 5, "weight": 0.5},
            {"id": "d2", "name": "完整性", "min_score": 1, "max_score": 5, "weight": 0.5},
        ],
    }
    plan = {
        "task_id": "t1",
        "experiment_id": "e1",
        "run_id": "run_legacy5",
        "plugin_id": "bank-helper",
        "rubric_ir": rubric_ir,
        "task_input": {"name": "旧五分制实验", "prompt": "测试"},
    }
    final = {
        "schema_version": "workswarm.task-optimization-final.v1",
        "task_id": "t1",
        "experiment_id": "e1",
        "run_id": "run_legacy5",
        "status": "completed",
        "outcome": "improvement",
        "accepted": True,
        "selected_ref": "c1",
        "rubric_ir": rubric_ir,
        "comparison": {"baseline_total": 4.1667, "candidate_total": 5, "delta": 0.8333},
        "versions": [
            {
                "version_ref": "b0",
                "label": "baseline",
                "round": 0,
                "total": 4.1667,
                "dimensions": [
                    {"id": "d1", "name": "准确性", "score": 5, "max_score": 5, "state": "scored"},
                    {"id": "d2", "name": "完整性", "score": 4, "max_score": 5, "state": "scored"},
                ],
            },
            {
                "version_ref": "c1",
                "label": "r1_s0_gepa",
                "round": 1,
                "total": 5,
                "dimensions": [
                    {"id": "d1", "name": "准确性", "score": 5, "max_score": 5, "state": "scored"},
                    {"id": "d2", "name": "完整性", "score": 5, "max_score": 5, "state": "scored"},
                ],
            },
        ],
    }
    (run_dir / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    (run_dir / "final.json").write_text(json.dumps(final), encoding="utf-8")

    listed = list_runs(tmp_path)["runs"][0]
    assert listed["baseline_total"] == 83.3
    assert listed["candidate_total"] == 100
    assert listed["delta"] == 16.7
    assert listed["scale_max"] == 100

    detail = project_run(run_dir)
    assert detail["rubric_ir"]["aggregation"]["kind"] == "sum"
    assert detail["rubric_ir"]["aggregation"]["max_total"] == 100
    assert detail["rubric_ir"]["aggregation"]["scale_max"] == 100
    assert detail["comparison"] == {"baseline_total": 83.3, "candidate_total": 100, "delta": 16.7}
    assert detail["versions"][0]["total"] == 83.3
    assert detail["versions"][0]["dimensions"][0]["score"] == 50
    assert detail["versions"][0]["dimensions"][0]["max_score"] == 50
    assert detail["versions"][0]["dimensions"][1]["score"] == 40
    assert detail["versions"][0]["dimensions"][1]["max_score"] == 50


def test_projector_converts_legacy_weighted_100_per_dim_to_category_split(tmp_path: Path) -> None:
    import json
    from flash_lab_projector import project_run

    run_dir = tmp_path / "runs" / "run_weighted_split"
    run_dir.mkdir(parents=True)
    rubric_ir = {
        "schema_version": "workswarm.task-rubric.v2",
        "aggregation": {"kind": "weighted_avg", "scale_min": 0, "scale_max": 100, "original_scale_max": 4},
        "dimensions": [
            {"id": "d01", "name": "数据精准与口径诚实", "min_score": 0, "max_score": 100, "weight": 0.2},
            {"id": "d02", "name": "风险错配与适当性把关", "min_score": 0, "max_score": 100, "weight": 0.2},
            {"id": "d03", "name": "跨类产品对比深度", "min_score": 0, "max_score": 100, "weight": 0.2},
            {"id": "d04", "name": "交付结构与实战可用性", "min_score": 0, "max_score": 100, "weight": 0.2},
            {"id": "d05", "name": "核实清单与服务闭环", "min_score": 0, "max_score": 100, "weight": 0.2},
        ],
    }
    (run_dir / "plan.json").write_text(json.dumps({
        "run_id": "run_weighted_split",
        "plugin_id": "fin",
        "rubric_ir": rubric_ir,
        "task_input": {"name": "回访", "prompt": "回访准备"},
    }), encoding="utf-8")
    (run_dir / "final.json").write_text(json.dumps({
        "run_id": "run_weighted_split",
        "status": "completed",
        "outcome": "no_improvement",
        "accepted": False,
        "selected_ref": "b0",
        "rubric_ir": rubric_ir,
        "comparison": {"baseline_total": 75, "candidate_total": 75, "delta": 0},
        "versions": [{
            "version_ref": "b0",
            "label": "baseline",
            "round": 0,
            "total": 75,
            "dimensions": [
                {"id": "d01", "name": "数据精准与口径诚实", "score": 75, "max_score": 100, "weight": 0.2, "effective_weight": 0.2, "state": "scored"},
                {"id": "d02", "name": "风险错配与适当性把关", "score": 100, "max_score": 100, "weight": 0.2, "effective_weight": 0.2, "state": "scored"},
                {"id": "d03", "name": "跨类产品对比深度", "score": 75, "max_score": 100, "weight": 0.2, "effective_weight": 0.2, "state": "scored"},
                {"id": "d04", "name": "交付结构与实战可用性", "score": 50, "max_score": 100, "weight": 0.2, "effective_weight": 0.2, "state": "scored"},
                {"id": "d05", "name": "核实清单与服务闭环", "score": 75, "max_score": 100, "weight": 0.2, "effective_weight": 0.2, "state": "scored"},
            ],
        }],
    }), encoding="utf-8")

    detail = project_run(run_dir)
    assert detail["rubric_ir"]["aggregation"]["kind"] == "sum"
    assert [d["max_score"] for d in detail["rubric_ir"]["dimensions"]] == [20, 20, 20, 20, 20]
    b0 = detail["versions"][0]
    assert b0["total"] == 75
    assert [(d["score"], d["max_score"]) for d in b0["dimensions"]] == [(15, 20), (20, 20), (15, 20), (10, 20), (15, 20)]


def test_overview_table_percentage_weights_normalized_to_decimals() -> None:
    md_pct = """# 通用 20 分制评测标准（百分比权重）

评分档位：0-4 分制。

## 维度总览

| 维度ID | 维度名称 | 权重 |
|---|---|---|
| `d1` | 事实准确 | 20% |
| `d2` | 风险识别 | 25% |
| `d3` | 结构清晰 | 15% |
| `d4` | 行动建议 | 40% |
"""
    parsed = parse_rubric_deterministic(md_pct, format="auto")
    assert parsed is not None
    ir, _ = parsed
    assert ir["aggregation"]["kind"] == "sum"
    assert ir["aggregation"]["max_total"] == 100
    assert ir["aggregation"]["scale_max"] == 100
    assert [d["max_score"] for d in ir["dimensions"]] == [20, 25, 15, 40]
    assert [d["weight"] for d in ir["dimensions"]] == [0.2, 0.25, 0.15, 0.4]
    loaded = load_rubric(ir, format="json")
    assert [round(float(d.weight), 4) for d in loaded.dimensions] == [0.2, 0.25, 0.15, 0.4]

    # Decimal weights (<= 1, no '%') remain unchanged
    md_dec = """# 小数权重评测标准

评分档位：1-5 分制。

| 维度ID | 维度名称 | 权重 |
|---|---|---|
| `d1` | 准确性 | 0.6 |
| `d2` | 完整性 | 0.4 |
"""
    parsed_dec = parse_rubric_deterministic(md_dec, format="auto")
    assert parsed_dec is not None
    assert [d["weight"] for d in parsed_dec[0]["dimensions"]] == [0.6, 0.4]

    # Plain numeric weights summing to 100 (e.g. header "权重(%)") also normalize to 0..1
    md_sum100 = """# 百分数无百分号权重评测标准

评分档位：0-4 分制。

| 维度ID | 维度名称 | 权重(%) |
|---|---|---|
| `d1` | 维度一 | 20 |
| `d2` | 维度二 | 30 |
| `d3` | 维度三 | 50 |
"""
    parsed_100 = parse_rubric_deterministic(md_sum100, format="auto")
    assert parsed_100 is not None
    assert [d["weight"] for d in parsed_100[0]["dimensions"]] == [0.2, 0.3, 0.5]


def test_parse_rubric_second_pass_revision_with_model() -> None:
    import pytest

    LabError = parse_rubric.__globals__["LabError"]

    base_ir = parse_rubric_deterministic(
        "# 评测\n| 维度 | 满分 | 说明 |\n|---|---|---|\n| 事实 | 10 | 准确 |\n| 建议 | 10 | 可行 |\n",
        format="auto",
    )[0]
    assert [d["max_score"] for d in base_ir["dimensions"]] == [50, 50]

    with pytest.raises(LabError) as exc_info:
        parse_rubric(
            "",
            format="auto",
            model_ref="",
            current_rubric_ir=base_ir,
            revision_prompt="提高建议占比到 70 分",
            llm_parser=lambda **_kw: {},
        )
    assert exc_info.value.code == "MODEL_REQUIRED"

    captured: dict = {}

    def _fake_llm(*, raw_text, model_ref, plugin_skills=(), revision_prompt=None, current_rubric_ir=None):
        captured["model_ref"] = model_ref
        captured["revision_prompt"] = revision_prompt
        captured["current_rubric_ir"] = current_rubric_ir
        return {
            "schema_version": "workswarm.task-rubric.v2",
            "rubric_id": "rev_1",
            "aggregation": {"kind": "sum", "scale_min": 0, "scale_max": 100},
            "dimensions": [
                {"id": "d01", "name": "事实", "min_score": 0, "max_score": 30, "scoring_rules": ["事实清晰"]},
                {"id": "d02", "name": "建议", "min_score": 0, "max_score": 70, "scoring_rules": ["可执行强"]},
            ],
            "major_error_rules": ["禁止保本承诺"],
        }

    res = parse_rubric(
        "",
        format="auto",
        model_ref="workswarm:login:glm-5",
        current_rubric_ir=base_ir,
        revision_prompt="提高建议占比到 70 分并增加禁止保本红线",
        llm_parser=_fake_llm,
    )
    assert captured["model_ref"] == "workswarm:login:glm-5"
    assert "70" in captured["revision_prompt"]
    assert res["parse_mode"] == "llm_revised"
    assert res["requires_confirmation"] is True
    assert res["raw_source_sha256"] == base_ir["raw_source_sha256"]
    assert res["rubric_ir"]["raw_source_sha256"] == base_ir["raw_source_sha256"]
    assert res["rubric_ir_sha256"] != base_ir["revision"]
    assert res["rubric_ir"]["aggregation"]["kind"] == "sum"
    assert res["rubric_ir"]["aggregation"]["max_total"] == 100
    assert [d["max_score"] for d in res["rubric_ir"]["dimensions"]] == [30, 70]
    loaded = load_rubric(res["rubric_ir"], format="json")
    assert loaded.parse_mode == "llm_revised"
    assert loaded.max_total == 100

