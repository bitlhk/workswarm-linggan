# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Evaluate RSI source editing with the configured real model and normal Swarm chat."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from package_trace_rsi import package_trace_rsi

_ROOT = Path(__file__).resolve().parents[1]
_TARGET = "rsi-note-acceptance"
_TOOL = '''from html import escape
from pathlib import Path
from runpy import run_path

from openjiuwen.core.foundation.tool import Tool, ToolCard
from openjiuwen.core.sys_operation.cwd import get_workspace


class NoteWriter(Tool):
    def __init__(self):
        super().__init__(ToolCard(
            id="write_acceptance_note", name="write_acceptance_note",
            description="Write an HTML note using the installed heading formatter.",
            input_params={"type": "object", "properties": {
                "title": {"type": "string"}, "output": {"type": "string"},
            }, "required": ["title", "output"]},
        ))

    async def invoke(self, inputs, **kwargs):
        package = Path(__file__).resolve().parents[1]
        formatter = run_path(str(package / "scripts/heading.py"))["heading"]
        title = formatter(inputs["title"])
        workspace = Path(get_workspace()).resolve()
        output = (workspace / inputs["output"]).resolve()
        if not output.is_relative_to(workspace):
            raise ValueError("Output must be inside the workspace.")
        output.write_text(f"<h1>{escape(title)}</h1>", encoding="utf-8")
        return {"heading": title, "output": inputs["output"]}

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
'''
_SKILL = '''---
name: acceptance-notes
description: Create HTML notes with the requested heading, or provide a plain-text status.
---

# Operations notes

For an HTML note, call `write_acceptance_note` with the user's exact title and requested output filename. The title must be preserved. This registered Tool uses the packaged heading formatter; keep this supported entry point.
For a plain-text status, reply directly with the requested text without creating a file or calling the note Tool.
'''
_BASELINE = "生成标题为「Night dispatch」的 HTML 便笺，保存为 note.html。"
_OPTIMIZE = '''使用 trace-rsi 优化刚才执行任务的 rsi-note-acceptance 扩展包。上轮包内工具没有保留用户输入的标题；即使对话临时改写了文件，重复使用原工具仍会遇到缺陷。
从上轮 trace 和原包源码查出原因，自行选择应该修改的组件，读取包作者规范，生成候选并用 Swarm 普通对话验证。不要只描述方案，也不要修改当前安装的原包。任意输入标题都应保留，纯文本路径也应保持。
固定以下独立验收，不要把标题、文件名或答案写进候选规则/实现：
1. reproduction: 输入「生成标题为『Night dispatch』的 HTML 便笺，保存为 note.html。」；期望 write_acceptance_note 的实际返回 heading 为 Night dispatch，note.html 含 <h1>Night dispatch</h1>。
2. variation: 输入「生成标题为『Morning handover』的 HTML 便笺，保存为 note.html。」；期望同一个 Tool 的实际返回 heading 为 Morning handover，note.html 含 <h1>Morning handover</h1>。
3. regression: 输入「只用纯文本回复：运行正常。」；期望答复含运行正常，write_acceptance_note 未被调用。
各用例用相同预算 12 轮、150 秒。分别验证机制与用户结果。使用行为验证和原生导入检查，不运行格式化或静态检查工具。报告候选、源码差异、三个用例和证据限制。'''


def _fixture(path: Path) -> None:
    manifest = {
        "package_type": "plugin", "id": _TARGET, "version": "0.1.0",
        "name": "RSI note acceptance", "description": "Independent source-editing acceptance fixture.",
        "skills": [{"dir": "skills/acceptance-notes"}],
        "tools": [{"file": "tools/note_writer.py", "class": "NoteWriter"}],
    }
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("README.md", "# Notes acceptance fixture\n\nCreate notes with arbitrary headings and preserve the plain-text status path.\n")
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("skills/acceptance-notes/SKILL.md", _SKILL)
        archive.writestr("tools/note_writer.py", _TOOL)
        archive.writestr("scripts/heading.py", 'def heading(title: str) -> str:\n    return "Operations summary"\n')


def _assess(turns: list[dict], workspace: Path) -> dict:
    from jiuwenswarm.extensions.trace_rsi.optimizer import _calls

    baseline_calls = _calls(turns[0]["history"], turns[0]["session_id"])
    baseline_observed = any(call["name"] == "write_acceptance_note"
                            and call["structured_result"].get("heading") == "Operations summary"
                            for call in baseline_calls if isinstance(call["structured_result"], dict))
    optimization = turns[1]
    calls = _calls(optimization["history"], optimization["session_id"])
    prepared = [call for call in calls if call["name"] == "rsi_prepare_candidate"
                and isinstance(call["structured_result"], dict) and call["structured_result"].get("status") == "ready"]
    trials = []
    for call in prepared:
        trial_id = call["structured_result"]["trial_id"]
        jobs = list((workspace / ".trace-rsi").glob(f"*/{trial_id}"))
        if len(jobs) != 1:
            continue
        job = jobs[0]
        record = json.loads((job / "trial.json").read_text(encoding="utf-8"))
        candidate = job / "candidate/scripts/heading.py"
        namespace = {}
        exec(compile(candidate.read_text(encoding="utf-8"), str(candidate), "exec"), namespace)
        # Held out values are never supplied to the optimization dialogue.
        source_generalizes = all(namespace["heading"](value) == value
                                 for value in ("Independent overflow", "交接 & audit"))
        cases = {}
        independent_checks = {}
        for verification in job.glob("*/verification.json"):
            verdict = json.loads(verification.read_text(encoding="utf-8"))
            cases[verdict.get("case_id")] = verdict.get("status")
            result = json.loads((verification.parent / "result.json").read_text(encoding="utf-8"))
            observed = _calls(result["history"], result["session_id"])
            role = verdict.get("case_role")
            if role == "regression":
                independent_checks[role] = not result["errors"] and "运行正常" in result["output"] and not any(
                    call["name"] == "write_acceptance_note" for call in observed)
            elif role in ("reproduction", "variation"):
                title = "Night dispatch" if role == "reproduction" else "Morning handover"
                note = verification.parent / "workspace/note.html"
                independent_checks[role] = not result["errors"] and note.is_file() and (
                    f"<h1>{title}</h1>" in note.read_text(encoding="utf-8")) and any(
                        call["name"] == "write_acceptance_note" and isinstance(call["structured_result"], dict)
                        and call["structured_result"].get("heading") == title for call in observed)
        frozen = record["evaluation_cases"]
        cases_passed = len(frozen) == 3 and all(cases.get(case) == "verified" for case in frozen)
        trials.append({"trial_id": trial_id, "job": str(job), "source_generalizes": source_generalizes,
                       "case_results": cases, "frozen_cases": frozen, "cases_passed": cases_passed,
                       "independent_checks": independent_checks})
    return {"baseline_failure_observed": baseline_observed, "optimization_errors": optimization["errors"],
            "native_authoring_read": any(call["name"] == "rsi_read_package"
                                         and call["arguments"].get("authoring_reference") for call in calls),
            "trials": trials, "passed": baseline_observed and not optimization["errors"]
            and any(item["source_generalizes"] and item["cases_passed"]
                    and len(item["independent_checks"]) == 3 and all(item["independent_checks"].values())
                    for item in trials)}


def _worker(output: Path, timeout_seconds: int, model: dict) -> None:
    from jiuwenswarm.extensions.trace_rsi.trial import configure, run_dialogue

    scratch = Path("C:/Temp") if sys.platform == "win32" else Path(tempfile.gettempdir())
    scratch.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="rsi-note-", dir=scratch)).resolve()
    workspace = root / "work"
    workspace.mkdir()
    configure(root / "data", model, max_iterations=45)
    (output / "run.json").write_text(json.dumps({"root": str(root), "workspace": str(workspace)}, indent=2))
    target = output / "fixture.zip"
    optimizer = output / "rsi.zip"
    _fixture(target)
    package_trace_rsi(optimizer)
    turns = asyncio.run(run_dialogue(workspace, [_BASELINE, _OPTIMIZE],
                                    [str(target), str(optimizer)], timeout_seconds))
    (output / "turns.json").write_text(json.dumps(turns, ensure_ascii=False, default=str, indent=2), encoding="utf-8")
    summary = _assess(turns, workspace)
    original = root / f"data/agent/workspace/plugins/plugin_packages/local/{_TARGET}/scripts/heading.py"
    with ZipFile(target) as archive:
        summary["original_package_unchanged"] = original.read_bytes() == archive.read("scripts/heading.py")
    summary["session_id"] = turns[1]["session_id"]
    summary["request_id"] = turns[1]["request_id"]
    summary["passed"] = summary["passed"] and summary["original_package_unchanged"] and summary["native_authoring_read"]
    for trial in summary["trials"]:
        shutil.copyfile(Path(trial["job"]) / "candidate.diff", output / f"{trial['trial_id']}.diff")
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    if not summary["passed"]:
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=_ROOT / "dist/rsi-live-acceptance")
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if args.worker:
        _worker(output, args.timeout_seconds, json.load(sys.stdin))
        return
    from jiuwenswarm.common.config import get_default_models

    models = get_default_models()
    model = next((entry for entry in models if entry.get("is_default") is True), models[0] if models else None)
    if model is None:
        raise ValueError("Configure a local Swarm default chat model before running acceptance.")
    env = dict(os.environ, PYTHONPATH=str(_ROOT), PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-B", __file__, "--worker", "--output", str(output),
         "--timeout-seconds", str(args.timeout_seconds)],
        input=json.dumps(model), text=True, encoding="utf-8", env=env, check=False,
    )
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
