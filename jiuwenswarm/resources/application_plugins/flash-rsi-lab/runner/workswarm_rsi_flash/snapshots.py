"""Source snapshots and restricted candidate patches (T04)."""

from __future__ import annotations

import contextlib
import difflib
import hashlib
import json
import os
import shutil
import stat
from pathlib import Path, PurePosixPath, PureWindowsPath

from ._platform_compat import platform_fs as _platform_fs
from .contracts import InputError, SourceFile, SourceManifest


def freeze_source(source_root: Path, destination: Path) -> SourceManifest:
    source = _source_root(source_root)
    destination = _fresh_destination(source, destination)
    _copy_tree(source, destination)
    return _manifest(destination)


def apply_candidate(
    source_root: Path,
    destination: Path,
    patch_text: str,
    *,
    editable_paths: tuple[str, ...],
    edit_budget: int,
    add_only: bool = False,
) -> SourceManifest:
    source = _source_root(source_root)
    if isinstance(edit_budget, bool) or not isinstance(edit_budget, int) or edit_budget < 1:
        raise InputError("PATCH_INVALID", "edit_budget 必须是正整数")
    editable = {_normalize_relative(path) for path in editable_paths}
    edits = _parse_patch(patch_text)
    if len(edits) > edit_budget:
        raise InputError("PATCH_INVALID", "补丁编辑数超过 edit_budget")

    originals: dict[str, str] = {}
    updated: dict[str, str] = {}
    for edit in edits:
        relative = _normalize_relative(edit["path"])
        if relative not in editable:
            raise InputError("PATCH_INVALID", f"路径不在 editable_paths 中: {relative}")
        target = edit["target"]
        if not target:
            raise InputError("PATCH_INVALID", "patch target 不能为空")
        content = edit["content"]
        if add_only:
            if target not in content:
                raise InputError(
                    "PATCH_INVALID",
                    f"ADD-only 约束违背：{relative} 中 content 必须完整保留原 target",
                )
            if content == target:
                raise InputError(
                    "PATCH_INVALID",
                    f"ADD-only 约束违背：{relative} 中 content 未包含增量内容",
                )
        target = _platform_fs.normalize_lf(target)
        content = _platform_fs.normalize_lf(content)
        if relative not in updated:
            originals[relative] = _read_text(source, relative)
            updated[relative] = originals[relative]
        current = updated[relative]
        occurrences = current.count(target)
        if occurrences != 1:
            raise InputError(
                "PATCH_INVALID",
                f"{relative} 中 target 出现 {occurrences} 次，必须恰好 1 次",
            )
        updated[relative] = current.replace(target, content, 1)

    destination = _fresh_destination(source, destination)
    _copy_tree(source, destination)
    for relative, text in updated.items():
        target_path = destination / relative
        if target_path.exists():
            with contextlib.suppress(OSError):
                os.chmod(_platform_fs.win_long_path(target_path), stat.S_IWRITE | stat.S_IREAD)
        _platform_fs.write_utf8_lf(target_path, text)
        if not _platform_fs.is_windows():
            with contextlib.suppress(OSError):
                shutil.copymode(source / relative, target_path)
    return _manifest(destination)


def compute_patch_diffs(
    before: SourceManifest,
    after: SourceManifest,
) -> list[dict[str, str]]:
    """Compute per-file SHA-256 and unified diff for files changed between two snapshots."""
    before_root = Path(before.root_ref)
    after_root = Path(after.root_ref)
    before_map = before.by_path
    after_map = after.by_path
    diffs: list[dict[str, str]] = []
    for relative in sorted(set(before_map) | set(after_map)):
        b_item = before_map.get(relative)
        a_item = after_map.get(relative)
        b_sha = b_item.sha256 if b_item else ""
        a_sha = a_item.sha256 if a_item else ""
        if b_sha == a_sha:
            continue
        b_lines = (
            _platform_fs.normalize_lf(
                (before_root / relative).read_text(encoding="utf-8", errors="replace")
            ).splitlines(keepends=True)
            if b_item and (before_root / relative).is_file()
            else []
        )
        a_lines = (
            _platform_fs.normalize_lf(
                (after_root / relative).read_text(encoding="utf-8", errors="replace")
            ).splitlines(keepends=True)
            if a_item and (after_root / relative).is_file()
            else []
        )
        unified = "".join(
            difflib.unified_diff(
                b_lines,
                a_lines,
                fromfile=f"a/{relative}",
                tofile=f"b/{relative}",
            )
        )
        diffs.append(
            {
                "path": relative,
                "before_sha256": b_sha,
                "after_sha256": a_sha,
                "unified_diff": unified,
            }
        )
    return diffs


def _source_root(source_root: Path) -> Path:
    source = Path(source_root).expanduser().resolve()
    if not source.is_dir():
        raise InputError("SNAPSHOT_INVALID", f"源材料目录不存在: {source}")
    return source


def _fresh_destination(source: Path, destination: Path) -> Path:
    destination = Path(destination).expanduser().absolute()
    resolved = destination.resolve()
    if resolved == source or source in resolved.parents:
        raise InputError("SNAPSHOT_INVALID", "快照目标不能位于源目录内")
    if destination.exists():
        raise InputError("SNAPSHOT_INVALID", f"快照目标已存在: {destination}")
    return destination


_CACHE_DIR_NAMES = frozenset({"__pycache__", ".pytest_cache"})
_CACHE_FILE_NAMES = frozenset({".DS_Store"})
_CACHE_SUFFIXES = frozenset({".pyc", ".pyo"})


def _is_runtime_cache(relative: Path) -> bool:
    return (
        any(part in _CACHE_DIR_NAMES for part in relative.parts)
        or relative.name in _CACHE_FILE_NAMES
        or relative.suffix.lower() in _CACHE_SUFFIXES
    )


def _copy_tree(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True)
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if _is_runtime_cache(relative):
            continue
        target = destination / relative
        if path.is_symlink():
            resolved = path.resolve()
            if not resolved.is_relative_to(source):
                raise InputError("SNAPSHOT_INVALID", f"符号链接越界: {relative}")
            if not resolved.is_file():
                raise InputError("SNAPSHOT_INVALID", f"不支持目录符号链接: {relative}")
            target.parent.mkdir(parents=True, exist_ok=True)
            # Freeze bytes, never retain a live pointer into the user's source tree.
            shutil.copy2(_platform_fs.win_long_path(resolved), _platform_fs.win_long_path(target))
        elif path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif path.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(_platform_fs.win_long_path(path), _platform_fs.win_long_path(target))
        else:
            raise InputError("SNAPSHOT_INVALID", f"不支持的文件类型: {relative}")


def _manifest(root: Path) -> SourceManifest:
    files = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(root)
        if _is_runtime_cache(relative):
            continue
        data = path.read_bytes()
        files.append(
            SourceFile(
                path=relative.as_posix(),
                sha256=hashlib.sha256(data).hexdigest(),
                size=len(data),
                executable=_platform_fs.is_executable_mode(path, path.stat().st_mode),
            )
        )
    digest = hashlib.sha256(
        json.dumps(
            [
                {
                    "path": item.path,
                    "sha256": item.sha256,
                    "size": item.size,
                    "executable": item.executable,
                }
                for item in files
            ],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return SourceManifest(digest=digest, files=tuple(files), root_ref=str(root))


def _normalize_relative(path: str) -> str:
    if not isinstance(path, str) or not path.strip():
        raise InputError("PATCH_INVALID", "patch path 必须是非空文本")
    pure = PurePosixPath(path)
    win_pure = PureWindowsPath(path)
    if (
        pure.is_absolute()
        or win_pure.is_absolute()
        or bool(win_pure.drive)
        or path.startswith("/")
        or "\\" in path
    ):
        raise InputError("PATCH_INVALID", f"patch path 必须是相对路径: {path!r}")
    if any(part == ".." for part in pure.parts):
        raise InputError("PATCH_INVALID", f"patch path 不能包含 ..: {path!r}")
    normalized = pure.as_posix()
    if not normalized or normalized == ".":
        raise InputError("PATCH_INVALID", f"patch path 无效: {path!r}")
    return normalized


def _read_text(source: Path, relative: str) -> str:
    path = source / relative
    resolved = path.resolve()
    if not resolved.is_relative_to(source) or not resolved.is_file():
        raise InputError("PATCH_INVALID", f"patch 目标不存在或越界: {relative}")
    try:
        return _platform_fs.read_utf8_lf(resolved)
    except UnicodeDecodeError as exc:
        raise InputError("PATCH_INVALID", f"patch 目标不是 UTF-8 文本: {relative}") from exc


def _parse_patch(patch_text: str) -> list[dict[str, str]]:
    if not isinstance(patch_text, str) or not patch_text.strip():
        raise InputError("PATCH_INVALID", "补丁不能为空")
    try:
        payload = json.loads(patch_text)
    except json.JSONDecodeError as exc:
        raise InputError("PATCH_INVALID", f"补丁不是合法 JSON: {exc.msg}") from exc
    if not isinstance(payload, dict):
        raise InputError("PATCH_INVALID", "补丁必须是对象")
    edits = payload.get("edits")
    if isinstance(edits, dict) and edits:
        edits = [edits]
    if not isinstance(edits, list) or not edits:
        raise InputError("PATCH_INVALID", "补丁必须包含至少一个编辑")
    parsed: list[dict[str, str]] = []
    for index, edit in enumerate(edits):
        if not isinstance(edit, dict):
            raise InputError("PATCH_INVALID", f"edits[{index}] 必须是对象")
        if edit.get("op") != "replace":
            raise InputError("PATCH_INVALID", f"edits[{index}].op 必须是 replace")
        for key in ("path", "target", "content"):
            if not isinstance(edit.get(key), str):
                raise InputError("PATCH_INVALID", f"edits[{index}].{key} 必须是文本")
        parsed.append(
            {
                "path": edit["path"],
                "target": edit["target"],
                "content": edit["content"],
            }
        )
    return parsed
