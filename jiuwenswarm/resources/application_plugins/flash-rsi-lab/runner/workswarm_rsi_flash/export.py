"""Whitelisted candidate export (T07)."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath

from .contracts import CHECK_NAMES, InputError
from .snapshots import _manifest

EXPORT_SCHEMA = "workswarm.flash-lab.export.v1"


def export_candidate(run_root: Path, destination: Path) -> dict:
    root = Path(run_root).resolve()
    plan_path = root / "plan.json"
    final_path = root / "final.json"
    if not plan_path.is_file() or not final_path.is_file():
        raise InputError("EXPORT_NOT_ALLOWED", "运行缺少 plan 或 final")
    plan = _read_record(plan_path)
    final = _read_record(final_path)
    if final.get("schema_version") != "workswarm.task-optimization-final.v1":
        raise InputError("EXPORT_NOT_ALLOWED", "未知的最终选择记录格式")

    if final.get("accepted") is not True or not final.get("selected_ref"):
        raise InputError("EXPORT_NOT_ALLOWED", "没有门禁通过的选中候选")
    if final.get("reason_codes") != []:
        raise InputError("EXPORT_NOT_ALLOWED", "选中记录存在冲突或失败原因")

    checks = final.get("checks")
    if (not isinstance(checks, dict) or set(checks) != set(CHECK_NAMES)
            or any(checks[name] is not True for name in CHECK_NAMES)):
        raise InputError("EXPORT_NOT_ALLOWED", "六项门禁必须全部明确通过")
    events = _verified_events(root, plan, final)
    decisions = [event for event in events if event["type"] == "selection.decided"]
    if len(decisions) != 1:
        raise InputError("EXPORT_NOT_ALLOWED", "缺少唯一的实际选择记录")
    decision = decisions[0]
    payload = decision.get("payload") or {}
    if (payload.get("selected_ref") != final["selected_ref"]
            or decision.get("version_ref") != final["selected_ref"]
            or payload.get("accepted") is not True
            or payload.get("reason_codes") != []):
        raise InputError("EXPORT_NOT_ALLOWED", "实际选择事件与 final 冲突")
    completed = [event for event in events if event["type"] == "run.completed"]
    if (len(completed) != 1 or completed[0] is not events[-1]
            or completed[0]["seq"] <= decision["seq"]
            or completed[0]["payload"].get("selected_ref") != final["selected_ref"]
            or completed[0]["payload"].get("accepted") is not True):
        raise InputError("EXPORT_NOT_ALLOWED", "运行完成记录与实际选择不一致")
    versions = final.get("versions")
    if not isinstance(versions, list) or any(not isinstance(version, dict) for version in versions):
        raise InputError("EXPORT_NOT_ALLOWED", "候选版本身份缺失或未知")
    selected_matches = [
        version
        for version in versions
        if version.get("version_ref") == final["selected_ref"]
        and version.get("label") != "baseline"
    ]
    if (
        len(selected_matches) != 1
        or selected_matches[0].get("valid") is not True
        or selected_matches[0].get("major_error") != "none"
    ):
        raise InputError("EXPORT_NOT_ALLOWED", "选中记录没有绑定有效候选版本")
    selected_version = selected_matches[0]
    selected_version_id = selected_version.get("version_id")

    workspace = final.get("candidate_workspace")
    if not workspace or not Path(workspace).is_dir():
        raise InputError("EXPORT_NOT_ALLOWED", "缺少候选材料目录")
    workspace = Path(workspace)
    legacy_registered = root / "calls" / "candidate-workspace"
    multi_registered = (
        root / "candidates" / str(selected_version_id) / "workspace"
        if isinstance(selected_version_id, str)
        and selected_version_id
        and "/" not in selected_version_id
        and "\\" not in selected_version_id
        and selected_version_id not in (".", "..")
        else None
    )
    if workspace.is_absolute() and workspace.resolve() == legacy_registered:
        if any(path.is_symlink() for path in (root / "calls", legacy_registered, workspace)):
            raise InputError("EXPORT_NOT_ALLOWED", "候选材料目录未绑定本次运行")
        is_multi = False
    elif multi_registered is not None and workspace.is_absolute() and workspace.resolve() == multi_registered:
        if any(
            path.is_symlink()
            for path in (root / "candidates", root / "candidates" / str(selected_version_id), multi_registered, workspace)
        ):
            raise InputError("EXPORT_NOT_ALLOWED", "候选材料目录未绑定本次运行")
        is_multi = True
    else:
        raise InputError("EXPORT_NOT_ALLOWED", "候选材料目录未绑定本次运行")

    if any(path.is_symlink() for path in workspace.rglob("*")):
        raise InputError("EXPORT_NOT_ALLOWED", "候选材料包含未冻结的符号链接")

    snapshot = _manifest(workspace)
    created_all = [event for event in events if event["type"] == "candidate.created"]
    if not is_multi:
        if len(created_all) != 1 or created_all[0]["seq"] >= decision["seq"]:
            raise InputError("EXPORT_NOT_ALLOWED", "缺少候选快照身份")
        created_event = created_all[0]
    else:
        matching_created = [
            event
            for event in created_all
            if event["seq"] < decision["seq"]
            and (event.get("payload") or {}).get("version_id") == selected_version_id
        ]
        if len(matching_created) != 1:
            raise InputError("EXPORT_NOT_ALLOWED", "缺少选中候选的唯一快照身份")
        created_event = matching_created[0]

    evaluated_calls = [
        event
        for event in events
        if event["type"] == "call.completed"
        and event.get("call_id") == final["selected_ref"]
        and event.get("stage") == "verification"
        and event["payload"].get("role") == "target"
        and event["payload"].get("status") == "completed"
    ]
    if (
        len(evaluated_calls) != 1
        or not created_event["seq"] < evaluated_calls[0]["seq"] < decision["seq"]
    ):
        raise InputError("EXPORT_NOT_ALLOWED", "选中候选没有绑定实际完成的验证调用")
    identity = created_event.get("payload") or {}
    if (
        not identity.get("version_ref")
        or snapshot.digest != identity["version_ref"]
        or created_event.get("version_ref") != snapshot.digest
        or identity.get("files") != [item.path for item in snapshot.files]
    ):
        raise InputError("EXPORT_NOT_ALLOWED", "当前候选材料与被评价的快照身份不一致")

    export_paths = plan.get("export_paths") or []
    if not export_paths:
        raise InputError("EXPORT_NOT_ALLOWED", "execution profile 未声明 export_paths")
    if export_paths != final.get("export_paths"):
        raise InputError("EXPORT_NOT_ALLOWED", "plan 与 final 导出白名单不一致")

    # Read and bind every exported byte before creating an archive. A rejected
    # request must not leave behind a partial candidate adoption package.
    contents = []
    for relative in export_paths:
        pure = PurePosixPath(relative)
        win_pure = PureWindowsPath(relative)
        if pure.is_absolute() or win_pure.is_absolute() or bool(win_pure.drive) or ".." in pure.parts or "\\" in relative:
            raise InputError("EXPORT_NOT_ALLOWED", f"导出白名单路径越界: {relative}")
        source = workspace / relative
        if not source.is_file() or relative not in snapshot.by_path:
            raise InputError("EXPORT_NOT_ALLOWED", f"白名单文件不存在: {relative}")
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != snapshot.by_path[relative].sha256:
            raise InputError("EXPORT_NOT_ALLOWED", "导出读取时的候选文件发生变化")
        contents.append((relative, data))

    destination = Path(destination)
    if destination.exists():
        raise InputError("EXPORT_NOT_ALLOWED", f"导出目标已存在: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)

    entries = []
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for relative, data in contents:
            archive.writestr(f"candidate/{relative}", data)
            entries.append(
                {"path": relative, "sha256": hashlib.sha256(data).hexdigest(),
                 "size": len(data)}
            )
        manifest = {
            "schema_version": EXPORT_SCHEMA,
            "task_id": final.get("task_id"),
            "run_id": final.get("run_id"),
            "selected_ref": final.get("selected_ref"),
            "algorithm_ref": final.get("algorithm_ref"),
            "rubric_digest": final.get("rubric_digest"),
            "files": entries,
            "local_loaded": None,
            "note": "导出仅表示 exported，不代表已经本地加载或采用。",
        }
        archive.writestr(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2),
        )

    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    artifact_id = destination.name
    return {
        "schema_version": EXPORT_SCHEMA,
        "exported": True,
        "artifact_id": artifact_id,
        "digest": digest,
        "path": str(destination),
        "files": entries,
        "local_loaded": None,
    }


def _verified_events(root: Path, plan: dict, final: dict) -> list[dict]:
    """Read the complete recorded prefix without creating or repairing a run."""
    try:
        data = (root / "events.jsonl").read_bytes()
        if not data or not data.endswith(b"\n"):
            raise ValueError("incomplete events")
        events = [json.loads(line) for line in data.splitlines()]
        for name in ("task_id", "experiment_id", "run_id"):
            if not isinstance(plan.get(name), str) or not plan[name] or final.get(name) != plan[name]:
                raise ValueError("unbound run identity")
        for sequence, event in enumerate(events, 1):
            if (not isinstance(event, dict) or type(event.get("seq")) is not int
                    or event["seq"] != sequence or not isinstance(event.get("type"), str)
                    or not isinstance(event.get("payload"), dict)
                    or any(event.get(name) != plan[name] for name in ("task_id", "experiment_id", "run_id"))):
                raise ValueError("unbound event identity")
    except (OSError, ValueError, TypeError):
        raise InputError("EXPORT_NOT_ALLOWED", "运行事件缺失、不完整或身份不一致") from None
    return events


def _read_record(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("expected record")
    except (OSError, ValueError):
        raise InputError("EXPORT_NOT_ALLOWED", "运行记录缺失或无法识别") from None
    return value
