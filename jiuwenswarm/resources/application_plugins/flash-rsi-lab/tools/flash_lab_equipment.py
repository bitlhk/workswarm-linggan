"""Identify current session equipment without copying plugin files."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_MAX_BYTES = 64 * 1024 * 1024
_MAX_FILES = 2000


def _session_equipment(session_id: str) -> dict[str, Any]:
    from jiuwenswarm.server.runtime.session.session_metadata import get_session_metadata
    metadata = get_session_metadata(session_id, cache_bust=True, enable_writeback=False)
    if not isinstance(metadata, dict) or not metadata:
        raise ValueError('session metadata unavailable')
    return metadata.get('session_equipment') or {}


def _plugin_dir(name: str) -> Path:
    from jiuwenswarm.server.runtime.extension_package_manager import resolve_plugin_dir
    return resolve_plugin_dir(name)


def _list_installed_plugin_dirs() -> list[tuple[str, Path]]:
    """Return installed (plugin_id, plugin_dir) pairs from WorkSwarm's local & built-in shelves."""
    from jiuwenswarm.server.runtime.extension_package_manager import (
        get_local_root,
        _built_in_root,
    )
    found: dict[str, Path] = {}
    for root in (get_local_root('plugin_packages'), _built_in_root('plugin_packages')):
        if not isinstance(root, Path) or root.is_symlink() or not root.is_dir():
            continue
        try:
            children = sorted(root.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for child in children:
            if child.name.startswith('.') or child.is_symlink() or not child.is_dir():
                continue
            manifest_path = child / 'manifest.json'
            if manifest_path.is_symlink() or not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding='utf-8-sig'))
            except (OSError, ValueError):
                continue
            if not isinstance(manifest, dict) or manifest.get('package_type') != 'plugin':
                continue
            pid = manifest.get('id') or child.name
            if isinstance(pid, str) and pid.strip() and pid not in found:
                found[pid.strip()] = child
    return list(found.items())


def _observed_skills(records: list[dict[str, Any]]) -> set[str]:
    names: set[str] = set()
    for row in records:
        if row.get('event_type') != 'chat.tool_call':
            continue
        call = row.get('tool_call')
        if not isinstance(call, dict) or (call.get('name') or call.get('tool_name')) != 'skill_tool':
            continue
        args = call.get('arguments')
        if isinstance(args, str):
            try: args = json.loads(args)
            except (ValueError, TypeError): continue
        if isinstance(args, dict) and isinstance(args.get('skill_name'), str) and args['skill_name'].strip():
            names.add(args['skill_name'].strip())
    return names


def collect_equipment(session_id: str, records: list[dict[str, Any]]) -> tuple[dict[str, Any], list[tuple[str, str, bytes]]]:
    """Inspect current metadata; session equipment is not a per-turn snapshot."""
    try:
        equipment = _session_equipment(session_id)
        if not isinstance(equipment, dict): equipment = {}
        available = True
    except Exception:
        equipment = {}; available = False
    raw_names = equipment.get('plugin_names')
    names = list(dict.fromkeys(name for name in raw_names if isinstance(name, str) and name)) if isinstance(raw_names, list) else []
    raw_connectors = equipment.get('mcp')
    connectors = list(dict.fromkeys(name for name in raw_connectors if isinstance(name, str) and name)) if isinstance(raw_connectors, list) else []
    observed_skills = _observed_skills(records)
    entries: list[dict[str, Any]] = []
    payload: list[tuple[str, str, bytes]] = []
    for name in names:
        item: dict[str, Any] = {'name': name, 'selection_source': 'session_equipment',
                                'historical_identity_verified': False, 'snapshot_status': 'unavailable',
                                'observed_skills': [], 'skills': [], 'prompt_sections': [], 'mcps': [], 'files': []}
        try:
            root = _plugin_dir(name)
            if root.is_symlink() or not root.is_dir(): raise ValueError('plugin directory unavailable')
            manifest_path = root/'manifest.json'
            if manifest_path.is_symlink() or not manifest_path.is_file(): raise ValueError('plugin manifest unavailable')
            if manifest_path.stat().st_size > 1024 * 1024: raise ValueError('plugin manifest exceeds snapshot limits')
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            if not isinstance(manifest, dict): raise ValueError('plugin manifest invalid')
            declared_skills = [Path(x['dir']).name for x in manifest.get('skills', [])
                               if isinstance(x, dict) and isinstance(x.get('dir'), str)] if isinstance(manifest.get('skills'), list) else []
            declared_prompts = [dict(x) for x in manifest.get('prompt_sections', [])
                                if isinstance(x, dict)] if isinstance(manifest.get('prompt_sections'), list) else []
            declared_mcps = [{'name': str(x.get('name') or ''), 'transport': str(x.get('transport') or '')}
                             for x in manifest.get('mcps', [])
                             if isinstance(x, dict)] if isinstance(manifest.get('mcps'), list) else []
            # Arbitrary plugin files may contain secrets in any format; a pattern
            # match cannot establish that it is safe to copy their bytes. Until a
            # trusted producer supplies a verified non-secret snapshot contract,
            # preserve metadata only and mark the snapshot unavailable.
            item.update(version='',
                        skills=declared_skills,
                        prompt_sections=declared_prompts,
                        mcps=declared_mcps,
                        observed_skills=sorted(observed_skills.intersection(declared_skills)),
                        reason='插件文件尚无可信安全采集机制，未复制；不能验证任务时版本')
        except Exception as exc:
            item['reason'] = str(exc)[:200] if isinstance(exc, ValueError) else '无法读取当前安装的插件包'
        entries.append(item)
    return ({'record_source':'session_equipment_current_state', 'metadata_available':available,
             'connectors_known': available and isinstance(raw_connectors, list),
             'plugins':entries, 'connectors':[{'name':name,'status':'selected_unverified'} for name in connectors],
             'unmatched_observed_skills':sorted(observed_skills - {s for x in entries for s in x['observed_skills']})}, payload)
