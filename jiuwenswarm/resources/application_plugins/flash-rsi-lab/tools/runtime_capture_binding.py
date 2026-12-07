"""Read request-bound host evidence; presence does not prove replay equivalence."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import re
import importlib.util
from pathlib import Path, PurePosixPath
from datetime import datetime
from zoneinfo import ZoneInfo

from vendor_compat import load_capture_export_policy, load_platform_fs

_MAX_BYTES = 4 * 1024 * 1024
_MAX_MATERIAL_BYTES = 128 * 1024 * 1024

class CaptureBudgetExceeded(ValueError):
    pass

def _read_private(root, relative, limit=_MAX_BYTES):
    pfs = load_platform_fs()
    return pfs.safe_read_under(Path(root), relative, max_bytes=limit, require_private=True)

def _plugin_files(root,doc,index):
    info=doc.get('plugins')
    if not isinstance(info,dict) or 'snapshot_manifest_sha256' not in info: return [],[]
    if info.get('snapshot_path','plugin-snapshot/manifest.json')!='plugin-snapshot/manifest.json':raise ValueError('invalid plugin snapshot')
    data=_read_private(workspace_dir(),root+'/plugin-snapshot/manifest.json')
    if hashlib.sha256(data).hexdigest()!=info.get('snapshot_manifest_sha256'):raise ValueError('plugin manifest changed')
    nested=json.loads(data)
    if nested.get('schema')!='workswarm.equipment-evidence.v1' or nested.get('session_id')!=doc['session_id'] or nested.get('request_id')!=doc['request_id'] or not isinstance(nested.get('plugins'),list):raise ValueError('plugin manifest invalid')
    prefix=f'runtime-captures/{index:03d}-plugins'
    rows=[{'snapshot_path':prefix+'/manifest.json','sha256':hashlib.sha256(data).hexdigest(),'size':len(data)}]
    payload=[(rows[0]['snapshot_path'],data)]
    total_size=len(data)
    for idx,plugin in enumerate(nested['plugins']):
        if plugin.get('snapshot_path')!=f'plugins/{idx:03d}' or not isinstance(plugin.get('files'),list):raise ValueError('invalid plugin list')
        for item in plugin['files']:
            if item.get('captured') is False:continue
            if item.get('captured') is not True or len(rows)>10000:raise ValueError('invalid file')
            rel='plugin-snapshot/'+plugin['snapshot_path']+'/'+item.get('path','')
            file_data=_read_private(workspace_dir(),root+'/'+rel,16*1024*1024)
            total_size+=len(file_data)
            if total_size>64*1024*1024:raise ValueError('plugin capture too large')
            digest=hashlib.sha256(file_data).hexdigest()
            if digest!=item.get('sha256') or len(file_data)!=item.get('size'):raise ValueError('plugin file changed')
            dest=prefix+'/'+plugin['snapshot_path']+'/'+item['path']
            rows.append({'snapshot_path':dest,'sha256':digest,'size':len(file_data)})
            payload.append((dest,file_data))
    return rows,payload

def workspace_dir() -> Path:
    from jiuwenswarm.common.utils import get_user_workspace_dir
    return Path(get_user_workspace_dir())

def _safe_directory(path: Path) -> bool:
    return load_platform_fs().is_private_dir(path)

def _read_host_manifest(session_id: str, request_id: str) -> bytes:
    hashed = lambda value: hashlib.sha256(value.encode('utf-8')).hexdigest()
    root = 'rsi-equipment-evidence/' + hashed(session_id) + '/' + hashed(request_id)
    data = _read_private(workspace_dir(), root + '/manifest.json')
    doc = json.loads(data)
    if (not isinstance(doc, dict) or doc.get('schema') != 'workswarm.task-environment.v1'
            or doc.get('session_id') != session_id or doc.get('request_id') != request_id
            or doc.get('completeness') != 'partial'):
        raise ValueError('unmatched evidence')
    return data, doc, root


def _final_model_observations(workspace, root, session_id, request_id, index):
    """Copy only bounded, content-free per-call digests; never attest tool completeness."""
    directory=workspace/root/'final-model-calls'
    if not directory.exists(): return [], []
    if directory.is_symlink() or not _safe_directory(directory): raise ValueError('invalid final observations directory')
    paths=sorted(directory.iterdir(),key=lambda p:p.name)
    if len(paths)>128: raise ValueError('too many final observations')
    metadata=[];payload=[]
    for path in paths:
        if path.is_symlink() or re.fullmatch(r'[a-f0-9]{32}\.json',path.name) is None:
            raise ValueError('invalid final observation name')
        content=_read_private(workspace,root+'/final-model-calls/'+path.name,16384)
        doc=json.loads(content)
        if not isinstance(doc,dict): raise ValueError('invalid final observation')
        version=doc.get('schema')
        names=('system_prompt','tools') if version=='workswarm.final-model-observation.v1' else ('system_prompt','tools','available_tools','permissions')
        if version=='workswarm.final-model-observation.v3': names+=('connectors','subagents')
        if (version not in ('workswarm.final-model-observation.v1','workswarm.final-model-observation.v2','workswarm.final-model-observation.v3')
                or set(doc)!={'schema','session_id','request_id','call_id','status',*names}
                or doc['status']!='partial_untrusted'
                or doc['session_id']!=session_id or doc['request_id']!=request_id or doc['call_id']!=path.stem):
            raise ValueError('unbound final observation')
        for name in names:
            value=doc[name]
            if not isinstance(value,dict) or value.get('status') not in ('partial','unknown'):
                raise ValueError('invalid final observation')
            if value['status']=='unknown' and set(value)!={'status'}: raise ValueError('invalid unknown observation')
            if value['status']=='partial' and (set(value)!={'status','sha256'} or not isinstance(value.get('sha256'),str)
                    or re.fullmatch(r'[a-f0-9]{64}',value['sha256']) is None):
                raise ValueError('invalid partial observation')
        canonical=(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
        destination=f'runtime-captures/{index:03d}-final/{path.name}'
        metadata.append({'call_id':doc['call_id'],'snapshot_path':destination,'size':len(canonical),
                         'sha256':hashlib.sha256(canonical).hexdigest(),
                         'fields':{name:doc[name]['status'] for name in names}})
        payload.append((destination,canonical))
    return metadata,payload


def _permission_observations(workspace, root, session_id, request_id, index):
    directory=workspace/root/'permission-observations'
    if not directory.exists(): return [], []
    if directory.is_symlink() or not _safe_directory(directory): raise ValueError('invalid permissions directory')
    paths=sorted(directory.iterdir(),key=lambda p:p.name)
    if len(paths)>128: raise ValueError('too many permission observations')
    metadata=[];payload=[]
    for path in paths:
        if path.is_symlink() or re.fullmatch(r'[a-f0-9]{32}\.json',path.name) is None:
            raise ValueError('invalid permission observation name')
        doc=json.loads(_read_private(workspace,root+'/permission-observations/'+path.name,16384))
        if (not isinstance(doc,dict) or set(doc)!={'schema','session_id','request_id','call_id','phase','status','effective_sha256'}
                or doc['schema']!='workswarm.permission-observation.v1' or doc['status']!='partial_untrusted'
                or doc['session_id']!=session_id or doc['request_id']!=request_id or doc['call_id']!=path.stem
                or doc['phase'] not in ('admission','replacement_verified')
                or not isinstance(doc['effective_sha256'],str) or re.fullmatch(r'[a-f0-9]{64}',doc['effective_sha256']) is None):
            raise ValueError('unbound permission observation')
        canonical=(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
        destination=f'runtime-captures/{index:03d}-permissions/{path.name}'
        metadata.append({'call_id':doc['call_id'],'phase':doc['phase'],'snapshot_path':destination,
                         'size':len(canonical),'sha256':hashlib.sha256(canonical).hexdigest()})
        payload.append((destination,canonical))
    return metadata,payload


def _configured_known_secrets():
    """Collect available host credentials in memory only; completeness is unverified."""
    return load_capture_export_policy().read_host_sensitive_values()


def _experimental_plugin_files(session_id,request_id,index,expected_digest):
    """Opt-in diagnostic bridge, never a completeness or secret-free attestation."""
    if os.environ.get('WORKSWARM_RSI_MATERIAL_EXPORT_POC') != '1': return [],[],None
    root_text=os.environ.get('WORKSWARM_RSI_SKILL_SNAPSHOT_EXPORT_POC_DIR')
    if not root_text or not expected_digest: return [],[],None
    root=Path(root_text)
    if not root.is_absolute() or any(p.is_symlink() for p in (root,*root.parents)) or not _safe_directory(root):
        raise ValueError('invalid experimental export root')
    hs=hashlib.sha256(session_id.encode()).hexdigest();hr=hashlib.sha256(request_id.encode()).hexdigest()
    session=root/hs;request=session/hr
    if not _safe_directory(session) or not _safe_directory(request): raise ValueError('invalid experimental request')
    children=list(request.iterdir())
    if len(children)!=1 or not _safe_directory(children[0]) or re.fullmatch(r'snapshot-[A-Za-z0-9_-]+-bundle',children[0].name) is None:
        raise ValueError('ambiguous experimental bundle')
    # The host removes the tools directory from sys.path after loading the API.
    # Load this plugin-owned helper from the adjacent fixed path at call time.
    helper_path=Path(__file__).with_name('flash_lab_experimental_snapshot.py')
    if helper_path.is_symlink() or not helper_path.is_file():raise ValueError('missing experimental helper')
    spec=importlib.util.spec_from_file_location('_flash_lab_experimental_snapshot_local',helper_path)
    if spec is None or spec.loader is None:raise ValueError('invalid experimental helper')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    classify_export = load_capture_export_policy().classify_export
    info,contents=module._read_request_snapshot(root,f'{hs}/{hr}/{children[0].name}',session_id=session_id,request_id=request_id,expected_digest=expected_digest)
    known_secrets=_configured_known_secrets()
    if any(classify_export(path,content,known_secrets=known_secrets)!='eligible_unverified' for path,content in contents.items()):
        raise ValueError('unsupported experimental content')
    rows=[];payload=[]
    for path,content in sorted(contents.items()):
        dest=f'runtime-captures/{index:03d}-plugins/plugins/000/{path}'
        rows.append({'snapshot_path':dest,'size':len(content),'sha256':hashlib.sha256(content).hexdigest()})
        payload.append((dest,content))
    return rows,payload,info


def _task_start_observation(workspace, root, session_id, request_id, index):
    content=_read_private(workspace,root+'/task-start.json',16384)
    doc=json.loads(content)
    keys={'schema','session_id','request_id','source','task_started_at_utc','task_timezone'}
    if (not isinstance(doc,dict) or set(doc)!=keys or doc['schema']!='workswarm.task-start-observation.v1'
            or doc['session_id']!=session_id or doc['request_id']!=request_id or doc['source']!='host_adapter_admission_clock'
            or not isinstance(doc['task_started_at_utc'],str)
            or re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z',doc['task_started_at_utc']) is None
            or not isinstance(doc['task_timezone'],str) or doc['task_timezone'].startswith('/') or '..' in doc['task_timezone'].split('/')):
        raise ValueError('invalid task start')
    datetime.fromisoformat(doc['task_started_at_utc'].replace('Z','+00:00'))
    ZoneInfo(doc['task_timezone'])
    canonical=(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
    dest=f'runtime-captures/{index:03d}-task-start.json'
    row={'snapshot_path':dest,'size':len(canonical),'sha256':hashlib.sha256(canonical).hexdigest(),
         'source':doc['source'],'task_started_at_utc':doc['task_started_at_utc'],'task_timezone':doc['task_timezone']}
    return row,[(dest,canonical)]


def _tool_snapshots(workspace,root,session_id,request_id,index):
    """Copy strictly validated partial POC tool metadata, never infer completeness."""
    directory=workspace/root/'tool-snapshots'
    if not directory.exists():return [],[]
    if directory.is_symlink() or not _safe_directory(directory):raise ValueError('invalid tool snapshot directory')
    paths=sorted(directory.iterdir(),key=lambda p:p.name)
    if len(paths)>128:raise ValueError('too many tool snapshots')
    from jiuwenswarm.server.runtime.rsi_tool_snapshot_poc import _safe_schema,_IDENT
    rows=[];payload=[]
    for path in paths:
        if path.is_symlink() or re.fullmatch(r'[a-f0-9]{32}\.json',path.name) is None:raise ValueError('invalid tool snapshot name')
        doc=json.loads(_read_private(workspace,root+'/tool-snapshots/'+path.name))
        if (not isinstance(doc,dict) or set(doc)!={'schema','session_id','request_id','call_id','status','tools'}
                or doc['schema']!='workswarm.tool-registry-snapshot-poc.v1' or doc['status']!='partial_untrusted'
                or doc['session_id']!=session_id or doc['request_id']!=request_id or doc['call_id']!=path.stem
                or not isinstance(doc['tools'],list) or len(doc['tools'])>2000):raise ValueError('invalid tool snapshot')
        names=set()
        for item in doc['tools']:
            if not isinstance(item,dict) or set(item)!={'name','exposure','execution','source','description','input_schema'}:raise ValueError('invalid tool metadata')
            if any(not isinstance(item[k],str) or _IDENT.fullmatch(item[k]) is None for k in ('name','exposure','execution')) or item['name'] in names:raise ValueError('invalid tool metadata')
            names.add(item['name'])
            source=item['source']
            if source!={'status':'unknown'}:
                if (not isinstance(source,dict) or set(source)!={'status','kind','server_id','server_name'} or source['status']!='partial' or source['kind']!='mcp'
                        or any(not isinstance(source[k],str) or _IDENT.fullmatch(source[k]) is None for k in ('server_id','server_name'))):raise ValueError('invalid tool source')
            if item['description']!={'status':'unknown'} or (item['input_schema']!={'status':'unknown'} and not _safe_schema(item['input_schema'])):raise ValueError('unsupported tool schema')
        canonical=(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
        dest=f'runtime-captures/{index:03d}-tools/{path.name}'
        rows.append({'snapshot_path':dest,'call_id':doc['call_id'],'sha256':hashlib.sha256(canonical).hexdigest(),'size':len(canonical),'status':'partial_untrusted','tool_count':len(doc['tools'])})
        payload.append((dest,canonical))
    return rows,payload


def _system_inputs(workspace,root,session_id,request_id,index,final_files):
    directory=workspace/root/'system-inputs'
    if not directory.exists():return [],[]
    if directory.is_symlink() or not _safe_directory(directory):raise ValueError('invalid system input directory')
    paths=sorted(directory.iterdir(),key=lambda p:p.name)
    if len(paths)>128:raise ValueError('too many system inputs')
    classify_export = load_capture_export_policy().classify_export
    known=_configured_known_secrets()
    final_by_id={Path(path).stem:json.loads(content) for path,content in final_files}
    rows=[];payload=[]
    for path in paths:
        if path.is_symlink() or re.fullmatch(r'[a-f0-9]{32}\.json',path.name) is None:raise ValueError('invalid system input name')
        doc=json.loads(_read_private(workspace,root+'/system-inputs/'+path.name))
        if (not isinstance(doc,dict) or set(doc)!={'schema','session_id','request_id','call_id','status','sha256','content'}
                or doc['schema']!='workswarm.system-input-snapshot-poc.v1' or doc['status']!='partial_untrusted'
                or doc['session_id']!=session_id or doc['request_id']!=request_id or doc['call_id']!=path.stem
                or not isinstance(doc['content'],str)):raise ValueError('invalid system input')
        raw=doc['content'].encode()
        if (hashlib.sha256(raw).hexdigest()!=doc['sha256'] or final_by_id.get(path.stem,{}).get('system_prompt')!={'status':'partial','sha256':doc['sha256']}
                or classify_export('system.txt',raw,known_secrets=known)!='eligible_unverified'):raise ValueError('unverifiable system input')
        canonical=(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
        dest=f'runtime-captures/{index:03d}-systems/{path.name}'
        rows.append({'snapshot_path':dest,'call_id':doc['call_id'],'sha256':hashlib.sha256(canonical).hexdigest(),'size':len(canonical),'status':'partial_untrusted','content_sha256':doc['sha256']})
        payload.append((dest,canonical))
    return rows,payload


def _full_tool_snapshots(workspace,root,session_id,request_id,index,final_files):
    directory=workspace/root/'tool-full-snapshots'
    if not directory.exists():return [],[]
    if directory.is_symlink() or not _safe_directory(directory):raise ValueError('invalid full tool directory')
    paths=sorted(directory.iterdir(),key=lambda p:p.name)
    if len(paths)>128:raise ValueError('too many full tool snapshots')
    classify_export = load_capture_export_policy().classify_export
    known=_configured_known_secrets();final_ids={Path(path).stem for path,_ in final_files}
    allowed={'id','name','description','exposure','execution','input_params','properties','parallel_safe','stateless','idempotent','server_name','server_id'}
    rows=[];payload=[]
    for path in paths:
        if path.is_symlink() or re.fullmatch(r'[a-f0-9]{32}\.json',path.name) is None:raise ValueError('invalid full tool name')
        doc=json.loads(_read_private(workspace,root+'/tool-full-snapshots/'+path.name))
        schema=doc.get('schema') if isinstance(doc,dict) else None
        keys={'schema','session_id','request_id','call_id','status','cards'}
        if schema=='workswarm.tool-full-snapshot-poc.v2':keys.add('registry')
        if (not isinstance(doc,dict) or set(doc)!=keys
                or schema not in ('workswarm.tool-full-snapshot-poc.v1','workswarm.tool-full-snapshot-poc.v2') or doc['status']!='partial_untrusted'
                or doc['session_id']!=session_id or doc['request_id']!=request_id or doc['call_id']!=path.stem
                or path.stem not in final_ids or not isinstance(doc['cards'],list) or len(doc['cards'])>2000):raise ValueError('invalid full tool snapshot')
        registry=doc.get('registry')
        if schema=='workswarm.tool-full-snapshot-poc.v2' and (not isinstance(registry,dict)
                or set(registry)!={'revision','scope','unsupported_ability_count','mcp_server_count','completeness'}
                or registry['scope']!='model_call_observation_only' or registry['completeness']!='unknown'
                or any(type(registry[k]) is not int or registry[k]<0 for k in ('revision','unsupported_ability_count','mcp_server_count'))
                or registry['mcp_server_count']>registry['unsupported_ability_count']):raise ValueError('invalid registry metadata')
        count=0
        for item in doc['cards']:
            if item=={'status':'unknown'}:continue
            if (not isinstance(item,dict) or set(item)!={'status','source','card'} or item['status']!='partial_untrusted'
                    or item['source']!={'status':'unknown'} or not isinstance(item['card'],dict) or set(item['card'])-allowed
                    or not isinstance(item['card'].get('name'),str)):raise ValueError('invalid full tool card')
            raw=json.dumps(item['card'],ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
            if classify_export('tool.json',raw,known_secrets=known)!='eligible_unverified':raise ValueError('unsupported full tool card')
            count+=1
        canonical=(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
        dest=f'runtime-captures/{index:03d}-full-tools/{path.name}'
        rows.append({'snapshot_path':dest,'call_id':doc['call_id'],'sha256':hashlib.sha256(canonical).hexdigest(),'size':len(canonical),'status':'partial_untrusted','known_count':count,'unknown_count':len(doc['cards'])-count,**({'registry':registry} if registry is not None else {})})
        payload.append((dest,canonical))
    return rows,payload


def _subagent_configs(workspace,root,session_id,request_id,index,final_files):
    directory=workspace/root/'subagent-configs'
    if not directory.exists():return [],[]
    if directory.is_symlink() or not _safe_directory(directory):raise ValueError('invalid subagent config directory')
    paths=sorted(directory.iterdir(),key=lambda p:p.name)
    if len(paths)>128:raise ValueError('too many subagent configs')
    classify_export = load_capture_export_policy().classify_export
    known=_configured_known_secrets();final_ids={Path(path).stem for path,_ in final_files}
    allowed={'status','name','description','system_prompt','language','prompt_mode','enable_task_loop','max_iterations','factory_name','enable_plan_mode','parallel_tool_calls','restrict_to_work_dir','tools','connectors','permissions','model','runtime_capabilities'}
    rows=[];payload=[]
    for path in paths:
        if path.is_symlink() or re.fullmatch(r'[a-f0-9]{32}\.json',path.name) is None:raise ValueError('invalid subagent config name')
        doc=json.loads(_read_private(workspace,root+'/subagent-configs/'+path.name))
        if (not isinstance(doc,dict) or set(doc)!={'schema','session_id','request_id','call_id','status','subagents'}
                or doc['schema']!='workswarm.subagent-config-snapshot-poc.v1' or doc['status']!='partial_untrusted'
                or doc['session_id']!=session_id or doc['request_id']!=request_id or doc['call_id']!=path.stem
                or path.stem not in final_ids or not isinstance(doc['subagents'],list) or len(doc['subagents'])>200):raise ValueError('invalid subagent config')
        count=0
        for item in doc['subagents']:
            if item=={'status':'unknown'}:continue
            if (not isinstance(item,dict) or set(item)!=allowed or item['status']!='partial_untrusted'
                    or not isinstance(item['name'],str) or not isinstance(item['system_prompt'],str)
                    or item['permissions']!={'status':'unknown'} or item['model']!={'status':'unknown'} or item['runtime_capabilities']!={'status':'unknown'}
                    or item['tools'] not in ({'status':'unknown'},{'status':'configured_empty'}) or item['connectors'] not in ({'status':'unknown'},{'status':'configured_empty'})):raise ValueError('invalid subagent projection')
            raw=json.dumps(item,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
            if classify_export('subagent.json',raw,known_secrets=known)!='eligible_unverified':raise ValueError('unsupported subagent projection')
            count+=1
        canonical=(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
        dest=f'runtime-captures/{index:03d}-subagents/{path.name}'
        rows.append({'snapshot_path':dest,'call_id':doc['call_id'],'sha256':hashlib.sha256(canonical).hexdigest(),'size':len(canonical),'status':'partial_untrusted','known_count':count,'unknown_count':len(doc['subagents'])-count})
        payload.append((dest,canonical))
    return rows,payload


def _manual_permissions(workspace,root,session_id,request_id,index):
    directory=workspace/root/'manual-permissions'
    if not directory.exists():return [],[]
    if directory.is_symlink() or not _safe_directory(directory):raise ValueError('invalid manual permission directory')
    paths=sorted(directory.iterdir(),key=lambda p:p.name)
    if len(paths)>1000:raise ValueError('too many manual permission observations')
    classify_export = load_capture_export_policy().classify_export
    from jiuwenswarm.server.runtime.rsi_manual_permission_snapshot_poc import _has_sensitive_key
    known=_configured_known_secrets();rows=[];payload=[]
    from flash_lab_tasks import session_records
    events=session_records(session_id)
    actual_calls={(r.get('request_id'),(r.get('tool_call') or {}).get('tool_call_id'),(r.get('tool_call') or {}).get('name'))
                  for r in events if isinstance(r,dict) and r.get('event_type')=='chat.tool_call' and isinstance(r.get('tool_call'),dict)}
    for path in paths:
        if path.is_symlink() or re.fullmatch(r'[a-f0-9]{32}\.json',path.name) is None:raise ValueError('invalid permission name')
        doc=json.loads(_read_private(workspace,root+'/manual-permissions/'+path.name))
        keys={'schema','session_id','request_id','call_id','tool_call_id','status','scope','tool_name','permissions','permissions_sha256'}
        if (not isinstance(doc,dict) or set(doc)!=keys or doc['schema']!='workswarm.manual-permission-observation.v1'
                or doc['status']!='partial_untrusted' or doc['scope']!='one_tool_decision_only'
                or doc['session_id']!=session_id or doc['request_id']!=request_id or doc['call_id']!=path.stem
                or not isinstance(doc['tool_call_id'],str) or not doc['tool_call_id'] or len(doc['tool_call_id'])>256
                or (request_id,doc['tool_call_id'],doc['tool_name']) not in actual_calls
                or not isinstance(doc['tool_name'],str) or re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]{0,127}',doc['tool_name']) is None
                or not isinstance(doc['permissions'],dict)):raise ValueError('invalid manual permission')
        raw=json.dumps(doc['permissions'],sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
        if _has_sensitive_key(doc['permissions']) or hashlib.sha256(raw).hexdigest()!=doc['permissions_sha256'] or classify_export('permissions.json',raw,known_secrets=known)!='eligible_unverified':raise ValueError('unsupported permission content')
        canonical=(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
        dest=f'runtime-captures/{index:03d}-manual/{path.name}'
        rows.append({'snapshot_path':dest,'call_id':doc['call_id'],'tool_call_id':doc['tool_call_id'],'sha256':hashlib.sha256(canonical).hexdigest(),'size':len(canonical),'status':'partial_untrusted','scope':doc['scope'],'tool_name':doc['tool_name'],'permissions_sha256':doc['permissions_sha256']})
        payload.append((dest,canonical))
    return rows,payload


def _manual_admission(workspace,root,session_id,request_id,index):
    doc=json.loads(_read_private(workspace,root+'/manual-admission.json'))
    keys={'schema','session_id','request_id','status','scope','permissions','permissions_sha256'}
    if (not isinstance(doc,dict) or set(doc)!=keys or doc['schema']!='workswarm.manual-permission-admission.v1'
            or doc['status']!='partial_untrusted' or doc['scope']!='manual_admission_only'
            or doc['session_id']!=session_id or doc['request_id']!=request_id or not isinstance(doc['permissions'],dict)):
        raise ValueError('invalid manual admission')
    raw=json.dumps(doc['permissions'],sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
    classify_export = load_capture_export_policy().classify_export
    from jiuwenswarm.server.runtime.rsi_manual_permission_snapshot_poc import _has_sensitive_key
    if _has_sensitive_key(doc['permissions']) or hashlib.sha256(raw).hexdigest()!=doc['permissions_sha256'] or classify_export('permissions.json',raw,known_secrets=_configured_known_secrets())!='eligible_unverified':raise ValueError('unsupported manual admission')
    canonical=(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
    dest=f'runtime-captures/{index:03d}-manual-admission.json'
    row={'snapshot_path':dest,'sha256':hashlib.sha256(canonical).hexdigest(),'size':len(canonical),'status':'partial_untrusted','scope':doc['scope'],'permissions_sha256':doc['permissions_sha256']}
    return row,[(dest,canonical)]


def _permission_disabled(workspace,root,session_id,request_id,index):
    doc=json.loads(_read_private(workspace,root+'/permission-disabled.json'))
    if (not isinstance(doc,dict) or set(doc)!={'schema','session_id','request_id','status','scope'}
            or doc['schema']!='workswarm.permission-disabled-observation.v1'
            or doc['session_id']!=session_id or doc['request_id']!=request_id
            or doc['status']!='observed_disabled_partial' or doc['scope']!='permission_interrupt_rail_only'):
        raise ValueError('invalid permission disabled observation')
    canonical=(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
    dest=f'runtime-captures/{index:03d}-permission-disabled.json'
    return {'snapshot_path':dest,'sha256':hashlib.sha256(canonical).hexdigest(),'size':len(canonical),
            'status':doc['status'],'scope':doc['scope']},[(dest,canonical)]


def _connectors_admission(workspace,root,session_id,request_id,index):
    doc=json.loads(_read_private(workspace,root+'/connectors-admission.json'))
    keys={'schema','session_id','request_id','status','scope','selected','registered_mcp','available_connectors','authorization_reference','authorization_scope'}
    if (not isinstance(doc,dict) or set(doc)!=keys or doc['schema']!='workswarm.connector-admission-observation.v1'
            or doc['session_id']!=session_id or doc['request_id']!=request_id or doc['status']!='partial_untrusted'
            or doc['scope']!='web_session_admission_only' or any(doc[k]!={'status':'unknown'} for k in ('available_connectors','authorization_reference','authorization_scope'))):
        raise ValueError('invalid connector observation')
    selected=doc['selected'];registered=doc['registered_mcp']
    valid_name=lambda name:isinstance(name,str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]{0,127}',name) is not None
    if not isinstance(selected,dict) or selected.get('status') not in ('unknown','observed_empty','partial'):raise ValueError('invalid selection')
    if selected['status']=='unknown':
        if set(selected)!={'status'}:raise ValueError('invalid selection')
    elif (set(selected)!={'status','names'} or not isinstance(selected['names'],list) or len(selected['names'])>1000
          or not all(valid_name(x) for x in selected['names']) or selected['names']!=sorted(set(selected['names']))
          or (selected['status']=='observed_empty') != (not selected['names'])):raise ValueError('invalid selection')
    if not isinstance(registered,dict) or registered.get('status') not in ('unknown','observed_empty','partial'):raise ValueError('invalid registry')
    if registered['status'] in ('unknown','observed_empty'):
        if set(registered)!={'status'}:raise ValueError('invalid registry')
    else:
        servers=registered.get('servers')
        if (set(registered)!={'status','servers'} or not isinstance(servers,list) or not servers or len(servers)>1000
                or any(not isinstance(s,dict) or set(s)!={'id','name'} or not valid_name(s['id']) or not valid_name(s['name']) for s in servers)
                or [s['id'] for s in servers]!=sorted({s['id'] for s in servers})):raise ValueError('invalid registry')
    classify_export = load_capture_export_policy().classify_export
    canonical=(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
    known=_configured_known_secrets()
    if known is None or classify_export('connectors.json',canonical,known_secrets=known)!='eligible_unverified':raise ValueError('unsafe connector observation')
    dest=f'runtime-captures/{index:03d}-connectors-admission.json'
    return {'snapshot_path':dest,'sha256':hashlib.sha256(canonical).hexdigest(),'size':len(canonical),'status':'partial_untrusted',
            'scope':doc['scope'],'selected_status':selected['status'],'registered_status':registered['status']},[(dest,canonical)]


def _registry_leases(workspace,root,session_id,request_id,index):
    directory=workspace/root/'registry-leases'
    if not directory.exists():return [],[]
    if directory.is_symlink() or not _safe_directory(directory):raise ValueError('invalid registry lease directory')
    paths=sorted(directory.iterdir(),key=lambda p:p.name)
    if len(paths)>16:raise ValueError('too many registry leases')
    classify_export = load_capture_export_policy().classify_export
    known=_configured_known_secrets();rows=[];payload=[]
    for path in paths:
        if path.is_symlink() or re.fullmatch(r'[a-f0-9]{32}\.json',path.name) is None:raise ValueError('invalid registry lease name')
        doc=json.loads(_read_private(workspace,root+'/registry-leases/'+path.name,16*1024*1024))
        if (not isinstance(doc,dict) or set(doc)!={'schema','session_id','request_id','status','origin','events'}
                or doc['schema']!='workswarm.registry-lease-poc.v1' or doc['status']!='partial_untrusted'
                or doc['origin']!='exclusive_session_lease_unverified' or doc['session_id']!=session_id or doc['request_id']!=request_id
                or not isinstance(doc['events'],list) or not 1<=len(doc['events'])<=1024):raise ValueError('invalid registry lease')
        previous=-1;unknown=0
        for event in doc['events']:
            if not isinstance(event,dict) or type(event.get('revision')) is not int or event['revision']<=previous:raise ValueError('invalid registry revision')
            previous=event['revision']
            if event.get('status')=='unknown' and set(event)=={'status','revision'}:unknown+=1;continue
            if event.get('status')!='partial_untrusted' or set(event)!={'status','revision','cards'} or not isinstance(event['cards'],list) or len(event['cards'])>2000:raise ValueError('invalid registry event')
            for item in event['cards']:
                if not isinstance(item,dict) or item.get('kind') not in ('tool','mcp_tool','workflow','agent','mcp_server','unsupported'):raise ValueError('invalid ability')
                if item.get('status')=='unknown' and set(item)=={'status','kind'}:continue
                if item.get('status')!='partial_untrusted' or set(item)!={'status','kind','card','implementation'} or item['implementation']!={'status':'unknown'} or not isinstance(item['card'],dict):raise ValueError('invalid ability')
                raw=json.dumps(item['card'],sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
                if classify_export('ability.json',raw,known_secrets=known)!='eligible_unverified':raise ValueError('unsupported ability content')
        canonical=(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
        dest=f'runtime-captures/{index:03d}-registry/{path.name}'
        rows.append({'snapshot_path':dest,'observation_id':path.stem,'sha256':hashlib.sha256(canonical).hexdigest(),'size':len(canonical),'status':'partial_untrusted','origin':doc['origin'],'event_count':len(doc['events']),'unknown_events':unknown})
        payload.append((dest,canonical))
    return rows,payload

def collect_runtime_captures(session_id, request_ids, *, remaining_budget=None):
    # Only the strictly typed, content-free public contract is copied. This is
    # partial evidence, not proof of provenance, completeness, or replay.
    fields = ('model','mode','system_prompt','plugins','skills','expert','tools','permissions','connectors','subagents')
    limit = _MAX_MATERIAL_BYTES if remaining_budget is None else min(_MAX_MATERIAL_BYTES, remaining_budget)
    rows, payload, total = [], [], 0
    for index, request_id in enumerate(request_ids):
        unknown = {'session_id':session_id, 'request_id':request_id, 'status':'unknown'}
        hashed = lambda value: hashlib.sha256(value.encode('utf-8')).hexdigest()
        relative = 'rsi-equipment-evidence/' + hashed(session_id) + '/' + hashed(request_id) + '/manifest.json'
        try:
            data = _read_private(workspace_dir(), relative)
            doc = json.loads(data)
            if (not isinstance(doc, dict) or set(doc) != {'schema','session_id','request_id','completeness',*fields}
                    or doc['schema'] != 'workswarm.task-environment.public.v2'
                    or doc['session_id'] != session_id or doc['request_id'] != request_id
                    or doc['completeness'] != 'partial'):
                raise ValueError('invalid public capture')
            for field in fields:
                item = doc[field]
                if not isinstance(item, dict) or item.get('status') not in ('unknown','partial'):
                    raise ValueError('invalid public field')
                if item['status'] == 'unknown' and set(item) != {'status'}:
                    raise ValueError('invalid unknown field')
                if item['status'] == 'partial' and (set(item) != {'status','sha256'}
                    or not isinstance(item.get('sha256'), str) or re.fullmatch('[a-f0-9]{64}', item['sha256']) is None):
                    raise ValueError('invalid partial field')
            try:
                final_rows, final_files = _final_model_observations(workspace_dir(),relative.rsplit('/',1)[0],session_id,request_id,index)
            except (OSError,ValueError,TypeError,UnicodeError):
                final_rows, final_files = [], []
            try:
                permission_rows, permission_files = _permission_observations(workspace_dir(),relative.rsplit('/',1)[0],session_id,request_id,index)
            except (OSError,ValueError,TypeError,UnicodeError):
                permission_rows, permission_files = [], []
            try:
                plugin_rows,plugin_files,plugin_info = _experimental_plugin_files(session_id,request_id,index,doc['plugins'].get('sha256'))
            except Exception:
                plugin_rows,plugin_files,plugin_info = [],[],None
            try:
                task_start,task_files=_task_start_observation(workspace_dir(),relative.rsplit('/',1)[0],session_id,request_id,index)
            except (OSError,ValueError,TypeError,UnicodeError,KeyError):
                task_start,task_files=None,[]
            try:
                tool_rows,tool_files=_tool_snapshots(workspace_dir(),relative.rsplit('/',1)[0],session_id,request_id,index)
            except (OSError,ValueError,TypeError,UnicodeError,ImportError):
                tool_rows,tool_files=[],[]
            try:
                system_rows,system_files=_system_inputs(workspace_dir(),relative.rsplit('/',1)[0],session_id,request_id,index,final_files)
            except Exception:
                system_rows,system_files=[],[]
            try:
                full_tool_rows,full_tool_files=_full_tool_snapshots(workspace_dir(),relative.rsplit('/',1)[0],session_id,request_id,index,final_files)
            except Exception:
                full_tool_rows,full_tool_files=[],[]
            try:
                subagent_rows,subagent_files=_subagent_configs(workspace_dir(),relative.rsplit('/',1)[0],session_id,request_id,index,final_files)
            except Exception:
                subagent_rows,subagent_files=[],[]
            try:
                manual_rows,manual_files=_manual_permissions(workspace_dir(),relative.rsplit('/',1)[0],session_id,request_id,index)
            except Exception:
                manual_rows,manual_files=[],[]
            try:
                admission_row,admission_files=_manual_admission(workspace_dir(),relative.rsplit('/',1)[0],session_id,request_id,index)
            except Exception:
                admission_row,admission_files=None,[]
            try:
                disabled_row,disabled_files=_permission_disabled(workspace_dir(),relative.rsplit('/',1)[0],session_id,request_id,index)
            except Exception:
                disabled_row,disabled_files=None,[]
            try:
                connector_row,connector_files=_connectors_admission(workspace_dir(),relative.rsplit('/',1)[0],session_id,request_id,index)
            except Exception:
                connector_row,connector_files=None,[]
            try:
                registry_rows,registry_files=_registry_leases(workspace_dir(),relative.rsplit('/',1)[0],session_id,request_id,index)
            except Exception:
                registry_rows,registry_files=[],[]
            states={field:doc[field]['status'] for field in fields}
            for field in ('system_prompt','tools','permissions','connectors','subagents'):
                if any(row['fields'].get(field)=='partial' for row in final_rows): states[field]='partial'
            if any(row['fields'].get('available_tools')=='partial' for row in final_rows): states['tools']='partial'
            if permission_rows: states['permissions']='partial'
            if tool_rows: states['tools']='partial'
            if full_tool_rows: states['tools']='partial'
            if subagent_rows: states['subagents']='partial'
            if manual_rows: states['permissions']='partial'
            if admission_row: states['permissions']='partial'
            if disabled_row: states['permissions']='partial'
            if connector_row: states['connectors']='partial'
            if registry_rows: states['tools']='partial'
            if not any(value == 'partial' for value in states.values()) and task_start is None:
                rows.append(unknown)
                continue
            canonical = (json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(',', ':'))+'\n').encode('utf-8')
            total += len(canonical)+sum(len(content) for _,content in final_files+permission_files+plugin_files+task_files+tool_files+system_files+full_tool_files+subagent_files+manual_files+admission_files+disabled_files+connector_files+registry_files)
            if total > limit:
                raise CaptureBudgetExceeded('runtime evidence exceeds material budget')
            dest = f'runtime-captures/{index:03d}.json'
            rows.append({**unknown, 'status':'partial', 'snapshot_path':dest, 'size':len(canonical),
                         'sha256':hashlib.sha256(canonical).hexdigest(), 'plugin_files':plugin_rows,
                         **({'plugin_snapshot_poc':plugin_info} if plugin_info else {}),
                         **({'task_start':task_start} if task_start else {}),
                         **({'tool_snapshots':tool_rows} if tool_rows else {}),
                         **({'system_inputs':system_rows} if system_rows else {}),
                         **({'tool_full_snapshots':full_tool_rows} if full_tool_rows else {}),
                         **({'subagent_configs':subagent_rows} if subagent_rows else {}),
                         **({'manual_permissions':manual_rows} if manual_rows else {}),
                         **({'manual_admission':admission_row} if admission_row else {}),
                         **({'permission_disabled':disabled_row} if disabled_row else {}),
                         **({'connectors_admission':connector_row} if connector_row else {}),
                         **({'registry_leases':registry_rows} if registry_rows else {}),
                         'fields':states, 'final_model_calls':final_rows,'permission_observations':permission_rows})
            payload.append((dest, canonical))
            payload.extend(final_files)
            payload.extend(permission_files)
            payload.extend(plugin_files)
            payload.extend(task_files)
            payload.extend(tool_files)
            payload.extend(system_files)
            payload.extend(full_tool_files)
            payload.extend(subagent_files)
            payload.extend(manual_files)
            payload.extend(admission_files)
            payload.extend(disabled_files)
            payload.extend(connector_files)
            payload.extend(registry_files)
        except CaptureBudgetExceeded:
            raise
        except (OSError, ValueError, TypeError, UnicodeError):
            rows.append(unknown)
    return rows, payload
