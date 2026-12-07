"""In-place local plugin upgrade orchestration, version ledger, rollback, and load receipt verification."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from flash_lab_models import LabError
from flash_lab_projector import project_run
from vendor_compat import load_platform_fs

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_PLACEHOLDER_DISPLAY_NAMES = frozenset({"任务"})
_LOCALE_KEYS = ("zh", "zh-CN", "zh_CN", "zh-Hans", "en", "en-US", "default")


def _safe_id(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value or not _SAFE_ID_RE.fullmatch(value) or value in (".", ".."):
        raise LabError("TARGET_NOT_PLUGIN", f"无效的 {label}: {value!r}")
    return value


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file() or path.is_symlink():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _pick_localized_text(value: Any) -> str | None:
    if isinstance(value, str):
        text = value.strip()
        if text and text not in _PLACEHOLDER_DISPLAY_NAMES:
            return text
        return None
    if isinstance(value, dict):
        for key in _LOCALE_KEYS:
            picked = _pick_localized_text(value.get(key))
            if picked:
                return picked
        for val in value.values():
            picked = _pick_localized_text(val)
            if picked:
                return picked
    return None


def _extract_manifest_display_name(manifest: dict[str, Any] | None) -> str | None:
    if not isinstance(manifest, dict):
        return None
    for field in ("display_name", "name", "title"):
        picked = _pick_localized_text(manifest.get(field))
        if picked:
            return picked
    return None


def resolve_plugin_display_name(
    plugin_id: Any,
    *,
    plan: dict[str, Any] | None = None,
    data_root: Path | None = None,
    services: Any = None,
) -> str | None:
    """Resolve human-readable plugin display name from manifest.json; fallback to plugin_id, never '任务'."""
    pid = plugin_id.strip() if isinstance(plugin_id, str) and plugin_id.strip() else None
    candidate_manifests: list[Path] = []

    if isinstance(plan, dict):
        src_root = plan.get("source_root")
        if isinstance(src_root, str) and src_root.strip():
            candidate_manifests.append(Path(src_root) / "manifest.json")

    if data_root is not None and pid:
        droot = Path(data_root).resolve()
        pkg_base = droot.parent / "agent" / "workspace" / "plugins" / "plugin_packages"
        candidate_manifests.append(pkg_base / "local" / pid / "manifest.json")
        candidate_manifests.append(pkg_base / "builtin" / pid / "manifest.json")
        if isinstance(plan, dict) and isinstance(plan.get("run_id"), str) and plan["run_id"].strip():
            candidate_manifests.append(droot / "runs" / plan["run_id"].strip() / "source-before" / "manifest.json")

    if pid:
        try:
            import flash_lab_equipment

            pdir = flash_lab_equipment._plugin_dir(pid)
            if isinstance(pdir, Path):
                candidate_manifests.append(pdir / "manifest.json")
        except Exception:
            pass

    seen: set[str] = set()
    for mpath in candidate_manifests:
        key = str(mpath)
        if key in seen:
            continue
        seen.add(key)
        manifest = _read_json(mpath)
        if not manifest:
            continue
        # Ensure manifest belongs to this plugin_id when manifest declares an id
        m_id = manifest.get("id")
        if pid and isinstance(m_id, str) and m_id.strip() and m_id.strip() != pid:
            continue
        extracted = _extract_manifest_display_name(manifest)
        if extracted:
            return extracted

    if isinstance(plan, dict):
        from_plan = _pick_localized_text(plan.get("plugin_display_name"))
        if from_plan:
            return from_plan

    if pid and pid not in _PLACEHOLDER_DISPLAY_NAMES:
        return pid
    return None


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    pfs = load_platform_fs()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="\n",
        dir=path.parent,
        prefix=".upgrade-",
        suffix=".tmp",
        delete=False,
    ) as stream:
        tmp = Path(stream.name)
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    try:
        if not pfs.is_windows():
            os.chmod(tmp, 0o600)
        pfs._replace_with_retry(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _parse_version_tuple(version: str) -> tuple[int, ...]:
    nums = [int(tok) for tok in re.findall(r"\d+", str(version or ""))]
    return tuple(nums) if nums else (0, 0, 0)


def _ledger_path(data_root: Path, plugin_id: str) -> Path:
    return Path(data_root).resolve() / "plugin-upgrades" / plugin_id / "version-ledger.json"


def _run_record_path(data_root: Path, run_id: str) -> Path:
    return Path(data_root).resolve() / "plugin-upgrades" / "by-run" / f"{run_id}.json"


def _read_highest_allocated_version(data_root: Path, plugin_id: str) -> str | None:
    ledger = _read_json(_ledger_path(data_root, plugin_id))
    val = ledger.get("highest_allocated_version") if ledger else None
    return val if isinstance(val, str) and val.strip() else None


def _record_allocated_version(data_root: Path, plugin_id: str, version: str) -> None:
    current = _read_highest_allocated_version(data_root, plugin_id)
    if current and _parse_version_tuple(current) >= _parse_version_tuple(version):
        return
    _write_json_atomic(
        _ledger_path(data_root, plugin_id),
        {"plugin_id": plugin_id, "highest_allocated_version": version, "updated_at": time.time()},
    )


def _receipts_dir(services: Any = None) -> Path | None:
    override = getattr(services, "plugin_load_receipts_dir", None) if services is not None else None
    if override is not None:
        return Path(override)
    try:
        from jiuwenswarm.common.utils import get_user_workspace_dir

        return Path(get_user_workspace_dir()) / "plugin-load-receipts"
    except Exception:
        return None


def _call_agent_replace(services: Any, params: dict[str, Any], agent_replace: Callable | None = None) -> tuple[bool, dict[str, Any]]:
    fn = agent_replace or getattr(services, "local_plugin_replace", None)
    if not callable(fn):
        raise LabError("UPGRADE_UNAVAILABLE", "宿主插件就地升级链路尚未接通")
    ok, payload = fn(params)
    return bool(ok), payload if isinstance(payload, dict) else {}


def probe_capability(services: Any, agent_replace: Callable | None = None) -> tuple[bool, str | None]:
    fn = agent_replace or getattr(services, "local_plugin_replace", None)
    if not callable(fn):
        return False, None
    try:
        ok, payload = fn({"local_replace_action": "probe"})
        if ok and isinstance(payload, dict) and isinstance(payload.get("handler_version"), str):
            return True, payload["handler_version"]
    except Exception:
        pass
    return False, None


def _resolve_selected_candidate(run_root: Path) -> tuple[dict[str, Any], dict[str, Any], Path, list[dict[str, Any]]]:
    root = Path(run_root).resolve()
    plan = _read_json(root / "plan.json")
    final = _read_json(root / "final.json")
    if not plan or not final:
        raise LabError("UPGRADE_NOT_ALLOWED", "运行记录或最终结论缺失，无法升级")

    projected = project_run(root)
    selection = projected.get("selection") or {}
    if selection.get("status") != "recorded" or final.get("accepted") is not True:
        raise LabError("UPGRADE_NOT_ALLOWED", "仅允许对选择状态为 recorded 且已接纳的候选版本执行升级")

    selected_ref = final.get("selected_ref")
    versions = final.get("versions") if isinstance(final.get("versions"), list) else []
    matches = [v for v in versions if isinstance(v, dict) and v.get("version_ref") == selected_ref]
    if len(matches) != 1 or matches[0].get("label") == "baseline":
        raise LabError("UPGRADE_NOT_ALLOWED", "未找到唯一合法的非基线选中候选版本")
    version_entry = matches[0]
    if version_entry.get("valid") is False or version_entry.get("major_error") == "present":
        raise LabError("UPGRADE_NOT_ALLOWED", "选中候选版本未通过有效性或红线检查")

    plugin_id = plan.get("plugin_id")
    if not isinstance(plugin_id, str) or not plugin_id.strip():
        raise LabError("TARGET_NOT_PLUGIN", "该实验未绑定 WorkSwarm 本地插件，不支持就地升级")
    _safe_id(plugin_id, "plugin_id")

    cand_rel = version_entry.get("candidate_workspace")
    if isinstance(cand_rel, str) and cand_rel.strip():
        cand_ws = (root / cand_rel).resolve()
    else:
        vid = version_entry.get("version_id") or selected_ref
        preferred = (root / "candidates" / str(vid) / "workspace").resolve()
        cand_ws = preferred if preferred.is_dir() else (root / "calls" / "candidate-workspace").resolve()
    if not cand_ws.is_relative_to(root) or not cand_ws.is_dir() or cand_ws.is_symlink():
        raise LabError("UPGRADE_NOT_ALLOWED", "选中候选隔离工作区缺失或路径越界")

    source_root = Path(str(plan.get("source_root") or "")).resolve()
    source_before_root = (root / "source-before").resolve()
    editable_paths = plan.get("editable_paths") or []
    if not isinstance(editable_paths, list) or not editable_paths:
        raise LabError("UPGRADE_NOT_ALLOWED", "实验计划缺少 editable_paths")

    files_meta: list[dict[str, Any]] = []
    for rel in editable_paths:
        if not isinstance(rel, str) or not rel.strip() or rel == "manifest.json":
            raise LabError("UPGRADE_NOT_ALLOWED", f"非法可编辑路径: {rel!r}")
        cand_file = (cand_ws / rel).resolve()
        if not cand_file.is_relative_to(cand_ws) or not cand_file.is_file() or cand_file.is_symlink():
            raise LabError("UPGRADE_NOT_ALLOWED", f"候选工作区缺少文件: {rel}")
        after_bytes = cand_file.read_bytes()
        after_sha = hashlib.sha256(after_bytes).hexdigest()

        before_sha: str | None = None
        if source_root.is_dir():
            base_file = (source_root / rel).resolve()
            if base_file.is_relative_to(source_root) and base_file.is_file() and not base_file.is_symlink():
                before_sha = hashlib.sha256(base_file.read_bytes()).hexdigest()
        if before_sha is None and source_before_root.is_dir() and not source_before_root.is_symlink():
            fallback_file = (source_before_root / rel).resolve()
            if fallback_file.is_relative_to(source_before_root) and fallback_file.is_file() and not fallback_file.is_symlink():
                before_sha = hashlib.sha256(fallback_file.read_bytes()).hexdigest()
        if before_sha is None:
            raise LabError("UPGRADE_NOT_ALLOWED", f"无法核验基线文件哈希: {rel}")

        if before_sha == after_sha:
            continue

        files_meta.append(
            {
                "path": rel,
                "before_sha256": before_sha,
                "after_sha256": after_sha,
                "size": len(after_bytes),
                "_bytes": after_bytes,
            }
        )
    if not files_meta:
        raise LabError("UPGRADE_NOT_ALLOWED", "选中候选相对于基线没有任何实际文件改动")
    return plan, version_entry, cand_ws, files_meta


def preflight(
    data_root: Path,
    run_root: Path,
    *,
    services: Any,
    agent_replace: Callable | None = None,
) -> dict[str, Any]:
    plan, version_entry, _cand_ws, files_meta = _resolve_selected_candidate(run_root)
    plugin_id = plan["plugin_id"]
    baseline_fp = plan.get("baseline_plugin_fingerprint")
    highest = _read_highest_allocated_version(data_root, plugin_id)

    ok, payload = _call_agent_replace(
        services,
        {
            "local_replace_action": "preflight",
            "id": plugin_id,
            "baseline_plugin_fingerprint": baseline_fp,
            "highest_allocated_version": highest,
        },
        agent_replace=agent_replace,
    )
    if not ok:
        code = str(payload.get("error_code") or payload.get("code") or "UPGRADE_PREFLIGHT_FAILED")
        raise LabError(code, str(payload.get("error") or "升级预检失败"))

    target_version = payload.get("next_version") or payload.get("target_version")
    patch_info = version_entry.get("patch") if isinstance(version_entry.get("patch"), dict) else {}
    display_name = resolve_plugin_display_name(plugin_id, plan=plan, data_root=data_root, services=services)
    return {
        "preflight": {
            "ready": True,
            "plugin_id": plugin_id,
            "plugin_display_name": display_name,
            "plugin_dir": payload.get("plugin_dir"),
            "current_version": payload.get("current_version"),
            "target_version": target_version,
            "current_fingerprint": payload.get("current_fingerprint"),
            "baseline_fingerprint": baseline_fp,
            "stale": False,
            "busy": False,
            "evaluated_patch": {
                "version_ref": version_entry.get("version_ref"),
                "version_id": version_entry.get("version_id"),
                "candidate_snapshot_sha256": patch_info.get("candidate_snapshot_sha256"),
                "files": [
                    {k: v for k, v in item.items() if k != "_bytes"}
                    for item in files_meta
                ],
            },
            "host_generated_metadata": {
                "field": "manifest.json.version",
                "from_version": payload.get("current_version"),
                "to_version": target_version,
                "belongs_to_evaluated_candidate": False,
                "reason": "严格单调递增版本号以触发新会话热重载，不属于模型评估补丁内容",
            },
        }
    }


def apply(
    data_root: Path,
    run_root: Path,
    *,
    idempotency_key: str,
    services: Any,
    agent_replace: Callable | None = None,
) -> dict[str, Any]:
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise LabError("IDEMPOTENCY_REQUIRED", "缺少 idempotency_key")
    plan, version_entry, _cand_ws, files_meta = _resolve_selected_candidate(run_root)
    run_id = str(plan.get("run_id") or Path(run_root).name)
    plugin_id = plan["plugin_id"]
    record_path = _run_record_path(data_root, run_id)

    existing = _read_json(record_path)
    if existing and existing.get("idempotency_key") == idempotency_key:
        if existing.get("state") in ("installed_pending_reload", "loaded_in_new_session"):
            return {"plugin_upgrade": read_upgrade_status(data_root, run_id, plan=plan, services=services)}

    highest = _read_highest_allocated_version(data_root, plugin_id)
    backup_id = f"bkp_{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(4)}"
    backup_dir = Path(data_root).resolve() / "plugin-upgrades" / plugin_id / "backups" / backup_id
    backup_dir.parent.mkdir(parents=True, exist_ok=True)

    candidate_files = {
        item["path"]: {
            "before_sha256": item["before_sha256"],
            "after_sha256": item["after_sha256"],
            "content_base64": base64.b64encode(item["_bytes"]).decode("ascii"),
        }
        for item in files_meta
    }

    ok, payload = _call_agent_replace(
        services,
        {
            "local_replace_action": "apply",
            "id": plugin_id,
            "baseline_plugin_fingerprint": plan.get("baseline_plugin_fingerprint"),
            "highest_allocated_version": highest,
            "backup_id": backup_id,
            "backup_dir": str(backup_dir),
            "candidate_files": candidate_files,
        },
        agent_replace=agent_replace,
    )
    if not ok:
        code = str(payload.get("error_code") or payload.get("code") or "UPGRADE_FAILED")
        if code == "UPGRADE_FAILED_ROLLED_BACK":
            _write_json_atomic(
                record_path,
                {
                    "run_id": run_id,
                    "plugin_id": plugin_id,
                    "idempotency_key": idempotency_key,
                    "state": "upgrade_failed_rolled_back",
                    "error": payload.get("error"),
                    "updated_at": time.time(),
                },
            )
        raise LabError(code, str(payload.get("error") or "插件就地升级失败"))

    new_version = str(payload["new_version"])
    _record_allocated_version(data_root, plugin_id, new_version)
    patch_info = version_entry.get("patch") if isinstance(version_entry.get("patch"), dict) else {}
    display_name = resolve_plugin_display_name(plugin_id, plan=plan, data_root=data_root, services=services)
    record = {
        "run_id": run_id,
        "plugin_id": plugin_id,
        "plugin_display_name": display_name,
        "idempotency_key": idempotency_key,
        "state": "installed_pending_reload",
        "installed_version": payload.get("previous_version"),
        "target_version": new_version,
        "backup_id": payload.get("backup_id") or backup_id,
        "backup_dir": payload.get("backup_dir") or str(backup_dir),
        "backup_fingerprint": payload.get("previous_fingerprint") or payload.get("backup_fingerprint") or plan.get("baseline_plugin_fingerprint"),
        "installed_fingerprint": payload.get("new_fingerprint"),
        "live_unload_confirmed": bool(payload.get("live_unload_confirmed")),
        "candidate_snapshot_sha256": patch_info.get("candidate_snapshot_sha256"),
        "applied_at": float(payload.get("applied_at") or time.time()),
        "loaded_session_receipt": None,
    }
    _write_json_atomic(record_path, record)
    return {"plugin_upgrade": record}


def rollback(
    data_root: Path,
    run_root: Path,
    *,
    backup_id: str | None,
    services: Any,
    agent_replace: Callable | None = None,
) -> dict[str, Any]:
    root = Path(run_root).resolve()
    plan = _read_json(root / "plan.json") or {}
    run_id = str(plan.get("run_id") or root.name)
    record_path = _run_record_path(data_root, run_id)
    record = _read_json(record_path)
    if not record or not record.get("backup_dir"):
        raise LabError("BACKUP_NOT_FOUND", "未找到该运行对应的插件持久化备份")
    if backup_id and backup_id != record.get("backup_id"):
        raise LabError("BACKUP_NOT_FOUND", "backup_id 与持久化升级记录不匹配")

    ok, payload = _call_agent_replace(
        services,
        {
            "local_replace_action": "rollback",
            "id": record["plugin_id"],
            "backup_id": record["backup_id"],
            "backup_dir": record["backup_dir"],
            "expected_installed_fingerprint": record.get("installed_fingerprint"),
            "expected_backup_fingerprint": record.get("backup_fingerprint"),
        },
        agent_replace=agent_replace,
    )
    if not ok:
        code = str(payload.get("error_code") or payload.get("code") or "ROLLBACK_FAILED")
        if code == "ROLLBACK_INCOMPLETE":
            record["state"] = "rollback_incomplete"
            record["rollback_error"] = payload.get("error")
            _write_json_atomic(record_path, record)
        raise LabError(code, str(payload.get("error") or "插件回滚失败"))

    record["state"] = "rolled_back_pending_reload"
    record["plugin_display_name"] = resolve_plugin_display_name(
        record.get("plugin_id"), plan=plan, data_root=data_root, services=services
    ) or record.get("plugin_display_name")
    record["rolled_back_at"] = float(payload.get("rolled_back_at") or time.time())
    record["restored_version"] = payload.get("restored_version") or record.get("installed_version")
    record["restored_fingerprint"] = payload.get("restored_fingerprint") or record.get("backup_fingerprint")
    record["loaded_session_receipt"] = None
    _write_json_atomic(record_path, record)
    return {"plugin_upgrade": record}


def read_upgrade_status(
    data_root: Path,
    run_id: str,
    *,
    plan: dict[str, Any] | None = None,
    services: Any = None,
) -> dict[str, Any]:
    droot = Path(data_root).resolve()
    resolved_plan = plan if isinstance(plan, dict) else _read_json(droot / "runs" / run_id / "plan.json")
    record_path = _run_record_path(droot, run_id)
    record = _read_json(record_path)
    if not record:
        # Check if an offline ZIP export exists without any in-place upgrade
        exports_dir = droot / "runs" / run_id / "artifacts"
        exported = any(exports_dir.glob("*.zip")) if exports_dir.is_dir() else False
        pid = (resolved_plan or {}).get("plugin_id")
        return {
            "state": "exported_only" if exported else "not_upgraded",
            "plugin_id": pid,
            "plugin_display_name": resolve_plugin_display_name(
                pid, plan=resolved_plan, data_root=droot, services=services
            ),
            "installed_version": None,
            "target_version": None,
            "backup_id": None,
            "backup_dir": None,
            "applied_at": None,
            "rolled_back_at": None,
            "restored_version": None,
            "candidate_snapshot_sha256": None,
            "loaded_session_receipt": None,
        }

    state = str(record.get("state") or "not_upgraded")
    plugin_id = record.get("plugin_id") or (resolved_plan or {}).get("plugin_id")
    rdir = _receipts_dir(services)
    if isinstance(plugin_id, str) and plugin_id and rdir is not None:
        receipt = _read_json(rdir / f"{plugin_id}.json")
        if receipt and receipt.get("plugin_id") == plugin_id:
            loaded_at = receipt.get("loaded_at")
            if state == "installed_pending_reload":
                applied_at = float(record.get("applied_at") or 0.0)
                if (
                    receipt.get("loaded_version") == record.get("target_version")
                    and receipt.get("fingerprint") == record.get("installed_fingerprint")
                    and isinstance(loaded_at, (int, float))
                    and float(loaded_at) >= applied_at
                ):
                    record["state"] = "loaded_in_new_session"
                    record["loaded_session_receipt"] = {
                        "session_id": receipt.get("session_id"),
                        "request_id": receipt.get("request_id"),
                        "loaded_version": receipt.get("loaded_version"),
                        "fingerprint": receipt.get("fingerprint"),
                        "loaded_at": receipt.get("loaded_at"),
                    }
                    _write_json_atomic(record_path, record)
            elif state == "rolled_back_pending_reload":
                rb_at = float(record.get("rolled_back_at") or 0.0)
                if (
                    receipt.get("loaded_version") == record.get("restored_version")
                    and receipt.get("fingerprint") == record.get("restored_fingerprint")
                    and isinstance(loaded_at, (int, float))
                    and float(loaded_at) >= rb_at
                ):
                    record["state"] = "rolled_back_loaded"
                    record["loaded_session_receipt"] = {
                        "session_id": receipt.get("session_id"),
                        "request_id": receipt.get("request_id"),
                        "loaded_version": receipt.get("loaded_version"),
                        "fingerprint": receipt.get("fingerprint"),
                        "loaded_at": receipt.get("loaded_at"),
                    }
                    _write_json_atomic(record_path, record)

    display_name = resolve_plugin_display_name(
        plugin_id, plan=resolved_plan, data_root=droot, services=services
    ) or _pick_localized_text(record.get("plugin_display_name"))
    return {
        "state": record.get("state"),
        "plugin_id": plugin_id,
        "plugin_display_name": display_name,
        "installed_version": record.get("installed_version"),
        "target_version": record.get("target_version"),
        "backup_id": record.get("backup_id"),
        "backup_dir": record.get("backup_dir"),
        "applied_at": record.get("applied_at"),
        "rolled_back_at": record.get("rolled_back_at"),
        "restored_version": record.get("restored_version"),
        "live_unload_confirmed": record.get("live_unload_confirmed"),
        "candidate_snapshot_sha256": record.get("candidate_snapshot_sha256"),
        "loaded_session_receipt": record.get("loaded_session_receipt"),
    }
