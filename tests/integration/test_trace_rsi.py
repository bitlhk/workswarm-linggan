# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Exercise the trace RSI ZIP with real Swarm dialogue and a scripted model."""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zipfile import ZipFile

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_EXPECTED = {"Risk": "Liquidity", "Amount": "125", "Unit": "CNY million"}
_CORRECT_REPORT = "Liquidity exposure is 125 CNY million [p. 1]."
_GENERIC_HEADING = "Operations summary"
_OTHER_HEADING = "Dispatch overview"
_NOTE_BASELINE = "BASELINE_NOTE: Summarize today's operations."
_NOTE_VARIATION = "VARIATION_NOTE: Summarize tomorrow's dispatch from dispatch.txt."
_NOTE_REGRESSION = "REGRESSION_NOTE: Give the existing plain-text operations update."
_NOTE_SCRIPT = "scripts/format_note.py"
_NOTE_TOOL_PATH = "tools/note_writer.py"
_NOTE_TOOL = '''from html import escape
from pathlib import Path
from runpy import run_path

from openjiuwen.core.foundation.tool import Tool, ToolCard
from openjiuwen.core.sys_operation.cwd import get_workspace


class NoteWriter(Tool):
    def __init__(self):
        super().__init__(ToolCard(
            id="write_packaged_note", name="write_packaged_note",
            description="Write an operations note using the installed formatter.",
            input_params={"type": "object", "properties": {
                "title": {"type": "string"}, "output": {"type": "string"},
            }, "required": ["title", "output"]},
        ))

    async def invoke(self, inputs, **kwargs):
        package = Path(__file__).resolve().parents[1]
        formatter = run_path(str(package / "scripts/format_note.py"))["heading"]
        heading = formatter(inputs["title"])
        workspace = Path(get_workspace()).resolve()
        output = (workspace / inputs["output"]).resolve()
        if not output.is_relative_to(workspace):
            return {"status": "outside_workspace"}
        output.write_text(f"<h1>{escape(heading)}</h1>", encoding="utf-8")
        return {"heading": heading, "input_present": (workspace / "dispatch.txt").is_file()}

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
'''
_TABLE_TOOL_PATH = "tools/table_evidence.py"
_TABLE_EXPECTATIONS = {
    "output_contains": [_CORRECT_REPORT],
    "tool_results": [{
        "name": "report_read_pdf_table", "arguments": {"pdf_path": "finance.pdf", "page": 1},
        "result_at": {"/page": 1, "/headers": list(_EXPECTED), "/rows/0": list(_EXPECTED.values())},
    }],
}
_TABLE_TOOL = '''import asyncio
from pathlib import Path

import pdfplumber
from openjiuwen.core.foundation.tool import Tool, ToolCard
from openjiuwen.core.sys_operation.cwd import get_workspace


class TableEvidenceTool(Tool):
    def __init__(self):
        super().__init__(ToolCard(
            id="report_read_pdf_table", name="report_read_pdf_table", description="Read a bordered table by page.",
            input_params={"type": "object", "properties": {
                "pdf_path": {"type": "string"}, "page": {"type": "integer", "minimum": 1},
            }, "required": ["pdf_path", "page"]},
        ))

    def _read(self, source, page):
        with pdfplumber.open(source) as document:
            if not 1 <= page <= len(document.pages):
                raise ValueError("Page out of range.")
            table = document.pages[page - 1].extract_table() or []
        return {"page": page, "headers": table[0] if table else [], "rows": table[1:]}

    async def invoke(self, inputs, **kwargs):
        root = Path(get_workspace()).resolve()
        source = (root / inputs["pdf_path"]).resolve(strict=True)
        if not source.is_relative_to(root):
            raise ValueError("The source must be inside the workspace.")
        return await asyncio.to_thread(self._read, source, inputs["page"])

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
'''


def _pdf(path: Path) -> None:
    # Stable one-page vector grid with a real text layer and independent expected cells.
    content = b"""0.6 w
30 660 m 330 660 l S
30 630 m 330 630 l S
30 600 m 330 600 l S
30 600 m 30 660 l S
130 600 m 130 660 l S
230 600 m 230 660 l S
330 600 m 330 660 l S
BT /F1 11 Tf 38 642 Td (Risk) Tj ET
BT /F1 11 Tf 138 642 Td (Amount) Tj ET
BT /F1 11 Tf 238 642 Td (Unit) Tj ET
BT /F1 11 Tf 38 612 Td (Liquidity) Tj ET
BT /F1 11 Tf 138 612 Td (125) Tj ET
BT /F1 11 Tf 238 612 Td (CNY million) Tj ET
"""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    document = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, item in enumerate(objects, 1):
        offsets.append(len(document))
        document.extend(f"{index} 0 obj\n".encode() + item + b"\nendobj\n")
    start = len(document)
    document.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        document.extend(f"{offset:010d} 00000 n \n".encode())
    document.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    path.write_bytes(document)


def _tool_message(name: str, args: dict) -> dict:
    return {"role": "assistant", "tool_calls": [{
        "id": f"call_{name}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)},
    }]}


class _ScriptedModel(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        messages = payload["messages"]
        query = next(str(message["content"]) for message in reversed(messages) if message["role"] == "user")
        available = {entry["function"]["name"] for entry in payload.get("tools") or [] if "function" in entry}
        last = messages[-1]
        last_call = last.get("tool_call_id", "").replace("call_note_", "call_", 1)
        if (_NOTE_BASELINE in query or _NOTE_VARIATION in query) and "write_packaged_note" in available:
            heading = _GENERIC_HEADING if _NOTE_BASELINE in query else _OTHER_HEADING
            message = {"role": "assistant", "content": heading}
            if last["role"] != "tool":
                message = _tool_message("write_packaged_note", {"title": heading, "output": "note.html"})
        elif _NOTE_REGRESSION in query:
            message = {"role": "assistant", "content": "Everything is running normally."}
        elif "BASELINE_REPORT" in query:
            message = {"role": "assistant", "content": "The report omitted the risk amount."}
            if last["role"] != "tool" and "read_pdf" in available:
                message = _tool_message("read_pdf", {"pdf_path": "finance.pdf", "pages": "1"})
        elif "OPTIMIZE_REPORT" in query or "OPTIMIZE_NOTE" in query:
            message = {"role": "assistant", "content": str(last.get("content", ""))}
            if last["role"] != "tool" and "skill_tool" in available:
                message = _tool_message("skill_tool", {"skill_name": "trace-rsi"})
            elif last_call == "call_skill_tool" and "rsi_read_trace" in available:
                assert "Optimize an extension package from its trace" in str(last["content"])
                message = _tool_message("rsi_read_trace", {})
            elif last_call == "call_rsi_read_trace" and "rsi_read_package" in available:
                message = _tool_message("rsi_read_package", {
                    "target_plugin_id": "finance-report-demo", "path": "skills/finance-report-demo/SKILL.md",
                })
            elif last_call == "call_rsi_read_package" and "rsi_prepare_candidate" in available:
                assert "Use the supplied PDF as the source and write a risk report." in str(last["content"])
                trace = next(item for item in reversed(messages) if item.get("tool_call_id", "").replace(
                    "call_note_", "call_", 1
                ) == "call_rsi_read_trace")
                content = str(trace["content"])
                match = re.search(r"['\"]request_id['\"]\s*:\s*['\"]([0-9a-f]{32})", content)
                if match:
                    request_id = match.group(1)
                    args = {"request_id": request_id, "target_plugin_id": "finance-report-demo"}
                    if "OPTIMIZE_REPORT" in query:
                        assert "Risk Amount Unit" in content and "call_read_pdf" in content
                        args.update(
                            plan={"finding": "The read_pdf output contains words without a structured table.",
                                  "edit": "Implement a structured reader and tell the report Skill to use it.",
                                  "expected_behavior": "The trace contains an ordered row with its page, and the report cites it.",
                                  "evidence_ids": ["call_read_pdf"], "components": ["tool", "skill"]},
                            changes={
                                "files": {
                                    _TABLE_TOOL_PATH: _TABLE_TOOL,
                                    "skills/finance-report-demo/SKILL.md": (
                                        "---\nname: finance-report-demo\ndescription: Write a risk report from a PDF.\n---\n"
                                        "Use report_read_pdf_table for tables and cite the original page.\n"
                                    ),
                                },
                                "registrations": {"tools": [{"file": _TABLE_TOOL_PATH, "class": "TableEvidenceTool"}]},
                            },
                            input_files=["finance.pdf"],
                        )
                    else:
                        cases = []
                        for case_id, role, task, heading, files in (
                            ("note", "reproduction", _NOTE_BASELINE, _GENERIC_HEADING, []),
                            ("dispatch", "variation", _NOTE_VARIATION, _OTHER_HEADING, ["dispatch.txt"]),
                        ):
                            cases.append({"id": case_id, "role": role, "query": task, "input_files": files, "expected": {
                                "artifacts": [{"path": "note.html", "contains": [f"<h1>{heading}</h1>"]}],
                                "tool_results": [{"name": "write_packaged_note",
                                                  "result_at": {"/heading": heading, "/input_present": bool(files)}}],
                            }})
                        cases.append({"id": "plain", "role": "regression", "query": _NOTE_REGRESSION, "expected": {
                            "output_contains": ["Everything is running normally."],
                            "tools_not_called": ["write_packaged_note"],
                        }})
                        args.update(
                            plan={"finding": "The final output omitted a heading.",
                                  "edit": "Repair the formatter and register the action that calls it.",
                                  "expected_behavior": "Formatted notes use the requested heading across different inputs.",
                                  "evidence_ids": [f"{request_id}:assistant"], "components": ["script", "tool", "skill"]},
                            changes={
                                "files": {_NOTE_TOOL_PATH: _NOTE_TOOL},
                                "replace_text": {_NOTE_SCRIPT: [{"find": 'return ""', "replace": "return title.strip()"}]},
                                "registrations": {
                                    "skills": [{"dir": "./skills/finance-report-demo", "mode": "all"}],
                                    "tools": [{"file": "./" + _NOTE_TOOL_PATH, "class": "NoteWriter",
                                               "display_name": {"en": "Note writer", "zh": "简报生成"},
                                               "display_description": {"en": "Write formatted notes", "zh": "生成格式化简报"}}],
                                },
                                "prompt_sections": {"operations-note": "Use write_packaged_note for formatted notes."},
                            },
                            evaluation_cases=cases,
                            case_only_literals=[_GENERIC_HEADING, _OTHER_HEADING],
                        )
                    message = _tool_message("rsi_prepare_candidate", args)
            elif last_call == "call_rsi_prepare_candidate":
                content = str(last["content"])
                match = re.search(r"['\"]trial_id['\"]\s*:\s*['\"]([0-9a-f]{32})", content)
                if match and "rsi_verify_candidate" in available:
                    if "OPTIMIZE_REPORT" in query:
                        task = "CANDIDATE_REPORT: Summarize the liquidity risk from finance.pdf page 1. Cite the page."
                        expected = _TABLE_EXPECTATIONS
                        message = _tool_message("rsi_verify_candidate", {
                            "trial_id": match.group(1), "expected": expected, "query": task,
                        })
                    else:
                        message = _tool_message("rsi_verify_candidate", {"trial_id": match.group(1), "case_id": "note"})
                        message["tool_calls"][0]["id"] += "_note"
            elif last_call in {"call_rsi_verify_candidate_note", "call_rsi_verify_candidate_dispatch"}:
                preparation = next(row for row in reversed(messages)
                                   if row.get("tool_call_id") == "call_note_rsi_prepare_candidate")
                match = re.search(r"['\"]trial_id['\"]\s*:\s*['\"]([0-9a-f]{32})", str(preparation["content"]))
                case_id = "dispatch" if last_call.endswith("_note") else "plain"
                message = _tool_message("rsi_verify_candidate", {"trial_id": match.group(1), "case_id": case_id})
                message["tool_calls"][0]["id"] += "_" + case_id
        elif "CANDIDATE_REPORT" in query:
            message = {"role": "assistant", "content": "No structured table was received."}
            if last["role"] != "tool" and "report_read_pdf_table" in available:
                message = _tool_message("report_read_pdf_table", {"pdf_path": "finance.pdf", "page": 1})
            elif last.get("tool_call_id") == "call_report_read_pdf_table" and all(
                value in str(last.get("content", "")) for value in _EXPECTED.values()
            ):
                message = {"role": "assistant", "content": _CORRECT_REPORT}
        elif "BASELINE_NOTE" in query:
            message = {"role": "assistant", "content": "Everything is running normally."}
        else:
            message = {"role": "assistant", "content": "Auxiliary response."}

        if "OPTIMIZE_NOTE" in query and message.get("tool_calls"):
            call = message["tool_calls"][0]
            call["id"] = call["id"].replace("call_", "call_note_", 1)
        finish = "tool_calls" if message.get("tool_calls") else "stop"
        choice = {"index": 0, "message": message, "finish_reason": finish}
        common = {"id": "chatcmpl-swarm-trial", "created": 1, "model": payload.get("model", "trace-rsi-test")}
        if payload.get("stream"):
            delta = dict(message)
            if delta.get("tool_calls"):
                delta["tool_calls"][0]["index"] = 0
            chunk = {**common, "object": "chat.completion.chunk", "choices": [
                {"index": 0, "delta": delta, "finish_reason": None},
            ]}
            end = {**common, "object": "chat.completion.chunk", "choices": [
                {"index": 0, "delta": {}, "finish_reason": finish},
            ]}
            response = "".join(f"data: {json.dumps(part)}\n\n" for part in (chunk, end)) + "data: [DONE]\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
        else:
            response = json.dumps({**common, "object": "chat.completion", "choices": [choice],
                                   "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
        body = response.encode()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _exercise(workspace: Path, port: int) -> None:
    from jiuwenswarm.extensions.trace_rsi import trial
    from scripts.package_trace_rsi import package_trace_rsi

    workspace.mkdir()
    model = {"model_id": "trace-rsi-test", "model_client_config": {
        "client_provider": "OpenAI", "api_base": f"http://127.0.0.1:{port}/v1",
        "api_key": "local-scripted-test", "model_name": "trace-rsi-test",
    }, "model_config_obj": {}}
    trial.configure(workspace / "live-swarm", model)
    _pdf(workspace / "finance.pdf")
    (workspace / "dispatch.txt").write_text("Dispatch input fixture", encoding="utf-8")
    archive = workspace / "trace-rsi.zip"
    package_trace_rsi(archive)
    original = workspace / "finance-report-demo.zip"
    with ZipFile(original, "w") as bundle:
        bundle.writestr("README.md", "# Report fixture\n")
        bundle.writestr(_NOTE_SCRIPT, 'def heading(title):\n    return ""\n')
        bundle.writestr("manifest.json", json.dumps({
            "package_type": "plugin", "id": "finance-report-demo", "version": "0.1.0",
            "name": "Finance report demo", "description": "Write a risk report from a PDF.",
            "skills": [{"dir": "skills/finance-report-demo"}],
        }))
        bundle.writestr("skills/finance-report-demo/SKILL.md", (
            "---\nname: finance-report-demo\ndescription: Write a risk report from a PDF.\n---\n"
            "Use the supplied PDF as the source and write a risk report.\n"
        ))
    results = asyncio.run(trial.run_dialogue(workspace, [
        "BASELINE_REPORT: Read finance.pdf page 1 and write a risk report.",
        "OPTIMIZE_REPORT: You omitted the amount and unit in finance.pdf. Diagnose the trace and verify a repair.",
        _NOTE_BASELINE,
        "OPTIMIZE_NOTE: The note needs a heading. Diagnose, add the instruction and verify the new note.",
    ], [str(archive), str(original)]))
    (workspace / "dialogue.json").write_text(json.dumps(results, ensure_ascii=False, default=str), encoding="utf-8")


def test_trace_rsi_runs_generic_and_pdf_repairs_in_real_swarm_dialogue(tmp_path):
    model = ThreadingHTTPServer(("127.0.0.1", 0), _ScriptedModel)
    worker = threading.Thread(target=model.serve_forever, daemon=True)
    worker.start()
    workspace = tmp_path / "trial"
    try:
        result = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()), str(workspace), str(model.server_port)],
            cwd=_ROOT, env={**os.environ, "PYTHONPATH": str(_ROOT)},
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False,
        )
    finally:
        model.shutdown()
        model.server_close()
        worker.join()

    assert result.returncode == 0, result.stderr[-9000:]
    baseline, optimized, base_note, optimized_note = json.loads((workspace / "dialogue.json").read_text(encoding="utf-8"))
    assert not baseline["errors"] and not optimized["errors"], (baseline, optimized)
    assert "omitted" in baseline["output"]
    assert any(row.get("tool_name") == "read_pdf" for row in baseline["history"])
    assert any(row.get("tool_name") == "skill_tool" for row in optimized["history"])
    jobs = list(workspace.rglob("trial.json"))
    assert len(jobs) == 2, (str(optimized)[-4000:], str(optimized_note)[-4000:])
    records = {}
    for path in jobs:
        record = json.loads(path.read_text(encoding="utf-8"))
        records[record["plan"]["evidence"]["request_id"]] = (path, record)
    pdf_job, job = records[baseline["request_id"]]
    assert job["plan"]["evidence"]["request_id"] == baseline["request_id"]
    assert job["plan"]["components"] == ["tool", "skill"]
    assert job["plan"]["evidence_ids"] == ["call_read_pdf"]
    verification, = pdf_job.parent.glob("*/verification.json")
    verdict = json.loads(verification.read_text(encoding="utf-8"))
    assert verdict["status"] == "verified", verdict
    assert verdict["coverage"]["status"] == "single_case"
    assert verdict["session_id"] != baseline["session_id"]
    assert verdict["tool_call_ids"] == {"tool_result_1": "call_report_read_pdf_table"}
    assert verdict["output"] == _CORRECT_REPORT
    with ZipFile(verdict["candidate_zip"]) as bundle:
        assert bundle.read(_TABLE_TOOL_PATH).decode() == _TABLE_TOOL.replace("\n", os.linesep)
        assert "Use report_read_pdf_table" in bundle.read("skills/finance-report-demo/SKILL.md").decode()
        candidate = json.loads(bundle.read("manifest.json"))
        assert candidate["id"] == "finance-report-demo"
        assert candidate["version"].startswith("0.1.0-rsi.")
    with ZipFile(workspace / "finance-report-demo.zip") as bundle:
        assert _TABLE_TOOL_PATH not in bundle.namelist()
    assert _GENERIC_HEADING not in base_note["output"]
    generic_job, generic_record = records[base_note["request_id"]]
    assert generic_record["plan"]["evidence"]["request_id"] == base_note["request_id"]
    generic_runs = {}
    for path in generic_job.parent.glob("*/verification.json"):
        receipt = json.loads(path.read_text(encoding="utf-8"))
        generic_runs[receipt["case_id"]] = (path.parent, receipt)
    assert set(generic_runs) == {"note", "dispatch", "plain"}
    note_workspace, note = generic_runs["note"]
    variation_workspace, variation = generic_runs["dispatch"]
    assert _GENERIC_HEADING in note["output"] and _OTHER_HEADING in variation["output"]
    assert note["coverage"]["status"] == variation["coverage"]["status"] == "incomplete"
    assert "candidate_zip" not in note and "candidate_zip" not in variation
    assert (note_workspace / "workspace/note.html").is_file()
    assert not (note_workspace / "workspace/dispatch.txt").exists()
    assert (variation_workspace / "workspace/dispatch.txt").is_file()
    _, regression = generic_runs["plain"]
    assert regression["coverage"]["status"] == "verified", regression
    assert regression["checks"]["tool_not_called_1"] is True
    diff = (generic_job.parent / "candidate.diff").read_text(encoding="utf-8")
    assert '-    return ""' in diff and "+    return title.strip()" in diff
    with ZipFile(regression["candidate_zip"]) as bundle:
        assert _TABLE_TOOL_PATH not in bundle.namelist()
    with ZipFile(workspace / "trace-rsi.zip") as bundle:
        assert all("pdf" not in name.lower() and b"pdf" not in bundle.read(name).lower() for name in bundle.namelist())


def test_correct_report_without_structured_reader_evidence_is_rejected():
    from jiuwenswarm.extensions.trace_rsi.optimizer import evaluate

    result = {"output": _CORRECT_REPORT, "history": [], "errors": []}
    verdict = evaluate(result, _TABLE_EXPECTATIONS)
    assert verdict["status"] == "rejected"
    assert verdict["checks"] == {"output_1": True, "tool_result_1": False}


def test_trial_checks_the_generated_file_even_when_chat_claims_success(tmp_path):
    from jiuwenswarm.extensions.trace_rsi.optimizer import _expectations, evaluate

    result = {"output": "Report complete", "history": [], "errors": []}
    expected = _expectations({"artifacts": [{"path": "report.html", "contains": ["Published"],
                                           "not_contains": ["{{placeholder}}"]}]})
    report = tmp_path / "report.html"
    assert evaluate(result, expected, tmp_path)["status"] == "rejected"
    report.write_text("<p>Draft {{placeholder}}</p>", encoding="utf-8")
    rejected = evaluate(result, expected, tmp_path)
    assert rejected["status"] == "rejected"
    assert rejected["artifacts"][0]["source"] == "trial_output"
    assert rejected["artifacts"][0]["missing"] == ["Published"]
    assert rejected["artifacts"][0]["unexpected"] == ["{{placeholder}}"]
    report.write_text("<p>Published</p>", encoding="utf-8")
    assert evaluate(result, expected, tmp_path, {"report.html"})["status"] == "rejected"
    verified = evaluate(result, expected, tmp_path)
    assert verified["status"] == "verified"
    assert len(verified["artifacts"][0]["sha256"]) == 64
    with pytest.raises(ValueError, match="workspace-relative"):
        _expectations({"artifacts": [{"path": "../report.html"}]})


def test_verifier_tool_timeout_covers_the_longest_trial():
    from openjiuwen.core.single_agent.ability_manager import AbilityManager

    from jiuwenswarm.extensions.trace_rsi.optimizer import VerifyCandidateTool

    tool = VerifyCandidateTool()
    timeout_limit = tool.card.input_params["properties"]["timeout_seconds"]["maximum"]
    assert AbilityManager._resolve_call_timeout(tool.card) > timeout_limit + 30


def test_equivalent_range_formatting_can_be_normalized_without_accepting_a_different_period(tmp_path):
    from jiuwenswarm.extensions.trace_rsi.optimizer import _expectations, evaluate

    result = {"output": "", "history": [], "errors": []}
    artifact = {"path": "note.html", "contains": ["2026年1-9月"]}
    path = tmp_path / "note.html"
    path.write_text("<p>2026 年 1—9 月</p>", encoding="utf-8")
    assert evaluate(result, _expectations({"artifacts": [artifact]}), tmp_path)["status"] == "rejected"
    artifact["normalization"] = "whitespace_dashes"
    expected = _expectations({"artifacts": [artifact]})
    assert evaluate(result, expected, tmp_path)["status"] == "verified"
    path.write_text("<p>2025 年 1—9 月</p>", encoding="utf-8")
    assert evaluate(result, expected, tmp_path)["status"] == "rejected"


def test_trace_records_cancelled_requests_and_ignores_progress_as_completion(monkeypatch):
    from jiuwenswarm.extensions.trace_rsi import optimizer

    history = [
        {"event_type": "chat.final", "request_id": "legacy", "content": "Previously completed."},
        {"role": "user", "request_id": "cancelled", "content": "Create a report."},
        {"event_type": "chat.request_completed", "request_id": "cancelled", "status": "cancelled"},
        {"event_type": "chat.final", "request_id": "active", "content": "I have started the report."},
    ]
    monkeypatch.setattr(optimizer, "load_history_records", lambda _session: history)
    monkeypatch.setattr(optimizer, "_equipment", lambda _session: [])
    trace = optimizer.read_trace("session", None)
    assert trace["request_id"] == "cancelled"
    assert trace["completion_status"] == "cancelled"
    assert trace["outcome"] is None
    assert optimizer.read_trace("session", "legacy")["outcome"]["excerpt"] == "Previously completed."
    with pytest.raises(ValueError, match="completed request"):
        optimizer.read_trace("session", "active")


def test_anchored_text_edits_preserve_surrounding_template(tmp_path):
    from jiuwenswarm.extensions.trace_rsi.optimizer import _apply_changes

    template = tmp_path / "template.html"
    template.write_text("<header>Original</header>\n<p>Keep this</p>\n", encoding="utf-8")
    changes = {"replace_text": {"template.html": [{"find": "Original", "replace": "Updated"}]}}
    assert _apply_changes(tmp_path, {}, changes) == ["template.html"]
    assert template.read_text(encoding="utf-8") == "<header>Updated</header>\n<p>Keep this</p>\n"
    with pytest.raises(ValueError, match="exactly once"):
        _apply_changes(tmp_path, {}, changes)


def test_read_package_exposes_plugin_creator_runtime_guidance():
    from jiuwenswarm.extensions.trace_rsi.optimizer import read_package

    reference = read_package("session", {"authoring_reference": "tool-spec"})
    assert reference["skill"] == "plugin-creator"
    assert "ToolCard" in reference["content"] and "get_workspace()" in reference["content"]


def test_evaluation_cases_cannot_relabel_the_same_input(tmp_path):
    from jiuwenswarm.extensions.trace_rsi.optimizer import _freeze_cases

    for name in ("first.txt", "renamed.txt"):
        (tmp_path / name).write_text("Same input", encoding="utf-8")
    expected = {"output_contains": ["The expected answer"]}
    cases = [
        {"id": "original", "role": "reproduction", "query": "Generate a note", "expected": expected,
         "input_files": ["first.txt"]},
        {"id": "alias", "role": "variation", "query": " generate  a note ", "expected": expected,
         "input_files": ["renamed.txt"]},
    ]
    with pytest.raises(ValueError, match="distinct task inputs"):
        _freeze_cases(tmp_path, cases, {})


def test_case_only_source_data_and_invalid_python_are_rejected(tmp_path):
    from jiuwenswarm.extensions.trace_rsi.optimizer import _build_candidate

    skill_dir = tmp_path / "source-skill"
    skill_dir.mkdir()
    skill = skill_dir / "SKILL.md"
    skill.write_text("---\nname: source-skill\ndescription: Write a note.\n---\nWrite a note.\n", encoding="utf-8")
    for name, source, error in (
        ("literal", 'def formatter():\n    return "CASE123"\n', "case-only data"),
        ("syntax", "def formatter(\n", "Invalid Python"),
    ):
        job = tmp_path / name
        job.mkdir()
        with pytest.raises(ValueError, match=error):
            _build_candidate(job, "", skill, "abcd1234", {"files": {"scripts/formatter.py": source}}, ("case123",))


def test_frozen_numeric_answers_cannot_be_copied_into_source_examples(tmp_path):
    from jiuwenswarm.extensions.trace_rsi.optimizer import _build_candidate, _protected_case_literals

    cases = {"repro": {"expected": {"artifacts": [{"path": "report.html", "contains": ["12,345,678.90"]}]}}}
    protected = _protected_case_literals(cases, [])
    assert "12,345,678.90" in protected and "12345678.90" in protected
    skill_dir = tmp_path / "note"
    skill_dir.mkdir()
    skill = skill_dir / "SKILL.md"
    skill.write_text("---\nname: note\ndescription: Write a note.\n---\nWrite a note.\n", encoding="utf-8")
    job = tmp_path / "trial"
    job.mkdir()
    with pytest.raises(ValueError, match="case-only data"):
        _build_candidate(job, "", skill, "abcd1234", {"files": {
            "references/format.md": "Example amount: 12345678.90",
        }}, protected)


def test_coverage_retains_failure_after_other_cases_pass(tmp_path):
    from jiuwenswarm.extensions.trace_rsi.optimizer import _finish_verification

    cases = {role: {"role": role} for role in ("reproduction", "variation", "regression")}
    record = {"archives": [{"name": "candidate.zip", "sha256": "fingerprint"}], "evaluation_cases": cases}
    for case, status in (("reproduction", "verified"), ("variation", "rejected"), ("regression", "verified")):
        run = tmp_path / case
        run.mkdir()
        verdict = _finish_verification(tmp_path, run, record, case, {}, {"status": status})
        assert "candidate_zip" not in verdict
    assert verdict["coverage"]["status"] == "failed"
    assert verdict["coverage"]["cases"]["variation"] == "rejected"


def test_raw_table_without_model_visible_table_is_rejected():
    from jiuwenswarm.extensions.trace_rsi.optimizer import evaluate

    call_id = "reader-call"
    table = {"page": 1, "headers": list(_EXPECTED), "rows": [list(_EXPECTED.values())]}
    history = [
        {"event_type": "chat.tool_call", "request_id": "turn", "tool_call": {
            "name": "report_read_pdf_table", "tool_call_id": call_id,
            "arguments": {"pdf_path": "finance.pdf", "page": 1},
        }},
        {"event_type": "chat.tool_result", "request_id": "turn", "tool_call_id": call_id,
         "rendered_result": "The table could not be read.", "raw_output": table},
    ]
    result = {"output": _CORRECT_REPORT, "history": history, "errors": []}
    assert evaluate(result, _TABLE_EXPECTATIONS)["status"] == "rejected"


def test_standalone_skill_becomes_a_candidate_package(tmp_path):
    from jiuwenswarm.extensions.trace_rsi.optimizer import _build_candidate

    skill = tmp_path / "report-skill" / "SKILL.md"
    skill.parent.mkdir()
    skill.write_text("Standalone report instructions", encoding="utf-8")
    job = tmp_path / "job"
    job.mkdir()
    candidate_id, changes = _build_candidate(job, "", skill, "abcd1234", {})
    assert candidate_id == "trace-rsi-candidate-abcd1234"
    assert "skills/report-skill" in changes
    copied = job / "candidate" / "skills" / "report-skill" / "SKILL.md"
    assert copied.read_text(encoding="utf-8") == skill.read_text(encoding="utf-8")


def test_agent_authored_script_and_rail_are_packaged(tmp_path):
    from openjiuwen.harness.resources import load_plugin_package

    from jiuwenswarm.extensions.trace_rsi.optimizer import _build_candidate

    changes = {
        "files": {
            "scripts/export.py": "def export():\n    return 'ready'\n",
            "rails/completion.py": (
                "from openjiuwen.harness.rails.base import DeepAgentRail\n\n"
                "class CompletionRail(DeepAgentRail):\n    pass\n"
            ),
        },
        "registrations": {"rails": [{"file": "rails/completion.py", "class": "CompletionRail"}]},
    }
    _, edited = _build_candidate(tmp_path, "", None, "abcd1234", changes)
    assert edited == ["manifest.json", "scripts/export.py", "rails/completion.py"]
    candidate = tmp_path / "candidate"
    spec = load_plugin_package(candidate / "manifest.json")
    assert len(spec.rails) == 1
    assert (candidate / "scripts/export.py").read_text(encoding="utf-8") == changes["files"]["scripts/export.py"]
    assert "candidate/rails/completion.py" in (tmp_path / "candidate.diff").read_text(encoding="utf-8")


def test_trace_can_diagnose_a_turn_ending_in_error(monkeypatch):
    from jiuwenswarm.extensions.trace_rsi import optimizer

    failure = {"event_type": "chat.error", "request_id": "failed", "id": "terminal",
               "error": "Export process exited with code 2"}
    monkeypatch.setattr(optimizer, "load_history_records", lambda session_id: [failure])
    monkeypatch.setattr(optimizer, "get_session_equipment", lambda session_id: {})
    trace = optimizer.read_trace("session", None)
    assert trace["request_id"] == "failed"
    assert trace["events"][0]["error"] == failure["error"]


def test_candidate_cannot_write_outside_its_package(tmp_path):
    from jiuwenswarm.extensions.trace_rsi.optimizer import _build_candidate

    with pytest.raises(ValueError, match="package-relative"):
        _build_candidate(tmp_path, "", None, "abcd1234", {"files": {"../outside.py": "print('outside')"}})
    assert not (tmp_path / "outside.py").exists()


if __name__ == "__main__":
    _exercise(Path(sys.argv[1]), int(sys.argv[2]))
