"""Freeze selected conversation evidence; no optimization or model call occurs."""
from __future__ import annotations

import hashlib
import base64
import binascii
import json
import os
import secrets
import shutil
import stat
from pathlib import Path
from typing import Any

from flash_lab_models import LabError
from flash_lab_tasks import session_records, task_turns
from flash_lab_equipment import collect_equipment
from flash_lab_rubric_discovery import discover_rubric
from flash_lab_rubric_parse import parse_rubric_deterministic
import runtime_capture_binding
import flash_lab_subagent_trace
from vendor_compat import load_platform_fs

_MAX_MATERIAL_BYTES = 128 * 1024 * 1024


def _read_bounded(path: Path, limit: int) -> bytes:
    """Read one stable regular file, bounded before allocating its contents."""
    pfs = load_platform_fs()
    target = Path(path)
    if target.is_symlink():
        raise OSError('symlink forbidden')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    fd = os.open(pfs.win_long_path(target), flags)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise OSError('not a regular file')
        if before.st_size > limit:
            raise LabError('MATERIAL_TOO_LARGE', '所选材料超过大小限制')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            content = stream.read(limit + 1)
        after = os.fstat(fd)
        if len(content) > limit:
            raise LabError('MATERIAL_TOO_LARGE', '所选材料超过大小限制')
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
                after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
            raise OSError('file changed during read')
        return content
    finally:
        os.close(fd)


def session_assets(session_id: str) -> list[dict]:
    from jiuwenswarm.server.runtime.session_assets import SessionAssetManager
    return SessionAssetManager()._load(session_id)


def report_delivery_matches(row: dict, source_path: str, name: str) -> bool:
    """Bind a generated asset to a reply or an exact native file-delivery path."""
    if row.get('event_type') == 'chat.final':
        return isinstance(row.get('content'), str) and name in row['content']
    if row.get('event_type') == 'chat.file' and isinstance(source_path, str):
        files = row.get('files')
        return isinstance(files, list) and any(
            isinstance(item, dict) and item.get('path') == source_path for item in files)
    return False


def _capture_reports(session_id: str, selected: list[dict], *, budget: int | None = None) -> tuple[list[dict], list[tuple[str, bytes]]]:
    """Capture registered generated HTML files or explicit chat.file HTML deliveries.

    This binds current bytes and the observed reply, not the historical bytes.
    """
    reports, files = [], []
    total_bytes = 0
    budget = _MAX_MATERIAL_BYTES if budget is None else budget
    assets = session_assets(session_id)
    non_generated_paths = {
        asset.get('path') for asset in assets
        if isinstance(asset, dict) and asset.get('source') != 'generated' and isinstance(asset.get('path'), str)
    }
    candidates: list[tuple[str | None, str]] = []
    seen_paths: set[str] = set()
    for asset in assets:
        raw = asset.get('path') if isinstance(asset, dict) else None
        if isinstance(asset, dict) and asset.get('source') == 'generated' and isinstance(raw, str) and raw not in seen_paths:
            seen_paths.add(raw)
            candidates.append((asset.get('asset_id'), raw))
    for row in selected:
        if row.get('event_type') != 'chat.file' or not isinstance(row.get('files'), list):
            continue
        for item in row['files']:
            raw = item.get('path') if isinstance(item, dict) else None
            if isinstance(raw, str) and raw not in seen_paths and raw not in non_generated_paths:
                seen_paths.add(raw)
                candidates.append((item.get('asset_id') or f'chat_file_{len(candidates):03d}', raw))
    for asset_id, raw in candidates:
        path = Path(raw)
        suffix = path.suffix.lower()
        if suffix not in ('.html', '.htm', '.md', '.txt') or not path.is_absolute():
            continue
        request_ids = list(dict.fromkeys(row.get('request_id') for row in selected
                          if row.get('request_id') and report_delivery_matches(row, raw, path.name)))
        if not request_ids or path.is_symlink():
            continue
        try:
            if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
                continue
            content = _read_bounded(path, min(16 * 1024 * 1024, budget - total_bytes))
            if len(content) > 16 * 1024 * 1024:
                continue
        except OSError:
            continue
        snapshot_ext = '.html' if suffix in ('.html', '.htm') else suffix
        snapshot_path = f'reports/{len(reports):03d}{snapshot_ext}'
        reports.append({'asset_id': asset_id, 'name': path.name,
                        'request_ids': request_ids, 'source_path': str(path),
                        'size': len(content), 'sha256': hashlib.sha256(content).hexdigest(),
                        'snapshot_path': snapshot_path, 'historical_content_verified': False})
        files.append((snapshot_path, content))
        total_bytes += len(content)
    return reports, files


def _supplements(raw: Any) -> tuple[list[dict[str, Any]], list[tuple[str, bytes]]]:
    if raw is None: return [], []
    if not isinstance(raw, list) or len(raw) > 10:
        raise LabError('MATERIAL_INVALID', '评价补充资料最多 10 个文件')
    metadata, payload = [], []
    total = 0
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict) or set(entry) != {'name', 'content_base64'}:
            raise LabError('MATERIAL_INVALID', '评价补充资料格式无效')
        name, encoded = entry.get('name'), entry.get('content_base64')
        if (not isinstance(name, str) or not name or len(name) > 255 or '/' in name or '\\' in name
                or name in ('.', '..') or not isinstance(encoded, str) or len(encoded) > 6 * 1024 * 1024):
            raise LabError('MATERIAL_INVALID', '评价补充资料名称或大小无效')
        try: content = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error): raise LabError('MATERIAL_INVALID', '评价补充资料编码无效') from None
        total += len(content)
        if len(content) > 4 * 1024 * 1024 or total > 4 * 1024 * 1024:
            raise LabError('MATERIAL_INVALID', '评价补充资料超过大小限制')
        path = f'supplements/{index:03d}'
        metadata.append({'name':name, 'size':len(content), 'sha256':hashlib.sha256(content).hexdigest(), 'snapshot_path':path})
        payload.append((path, content))
    return metadata, payload


def _prepare(session_id: str, request_ids: Any, supplements: Any = None) -> tuple:
    if (not isinstance(request_ids, list) or not request_ids or len(request_ids) > 100
            or any(not isinstance(value, str) or not value for value in request_ids)
            or len(set(request_ids)) != len(request_ids)):
        raise LabError('MATERIAL_SELECTION_INVALID', '请选择 1 至 100 个不同的已完成任务轮次')
    records = session_records(session_id)
    turns = task_turns(session_id, records)
    available = {row['request_id'] for row in turns}
    if not set(request_ids) <= available:
        raise LabError('MATERIAL_SELECTION_INVALID', '所选轮次不存在、尚未完成或无法可靠识别')
    selected = [row for row in records if isinstance(row, dict) and row.get('request_id') in request_ids]
    execution_models = [{'request_id': turn['request_id'], **turn['execution_model']}
                        for turn in turns if turn['request_id'] in request_ids]
    data = (json.dumps(selected, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode('utf-8')
    records_sha256 = hashlib.sha256(data).hexdigest()
    equipment, plugin_files = collect_equipment(session_id, selected)
    supplement_info, supplement_files = _supplements(supplements)
    prior_size = (len(data) + sum(len(content) for _, _, content in plugin_files)
                  + sum(len(content) for _, content in supplement_files))
    if prior_size > _MAX_MATERIAL_BYTES:
        raise LabError('MATERIAL_TOO_LARGE', '所选材料超过 128 MiB，请减少轮次或文件')
    reports, report_files = _capture_reports(session_id, selected, budget=_MAX_MATERIAL_BYTES-prior_size)
    child_files = []
    if any(row.get('event_type')=='chat.tool_result' and row.get('tool_name')=='task_tool'
           and row.get('success') is True for row in selected):
        try:
            child_root, known_secrets = flash_lab_subagent_trace.host_context(session_id)
            child_rows, child_files = flash_lab_subagent_trace.collect_subagent_traces(
                child_root,session_id,records,request_ids,known_secrets=known_secrets)
        except Exception:
            child_rows = [{'parent_request_id':rid,'status':'unknown'} for rid in request_ids]
        equipment = {**equipment,'subagent_traces':child_rows}
    existing_size = prior_size + sum(len(content) for _, content in report_files + child_files)
    if existing_size > _MAX_MATERIAL_BYTES:
        raise LabError('MATERIAL_TOO_LARGE','所选材料超过 128 MiB，请减少轮次或文件')
    try:
        runtime_capture, runtime_files = runtime_capture_binding.collect_runtime_captures(
            session_id, request_ids, remaining_budget=_MAX_MATERIAL_BYTES-existing_size)
    except runtime_capture_binding.CaptureBudgetExceeded:
        raise LabError('MATERIAL_TOO_LARGE','所选材料和环境快照超过 128 MiB，请减少轮次或文件') from None
    rubric = discover_rubric(selected)
    if rubric['status'] == 'missing' and supplement_files:
        supplement_messages = []
        for info, (_path, content) in zip(supplement_info, supplement_files):
            try: text = content.decode('utf-8')
            except UnicodeDecodeError: continue
            supplement_messages.append({'role':'user', 'content':text, 'request_id':info['name']})
        rubric = discover_rubric(supplement_messages)
        if rubric['status'] == 'found':
            rubric['source']['kind'] = 'supplement'
        elif rubric['status'] == 'missing':
            parsed_supplements = []
            for msg in supplement_messages:
                det = parse_rubric_deterministic(msg['content'], format='auto')
                if det is not None:
                    ir, raw_sha = det
                    parsed_supplements.append((msg['request_id'], ir, raw_sha))
            if len(parsed_supplements) == 1:
                req_name, ir, raw_sha = parsed_supplements[0]
                rubric = {
                    'status': 'found',
                    'format': 'json',
                    'sha256': raw_sha,
                    'value': ir,
                    'source': {'request_id': req_name, 'role': 'user', 'event_type': None, 'kind': 'supplement'},
                    'validation': 'candidate_requires_runner_validation',
                }
            elif len(parsed_supplements) > 1:
                rubric = {'status': 'ambiguous', 'count': len(parsed_supplements)}
            else:
                rubric = {'status':'supplement_unparsed'}
    binding = {'session_id': session_id, 'request_ids': list(request_ids),
               'records_sha256': records_sha256, 'equipment': equipment, 'rubric': rubric,
               'supplements':supplement_info, 'execution_models':execution_models, 'reports':reports,
               'runtime_capture':runtime_capture}
    digest = hashlib.sha256(json.dumps(binding, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
    has_tools = any(str(row.get('event_type') or '').startswith('chat.tool_') for row in selected)
    child_traces = equipment.get('subagent_traces', [])
    child_count = sum(row.get('status')=='partial_untrusted' for row in child_traces)
    child_unknown = any(row.get('status')=='unknown' for row in child_traces)
    execution_detail = ('已收集所选轮次现存的会话事件；'
                        + (f'可冻结 {child_count} 条子代理轨迹，运行环境和完整性尚未证明。' if child_count
                           else '子代理和工具外轨迹未核实。')
                        + ('部分子代理轨迹不可用。' if child_unknown else ''))
    turn_summaries: list[dict[str, Any]] = []
    seen_req_order: list[str] = []
    for row in selected:
        rid = row.get('request_id')
        if isinstance(rid, str) and rid in request_ids and rid not in seen_req_order:
            seen_req_order.append(rid)
    for rid in request_ids:
        if rid not in seen_req_order:
            seen_req_order.append(rid)
    for idx, rid in enumerate(seen_req_order, start=1):
        u_prompts = [row['content'] for row in selected if row.get('request_id') == rid and row.get('role') in ('user', 'human') and isinstance(row.get('content'), str)]
        a_finals = [row['content'] for row in selected if row.get('request_id') == rid and row.get('event_type') == 'chat.final' and isinstance(row.get('content'), str) and row['content'].strip()]
        prompt_text = u_prompts[0] if len(u_prompts) == 1 else ''
        final_text = a_finals[-1] if a_finals else ''
        turn_summaries.append({
            'turn_index': idx,
            'request_id': rid,
            'prompt': prompt_text,
            'reference_answer': final_text[:1000],
            'answer_sha256': hashlib.sha256(final_text.encode('utf-8')).hexdigest() if final_text else None,
        })
    has_chat_response = any(bool(t.get('answer_sha256')) for t in turn_summaries)
    if not reports:
        if has_chat_response:
            delivery = {'status':'chat_response_captured', 'detail':f'已捕获 {len(turn_summaries)} 轮对话回复文本（无生成报告文件），将按对话型产物执行新批次优化。'}
            output_mode = 'chat_response'
        else:
            delivery = {'status':'missing', 'detail':'未发现所选轮次交付的已登记 HTML 报告或有效对话回复；请核对任务交付记录。'}
            output_mode = 'chat_response'
    elif len(reports) != 1 or request_ids[0] not in reports[0].get('request_ids', []):
        delivery = {'status':'ambiguous', 'detail':f'识别到 {len(reports)} 份报告，但无法唯一关联所选的起始任务；请核对交付记录和任务轮次。'}
        output_mode = 'file'
    else:
        delivery = {'status':'partial', 'detail':'已识别所选任务交付的当前会话报告；历史文件内容、其他附件和中间文件尚未核实。'}
        output_mode = 'file'
    def runtime_category(fields: tuple[str, ...], message: str) -> dict:
        labels={'model':'执行模型','mode':'运行模式','system_prompt':'系统提示','plugins':'插件文件和版本',
                'skills':'技能文件和版本','expert':'专家','tools':'可用工具与工具定义','permissions':'权限',
                'connectors':'连接器及授权','subagents':'子代理'}
        states=[row.get('fields',{}).get(field,'unknown') for row in runtime_capture for field in fields]
        observed=sum(state=='partial' for state in states)
        pieces=[]
        for index,row in enumerate(runtime_capture):
            values=row.get('fields',{})
            items=[labels[field]+'：'+('仅记录名称，文件和版本未核验' if field=='skills' and values.get(field)=='partial' else '已记录部分信息' if values.get(field)=='partial' else '未采集') for field in fields]
            pieces.append('轮次 '+str(index+1)+'：'+'，'.join(items))
        detail=message+'；'.join(pieces)+'。已记录的信息不代表可完整重放。'
        return {'status':'partial' if observed else 'missing','detail':detail}
    result = {
        'session_id': session_id, 'request_ids': list(request_ids), 'digest': digest, 'records_sha256': records_sha256,
        'output_mode': output_mode, 'delivery_mode': output_mode, 'turns': turn_summaries,
        'equipment': equipment, 'rubric': rubric, 'supplements':supplement_info, 'execution_models':execution_models, 'reports':reports,
        'runtime_capture':runtime_capture,
        'scope': 'selected_conversation_trace_and_current_plugins', 'optimization_ready': False,
        'categories': {
            'runtime_environment': {'status':'partial' if any(row['status']=='partial' for row in runtime_capture) else 'missing',
                'detail':'已读取与任务标识匹配的部分环境摘要；来源及完整性尚未核验，不能证明环境一致。' if all(row['status']=='partial' for row in runtime_capture) else '部分或全部所选任务没有运行期环境记录；不能用当前配置补造。'},
            'runtime_model': runtime_category(('model','mode','system_prompt'),'执行模型、模式及系统提示配置：'),
            'runtime_plugins': runtime_category(('plugins','skills','expert'),'插件、技能和专家：'),
            'runtime_tools': runtime_category(('tools','permissions'),'工具及权限（模型调用摘要仅涵盖该次可见工具，不能证明全部可用或懒加载工具）：'),
            'runtime_connectors': runtime_category(('connectors',),'连接器身份与授权范围：'),
            'runtime_subagents': runtime_category(('subagents',),'子代理配置及可用能力：'),
            'task_version': {'status':'partial', 'detail':'已读取当前会话装备和可识别的技能调用；插件文件未复制，任务时版本尚未核实。'},
            'execution': {'status':'partial' if has_tools else 'missing', 'detail':execution_detail},
            'delivery': delivery,
            'evaluation': {'status':'unverified', 'detail':'已保留所选对话；尚未识别并核实评价读取的量表、原报告及归因引用。'},
        },
        'limitations': ['插件列表来自会话当前装备；插件文件未复制，尚不能证明任务执行时的版本。',
                        '所捕获报告为当前文件，历史字节未核实；连接器授权和完整运行配置尚未冻结；评价标准候选须经正式校验。',
                        '该证据包尚不能直接用于优化；冻结不会启动模型或优化。'],
    }
    return result, data, plugin_files, supplement_files, report_files, runtime_files + child_files


def inspect(session_id: str, request_ids: Any, supplements: Any = None) -> dict:
    return _prepare(session_id, request_ids, supplements)[0]


def freeze(data_root: Path, session_id: str, request_ids: Any, expected_digest: Any, supplements: Any = None) -> dict:
    result, data, plugin_files, supplement_files, report_files, runtime_files = _prepare(session_id, request_ids, supplements)
    if not isinstance(expected_digest, str) or expected_digest != result['digest']:
        raise LabError('MATERIAL_CHANGED', '对话或选择自检查后发生变化，请重新检查')
    base = Path(data_root).resolve() / 'material-submissions'
    if base.is_symlink():
        raise LabError('MATERIAL_INVALID', '材料目录不能是符号链接')
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    submission_id = 'material_' + secrets.token_hex(12)
    root = base / submission_id
    root.mkdir(mode=0o700)
    pfs = load_platform_fs()
    try:
        records_path = root / 'selected-records.json'
        fd = pfs.open_private_create_excl(records_path)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        for snapshot_id, relative, content in plugin_files:
            target = root / 'plugins' / snapshot_id / relative
            target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            fd = pfs.open_private_create_excl(target)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(content)
        for relative, content in supplement_files + report_files + runtime_files:
            target = root / relative
            target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            fd = pfs.open_private_create_excl(target)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(content)
        manifest = {**result, 'schema_version': 2, 'submission_id': submission_id,
                    'records_file': records_path.name}
        fd = pfs.open_private_create_excl(root / 'manifest.json')
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as stream:
            json.dump(manifest, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
    except Exception:
        pfs.rmtree_robust(root, ignore_errors=True)
        raise
    return {'submission_id': submission_id, 'relative_path': f'material-submissions/{submission_id}',
            'optimization_ready': False, 'digest': result['digest']}
