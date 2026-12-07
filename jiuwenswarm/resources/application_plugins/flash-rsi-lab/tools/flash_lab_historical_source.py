"""Construct an isolated native source from a verified frozen task submission.

The current adapter supports one observed skill from one skill-only plugin. The
plugin archive stays intact; the editable runtime skill is a separate copy.
This is an exploratory execution source, not a publishable plugin package.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path, PurePosixPath

from flash_lab_models import LabError
from flash_lab_rubric_discovery import discover_rubric
from flash_lab_materials import report_delivery_matches
from flash_lab_subagent_trace import verify_subagent_traces


def _fail(message):
    raise LabError('HISTORICAL_MATERIAL_INVALID', message)


def _path(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or '\\' in relative:
        _fail('材料路径无效')
    p=PurePosixPath(relative)
    if p.is_absolute() or '..' in p.parts:
        _fail('材料路径越界')
    current=root
    for part in p.parts:
        current=current/part
        if current.is_symlink(): _fail('材料不允许符号链接')
    if not current.resolve().is_relative_to(root.resolve()): _fail('材料路径越界')
    return current


def _verified(root: Path, relative: str, digest: str) -> bytes:
    path=_path(root, relative)
    try: data=path.read_bytes()
    except OSError: _fail('冻结材料缺失')
    if not isinstance(digest,str) or hashlib.sha256(data).hexdigest()!=digest:
        _fail('冻结材料哈希不匹配')
    return data


def verify_runtime_capture_files(root: Path, manifest: dict) -> None:
    verify_subagent_traces(root,manifest)
    rows=manifest.get('runtime_capture')
    if not isinstance(rows,list) or len(rows)!=len(manifest.get('request_ids',[])):
        _fail('任务运行环境记录不完整')
    for index,(row,request_id) in enumerate(zip(rows,manifest['request_ids'])):
        if not isinstance(row,dict) or row.get('session_id')!=manifest.get('session_id') or row.get('request_id')!=request_id:
            _fail('任务运行环境记录归属不匹配')
        if row.get('status')=='unknown':
            continue
        if row.get('status')!='partial' or row.get('snapshot_path')!=f'runtime-captures/{index:03d}.json':
            _fail('任务运行环境记录状态无效')
        data=_verified(root,row['snapshot_path'],row.get('sha256'))
        if len(data)!=row.get('size'): _fail('任务运行环境记录大小不匹配')
        try: doc=json.loads(data)
        except (UnicodeError,ValueError): _fail('任务运行环境记录无效')
        if (not isinstance(doc,dict) or doc.get('session_id')!=manifest.get('session_id')
                or doc.get('request_id')!=request_id or doc.get('completeness')!='partial'):
            _fail('任务运行环境记录归属不匹配')
        start=row.get('task_start')
        if start is not None:
            if not isinstance(start,dict) or start.get('snapshot_path')!=f'runtime-captures/{index:03d}-task-start.json':
                _fail('任务开始时间记录无效')
            content=_verified(root,start['snapshot_path'],start.get('sha256'))
            if len(content)!=start.get('size'): _fail('任务开始时间记录大小不匹配')
            try: start_doc=json.loads(content)
            except (UnicodeError,ValueError): _fail('任务开始时间记录无效')
            if (not isinstance(start_doc,dict) or start_doc.get('schema')!='workswarm.task-start-observation.v1'
                    or start_doc.get('session_id')!=manifest.get('session_id') or start_doc.get('request_id')!=request_id
                    or start_doc.get('source')!='host_adapter_admission_clock'
                    or any(start_doc.get(k)!=start.get(k) for k in ('source','task_started_at_utc','task_timezone'))):
                _fail('任务开始时间记录归属不匹配')
        plugin_files=row.get('plugin_files')
        if not isinstance(plugin_files,list) or len(plugin_files)>10001: _fail('插件文件清单无效')
        for item in plugin_files:
            if not isinstance(item,dict): _fail('插件文件清单无效')
            relative=item.get('snapshot_path')
            if not isinstance(relative,str) or not relative.startswith(f'runtime-captures/{index:03d}-plugins/'):
                _fail('插件文件路径无效')
            content=_verified(root,relative,item.get('sha256'))
            if len(content)!=item.get('size'): _fail('插件文件大小不匹配')
        snapshots=row.get('tool_snapshots',[])
        if not isinstance(snapshots,list) or len(snapshots)>128:_fail('工具快照无效')
        for item in snapshots:
            if not isinstance(item,dict) or not isinstance(item.get('call_id'),str) or re.fullmatch(r'[a-f0-9]{32}',item['call_id']) is None:
                _fail('工具快照无效')
            if item.get('snapshot_path')!=f"runtime-captures/{index:03d}-tools/{item['call_id']}.json":_fail('工具快照路径无效')
            content=_verified(root,item['snapshot_path'],item.get('sha256'))
            if len(content)!=item.get('size'):_fail('工具快照大小不匹配')
            try:tool_doc=json.loads(content)
            except (UnicodeError,ValueError):_fail('工具快照无效')
            if (not isinstance(tool_doc,dict) or tool_doc.get('schema')!='workswarm.tool-registry-snapshot-poc.v1'
                    or tool_doc.get('session_id')!=manifest.get('session_id') or tool_doc.get('request_id')!=request_id
                    or tool_doc.get('call_id')!=item['call_id'] or tool_doc.get('status')!='partial_untrusted'):
                _fail('工具快照归属不匹配')
        full_tools=row.get('tool_full_snapshots',[])
        if not isinstance(full_tools,list) or len(full_tools)>128:_fail('工具完整定义快照无效')
        for item in full_tools:
            if not isinstance(item,dict) or not isinstance(item.get('call_id'),str) or re.fullmatch(r'[a-f0-9]{32}',item['call_id']) is None:_fail('工具完整定义快照无效')
            if item.get('snapshot_path')!=f"runtime-captures/{index:03d}-full-tools/{item['call_id']}.json":_fail('工具完整定义快照路径无效')
            content=_verified(root,item['snapshot_path'],item.get('sha256'))
            if len(content)!=item.get('size'):_fail('工具完整定义快照大小不匹配')
            try:full_doc=json.loads(content)
            except (UnicodeError,ValueError):_fail('工具完整定义快照无效')
            if (not isinstance(full_doc,dict) or full_doc.get('schema') not in ('workswarm.tool-full-snapshot-poc.v1','workswarm.tool-full-snapshot-poc.v2')
                    or full_doc.get('session_id')!=manifest.get('session_id') or full_doc.get('request_id')!=request_id
                    or full_doc.get('call_id')!=item['call_id'] or full_doc.get('status')!='partial_untrusted'
                    or full_doc.get('registry')!=item.get('registry')):
                _fail('工具完整定义快照归属不匹配')
        subs=row.get('subagent_configs',[])
        if not isinstance(subs,list) or len(subs)>128:_fail('子代理配置快照无效')
        for item in subs:
            if not isinstance(item,dict) or not isinstance(item.get('call_id'),str) or re.fullmatch(r'[a-f0-9]{32}',item['call_id']) is None:_fail('子代理配置快照无效')
            if item.get('snapshot_path')!=f"runtime-captures/{index:03d}-subagents/{item['call_id']}.json":_fail('子代理配置路径无效')
            content=_verified(root,item['snapshot_path'],item.get('sha256'))
            if len(content)!=item.get('size'):_fail('子代理配置大小不匹配')
            try:sub_doc=json.loads(content)
            except (UnicodeError,ValueError):_fail('子代理配置无效')
            if (not isinstance(sub_doc,dict) or sub_doc.get('schema')!='workswarm.subagent-config-snapshot-poc.v1'
                    or sub_doc.get('session_id')!=manifest.get('session_id') or sub_doc.get('request_id')!=request_id
                    or sub_doc.get('call_id')!=item['call_id'] or sub_doc.get('status')!='partial_untrusted'):_fail('子代理配置归属不匹配')
        manuals=row.get('manual_permissions',[])
        if not isinstance(manuals,list) or len(manuals)>1000:_fail('工具权限观察无效')
        for item in manuals:
            if not isinstance(item,dict) or not isinstance(item.get('call_id'),str) or re.fullmatch(r'[a-f0-9]{32}',item['call_id']) is None:_fail('工具权限观察无效')
            if item.get('snapshot_path')!=f"runtime-captures/{index:03d}-manual/{item['call_id']}.json":_fail('工具权限观察路径无效')
            content=_verified(root,item['snapshot_path'],item.get('sha256'))
            if len(content)!=item.get('size'):_fail('工具权限观察大小不匹配')
            try:permission_doc=json.loads(content)
            except (UnicodeError,ValueError):_fail('工具权限观察无效')
            if (not isinstance(permission_doc,dict) or permission_doc.get('schema')!='workswarm.manual-permission-observation.v1'
                    or permission_doc.get('session_id')!=manifest.get('session_id') or permission_doc.get('request_id')!=request_id
                    or permission_doc.get('call_id')!=item['call_id'] or permission_doc.get('status')!='partial_untrusted'
                    or permission_doc.get('scope')!='one_tool_decision_only' or permission_doc.get('tool_name')!=item.get('tool_name')
                    or not isinstance(permission_doc.get('tool_call_id'),str) or permission_doc.get('tool_call_id')!=item.get('tool_call_id')):_fail('工具权限观察归属不匹配')
            try:raw=json.dumps(permission_doc['permissions'],ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
            except (KeyError,TypeError,ValueError):_fail('工具权限观察无效')
            if hashlib.sha256(raw).hexdigest()!=item.get('permissions_sha256') or permission_doc.get('permissions_sha256')!=item.get('permissions_sha256'):_fail('工具权限观察内容不匹配')
        admission=row.get('manual_admission')
        if admission is not None:
            if not isinstance(admission,dict) or admission.get('snapshot_path')!=f'runtime-captures/{index:03d}-manual-admission.json':_fail('权限准入记录无效')
            content=_verified(root,admission['snapshot_path'],admission.get('sha256'))
            if len(content)!=admission.get('size'):_fail('权限准入记录大小不匹配')
            try:admission_doc=json.loads(content)
            except (UnicodeError,ValueError):_fail('权限准入记录无效')
            if (not isinstance(admission_doc,dict) or admission_doc.get('schema')!='workswarm.manual-permission-admission.v1'
                    or admission_doc.get('session_id')!=manifest.get('session_id') or admission_doc.get('request_id')!=request_id
                    or admission_doc.get('status')!='partial_untrusted' or admission_doc.get('scope')!='manual_admission_only'):_fail('权限准入记录归属不匹配')
            try:raw=json.dumps(admission_doc['permissions'],ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
            except (KeyError,TypeError,ValueError):_fail('权限准入记录无效')
            if hashlib.sha256(raw).hexdigest()!=admission.get('permissions_sha256') or admission_doc.get('permissions_sha256')!=admission.get('permissions_sha256'):_fail('权限准入记录内容不匹配')
        disabled=row.get('permission_disabled')
        if disabled is not None:
            if (not isinstance(disabled,dict) or disabled.get('snapshot_path')!=f'runtime-captures/{index:03d}-permission-disabled.json'
                    or disabled.get('status')!='observed_disabled_partial' or disabled.get('scope')!='permission_interrupt_rail_only'):_fail('权限关闭观察无效')
            content=_verified(root,disabled['snapshot_path'],disabled.get('sha256'))
            if len(content)!=disabled.get('size'):_fail('权限关闭观察大小不匹配')
            try:disabled_doc=json.loads(content)
            except (UnicodeError,ValueError):_fail('权限关闭观察无效')
            if disabled_doc!={'schema':'workswarm.permission-disabled-observation.v1','session_id':manifest.get('session_id'),
                             'request_id':request_id,'status':'observed_disabled_partial','scope':'permission_interrupt_rail_only'}:_fail('权限关闭观察归属不匹配')
        connectors=row.get('connectors_admission')
        if connectors is not None:
            if (not isinstance(connectors,dict) or connectors.get('snapshot_path')!=f'runtime-captures/{index:03d}-connectors-admission.json'
                    or connectors.get('status')!='partial_untrusted' or connectors.get('scope')!='web_session_admission_only'):_fail('连接器观察无效')
            content=_verified(root,connectors['snapshot_path'],connectors.get('sha256'))
            if len(content)!=connectors.get('size'):_fail('连接器观察大小不匹配')
            try:connector_doc=json.loads(content)
            except (UnicodeError,ValueError):_fail('连接器观察无效')
            if (not isinstance(connector_doc,dict) or connector_doc.get('schema')!='workswarm.connector-admission-observation.v1'
                    or connector_doc.get('session_id')!=manifest.get('session_id') or connector_doc.get('request_id')!=request_id
                    or connector_doc.get('status')!='partial_untrusted' or connector_doc.get('scope')!='web_session_admission_only'
                    or connector_doc.get('selected',{}).get('status')!=connectors.get('selected_status')
                    or connector_doc.get('registered_mcp',{}).get('status')!=connectors.get('registered_status')):_fail('连接器观察归属不匹配')
        leases=row.get('registry_leases',[])
        if not isinstance(leases,list) or len(leases)>16:_fail('注册表观察无效')
        for item in leases:
            if not isinstance(item,dict) or not isinstance(item.get('observation_id'),str) or re.fullmatch(r'[a-f0-9]{32}',item['observation_id']) is None:_fail('注册表观察无效')
            if item.get('snapshot_path')!=f"runtime-captures/{index:03d}-registry/{item['observation_id']}.json":_fail('注册表观察路径无效')
            content=_verified(root,item['snapshot_path'],item.get('sha256'))
            if len(content)!=item.get('size'):_fail('注册表观察大小不匹配')
            try:lease_doc=json.loads(content)
            except (UnicodeError,ValueError):_fail('注册表观察无效')
            if (not isinstance(lease_doc,dict) or lease_doc.get('schema')!='workswarm.registry-lease-poc.v1'
                    or lease_doc.get('session_id')!=manifest.get('session_id') or lease_doc.get('request_id')!=request_id
                    or lease_doc.get('status')!='partial_untrusted' or lease_doc.get('origin')!='exclusive_session_lease_unverified'):_fail('注册表观察归属不匹配')
        systems=row.get('system_inputs',[])
        if not isinstance(systems,list) or len(systems)>128:_fail('系统提示快照无效')
        for item in systems:
            if not isinstance(item,dict) or not isinstance(item.get('call_id'),str) or re.fullmatch(r'[a-f0-9]{32}',item['call_id']) is None:_fail('系统提示快照无效')
            if item.get('snapshot_path')!=f"runtime-captures/{index:03d}-systems/{item['call_id']}.json":_fail('系统提示快照路径无效')
            content=_verified(root,item['snapshot_path'],item.get('sha256'))
            if len(content)!=item.get('size'):_fail('系统提示快照大小不匹配')
            try:system_doc=json.loads(content)
            except (UnicodeError,ValueError):_fail('系统提示快照无效')
            if (not isinstance(system_doc,dict) or system_doc.get('schema')!='workswarm.system-input-snapshot-poc.v1'
                    or system_doc.get('session_id')!=manifest.get('session_id') or system_doc.get('request_id')!=request_id
                    or system_doc.get('call_id')!=item['call_id'] or system_doc.get('status')!='partial_untrusted'
                    or not isinstance(system_doc.get('content'),str) or hashlib.sha256(system_doc['content'].encode()).hexdigest()!=item.get('content_sha256')):
                _fail('系统提示快照归属不匹配')
        calls=row.get('final_model_calls',[])
        if not isinstance(calls,list) or len(calls)>128: _fail('模型输入记录无效')
        for item in calls:
            if not isinstance(item,dict) or not isinstance(item.get('call_id'),str) or re.fullmatch(r'[a-f0-9]{32}',item['call_id']) is None:
                _fail('模型输入记录无效')
            if item.get('snapshot_path')!=f"runtime-captures/{index:03d}-final/{item['call_id']}.json":
                _fail('模型输入记录路径无效')
            content=_verified(root,item['snapshot_path'],item.get('sha256'))
            if len(content)!=item.get('size'): _fail('模型输入记录大小不匹配')
            try: final=json.loads(content)
            except (UnicodeError,ValueError): _fail('模型输入记录无效')
            if (not isinstance(final,dict) or final.get('session_id')!=manifest.get('session_id')
                    or final.get('request_id')!=request_id or final.get('call_id')!=item['call_id']
                    or final.get('schema') not in ('workswarm.final-model-observation.v1','workswarm.final-model-observation.v2','workswarm.final-model-observation.v3')
                    or final.get('status')!='partial_untrusted'):
                _fail('模型输入记录归属不匹配')
        permissions=row.get('permission_observations',[])
        if not isinstance(permissions,list) or len(permissions)>128: _fail('权限记录无效')
        for item in permissions:
            if not isinstance(item,dict) or not isinstance(item.get('call_id'),str) or re.fullmatch(r'[a-f0-9]{32}',item['call_id']) is None:
                _fail('权限记录无效')
            if item.get('snapshot_path')!=f"runtime-captures/{index:03d}-permissions/{item['call_id']}.json":
                _fail('权限记录路径无效')
            content=_verified(root,item['snapshot_path'],item.get('sha256'))
            if len(content)!=item.get('size'): _fail('权限记录大小不匹配')
            try: observation=json.loads(content)
            except (UnicodeError,ValueError): _fail('权限记录无效')
            if (not isinstance(observation,dict) or observation.get('session_id')!=manifest.get('session_id')
                    or observation.get('request_id')!=request_id or observation.get('call_id')!=item['call_id']
                    or observation.get('phase')!=item.get('phase') or observation.get('schema')!='workswarm.permission-observation.v1'
                    or observation.get('status')!='partial_untrusted'):
                _fail('权限记录归属不匹配')


def experimental_plugin_from_material(root,manifest,plugin):
    """Map only a request-bound isolated snapshot; never establish provenance."""
    try:
        root=Path(root)
        if (os.environ.get('WORKSWARM_RSI_MATERIAL_EXPORT_POC')!='1'
                or os.environ.get('FLASHRSI_ISOLATED_EQUIPMENT_POC')!='1'
                or not root.is_absolute() or not root.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())):_fail('实验材料仅支持隔离目录')
        request_ids=manifest.get('request_ids');rows=manifest.get('runtime_capture')
        if not isinstance(request_ids,list) or not request_ids or not isinstance(rows,list) or len(rows)!=len(request_ids):_fail('实验材料请求不完整')
        row=rows[0]; session=manifest.get('session_id');request=request_ids[0]
        if row.get('session_id')!=session or row.get('request_id')!=request or row.get('status')!='partial':_fail('实验材料请求不匹配')
        info=row.get('plugin_snapshot_poc');items=row.get('plugin_files')
        if (not isinstance(info,dict) or info.get('status')!='partial_untrusted' or info.get('plugin_id')!=plugin.get('name')
                or not isinstance(items,list) or not items or len(items)>2000 or info.get('file_count')!=len(items)):_fail('实验插件清单无效')
        capture=json.loads(_verified(root,row['snapshot_path'],row['sha256']))
        if (capture.get('session_id')!=session or capture.get('request_id')!=request
                or (capture.get('plugins') or {}).get('sha256')!=info.get('sha256')):_fail('实验宿主摘要不匹配')
        prefix='runtime-captures/000-plugins/plugins/000/'
        entries=[];paths=set()
        for item in items:
            rel=item.get('snapshot_path')
            if not isinstance(rel,str) or not rel.startswith(prefix):_fail('实验插件路径无效')
            name=rel[len(prefix):]
            if not name or name in paths:_fail('实验插件文件清单重复')
            data=_verified(root,rel,item.get('sha256'))
            if len(data)!=item.get('size'):_fail('实验插件大小不匹配')
            paths.add(name);entries.append({'path':name,'size':len(data),'sha256':item['sha256']})
        plugin_root=_path(root,prefix.rstrip('/'))
        discovered=list(plugin_root.rglob('*'))
        if any(p.is_symlink() for p in discovered) or {p.relative_to(plugin_root).as_posix() for p in discovered if p.is_file()}!=paths:_fail('实验插件文件不匹配')
        package=json.loads(_verified(root,prefix+'manifest.json',next(i['sha256'] for i in items if i['snapshot_path']==prefix+'manifest.json')))
        if package.get('id')!=info['plugin_id'] or package.get('version')!=info.get('version') or package.get('package_type')!='plugin':_fail('实验插件身份不匹配')
        aggregate=hashlib.sha256(json.dumps([{'id':info['plugin_id'],'version':info['version'],'files':sorted(entries,key=lambda x:x['path'])}],sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        if aggregate!=info['sha256']:_fail('实验插件摘要不匹配')
        return {'status':'partial_untrusted','plugin_root':plugin_root,
                'listed':[{'path':i['snapshot_path'][len(prefix):],'size':i['size'],'sha256':i['sha256']} for i in items],
                'experimental_candidate_plugin':{'source_session_id':session,'source_request_id':request,'snapshot_sha256':aggregate}}
    except LabError:raise
    except (OSError,ValueError,TypeError,KeyError,StopIteration,AttributeError):_fail('实验插件材料不可验证')


def build_historical_source(data_root, submission_id, template_root):
    root=Path(data_root).resolve()
    if not isinstance(submission_id,str) or not re.fullmatch(r'material_[A-Za-z0-9_-]+',submission_id):
        _fail('材料编号无效')
    submission=_path(root,'material-submissions/'+submission_id)
    try: manifest=json.loads(_path(submission,'manifest.json').read_text(encoding='utf-8'))
    except (OSError,ValueError): _fail('材料清单不可读取')
    if manifest.get('submission_id')!=submission_id: _fail('材料编号不匹配')
    keys=('session_id','request_ids','records_sha256','equipment','rubric','supplements','execution_models','reports')
    if manifest.get('schema_version') == 2:
        keys += ('runtime_capture',)
    elif manifest.get('schema_version', 1) != 1:
        _fail('材料版本不支持')
    if any(key not in manifest for key in keys): _fail('材料绑定信息不完整')
    binding={key:manifest[key] for key in keys}
    digest=hashlib.sha256(json.dumps(binding,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if digest!=manifest.get('digest'): _fail('冻结材料清单摘要不匹配')
    if manifest.get('schema_version') == 2:
        verify_runtime_capture_files(submission,manifest)
    records=json.loads(_verified(submission,manifest.get('records_file'),manifest.get('records_sha256')))
    request_ids=manifest.get('request_ids')
    if not isinstance(records,list) or not isinstance(request_ids,list) or not request_ids: _fail('任务记录缺失')
    prompts=[r.get('content') for r in records if isinstance(r,dict) and r.get('request_id')==request_ids[0] and r.get('role') in ('user','human') and isinstance(r.get('content'),str)]
    if len(prompts)!=1 or not prompts[0].strip(): _fail('原任务无法唯一确认')
    equipment=manifest.get('equipment') or {}
    if equipment.get('connectors_known') is not True: _fail('连接器配置未知，无法证明等价执行')
    if equipment.get('connectors') or equipment.get('unmatched_observed_skills'): _fail('连接器或未关联能力暂不支持等价执行')
    plugins=equipment.get('plugins') or []
    if len(plugins)!=1: _fail('暂只支持唯一插件')
    plugin=plugins[0]
    experimental=None
    if plugin.get('snapshot_status')!='captured_current_installation':
        captures=manifest.get('runtime_capture')
        first=captures[0] if isinstance(captures,list) and captures else None
        if not isinstance(first,dict) or not (first.get('plugin_snapshot_poc') or first.get('plugin_files')):
            _fail('任务运行时插件快照不可用，无法核对插件版本；请使用启用采集后的新任务')
        experimental=experimental_plugin_from_material(submission,manifest,plugin)
        plugin_root=experimental['plugin_root'];listed=experimental['listed']
    else:
        plugin_root=_path(submission,plugin.get('snapshot_path'))
        listed=plugin.get('files') or []
    if not listed: _fail('插件快照为空')
    paths=set(); captured={}
    for item in listed:
        rel=item.get('path');data=_verified(plugin_root,rel,item.get('sha256'))
        if rel in paths or len(data)!=item.get('size'): _fail('插件文件清单无效')
        paths.add(rel);captured[rel]=data
    actual={p.relative_to(plugin_root).as_posix() for p in plugin_root.rglob('*') if p.is_file() and not p.is_symlink()}
    if any(p.is_symlink() for p in plugin_root.rglob('*')) or actual!=paths: _fail('插件文件与冻结清单不一致')
    try: package=json.loads(captured['manifest.json'].decode('utf-8'))
    except (KeyError,UnicodeError,ValueError): _fail('插件清单无效')
    if package.get('id')!=plugin.get('name'): _fail('插件身份不一致')
    if any(package.get(k) for k in ('tools','mcp','connectors','hooks','rails','agents','entrypoint','commands')):
        _fail('含额外能力的插件暂不支持等价执行')
    observed=plugin.get('observed_skills') or []
    if len(observed)!=1 or not re.fullmatch(r'[A-Za-z0-9_-]+',observed[0]): _fail('实际调用的技能无法唯一确认')
    skill=observed[0]
    declared=[x.get('dir') for x in package.get('skills',[]) if isinstance(x,dict) and isinstance(x.get('dir'),str) and PurePosixPath(x['dir']).name==skill]
    if len(declared)!=1: _fail('技能未在插件中唯一声明')
    rel=PurePosixPath(declared[0]).as_posix()
    skill_root=_path(plugin_root,rel)
    if not (skill_root/'SKILL.md').is_file(): _fail('技能文件缺失')
    skill_bytes=captured[rel+'/SKILL.md']
    try: skill_text=skill_bytes.decode('utf-8')
    except UnicodeDecodeError: _fail('技能文件不是 UTF-8')
    call_ids=set()
    for row in records:
        if not isinstance(row,dict) or row.get('event_type')!='chat.tool_call' or row.get('request_id')!=request_ids[0]: continue
        call=row.get('tool_call') or {}
        if not isinstance(call,dict) or call.get('name')!='skill_tool': continue
        args=call.get('arguments')
        if isinstance(args,str):
            try: args=json.loads(args)
            except ValueError: continue
        identifier=call.get('tool_call_id') or call.get('id')
        if isinstance(args,dict) and args.get('skill_name')==skill and isinstance(identifier,str): call_ids.add(identifier)
    matches=[r for r in records if isinstance(r,dict) and r.get('event_type')=='chat.tool_result'
             and r.get('request_id')==request_ids[0] and r.get('tool_name')=='skill_tool'
             and r.get('success') is True and r.get('tool_call_id') in call_ids
             and isinstance(r.get('rendered_result'),str) and skill_text and skill_text in r['rendered_result']]
    trace_match={'verified':bool(matches),'sha256':hashlib.sha256(skill_bytes).hexdigest() if matches else None,
                 'source':'selected_successful_skill_tool_result' if matches else None,
                 'scope':'仅证明当前 SKILL.md 内容出现在选中轮次的成功工具结果，不证明完整插件或运行配置等价。'}
    reports=manifest.get('reports') or []
    if len(reports)!=1 or request_ids[0] not in reports[0].get('request_ids',[]): _fail('原报告无法唯一关联')
    report=reports[0];report_data=_verified(submission,report.get('snapshot_path'),report.get('sha256'))
    if not isinstance(report.get('asset_id'),str) or not isinstance(report.get('name'),str) or not any(
        r.get('request_id')==request_ids[0]
        and report_delivery_matches(r,report.get('source_path'),report['name'])
        for r in records if isinstance(r,dict)):
        _fail('报告未在所选完成回复中关联')
    rubric=manifest.get('rubric') or {}
    if rubric.get('status')!='found' or rubric.get('format') not in ('json','markdown','business_markdown'): _fail('评价标准未识别')
    supplements=manifest.get('supplements') or []
    supplement_data={item.get('name'):_verified(submission,item.get('snapshot_path'),item.get('sha256')) for item in supplements}
    if (rubric.get('source') or {}).get('kind')=='supplement':
        content=supplement_data.get(rubric['source'].get('request_id'))
        if content is None: _fail('评价资料缺失')
        try: text=content.decode('utf-8')
        except UnicodeDecodeError: _fail('评价资料不是 UTF-8')
        found=discover_rubric([{'role':'user','content':text}])
    else:
        found=discover_rubric(records)
    if found.get('status')!='found' or found.get('format')!=rubric.get('format') or found.get('value')!=rubric.get('value'):
        _fail('评价标准与冻结原件不一致')
    template=Path(template_root).resolve() if template_root else None
    if not template or not (template/'runtime').is_dir() or not (template/'config.yaml').is_file(): _fail('宿主执行模板不可用')
    native_init = template/'runtime/jiuwenswarm/__init__.py'
    if native_init.is_file() and b'offline native probe forbids non-loopback' in native_init.read_bytes():
        _fail('宿主执行模板是禁用联网的离线测试夹具')
    for path in template.rglob('*'):
        if path.is_symlink(): _fail('宿主执行模板含符号链接')
    sources=root/'sources';sources.mkdir(parents=True,exist_ok=True)
    target=Path(tempfile.mkdtemp(prefix='historical_',dir=sources))
    try:
        for name in ('config.yaml','components.yaml','prompts','runtime'):
            src=template/name
            if src.is_dir(): shutil.copytree(src,target/name)
            elif src.is_file(): shutil.copy2(src,target/name)
        for relative,content in captured.items():
            file=_path(target/'plugin_snapshot',relative);file.parent.mkdir(parents=True,exist_ok=True);file.write_bytes(content)
        shutil.copytree(target/'plugin_snapshot'/rel,target/'skills'/skill)
        report_rel='historical/report.html';(target/'historical').mkdir();(target/report_rel).write_bytes(report_data)
        mapping={'plugin_name':plugin['name'],'plugin_path':rel+'/SKILL.md','runtime_path':f'skills/{skill}/SKILL.md','skill_trace_match':trace_match,
                 'warning':'运行技能副本可编辑，完整插件快照未修改；不得直接作为可发布插件。'}
        (target/'component-mapping.json').write_text(json.dumps(mapping,ensure_ascii=False,indent=2),encoding='utf-8')
    except Exception:
        from vendor_compat import load_platform_fs
        load_platform_fs().rmtree_robust(target,ignore_errors=True);raise
    return {'source_root':target,'editable_paths':[mapping['runtime_path']],'export_paths':[],
            'baseline_input':{'relative_path':report_rel,'sha256':report['sha256']},
            'task_input':{'name':'历史任务','prompt':prompts[0],'output':{'relative_path':'report.html','kind':'html'},
                          'source_task':{'session_id':manifest['session_id'],'request_id':request_ids[0]}},
            'rubric_input':rubric['value'],'rubric_format':rubric['format'],'component_mapping':mapping,
            **({'experimental_candidate_plugin':experimental['experimental_candidate_plugin']} if experimental is not None else {})}
