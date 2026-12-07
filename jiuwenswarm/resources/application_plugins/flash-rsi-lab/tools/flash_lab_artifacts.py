"""Read registered run artifacts and export selected candidates (T09)."""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import os
import shutil
import subprocess
from tempfile import TemporaryDirectory
import zipfile
from pathlib import Path
from typing import Any

from flash_lab_models import LabError
from vendor_compat import load_platform_proc

MAX_BYTES = 1024 * 1024


def read_artifact(
    run_root: Path, artifact_id: str, *, offset: int = 0, limit: int | None = None
) -> dict[str, Any]:
    path = _artifact_path(run_root, artifact_id)
    data = path.read_bytes()
    start = max(int(offset or 0), 0)
    if start > len(data):
        raise LabError("REFERENCE_MISMATCH", "offset 超出制品长度")
    size = min(int(limit) if limit else MAX_BYTES, MAX_BYTES)
    chunk = data[start:start + size]
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    try:
        text = chunk.decode("utf-8")
        encoding, content = "text", text
    except UnicodeDecodeError:
        encoding, content = "base64", base64.b64encode(chunk).decode("ascii")
    return {
        "artifact_id": artifact_id,
        "media_type": media_type,
        "digest": hashlib.sha256(data).hexdigest(),
        "total_bytes": len(data),
        "offset": start,
        "next_offset": min(start + len(chunk), len(data)),
        "encoding": encoding,
        "content": content,
    }


def export_candidate(
    run_root: Path, *, version_ref: str | None, idempotency_key: str, services: Any
) -> dict[str, Any]:
    root = Path(run_root).resolve()
    final = _json(root / "final.json")
    if not final or not final.get("accepted") or not final.get("selected_ref"):
        raise LabError("EXPORT_NOT_ALLOWED", "没有门禁通过的选中候选")
    if version_ref and version_ref != final.get("selected_ref"):
        raise LabError("REFERENCE_MISMATCH", "version_ref 与最终选中不一致")
    if not isinstance(idempotency_key, str) or not idempotency_key:
        raise LabError("IDEMPOTENCY_REQUIRED", "缺少 idempotency_key")

    python = getattr(services, "runner_python", None)
    if python is None:
        raise LabError("RUNTIME_NOT_READY", "runtime manifest 缺少解释器")
    exports = root / "exports"
    artifacts = root / "artifacts"
    if exports.is_symlink() or artifacts.is_symlink():
        raise LabError("REFERENCE_MISMATCH", "导出或制品目录不能是符号链接")
    exports.mkdir(exist_ok=True)
    digest_key = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:8]
    stem = str(final["selected_ref"])[:24]
    if not stem or "/" in stem or "\\" in stem or ".." in stem:
        raise LabError("REFERENCE_MISMATCH", "选中版本引用无效")
    artifact_id = f"{stem}-{digest_key}.zip"
    registered = artifacts / artifact_id
    if registered.is_symlink():
        raise LabError("REFERENCE_MISMATCH", "已登记导出不能是符号链接")
    # A cached ZIP is an artifact, never permission to export. Always ask the
    # runner to recheck the current decision, gates and evaluated snapshot.
    with TemporaryDirectory(prefix=".export-check-", dir=exports) as temporary:
        destination = Path(temporary) / artifact_id
        subcmd_builder = getattr(services, "runner_subcommand", None)
        if callable(subcmd_builder):
            cmd = subcmd_builder("export", "--run", str(root), "--output", str(destination))
        else:
            cmd = [str(python), "-X", "utf8", "-m", "workswarm_rsi_flash", "export",
                   "--run", str(root), "--output", str(destination)]
        pproc = load_platform_proc()
        env_builder = getattr(services, "runner_env", None)
        if callable(env_builder):
            env = env_builder()
        else:
            env = pproc.utf8_env(os.environ)
            plugin_root = Path(__file__).resolve().parent.parent
            extra = [
                str(plugin_root / "runner"),
                str(plugin_root / "flashrsi_vendor"),
                str(plugin_root / "vendor_host_helpers"),
            ]
            existing = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = os.pathsep.join(extra + ([existing] if existing else []))
        extra_kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)} if pproc.is_windows() else {}
        process = subprocess.run(
            cmd,
            capture_output=True, text=True, encoding="utf-8", timeout=120, env=env,
            **extra_kw,
        )
        if process.returncode != 0:
            raise LabError("EXPORT_NOT_ALLOWED", (process.stdout or process.stderr)[-500:])
        receipt = _json_text(process.stdout)
        if (receipt.get("exported") is not True or not destination.is_file()
                or receipt.get("digest") != hashlib.sha256(destination.read_bytes()).hexdigest()):
            raise LabError("EXPORT_NOT_ALLOWED", "运行器未返回可验证的导出回执")
        registered.parent.mkdir(parents=True, exist_ok=True)
        if not _same_package(registered, destination):
            shutil.copy2(destination, registered)
    return {
        "exported": True,
        "artifact_id": artifact_id,
        "digest": hashlib.sha256(registered.read_bytes()).hexdigest(),
        "local_loaded": None,
    }


def _same_package(cached: Path, verified: Path) -> bool:
    """Ignore ZIP timestamp changes while preserving an identical cached receipt."""
    if not cached.is_file():
        return False
    try:
        with zipfile.ZipFile(cached) as old, zipfile.ZipFile(verified) as new:
            old_entries, new_entries = old.infolist(), new.infolist()
            if [(item.filename, item.file_size) for item in old_entries] != [
                (item.filename, item.file_size) for item in new_entries
            ]:
                return False
            return all(old.read(item) == new.read(item.filename) for item in old_entries)
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError):
        return False


def _artifact_path(run_root: Path, artifact_id: str) -> Path:
    if (not isinstance(artifact_id, str) or not artifact_id
            or "/" in artifact_id or "\\" in artifact_id or ".." in artifact_id):
        raise LabError("REFERENCE_MISMATCH", "artifact_id 无效")
    path = Path(run_root) / "artifacts" / artifact_id
    root = Path(run_root).resolve()
    if (path.is_symlink() or path.parent.is_symlink()
            or not path.resolve().is_relative_to(root / "artifacts") or not path.is_file()):
        raise LabError("REFERENCE_MISMATCH", f"制品不属于该运行: {artifact_id}")
    return path


def _json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _json_text(text: str) -> dict:
    try:
        value = json.loads(text or "{}")
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}
