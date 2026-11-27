# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Read Swarm evidence, stage package changes, and verify a candidate conversation."""

from __future__ import annotations

import ast
import asyncio
import difflib
import hashlib
import json
import os
import re
import shutil
import sys
import time
import uuid
from importlib.resources import files as resource_files
from pathlib import Path, PurePosixPath
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from openjiuwen.core.foundation.tool import Tool, ToolCard
from openjiuwen.core.kv_cache import resolve_session_lineage
from openjiuwen.core.session import get_current_session
from openjiuwen.core.sys_operation.cwd import get_workspace
from openjiuwen.harness.resources import load_plugin_package

from jiuwenswarm.common.config import get_default_models
from jiuwenswarm.runtime.events import TERMINAL_ERROR_EVENT_TYPES
from jiuwenswarm.server.runtime import extension_package_manager as catalog
from jiuwenswarm.server.runtime.session.history_artifacts import read_artifact_chunk
from jiuwenswarm.server.runtime.session.session_history import load_history_records
from jiuwenswarm.server.runtime.session.session_metadata import get_session_equipment

_PACKAGE = Path(__file__).resolve().parent
_OPTIMIZER = "trace-rsi"
_COMPONENTS = {"prompt", "skill", "script", "tool", "rail"}
_CASE_ROLES = {"reproduction", "variation", "regression"}
_AUTHORING_REFERENCES = {
    "workflow": "SKILL.md",
    **{name: f"references/{name}.md" for name in (
        "fill-package", "manifest-spec", "skill-spec", "tool-spec", "rail-spec", "code-quality",
    )},
}
_SOURCE_SUFFIXES = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".py", ".sh", ".ps1", ".js", ".mjs",
    ".html", ".htm", ".css",
}
_MAX_ARTIFACT_BYTES = 1024 * 1024
_MAX_TRIAL_TIMEOUT_SECONDS = 1200
_PROCESS_GRACE_SECONDS = 90
_VERIFIER_TIMEOUT_SECONDS = _MAX_TRIAL_TIMEOUT_SECONDS + _PROCESS_GRACE_SECONDS + 15
_REQUEST_COMPLETED = "chat.request_completed"
_EVENTS = TERMINAL_ERROR_EVENT_TYPES | {
    "chat.tool_call", "chat.tool_result", "chat.final", "chat.llm_call_start",
    "context.compact_boundary", "context.compact_summary",
}
_MISSING = object()


def _context() -> tuple[str, Path]:
    session_id, _ = resolve_session_lineage(get_current_session())
    workspace = get_workspace()
    if not session_id or not workspace:
        raise ValueError("This tool requires an active Swarm session and a local workspace.")
    return session_id, Path(workspace).resolve(strict=True)


def _workspace_file(workspace: Path, value: str) -> Path:
    if not value.strip():
        raise ValueError("A workspace file is required.")
    path = (workspace / value).resolve(strict=True)
    if not path.is_relative_to(workspace) or not path.is_file():
        raise ValueError("Select a file inside the current workspace.")
    return path


def _directory(workspace: Path, session_id: str) -> Path:
    scope = hashlib.sha256(session_id.encode()).hexdigest()[:24]
    directory = (workspace / ".trace-rsi" / scope).resolve()
    if not directory.is_relative_to(workspace):
        raise ValueError("Trial storage must be inside the current workspace.")
    return directory


def _structured(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        try:
            value = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            return _MISSING
    return value if isinstance(value, (dict, list, str, int, float, bool)) or value is None else _MISSING


def _mapping(value: Any) -> dict[str, Any]:
    value = _structured(value)
    return value if isinstance(value, dict) else {}


def _visible_result(session_id: str, event: dict[str, Any]) -> str:
    ref = _mapping(_mapping(event.get("payload_refs")).get("rendered_result"))
    if ref:
        size = ref.get("bytes")
        if type(size) is not int or not 0 < size <= 256 * 1024:
            return ""
        chunk = read_artifact_chunk(session_id, ref["sha256"], max_bytes=max(4, size))
        return str(chunk["content"]) if chunk["eof"] else ""
    return str(event.get("rendered_result") or "")


def _calls(history: list[dict[str, Any]], session_id: str | None = None) -> list[dict[str, Any]]:
    issued = {}
    completed = []
    for event in history:
        request = event.get("request_id")
        if event.get("event_type") == "chat.tool_call":
            call = _mapping(event.get("tool_call"))
            call_id = call.get("tool_call_id") or call.get("id")
            if request and call_id:
                issued[request, call_id] = call
        elif event.get("event_type") == "chat.tool_result":
            call_id = event.get("tool_call_id")
            call = issued.get((request, call_id))
            if call and not event.get("error") and not event.get("is_error"):
                visible = event.get("rendered_result") or ""
                if session_id is not None:
                    visible = _visible_result(session_id, event)
                completed.append({"name": call.get("name"), "arguments": _mapping(call.get("arguments")),
                                  "tool_call_id": call_id, "visible": visible, "structured_result": _structured(visible)})
    return completed


def _read_turn(session_id: str, request_id: str | None) -> tuple[str, list[dict[str, Any]]]:
    history = load_history_records(session_id)
    terminal_events = TERMINAL_ERROR_EVENT_TYPES | {"chat.final"}

    def has_receipt(event: dict[str, Any]) -> bool:
        return bool(event.get("request_id") and event.get("event_type") == _REQUEST_COMPLETED)

    first_receipt = next((index for index, event in enumerate(history) if has_receipt(event)), len(history))
    candidates = [event["request_id"] for index, event in enumerate(history) if has_receipt(event) or (
        index < first_receipt and event.get("request_id") and event.get("event_type") in terminal_events
    )]
    selected = request_id or (candidates[-1] if candidates else "")
    if not selected or selected not in candidates:
        raise ValueError("Select a completed request in the current session.")
    return selected, [event for event in history if event.get("request_id") == selected]


def _equipment(session_id: str) -> list[str]:
    return [item for item in get_session_equipment(session_id).get("plugin_names", []) if item != _OPTIMIZER]


def read_trace(session_id: str, request_id: str | None, offset: int | None = None) -> dict[str, Any]:
    selected, events = _read_turn(session_id, request_id)
    projected = []
    for event in events:
        kind = event.get("event_type")
        if kind not in _EVENTS and event.get("role") != "user":
            continue
        if kind == "chat.tool_result":
            text = _visible_result(session_id, event)
        else:
            text = str(event.get("content") or "")
        call = _mapping(event.get("tool_call"))
        arguments = call.get("arguments")
        if arguments is not None and not isinstance(arguments, str):
            arguments = json.dumps(arguments, ensure_ascii=False, default=str)
        projected.append({
            "type": kind or event.get("role"),
            "id": event.get("tool_call_id") or call.get("tool_call_id") or call.get("id") or event.get("id"),
            "tool": event.get("tool_name") or call.get("name"), "arguments": arguments[:1200] if arguments else arguments,
            "arguments_truncated": bool(arguments and len(arguments) > 1200),
            "error": str(event.get("error") or "")[:400], "excerpt": text[:1200], "truncated": len(text) > 1200,
        })
    start = 0 if offset is None else offset
    if type(start) is not int or not 0 <= start <= len(projected):
        raise ValueError("Use a valid trace offset.")
    end = min(len(projected), start + 10)
    outcome = next((event for event in reversed(projected) if (
        event["type"] in TERMINAL_ERROR_EVENT_TYPES or event["type"] == "chat.final"
    )), None)
    completion = next((event.get("status") for event in reversed(events)
                       if event.get("event_type") == _REQUEST_COMPLETED), None)
    return {"session_id": session_id, "request_id": selected, "packages": _equipment(session_id),
            "events": projected[start:end], "omitted_events": start + len(projected) - end,
            "outcome": outcome, "completion_status": completion, "start_offset": start,
            "next_offset": end if end < len(projected) else None}


def _file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _archive(source: Path, destination: Path) -> dict[str, str]:
    with ZipFile(destination, "w", ZIP_DEFLATED) as bundle:
        for path in sorted(source.rglob("*")):
            if path.is_symlink():
                raise ValueError("The local prototype requires packages without symbolic links.")
            relative = path.relative_to(source)
            if path.is_file() and "__pycache__" not in relative.parts:
                bundle.write(path, relative.as_posix())
    return {"name": destination.name, "sha256": _file_digest(destination)}


def _package_root(package_id: str) -> Path:
    if not catalog.is_plugin_allowed(package_id):
        raise ValueError(f"The package is not installed: {package_id}")
    root = catalog.resolve_plugin_dir(package_id)
    manifest = catalog.read_package_manifest(root) or {}
    if manifest.get("mcps") or _mapping(manifest.get("metadata")).get("plugin_runtime"):
        raise ValueError(f"This local trial cannot recreate the dependencies of {package_id}.")
    return root


def _relative_source(name: str) -> PurePosixPath:
    if not isinstance(name, str) or any(char in name for char in ("\\", ":", "\0")):
        raise ValueError("Use a package-relative source path with forward slashes.")
    parts = name.split("/")
    if any(not part or part in (".", "..") or part.startswith(".") for part in parts):
        raise ValueError("Use a regular package-relative source path.")
    relative = PurePosixPath(name)
    if relative.suffix.lower() not in _SOURCE_SUFFIXES:
        raise ValueError(f"Unsupported source file type: {name}")
    return relative


def _source_path(root: Path, name: str) -> Path:
    relative = _relative_source(name)
    path = root.joinpath(*relative.parts).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("The source file is outside the package.")
    return path


def read_package(session_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
    reference = inputs.get("authoring_reference")
    if reference is not None:
        if reference not in _AUTHORING_REFERENCES:
            raise ValueError("Select a supported plugin-creator reference.")
        source = resource_files("jiuwenswarm").joinpath(
            "resources", "agent", "workspace", "skills", "plugin-creator", *_AUTHORING_REFERENCES[reference].split("/"),
        )
        return {"skill": "plugin-creator", "reference": reference, "content": source.read_text(encoding="utf-8-sig")}
    selected = _equipment(session_id)
    target = inputs.get("target_plugin_id") or ""
    if not target:
        return {"available_packages": selected}
    if target not in selected:
        raise ValueError("The target package must be selected in the current session.")
    root = _package_root(target)
    name = inputs.get("path")
    if name:
        path = _source_path(root, name)
        if not path.is_file() or path.stat().st_size > 64 * 1024:
            raise ValueError("Select a package source file up to 64 KiB.")
        return {"target_plugin_id": target, "path": name, "content": path.read_text(encoding="utf-8-sig")}
    paths = [path.relative_to(root).as_posix() for path in sorted(root.rglob("*"))
             if path.is_file() and not path.is_symlink() and path.suffix.lower() in _SOURCE_SUFFIXES
             and not any(part.startswith(".") for part in path.relative_to(root).parts)]
    return {"target_plugin_id": target, "manifest": catalog.read_package_manifest(root),
            "files": paths[:150], "omitted_files": max(0, len(paths) - 150),
            "authoring_references": list(_AUTHORING_REFERENCES)}


def _copy_tree(source: Path, destination: Path) -> None:
    if destination.is_relative_to(source) or any(path.is_symlink() for path in source.rglob("*")):
        raise ValueError("The source directory cannot be copied into this candidate.")
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns("__pycache__"))


def _apply_changes(staging: Path, manifest: dict[str, Any], changes: dict[str, Any]) -> list[str]:
    edited = []
    files = _mapping(changes.get("files"))
    for name, edits in _mapping(changes.get("replace_text")).items():
        if name in files or name.casefold() == "manifest.json" or not isinstance(edits, list) or not edits:
            raise ValueError("Supply anchored text edits for an existing source file once.")
        path = _source_path(staging, name)
        content = path.read_text(encoding="utf-8-sig")
        for edit in edits:
            find, replacement = _mapping(edit).get("find"), _mapping(edit).get("replace")
            if not isinstance(find, str) or not find.strip() or not isinstance(replacement, str):
                raise ValueError("Each text edit requires nonempty find text and replacement text.")
            if content.count(find) != 1:
                raise ValueError(f"The text to replace must occur exactly once in {name}.")
            content = content.replace(find, replacement, 1)
        files[name] = content
    for name, content in files.items():
        relative = _relative_source(name)
        if relative.as_posix().casefold() == "manifest.json" or not isinstance(content, str) or not content.strip():
            raise ValueError("Supply nonempty source text and use registrations for manifest changes.")
        path = _source_path(staging, name)
        if path.is_file() and path.read_text(encoding="utf-8") == content:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        edited.append(relative.as_posix())

    registrations = _mapping(changes.get("registrations"))
    for key, rows in registrations.items():
        if key not in {"skills", "tools", "rails"} or not isinstance(rows, list):
            raise ValueError("Registrations supports only skills, tools, and rails lists.")
        destination = manifest.setdefault(key, [])
        for row in rows:
            fields = {"dir"} if key == "skills" else {"file", "class"}
            optional = {"mode"} if key == "skills" else {"display_name", "display_description"}
            if not isinstance(row, dict) or not fields <= row.keys() <= fields | optional or any(
                not isinstance(row[field], str) or not row[field].strip() for field in fields
            ):
                raise ValueError(f"Invalid {key} declaration. Required fields: {', '.join(sorted(fields))}.")
            if key == "skills":
                name = row["dir"].rstrip("/") + "/SKILL.md"
                if "mode" in row and (not isinstance(row["mode"], str) or not row["mode"].strip()):
                    raise ValueError("A Skill mode must be nonempty text.")
            else:
                name = row["file"]
                if not name.endswith(".py") or not row["class"].isidentifier():
                    raise ValueError("A tool or Rail declaration needs a Python file and class name.")
                for field in optional & row.keys():
                    label = row[field]
                    if not isinstance(label, dict) or any(
                        not isinstance(label.get(language), str) or not label[language].strip()
                        for language in ("en", "zh")
                    ):
                        raise ValueError(f"{field} requires nonempty en and zh values.")
            if not _source_path(staging, name.removeprefix("./")).is_file():
                raise ValueError(f"Registration refers to a missing file: {name}")
            entry_path = "dir" if key == "skills" else "file"
            identity = row[entry_path].removeprefix("./").rstrip("/"), row.get("class")
            for index, entry in enumerate(destination):
                old = {"dir": entry} if key == "skills" and isinstance(entry, str) else _mapping(entry)
                old_identity = str(old.get(entry_path) or "").removeprefix("./").rstrip("/"), old.get("class")
                if identity == old_identity:
                    merged = dict(old, **{field: row[field] for field in optional & row.keys()})
                    if merged != old:
                        destination[index] = merged
                        edited.append("manifest.json")
                    break
            else:
                destination.append(row)
                edited.append("manifest.json")

    for name, content in _mapping(changes.get("prompt_sections")).items():
        if not name.strip() or not isinstance(content, str) or not content.strip():
            raise ValueError("Prompt section names and content must be nonempty.")
        sections = manifest.setdefault("prompt_sections", [])
        sections[:] = [part for part in sections if not isinstance(part, dict) or part.get("name") != name]
        sections.append({"name": name, "content": {"zh": content, "en": content}})
        if "manifest.json" not in edited:
            edited.append("manifest.json")
    return edited


def _build_candidate(job: Path, target: str, skill: Path | None, trial_id: str,
                     changes: dict[str, Any], case_literals: tuple[str, ...] = ()) -> tuple[str, list[str]]:
    staging = job / "candidate"
    manifest_path = staging / "manifest.json"
    source = None
    if target:
        source = _package_root(target)
        _copy_tree(source, staging)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    else:
        staging.mkdir()
        (staging / "README.md").write_text("# Swarm extension candidate\n", encoding="utf-8")
        manifest = {"id": f"trace-rsi-candidate-{trial_id[:8]}", "name": "Swarm extension candidate",
                    "description": "An extension candidate prepared by Trace RSI.", "package_type": "plugin"}
    changed = ["manifest.json"]
    if skill is not None:
        skill_dir = staging / "skills" / skill.parent.name
        _copy_tree(skill.parent, skill_dir)
        manifest.setdefault("skills", []).append({"dir": skill_dir.relative_to(staging).as_posix()})
        changed.append(skill_dir.relative_to(staging).as_posix())
    edits = _apply_changes(staging, manifest, changes)
    if not edits and skill is None:
        raise ValueError("Provide a candidate change or a standalone Skill.")
    changed.extend(name for name in edits if name not in changed)
    version = str(manifest.get("version") or "0.1.0").partition("+")[0]
    base, separator, suffix = version.partition("-")
    manifest["version"] = f"{base}-{suffix + '.' if separator else ''}rsi.{trial_id[:8]}"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    catalog.validate_linggan_plugin(staging)
    load_plugin_package(manifest_path)
    patch = []
    for name in changed:
        path = staging / name
        if not path.is_file():
            continue
        old_path = source / name if source is not None else None
        before = old_path.read_text(encoding="utf-8-sig") if old_path and old_path.is_file() else ""
        after = path.read_text(encoding="utf-8-sig")
        if path.suffix == ".py":
            try:
                compile(after, name, "exec")
            except SyntaxError as exc:
                raise ValueError(f"Invalid Python in {name}, line {exc.lineno}: {exc.msg}") from exc
        if any(after.casefold().count(value) > before.casefold().count(value) for value in case_literals):
            raise ValueError(f"Candidate introduces case-only data in {name}.")
        patch.extend(difflib.unified_diff(
            before.splitlines(), after.splitlines(), f"before/{name}", f"candidate/{name}", lineterm="",
        ))
    (job / "candidate.diff").write_text("\n".join(patch) + "\n", encoding="utf-8")
    return manifest["id"], changed


def _selected_inputs(workspace: Path, names: Any) -> dict[str, Path]:
    if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
        raise ValueError("input_files must be a list of workspace-relative strings.")
    paths = [_workspace_file(workspace, name) for name in names]
    return {path.relative_to(workspace).as_posix(): path for path in paths}


def _freeze_cases(workspace: Path, rows: Any, assets: dict[str, Path]) -> dict[str, dict[str, Any]]:
    if not isinstance(rows, list):
        raise ValueError("evaluation_cases must be a list.")
    common = dict(assets)
    cases = {}
    seen = set()
    for row in rows:
        case = _mapping(row)
        case_id, role, query = case.get("id"), case.get("role"), case.get("query")
        if not isinstance(case_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", case_id) or case_id in cases:
            raise ValueError("Each evaluation case needs a unique id of 1–48 letters, digits, hyphens or underscores.")
        if not isinstance(role, str) or role not in _CASE_ROLES or not isinstance(query, str) or not query.strip():
            raise ValueError("Each case needs a reproduction, variation or regression role and a task query.")
        selected = _selected_inputs(workspace, case["input_files"]) if "input_files" in case else common
        case_key = " ".join(query.split()).casefold(), tuple(sorted({_file_digest(path) for path in selected.values()}))
        if case_key in seen:
            raise ValueError("Evaluation cases must exercise distinct task inputs.")
        seen.add(case_key)
        assets.update(selected)
        cases[case_id] = {"role": role, "query": query.strip(), "input_files": list(selected),
                          "expected": _expectations(_mapping(case.get("expected")))}
    return cases


def _protected_case_literals(cases: dict[str, dict[str, Any]], supplied: list[str]) -> tuple[str, ...]:
    protected = {value.casefold() for value in supplied}
    pattern = re.compile(
        r"(?<![\w.])(?:\d[\d,]{4,}\.\d{2,}|\d{6,})(?![\w.])"
        r"|\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b",
    )
    for case in cases.values():
        expected = json.dumps(case["expected"], ensure_ascii=False)
        for match in pattern.finditer(expected):
            value = match.group().casefold()
            protected.update((value, value.replace(",", "")))
    return tuple(sorted(protected))


def prepare(session_id: str, workspace: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    request_id, history = _read_turn(session_id, inputs["request_id"])
    selected = _equipment(session_id)
    target = inputs.get("target_plugin_id") or ""
    if target and target not in selected:
        raise ValueError("The target package must be selected in the current session.")
    if not target and len(selected) > 1:
        return {"status": "target_required", "packages": selected}
    target = target or (selected[0] if selected else "")
    skill = _workspace_file(workspace, inputs["skill_path"]) if inputs.get("skill_path") else None
    if skill is not None and (target or skill.name != "SKILL.md" or skill.parent == workspace):
        raise ValueError("A standalone Skill must be SKILL.md in a dedicated directory and have no target package.")

    names = inputs.get("input_files")
    assets = _selected_inputs(workspace, [] if names is None else names)
    cases = _freeze_cases(workspace, inputs.get("evaluation_cases", []), assets)
    case_literals = inputs.get("case_only_literals", [])
    if not isinstance(case_literals, list) or any(not isinstance(value, str) or not value.strip() for value in case_literals):
        raise ValueError("case_only_literals must be a list of nonempty strings.")
    plan = _mapping(inputs.get("plan"))
    if any(not isinstance(plan.get(key), str) or not plan[key].strip()
           for key in ("finding", "edit", "expected_behavior")):
        raise ValueError("Provide the trace finding, planned edit, and expected behavior.")
    components = plan.get("components")
    if not isinstance(components, list) or not components or any(
        not isinstance(component, str) or component not in _COMPONENTS for component in components
    ):
        raise ValueError("Name the affected components using prompt, skill, script, tool, or rail.")
    known_ids = {event.get("id") for event in history} | {event.get("tool_call_id") for event in history}
    for event in history:
        call = _mapping(event.get("tool_call"))
        call_id = call.get("tool_call_id") or call.get("id")
        if isinstance(call_id, str):
            known_ids.add(call_id)
    references = plan.get("evidence_ids")
    if not isinstance(references, list) or not references or any(
        not isinstance(ref, str) or not ref or ref not in known_ids for ref in references
    ):
        raise ValueError("Reference at least one event or tool call from the selected turn.")
    plan["evidence"] = dict(_mapping(plan.get("evidence")), session_id=session_id, request_id=request_id)

    trial_id = uuid.uuid4().hex
    job = _directory(workspace, session_id) / trial_id
    job.mkdir(parents=True, exist_ok=False)
    changes = dict(_mapping(inputs.get("changes")))
    files = dict(_mapping(changes.get("files")))
    for destination, source_path in _mapping(changes.pop("from_workspace", {})).items():
        _relative_source(destination)
        if destination in files or not isinstance(source_path, str):
            raise ValueError("Supply one workspace draft for each package destination.")
        source = _workspace_file(workspace, source_path)
        if source.stat().st_size > 64 * 1024:
            raise ValueError("A workspace source draft must be up to 64 KiB.")
        files[destination] = source.read_text(encoding="utf-8-sig")
    changes["files"] = files
    protected = _protected_case_literals(cases, case_literals)
    candidate_id, changed = _build_candidate(job, target, skill, trial_id, changes, protected)
    files = []
    for relative, source in assets.items():
        destination = job / "inputs" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        files.append({"name": relative, "sha256": _file_digest(destination)})
    companions = [item for item in selected if item != target]
    archives = [_archive(_package_root(item), job / f"companion-{index}.zip") for index, item in enumerate(companions)]
    candidate = _archive(job / "candidate", job / "candidate.zip")
    archives.append(candidate)
    record = {"inputs": files, "candidate_id": candidate_id, "archives": archives, "plan": plan,
              "evaluation_cases": cases, "case_only_literals": list(protected)}
    (job / "trial.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"status": "ready", "trial_id": trial_id, "plan": plan, "changed_files": changed,
            "candidate_id": candidate_id, "diff": str(job / "candidate.diff"),
            "evaluation_cases": {case_id: case["role"] for case_id, case in cases.items()},
            "missing_roles": sorted(_CASE_ROLES - {case["role"] for case in cases.values()})}


def _expectations(value: dict[str, Any]) -> dict[str, Any]:
    output = value.get("output_contains", [])
    tools = value.get("tool_results", [])
    skipped = value.get("tools_not_called", [])
    artifacts = value.get("artifacts", [])
    if not isinstance(output, list) or any(not isinstance(item, str) or not item.strip() for item in output):
        raise ValueError("expected.output_contains must be a list of nonempty strings.")
    if not isinstance(tools, list):
        raise ValueError("expected.tool_results must be a list.")
    if not isinstance(skipped, list) or any(not isinstance(name, str) or not name.strip() for name in skipped):
        raise ValueError("expected.tools_not_called must be a list of nonempty tool names.")
    for item in tools:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"].strip():
            raise ValueError("A tool assertion requires a name.")
        contains, result_at = item.get("contains"), item.get("result_at", {})
        if contains is not None and (not isinstance(contains, str) or not contains.strip()):
            raise ValueError("contains must be nonempty text.")
        if not isinstance(result_at, dict) or any(not isinstance(key, str) or (
            key and not key.startswith("/")
        ) for key in result_at):
            raise ValueError("result_at must map JSON Pointers to expected values.")
        if not isinstance(item.get("arguments", {}), dict) or not (contains or result_at):
            raise ValueError("Verify a tool result with contains or result_at. arguments is an optional object.")
    if not isinstance(artifacts, list):
        raise ValueError("expected.artifacts must be a list.")
    for item in artifacts:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise ValueError("Each artifact assertion requires a workspace-relative path.")
        _artifact_path(item["path"])
        if item.get("normalization", "literal") not in {"literal", "whitespace_dashes"}:
            raise ValueError("Artifact normalization must be literal or whitespace_dashes.")
        for key in ("contains", "not_contains"):
            patterns = item.get(key, [])
            if not isinstance(patterns, list) or any(not isinstance(text, str) or not text.strip() for text in patterns):
                raise ValueError(f"Artifact {key} must be a list of nonempty strings.")
    if not output and not tools and not artifacts and not skipped:
        raise ValueError("Provide at least one independent assertion.")
    return {"output_contains": output, "tool_results": tools, "artifacts": artifacts, "tools_not_called": skipped}


def _artifact_path(name: str) -> PurePosixPath:
    if any(char in name for char in ("\\", ":", "\0")) or any(
        not part or part in (".", "..") for part in name.split("/")
    ):
        raise ValueError("Use a workspace-relative artifact path with forward slashes.")
    return PurePosixPath(name)


def _check_artifact(workspace: Path | None, item: dict[str, Any], inputs: set[str]) -> dict[str, Any]:
    name = item["path"]
    if workspace is None or name.casefold() in inputs:
        return {"path": name, "passed": False}
    try:
        original = workspace.joinpath(*_artifact_path(name).parts)
        path = original.resolve(strict=True)
        if original != path or not path.is_relative_to(workspace) or not path.is_file():
            return {"path": name, "passed": False}
        with path.open("rb") as stream:
            content = stream.read(_MAX_ARTIFACT_BYTES + 1)
        if not content or len(content) > _MAX_ARTIFACT_BYTES:
            return {"path": name, "passed": False}
        positives = item.get("contains", [])
        negatives = item.get("not_contains", [])
        decoded = content.decode("utf-8-sig") if positives or negatives else ""
    except (OSError, RuntimeError, UnicodeError, ValueError):
        return {"path": name, "passed": False}
    def comparable(text: str) -> str:
        if item.get("normalization") == "whitespace_dashes":
            return re.sub(r"\s+", "", text).translate(str.maketrans({"—": "-", "–": "-"}))
        return text

    observed = comparable(decoded)
    missing = [text for text in positives if comparable(text) not in observed]
    unexpected = [text for text in negatives if comparable(text) in observed]
    return {
        "path": name, "source": "trial_output", "passed": not missing and not unexpected,
        "missing": missing, "unexpected": unexpected, "bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(), "normalization": item.get("normalization", "literal"),
    }


def _value_at(value: Any, pointer: str) -> Any:
    if pointer:
        for part in pointer[1:].split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            if isinstance(value, dict) and key in value:
                value = value[key]
            elif isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]{0,8}", key) and int(key) < len(value):
                value = value[int(key)]
            else:
                return _MISSING
    return value


def _matches_tool(call: dict[str, Any], expected: dict[str, Any]) -> bool:
    if call["name"] != expected["name"] or any(
        call["arguments"].get(key, _MISSING) != value for key, value in expected.get("arguments", {}).items()
    ):
        return False
    if expected.get("contains") and expected["contains"] not in call["visible"]:
        return False
    for pointer, value in expected.get("result_at", {}).items():
        observed = _value_at(call["structured_result"], pointer)
        if observed is _MISSING or json.dumps(observed, sort_keys=True) != json.dumps(value, sort_keys=True):
            return False
    return True


def evaluate(result: dict[str, Any], expected: dict[str, Any], workspace: Path | None = None,
             input_paths: set[str] | None = None) -> dict[str, Any]:
    calls = _calls(result["history"])
    output = result.get("output") or ""
    checks = {f"output_{index}": item in output for index, item in enumerate(expected["output_contains"], 1)}
    matched = {}
    for index, item in enumerate(expected["tool_results"], 1):
        key = f"tool_result_{index}"
        call = next((value for value in calls if _matches_tool(value, item)), None)
        checks[key] = call is not None
        if call is not None:
            matched[key] = call["tool_call_id"]
    if expected.get("tools_not_called"):
        issued = {_mapping(row.get("tool_call")).get("name") for row in result["history"]
                  if row.get("event_type") == "chat.tool_call"}
        checks.update({f"tool_not_called_{index}": name not in issued
                       for index, name in enumerate(expected["tools_not_called"], 1)})
    outcome = {"checks": checks, "tool_call_ids": matched}
    artifacts = expected.get("artifacts", [])
    if artifacts:
        checked = [_check_artifact(workspace, item, input_paths or set()) for item in artifacts]
        checks.update({f"artifact_{index}": item["passed"] for index, item in enumerate(checked, 1)})
        outcome["artifacts"] = checked
    if result["errors"]:
        outcome["status"] = "blocked"
    else:
        outcome["status"] = "verified" if all(outcome["checks"].values()) else "rejected"
    return outcome


def _configured_model() -> dict[str, Any]:
    entries = get_default_models()
    model = next((entry for entry in entries if entry.get("is_default") is True), None)
    model = model or (entries[0] if entries else {})
    client = _mapping(model.get("model_client_config"))
    if not client.get("model_name") or not client.get("api_base"):
        raise ValueError("Configure a local Swarm default chat model for trial runs.")
    return model


def _snapshot_file(root: Path, entry: dict[str, str]) -> Path:
    path = (root / entry["name"]).resolve(strict=True)
    if not path.is_relative_to(root) or _file_digest(path) != entry["sha256"]:
        raise ValueError("A staged snapshot changed after preparation.")
    return path


def _write_verification(path: Path, verdict: dict[str, Any]) -> None:
    staging = path.with_suffix(".tmp")
    staging.write_text(json.dumps(verdict, ensure_ascii=False, indent=2), encoding="utf-8")
    staging.replace(path)


def _finish_verification(job: Path, run_dir: Path, record: dict[str, Any], case_id: str | None,
                         expected: dict[str, Any], verdict: dict[str, Any]) -> dict[str, Any]:
    path = run_dir / "verification.json"
    cases = record.get("evaluation_cases", {})
    candidate = record["archives"][-1]
    if case_id is None:
        coverage = {"status": "single_case", "missing_roles": sorted(_CASE_ROLES - {"reproduction"})}
    else:
        verdict.update({"case_id": case_id, "case_role": cases[case_id]["role"],
                        "candidate_sha256": candidate["sha256"], "completed_at_ns": time.time_ns()})
        _write_verification(path, dict(verdict, expected=expected))
        latest = {}
        for item in job.glob("*/verification.json"):
            previous = json.loads(item.read_text(encoding="utf-8"))
            if previous.get("case_id") in cases and previous.get("candidate_sha256") == candidate["sha256"]:
                previous_id = previous["case_id"]
                receipt = (previous.get("completed_at_ns", 0), item.parent.name, previous["status"])
                if previous_id not in latest or receipt > latest[previous_id]:
                    latest[previous_id] = receipt
        statuses = {key: receipt[2] for key, receipt in latest.items()}
        missing_roles = sorted(_CASE_ROLES - {case["role"] for case in cases.values()})
        pending = sorted(cases.keys() - statuses.keys())
        coverage_status = "incomplete"
        if any(status != "verified" for status in statuses.values()):
            coverage_status = "failed"
        elif not pending and not missing_roles:
            coverage_status = "verified"
        coverage = {"status": coverage_status, "cases": statuses, "pending": pending,
                    "missing_roles": missing_roles}
    verdict["coverage"] = coverage
    if verdict["status"] == "verified" and (case_id is None or coverage["status"] == "verified"):
        verdict["candidate_zip"] = str(_snapshot_file(job, candidate))
    _write_verification(path, dict(verdict, expected=expected))
    return verdict


async def verify(session_id: str, workspace: Path, inputs: dict[str, Any]) -> dict[str, Any]:
    trial_id = inputs["trial_id"]
    if not re.fullmatch(r"[0-9a-f]{32}", trial_id):
        raise ValueError("Invalid trial ID.")
    root = _directory(workspace, session_id)
    job = (root / trial_id).resolve(strict=True)
    if job.parent != root:
        raise ValueError("Trial directory is outside the current session.")
    record = json.loads((job / "trial.json").read_text(encoding="utf-8"))
    cases = record.get("evaluation_cases", {})
    case_id = inputs.get("case_id")
    selected_inputs = record["inputs"]
    if cases:
        if not isinstance(case_id, str) or case_id not in cases or "query" in inputs or "expected" in inputs:
            raise ValueError("Select a frozen case_id without supplying query or expected overrides.")
        case = cases[case_id]
        query, expected = case["query"], case["expected"]
        selected_inputs = [entry for entry in selected_inputs if entry["name"] in case["input_files"]]
    else:
        if case_id is not None:
            raise ValueError("This trial has no frozen evaluation cases.")
        query = inputs.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Supply the task prompt for the Swarm trial.")
        query = query.strip()
        expected = _expectations(_mapping(inputs.get("expected")))
    iterations = inputs.get("max_iterations", 10)
    timeout = inputs.get("timeout_seconds", 150)
    if (type(iterations) is not int or not 1 <= iterations <= 40
            or type(timeout) is not int or not 30 <= timeout <= _MAX_TRIAL_TIMEOUT_SECONDS):
        raise ValueError(f"Use 1–40 iterations and 30–{_MAX_TRIAL_TIMEOUT_SECONDS} seconds for a trial.")
    archives = [str(_snapshot_file(job, entry)) for entry in record["archives"]]
    run_dir = job / uuid.uuid4().hex
    run_workspace = run_dir / "workspace"
    run_workspace.mkdir(parents=True)
    for entry in selected_inputs:
        source = _snapshot_file(job / "inputs", entry)
        destination = (run_workspace / entry["name"]).resolve()
        if not destination.is_relative_to(run_workspace):
            raise ValueError("A staged input path is outside the trial workspace.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
    spec = {"model": _configured_model(), "query": query, "packages": archives,
            "max_iterations": iterations, "timeout_seconds": timeout}
    env = os.environ.copy()
    env.pop("JIUWENSWARM_CONFIG_DIR", None)
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-B", str(_PACKAGE / "trial.py"), str(job), str(run_dir),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, env=env,
    )
    try:
        await asyncio.wait_for(process.communicate(json.dumps(spec).encode("utf-8")), timeout + _PROCESS_GRACE_SECONDS)
    except asyncio.CancelledError:
        if process.returncode is None:
            process.kill()
            await process.wait()
        raise
    except TimeoutError:
        if process.returncode is None:
            process.kill()
            await process.wait()
        verdict = {"status": "blocked", "reason": "Swarm 试跑进程超时。", "run_dir": str(run_dir)}
        return _finish_verification(job, run_dir, record, case_id, expected, verdict)
    result_path = run_dir / "result.json"
    if process.returncode or not result_path.is_file():
        verdict = {"status": "blocked", "reason": "Swarm 试跑未产出结果。请检查试跑目录下的 Swarm 日志。", "run_dir": str(run_dir)}
        return _finish_verification(job, run_dir, record, case_id, expected, verdict)
    result = json.loads(result_path.read_text(encoding="utf-8"))
    verdict = evaluate(result, expected, run_workspace.resolve(), {entry["name"].casefold() for entry in selected_inputs})
    verdict.update({"session_id": result["session_id"], "request_id": result["request_id"],
                    "output": result["output"], "errors": result["errors"], "trial_result": str(result_path)})
    return _finish_verification(job, run_dir, record, case_id, expected, verdict)


class _LocalTool(Tool):
    async def stream(self, inputs: dict[str, Any], **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)


class ReadTraceTool(_LocalTool):
    def __init__(self) -> None:
        super().__init__(ToolCard(
            id="rsi_read_trace", name="rsi_read_trace",
            description="Read evidence from a completed turn in this Swarm session.",
            input_params={"type": "object", "properties": {
                "request_id": {"type": "string"}, "offset": {"type": "integer", "minimum": 0},
            }},
        ))

    async def invoke(self, inputs: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        session_id, _ = _context()
        return await asyncio.to_thread(read_trace, session_id, inputs.get("request_id"), inputs.get("offset"))


class ReadPackageTool(_LocalTool):
    def __init__(self) -> None:
        super().__init__(ToolCard(
            id="rsi_read_package", name="rsi_read_package",
            description="Inspect a selected package, read its source, or consult built-in plugin-creator guidance.",
            input_params={"type": "object", "properties": {
                "target_plugin_id": {"type": "string"}, "path": {"type": "string"},
                "authoring_reference": {"type": "string", "enum": list(_AUTHORING_REFERENCES)},
            }},
        ))

    async def invoke(self, inputs: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        session_id, _ = _context()
        return await asyncio.to_thread(read_package, session_id, inputs)


_STRINGS = {"type": "array", "items": {"type": "string"}}
_EXPECTED_SCHEMA = {"type": "object", "properties": {
    "output_contains": _STRINGS,
    "tools_not_called": _STRINGS,
    "tool_results": {"type": "array", "items": {"type": "object", "properties": {
        "name": {"type": "string"}, "contains": {"type": "string"},
        "arguments": {"type": "object"},
        "result_at": {"type": "object", "description": "JSON pointers to exact expected values."},
    }, "required": ["name"]}},
    "artifacts": {"type": "array", "items": {"type": "object", "properties": {
        "path": {"type": "string"}, "contains": _STRINGS, "not_contains": _STRINGS,
        "normalization": {"type": "string", "enum": ["literal", "whitespace_dashes"]},
    }, "required": ["path"]}},
}}
_I18N_SCHEMA = {"type": "object", "properties": {"en": {"type": "string"}, "zh": {"type": "string"}},
                "required": ["en", "zh"]}
_CLASS_REGISTRATION = {"type": "array", "items": {"type": "object", "properties": {
    "file": {"type": "string"}, "class": {"type": "string"},
    "display_name": _I18N_SCHEMA, "display_description": _I18N_SCHEMA,
}, "required": ["file", "class"]}}


class PrepareCandidateTool(_LocalTool):
    def __init__(self) -> None:
        super().__init__(ToolCard(
            id="rsi_prepare_candidate", name="rsi_prepare_candidate",
            description="Stage a package candidate from a traced change plan and input snapshots.",
            input_params={"type": "object", "properties": {
                "request_id": {"type": "string"}, "target_plugin_id": {"type": "string"},
                "skill_path": {"type": "string", "description": "Workspace path to a standalone SKILL.md"},
                "plan": {"type": "object", "properties": {
                    "finding": {"type": "string"}, "edit": {"type": "string"},
                    "expected_behavior": {"type": "string"},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                    "components": {"type": "array", "items": {"type": "string", "enum": sorted(_COMPONENTS)}},
                }, "required": ["finding", "edit", "expected_behavior", "evidence_ids", "components"]},
                "changes": {"type": "object", "properties": {
                    "files": {"type": "object", "additionalProperties": {"type": "string"}},
                    "from_workspace": {"type": "object", "additionalProperties": {"type": "string"},
                                       "description": "Package destination path to workspace-relative draft path."},
                    "replace_text": {"type": "object", "additionalProperties": {"type": "array", "items": {
                        "type": "object", "properties": {"find": {"type": "string"}, "replace": {"type": "string"}},
                        "required": ["find", "replace"],
                    }}},
                    "prompt_sections": {"type": "object", "additionalProperties": {"type": "string"}},
                    "registrations": {"type": "object", "properties": {
                        "skills": {"type": "array", "items": {"type": "object", "properties": {
                            "dir": {"type": "string"}, "mode": {"type": "string"},
                        }, "required": ["dir"]}},
                        "tools": _CLASS_REGISTRATION, "rails": _CLASS_REGISTRATION,
                    }},
                }},
                "input_files": _STRINGS,
                "case_only_literals": {**_STRINGS, "description": "Case-specific literals to keep out of source changes."},
                "evaluation_cases": {"type": "array", "items": {"type": "object", "properties": {
                    "id": {"type": "string"}, "role": {"type": "string", "enum": sorted(_CASE_ROLES)},
                    "query": {"type": "string"}, "expected": _EXPECTED_SCHEMA,
                    "input_files": {**_STRINGS, "description": "Optional case-specific inputs replacing the common list."},
                }, "required": ["id", "role", "query", "expected"]}},
            }, "required": ["request_id"]},
        ))

    async def invoke(self, inputs: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        session_id, workspace = _context()
        return await asyncio.to_thread(prepare, session_id, workspace, inputs)


class VerifyCandidateTool(_LocalTool):
    def __init__(self) -> None:
        super().__init__(ToolCard(
            id="rsi_verify_candidate", name="rsi_verify_candidate",
            description="Run one frozen case via Swarm chat. Use query and expected only for an exploratory replay.",
            properties={"resilience": {"timeout_s": _VERIFIER_TIMEOUT_SECONDS}},
            input_params={"type": "object", "properties": {
                "trial_id": {"type": "string"}, "case_id": {"type": "string"},
                "query": {"type": "string", "minLength": 1},
                "max_iterations": {"type": "integer", "minimum": 1, "maximum": 40},
                "timeout_seconds": {"type": "integer", "minimum": 30, "maximum": _MAX_TRIAL_TIMEOUT_SECONDS},
                "expected": _EXPECTED_SCHEMA,
            }, "required": ["trial_id"]},
        ))

    async def invoke(self, inputs: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        session_id, workspace = _context()
        return await verify(session_id, workspace, inputs)
