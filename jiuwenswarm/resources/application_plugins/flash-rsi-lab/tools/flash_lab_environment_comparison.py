"""Fail-closed comparison of two externally verified environment snapshots.

This module does not capture, authenticate, or replay environments. A caller
must supply a trusted provenance verifier; it is intentionally not wired to
any production acceptance gate.
"""
from __future__ import annotations

import re
from copy import deepcopy
from pathlib import PurePosixPath
from typing import Any, Callable

_FIELDS = ('model', 'mode', 'system_prompt', 'plugins', 'skills', 'experts',
           'tools', 'connectors', 'subagents')
_COLLECTIONS = ('plugins', 'skills', 'experts', 'tools', 'connectors', 'subagents')
_BINDING = ('session_id', 'request_id', 'run_id', 'candidate_id')
_SHA = re.compile(r'[0-9a-f]{64}\Z')


def _known(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip()) and value.strip().lower() not in {'unknown', 'unverified', 'missing'}
    if isinstance(value, dict):
        return all(isinstance(k, str) and k and _known(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_known(item) for item in value)
    return isinstance(value, (bool, int, float))


def _files(item: dict) -> bool:
    files = item.get('files')
    return (isinstance(files, dict) and bool(files) and all(
        isinstance(k, str) and bool(k) and '\\' not in k and not PurePosixPath(k).is_absolute()
        and all(part not in ('', '.', '..') for part in k.split('/')) and isinstance(v, str) and _SHA.fullmatch(v)
        for k, v in files.items()))


def _items(value: Any, kind: str) -> bool:
    if not isinstance(value, list):
        return False
    ids = set()
    for item in value:
        if not isinstance(item, dict) or not _known(item):
            return False
        ident = item.get('id')
        if not isinstance(ident, str) or not ident.strip() or ident in ids:
            return False
        ids.add(ident)
        if kind in ('plugins', 'skills', 'experts'):
            if not isinstance(item.get('version'), str) or not item['version'].strip() or not _files(item):
                return False
        elif kind == 'tools':
            if not isinstance(item.get('schema'), dict) or not item['schema'] or not isinstance(item.get('loading'), str) or not isinstance(item.get('permissions'), dict) or not item['permissions']:
                return False
        elif kind == 'connectors':
            if not isinstance(item.get('identity'), str) or not item['identity'].strip() or not isinstance(item.get('authorization_ref'), str) or not item['authorization_ref'].strip() or not isinstance(item.get('scope'), list):
                return False
        elif kind == 'subagents':
            if not isinstance(item.get('config'), dict) or not item['config'] or not isinstance(item.get('capabilities'), dict) or not item['capabilities']:
                return False
    return True


def _valid(field: str, value: Any) -> bool:
    if not _known(value):
        return False
    if field == 'mode':
        return isinstance(value, str)
    if field == 'model':
        return isinstance(value, dict) and isinstance(value.get('id'), str) and bool(value['id']) and isinstance(value.get('config'), dict) and bool(value['config'])
    if field == 'system_prompt':
        return isinstance(value, dict) and isinstance(value.get('sha256'), str) and bool(_SHA.fullmatch(value['sha256'])) and isinstance(value.get('config'), dict) and bool(value['config'])
    return _items(value, field)


def _canonical(field: str, value: Any, order: str) -> Any:
    result = deepcopy(value)
    if field not in _COLLECTIONS:
        return result
    for item in result:
        if field == 'connectors' and all(isinstance(scope, str) for scope in item['scope']):
            item['scope'] = sorted(item['scope'])
    return sorted(result, key=lambda item: item['id']) if order == 'set' else result


def _authorized_view(baseline: dict, candidate: dict, grants: Any) -> tuple[dict, bool]:
    result = deepcopy(baseline)
    if not isinstance(grants, list):
        return result, False
    seen = set()
    for grant in grants:
        if not isinstance(grant, dict) or set(grant) != {'kind', 'id', 'path', 'before', 'after'}:
            return result, False
        kind, identity, path, before, after = (grant[k] for k in ('kind', 'id', 'path', 'before', 'after'))
        if kind not in ('plugins', 'skills') or not all(isinstance(x, str) and x for x in (identity,path,before,after)):
            return result, False
        if '\\' in path or PurePosixPath(path).is_absolute() or any(part in ('', '.', '..') for part in path.split('/')) or not _SHA.fullmatch(before) or not _SHA.fullmatch(after) or before == after:
            return result, False
        key=(kind,identity,path)
        if key in seen:
            return result, False
        seen.add(key)
        left = [x for x in result.get(kind, []) if isinstance(x, dict) and x.get('id') == identity] if isinstance(result.get(kind), list) else []
        right = [x for x in candidate.get(kind, []) if isinstance(x, dict) and x.get('id') == identity] if isinstance(candidate.get(kind), list) else []
        if len(left)!=1 or len(right)!=1 or not isinstance(left[0].get('files'),dict) or not isinstance(right[0].get('files'),dict) or left[0]['files'].get(path)!=before or right[0]['files'].get(path)!=after:
            return result, False
        left[0]['files'][path]=after
    return result, True


def compare_environment(baseline: Any, candidate: Any, *, verify_provenance: Callable[[dict], bool] | None = None,
                        authorized_file_changes: list[dict] | None = None,
                        expected_binding: dict | None = None,
                        verify_authorization: Callable[[dict, dict], bool] | None = None) -> dict:
    missing: list[str] = []
    differences: list[str] = []
    binding_valid = (isinstance(expected_binding, dict) and set(expected_binding) == set(_BINDING)
                     and all(isinstance(expected_binding.get(k), str) and _known(expected_binding[k]) for k in _BINDING))
    if not binding_valid:
        missing.append('expected_binding')
    for label, snap in (('baseline', baseline), ('candidate', candidate)):
        if not isinstance(snap, dict):
            missing.extend(f'{label}.{field}' for field in _FIELDS)
            missing.append(f'{label}.provenance')
            continue
        for field in _FIELDS:
            if not _valid(field, snap.get(field)):
                missing.append(f'{label}.{field}')
        if not binding_valid or snap.get('binding') != expected_binding:
            missing.append(f'{label}.binding')
        orders = snap.get('order_semantics')
        if not isinstance(orders, dict) or set(orders) != set(_COLLECTIONS) or any(orders[k] not in ('ordered', 'set') for k in _COLLECTIONS):
            missing.append(f'{label}.order_semantics')
        try:
            provenance = snap.get('provenance')
            trusted = (isinstance(provenance, dict) and bool(provenance) and _known(provenance)
                       and callable(verify_provenance) and verify_provenance(snap) is True)
        except Exception:
            trusted = False
        if not trusted:
            missing.append(f'{label}.provenance')
    if isinstance(baseline, dict) and isinstance(candidate, dict):
        view, valid_grants = _authorized_view(baseline, candidate, [] if authorized_file_changes is None else authorized_file_changes)
        if authorized_file_changes:
            try:
                valid_grants = valid_grants and binding_valid and callable(verify_authorization) and all(
                    verify_authorization(grant, expected_binding) is True for grant in authorized_file_changes)
            except Exception:
                valid_grants = False
        if not valid_grants:
            missing.append('authorized_file_changes')
        baseline_order, candidate_order = baseline.get('order_semantics'), candidate.get('order_semantics')
        if isinstance(baseline_order,dict) and isinstance(candidate_order,dict) and baseline_order != candidate_order:
            differences.append('order_semantics')
        for field in _FIELDS:
            order = baseline_order.get(field,'ordered') if isinstance(baseline_order,dict) else 'ordered'
            if _valid(field, baseline.get(field)) and _valid(field, candidate.get(field)) and _canonical(field, view[field],order) != _canonical(field, candidate[field],order):
                differences.append(field)
    return {'verified': not missing and not differences, 'missing': missing, 'differences': differences}
