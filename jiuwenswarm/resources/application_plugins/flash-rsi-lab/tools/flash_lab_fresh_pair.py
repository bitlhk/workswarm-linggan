"""Import immutable task intent for a new same-batch baseline/candidate pair.

The reference contains no claim that historical equipment can be replayed.
"""
import hashlib
import json
import logging
import re
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from flash_lab_models import LabError
from flash_lab_historical_source import _path, _verified, verify_runtime_capture_files
from flash_lab_rubric_discovery import discover_rubric
from flash_lab_rubric_parse import parse_rubric_deterministic
import flash_lab_equipment as equipment
from vendor_compat import (
    load_capture_export_policy,
    load_platform_fs,
    load_platform_proc,
    load_skill_snapshot_poc,
)

_BOOTSTRAP_ENTRY = Path(__file__).resolve().parent.parent / "runtime" / "bootstrap_entry.py"

logger = logging.getLogger(__name__)

_SAFE_FREEZE_REASONS = frozenset({
    'permission config unknown', 'target model identity unavailable', 'model catalog invalid',
    'model catalog ambiguous', 'invalid config key', 'active secret reference unsupported',
    'unclassified secret in config', 'unsupported config value', 'source tree unavailable',
    'symlink', 'sensitive source file', 'secret in source', 'unsupported file',
    'runtime incomplete', 'offline probe template is not a real runtime', 'invalid skill',
})


def _safe_exc_reason(exc):
    if isinstance(exc, ValueError) and exc.args and isinstance(exc.args[0], str) and exc.args[0] in _SAFE_FREEZE_REASONS:
        return exc.args[0]
    return type(exc).__name__


def load_fresh_reference(data_root, submission_id, *, confirmed_rubric_ir=None):
    if not isinstance(submission_id,str) or not re.fullmatch(r'material_[A-Za-z0-9_-]+',submission_id):
        raise LabError('MATERIAL_INVALID','材料编号无效')
    root=_path(Path(data_root).resolve(),'material-submissions/'+submission_id)
    try:manifest=json.loads(_path(root,'manifest.json').read_text(encoding='utf-8'))
    except (OSError,ValueError):raise LabError('MATERIAL_INVALID','材料清单不可读取')
    keys=('session_id','request_ids','records_sha256','equipment','rubric','supplements','execution_models','reports')
    if manifest.get('submission_id')!=submission_id or manifest.get('schema_version',1) not in (1,2):
        raise LabError('MATERIAL_INVALID','材料编号或版本无效')
    if manifest.get('schema_version')==2:keys+=('runtime_capture',)
    if any(k not in manifest for k in keys):raise LabError('MATERIAL_INVALID','材料绑定信息不完整')
    binding={k:manifest[k] for k in keys}
    sha=hashlib.sha256(json.dumps(binding,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if sha!=manifest.get('digest'):raise LabError('MATERIAL_INVALID','材料摘要不匹配')
    if manifest.get('schema_version')==2:verify_runtime_capture_files(root,manifest)
    request_ids=manifest['request_ids'];session=manifest['session_id']
    if not isinstance(session,str) or not session or not isinstance(request_ids,list) or not request_ids or not all(isinstance(x,str) and x for x in request_ids):
        raise LabError('MATERIAL_INVALID','原任务来源缺失')
    request=request_ids[0]
    try:records=json.loads(_verified(root,manifest.get('records_file'),manifest['records_sha256']))
    except (ValueError,UnicodeError):raise LabError('MATERIAL_INVALID','任务记录无效')
    if not isinstance(records,list):raise LabError('MATERIAL_INVALID','任务记录无效')
    ordered_rids=[]
    for row in records:
        if isinstance(row,dict) and row.get('request_id') in request_ids and row['request_id'] not in ordered_rids:
            ordered_rids.append(row['request_id'])
    for rid in request_ids:
        if rid not in ordered_rids:ordered_rids.append(rid)
    turn_prompts=[]
    for rid in ordered_rids:
        rid_prompts=[r['content'] for r in records if isinstance(r,dict) and r.get('request_id')==rid
                     and r.get('role') in ('user','human') and isinstance(r.get('content'),str)]
        if len(rid_prompts)!=1 or not rid_prompts[0].strip():raise LabError('MATERIAL_INVALID','原任务无法唯一确认')
        turn_prompts.append(rid_prompts[0])
    models=[row.get('name') for row in manifest['execution_models'] if isinstance(row,dict) and row.get('request_id') in ordered_rids and isinstance(row.get('name'),str) and row['name'].strip()]
    unique_models=list(dict.fromkeys(models))
    if not unique_models:raise LabError('MODEL_REQUIRED','原执行模型无法唯一确认')
    if len(unique_models)>1:raise LabError('MODEL_CONFIRMATION_REQUIRED','所选多轮对话使用了不同模型，请确认目标执行模型')
    rubric=manifest['rubric']
    supplements=manifest['supplements']
    if not isinstance(supplements,list):raise LabError('MATERIAL_INVALID','评价资料无效')
    content={item.get('name'):_verified(root,item.get('snapshot_path'),item.get('sha256')) for item in supplements if isinstance(item,dict)}
    raw_by_sha={}
    for item in supplements:
        if isinstance(item,dict) and isinstance(item.get('sha256'),str) and item.get('name') in content:
            try:
                raw_by_sha[item['sha256']]=content[item['name']].decode('utf-8')
            except UnicodeError:
                pass
    rubric_raw_markdown=None
    if confirmed_rubric_ir is not None:
        if not isinstance(confirmed_rubric_ir,dict):
            raise LabError('RUBRIC_REQUIRED','确认的评价标准格式无效')
        if not isinstance(rubric,dict) or rubric.get('status') not in ('found','supplement_unparsed'):
            raise LabError('RUBRIC_REQUIRED','冻结材料未包含可绑定的评价标准原件')
        allowed_shas={item.get('sha256') for item in supplements if isinstance(item,dict) and isinstance(item.get('sha256'),str) and item.get('sha256')}
        if rubric.get('status')=='found' and isinstance(rubric.get('sha256'),str) and rubric.get('sha256'):
            allowed_shas.add(rubric['sha256'])
        bound_sha=confirmed_rubric_ir.get('raw_source_sha256') if 'raw_source_sha256' in confirmed_rubric_ir else confirmed_rubric_ir.get('revision')
        if not isinstance(bound_sha,str) or len(bound_sha)!=64 or bound_sha not in allowed_shas:
            raise LabError('RUBRIC_REQUIRED','确认的评价标准未绑定到冻结材料原件 SHA-256')
        rubric_value=confirmed_rubric_ir
        rubric_format='json'
        rubric_source_sha=bound_sha
        rubric_raw_markdown=raw_by_sha.get(bound_sha)
    else:
        if not isinstance(rubric,dict) or rubric.get('status')!='found' or rubric.get('format') not in ('json','markdown','business_markdown'):
            raise LabError('RUBRIC_REQUIRED','评价标准未识别')
        if (rubric.get('source') or {}).get('kind')=='supplement':
            raw=content.get(rubric['source'].get('request_id'))
            if raw is None:raise LabError('RUBRIC_REQUIRED','评价资料缺失')
            try:text=raw.decode('utf-8')
            except UnicodeError:raise LabError('RUBRIC_REQUIRED','评价资料编码无效')
            rubric_raw_markdown=text
            found=discover_rubric([{'role':'user','content':text}])
            if found.get('status')=='missing':
                det=parse_rubric_deterministic(text,format='auto')
                if det is not None:
                    ir,raw_sha=det
                    found={'status':'found','format':'json','sha256':raw_sha,'value':ir}
        else:found=discover_rubric(records)
        if found.get('status')!='found' or found.get('format')!=rubric.get('format') or found.get('value')!=rubric.get('value'):
            raise LabError('RUBRIC_REQUIRED','评价标准与冻结原件不一致')
        rubric_value=rubric['value']
        rubric_format=rubric['format']
        rubric_source_sha=found['sha256']
        if rubric_raw_markdown is None and isinstance(rubric_value,str):
            rubric_raw_markdown=rubric_value
    # Estimate observed source-session step complexity for generic adaptive budget sizing
    observed_tool_calls=0
    observed_assistant_steps=0
    for row in records:
        if not isinstance(row,dict) or row.get('request_id') not in ordered_rids:
            continue
        ev_type=str(row.get('event_type') or '')
        if ev_type in ('chat.tool_call','tool.call','tool_call'):
            observed_tool_calls+=1
        elif row.get('role')=='assistant':
            observed_assistant_steps+=1
            tcs=row.get('tool_calls')
            if isinstance(tcs,list):
                observed_tool_calls+=len(tcs)
    reports=manifest['reports'];report_sha=None;output=None
    if isinstance(reports,list) and len(reports)==1 and request in reports[0].get('request_ids',[]):
        _verified(root,reports[0].get('snapshot_path'),reports[0].get('sha256'));report_sha=reports[0]['sha256']
        name=reports[0].get('name')
        if isinstance(name,str) and name and Path(name).name==name and name not in ('.','..'):
            kind={'.html':'html','.htm':'html','.md':'markdown','.txt':'text'}.get(Path(name).suffix.lower())
            if kind:output={'mode':'file','relative_path':name,'kind':kind}
    if output is None:
        output={'mode':'chat_response','kind':'multi_turn' if len(turn_prompts)>1 else 'single_turn'}
    first_prompt = ' '.join(str(turn_prompts[0] or '').split()).strip()
    derived_name = (first_prompt[:36] + '…') if len(first_prompt) > 36 else (first_prompt or '对话优化任务')
    task_input={'name':derived_name,'prompt':turn_prompts[0],'turns':turn_prompts,'output':output,
                'source_task':{'session_id':session,'request_id':request}}
    return {'baseline_strategy':'fresh_pair','reference_material_submission_id':submission_id,
            'reference_report_sha256':report_sha,'original_model_name':unique_models[0],
            'task_input':task_input,
            'rubric_input':rubric_value,'rubric_format':rubric_format,'rubric_source_sha256':rubric_source_sha,
            **({'rubric_raw_markdown':rubric_raw_markdown} if isinstance(rubric_raw_markdown,str) and rubric_raw_markdown.strip() else {}),
            'source_complexity':{'observed_tool_calls':observed_tool_calls,'observed_assistant_steps':observed_assistant_steps,'report_count':len(reports) if isinstance(reports,list) else 0},
            'reference_equipment':manifest['equipment']}


def _equipment_trace_evidence(session_id, names, reference_equipment):
    """Extract per-plugin observed skills and unmatched observed skills from frozen or live trace."""
    source = reference_equipment
    if not (isinstance(source, dict) and isinstance(source.get('plugins'), list)):
        try:
            from flash_lab_tasks import session_records
            records = session_records(session_id)
            source, _ = equipment.collect_equipment(session_id, records)
        except Exception:
            source = None
    observed = {}
    unmatched = []
    if isinstance(source, dict):
        if isinstance(source.get('plugins'), list):
            for entry in source['plugins']:
                if not isinstance(entry, dict):
                    continue
                name = entry.get('name')
                if isinstance(name, str) and name in names:
                    skills = [s for s in (entry.get('observed_skills') or []) if isinstance(s, str) and s.strip()]
                    observed[name] = list(dict.fromkeys(skills))
        raw_unmatched = source.get('unmatched_observed_skills')
        if isinstance(raw_unmatched, list):
            unmatched = list(dict.fromkeys(s.strip() for s in raw_unmatched if isinstance(s, str) and s.strip()))
    return observed, unmatched


def _installed_plugins_matching_skills(unmatched_skills):
    """Find installed plugins whose declared skill set covers all unmatched observed skills."""
    needed = set(unmatched_skills)
    if not needed:
        return []
    try:
        installed = equipment._list_installed_plugin_dirs()
    except Exception:
        return []
    matches = []
    for plugin_id, plugin_dir in installed:
        manifest_path = Path(plugin_dir) / 'manifest.json'
        if manifest_path.is_symlink() or not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            continue
        if not isinstance(manifest, dict) or manifest.get('package_type') != 'plugin':
            continue
        declared = {
            Path(item['dir']).name
            for item in (manifest.get('skills') or [])
            if isinstance(item, dict) and isinstance(item.get('dir'), str) and item['dir'].strip()
        }
        if needed <= declared:
            matches.append((plugin_id, sorted(needed)))
    return matches


def _resolve_target_plugin(session_id, selection, *, reference_equipment=None, target_plugin_id=None):
    """Resolve the single optimization target plugin from session equipment + trace evidence."""
    raw_names = selection.get('plugin_names')
    names = list(dict.fromkeys(n for n in raw_names if isinstance(n, str) and n.strip())) if isinstance(raw_names, list) else []
    observed, unmatched = _equipment_trace_evidence(session_id, names, reference_equipment)
    if target_plugin_id is not None:
        if not isinstance(target_plugin_id, str) or not target_plugin_id.strip():
            raise LabError('EQUIPMENT_UNSUPPORTED', f'指定的目标插件无效：{target_plugin_id}')
        selected = target_plugin_id.strip()
        if selected not in names:
            try:
                pdir = equipment._plugin_dir(selected)
                if not (isinstance(pdir, Path) and not pdir.is_symlink() and (pdir / 'manifest.json').is_file()):
                    raise ValueError('not installed')
            except Exception:
                raise LabError('EQUIPMENT_UNSUPPORTED', f'指定的目标插件不在当前会话装备或已安装插件中：{target_plugin_id}') from None
        return selected, {
            'mode': 'explicit_target',
            'equipped_plugins': names,
            'active_plugins': [selected],
            'observed_skills': observed.get(selected, []),
        }
    active = [name for name in names if observed.get(name)]
    if active and unmatched:
        raise LabError(
            'PLUGIN_SELECTION_REQUIRED',
            f"当前会话轨迹同时命中已装备插件（{'、'.join(active)}）与未装备技能（{'、'.join(unmatched)}），无法自动唯一确定优化目标，请显式指定 target_plugin_id",
        )
    if not active and unmatched:
        inferred = _installed_plugins_matching_skills(unmatched)
        if len(inferred) == 1:
            selected, matched_skills = inferred[0]
            return selected, {
                'mode': 'inferred_from_observed_skills',
                'equipped_plugins': names,
                'active_plugins': [selected],
                'observed_skills': matched_skills,
                'inferred_from_unmatched_skills': unmatched,
            }
        if not inferred:
            raise LabError(
                'PLUGIN_SELECTION_REQUIRED',
                f"所选轮次调用了当前会话未装备的技能（{'、'.join(unmatched)}），未找到唯一匹配的已安装插件，请显式指定 target_plugin_id",
            )
        raise LabError(
            'PLUGIN_SELECTION_REQUIRED',
            f"所选轮次调用的技能（{'、'.join(unmatched)}）同时匹配多个已安装插件（{'、'.join(p for p, _ in inferred)}），请显式指定 target_plugin_id",
        )
    if not names:
        raise LabError('EQUIPMENT_UNSUPPORTED', '当前会话未装备可用的技能类插件')
    if len(names) == 1:
        selected = names[0]
        return selected, {
            'mode': 'single_equipped',
            'equipped_plugins': names,
            'active_plugins': [selected],
            'observed_skills': observed.get(selected, []),
        }
    if len(active) == 1:
        selected = active[0]
        return selected, {
            'mode': 'auto_narrowed_from_trace',
            'equipped_plugins': names,
            'active_plugins': [selected],
            'narrowed_from_plugins': names,
            'observed_skills': observed[selected],
        }
    if not active:
        raise LabError(
            'PLUGIN_SELECTION_REQUIRED',
            f"当前会话装备了多个插件（{'、'.join(names)}），且运行轨迹未观测到唯一命中的插件技能，请显式指定 target_plugin_id",
        )
    raise LabError(
        'PLUGIN_SELECTION_REQUIRED',
        f"当前会话轨迹同时命中多个插件（{'、'.join(active)}），无法自动唯一确定优化目标，请显式指定 target_plugin_id",
    )


def stage_current_plugin(data_root, session_id, *, reference_equipment=None, target_plugin_id=None):
    """Stage the current selected skill-only package, not a historical version."""
    read_host_sensitive_values = load_capture_export_policy().read_host_sensitive_values
    snapshot_skill_only = load_skill_snapshot_poc().snapshot_skill_only
    snapshot=None
    try:
        selection=equipment._session_equipment(session_id)
        if not isinstance(selection,dict) or not isinstance(selection.get('plugin_names'),list) or not isinstance(selection.get('mcp'),list):
            raise LabError('EQUIPMENT_UNKNOWN','当前任务装备未完整记录')
        selected_id, plugin_selection = _resolve_target_plugin(
            session_id,
            selection,
            reference_equipment=reference_equipment,
            target_plugin_id=target_plugin_id,
        )
        if selection['mcp'] or selection.get('agent_template_name'):
            raise LabError('EQUIPMENT_UNSUPPORTED','当前不支持连接器或专家的可恢复批次')
        known=read_host_sensitive_values()
        if known is None:raise LabError('EQUIPMENT_UNKNOWN','无法核验宿主敏感配置')
        base=Path(data_root).resolve()/'private-fresh-snapshots';base.mkdir(mode=0o700,parents=True,exist_ok=True)
        plugin_dir=equipment._plugin_dir(selected_id)
        from jiuwenswarm.server.runtime.plugin_package_lifecycle import package_fingerprint
        baseline_fp=package_fingerprint(plugin_dir)
        snapshot=snapshot_skill_only(plugin_dir,base,known_secrets=known)
        package=json.loads((snapshot.path/'manifest.json').read_text(encoding='utf-8-sig'))
        version=package.get('version');skills=package.get('skills')
        if package.get('id')!=selected_id or not isinstance(version,str) or not version or not isinstance(skills,list):
            raise LabError('EQUIPMENT_UNKNOWN','当前插件身份或版本不可确认')
        skill_names=[Path(s['dir']).name for s in skills]
        if not skill_names or len(set(skill_names))!=len(skill_names):raise LabError('EQUIPMENT_UNKNOWN','技能身份不可确认')
        return {'snapshot_root':snapshot.path,'plugin_id':selected_id,'version':version,'skills':skill_names,
                'prompt_sections':list(package.get('prompt_sections') or []),
                'mcps':list(package.get('mcps') or []),
                'baseline_plugin_fingerprint':baseline_fp,
                'plugin_selection':plugin_selection,
                'origin':'current_session_selection','status':'partial_untrusted'}
    except LabError:
        if snapshot is not None:snapshot.close()
        raise
    except Exception as exc:
        if snapshot is not None:snapshot.close()
        logger.warning('stage_current_plugin rejected: %s',_safe_exc_reason(exc))
        raise LabError('EQUIPMENT_UNKNOWN','无法安全冻结当前插件') from None


_RUNTIME_CACHE_DIRS = frozenset({'__pycache__', '.pytest_cache'})
_RUNTIME_CACHE_FILES = frozenset({'.DS_Store'})
_RUNTIME_CACHE_SUFFIXES = frozenset({'.pyc', '.pyo'})


def _is_runtime_cache(relative: Path) -> bool:
    return (
        any(part in _RUNTIME_CACHE_DIRS for part in relative.parts)
        or relative.name in _RUNTIME_CACHE_FILES
        or relative.suffix.lower() in _RUNTIME_CACHE_SUFFIXES
    )


def source_digest(root):
    pfs = load_platform_fs()
    entries=[]
    for p in sorted(Path(root).rglob('*')):
        if p.is_symlink():raise LabError('EQUIPMENT_UNKNOWN','运行文件包含符号链接')
        if p.is_file():
            rel = p.relative_to(root)
            if _is_runtime_cache(rel):
                continue
            data=p.read_bytes()
            entries.append({'path':rel.as_posix(),'sha256':hashlib.sha256(data).hexdigest(),
                            'size':len(data),'executable':pfs.is_executable_mode(p, p.stat().st_mode)})
    return hashlib.sha256(json.dumps(entries,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def probe_native_runtime(python):
    """Observe the chosen interpreter without resolving away its venv identity."""
    pproc = load_platform_proc()
    path=Path(python)
    if not path.is_absolute() or not path.is_file():raise LabError('EQUIPMENT_UNKNOWN','原生解释器不可用')
    script='''import hashlib, importlib.metadata, json, os, platform, re, sys
from pathlib import Path
rows=[]
for dist in importlib.metadata.distributions():
 name=dist.metadata.get("Name")
 if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*",name): raise ValueError("invalid distribution")
 version=dist.version
 if not isinstance(version,str) or not version or len(version)>256: raise ValueError("invalid version")
 rows.append({"name":re.sub(r"[-_.]+","-",name).lower(),"version":version})
rows.sort(key=lambda x:(x["name"],x["version"]))
if len({x["name"] for x in rows})!=len(rows): raise ValueError("ambiguous distribution")
raw=json.dumps(rows,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
print(json.dumps({"python_version":platform.python_version(),"python_executable_sha256":hashlib.sha256(Path(os.path.realpath(sys.executable)).read_bytes()).hexdigest(),"distributions":rows,"distributions_sha256":hashlib.sha256(raw).hexdigest()}))
'''
    try:
        if pproc.is_frozen_executable(path) and _BOOTSTRAP_ENTRY.is_file():
            cmd = [str(path), str(_BOOTSTRAP_ENTRY), '--mode', 'probe_runtime']
        else:
            cmd = [str(path), '-I', '-X', 'utf8', '-c', script]
        extra_kw = {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)} if pproc.is_windows() else {}
        result=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',timeout=60,check=True,env=pproc.utf8_env(),**extra_kw)
        obj=json.loads(result.stdout)
        if not isinstance(obj,dict) or set(obj)!={'python_version','python_executable_sha256','distributions','distributions_sha256'}:raise ValueError('invalid probe')
        return obj
    except (OSError,ValueError,subprocess.SubprocessError):raise LabError('EQUIPMENT_UNKNOWN','无法核验原生解释器及依赖版本') from None


def build_fresh_source(data_root,template,staged,model_ref,*,runtime_python,target_model_entry):
    """Freeze one trusted host template and a current plugin as a new batch source.

    This is a source producer, not proof that a native process recovered it.
    """
    import yaml
    policy = load_capture_export_policy()
    read_host_sensitive_values = policy.read_host_sensitive_values
    _SENSITIVE_KEY = policy._SENSITIVE_KEY
    pfs = load_platform_fs()
    runtime=probe_native_runtime(runtime_python)
    known=read_host_sensitive_values()
    if known is None:raise LabError('EQUIPMENT_UNKNOWN','无法检查运行配置敏感内容')
    template=Path(template)
    if not template.is_absolute() or template.is_symlink() or not template.is_dir():raise LabError('EQUIPMENT_UNKNOWN','运行模板不可用')
    try:
        config=yaml.safe_load((template/'config.yaml').read_text(encoding='utf-8'))
        if not isinstance(config,dict) or not isinstance(config.get('permissions'),dict) or type(config['permissions'].get('enabled')) is not bool:
            raise ValueError('permission config unknown')
        if (not isinstance(model_ref,str) or not model_ref.startswith('workswarm:')
                or not isinstance(target_model_entry,dict) or target_model_entry.get('model_id')!=model_ref.removeprefix('workswarm:')):
            raise ValueError('target model identity unavailable')
        models=config.setdefault('models',{})
        if not isinstance(models,dict):raise ValueError('model catalog invalid')
        defaults=models.setdefault('defaults',[])
        if not isinstance(defaults,list) or any(not isinstance(x,dict) for x in defaults):raise ValueError('model catalog invalid')
        matching=[x for x in defaults if x.get('model_id')==target_model_entry['model_id']]
        if len(matching)>1:raise ValueError('model catalog ambiguous')
        if matching:defaults[defaults.index(matching[0])]=target_model_entry
        else:defaults.append(target_model_entry)
        def sanitize(value,path=()):
            if isinstance(value,dict):
                result={}
                for k,v in value.items():
                    if not isinstance(k,str):raise ValueError('invalid config key')
                    if path==('channels','wechat') and k=='credential_file' and value.get('enabled') is False:
                        result[k]='';continue
                    if path==('browser','decision') and k=='api_key_env' and isinstance(v,str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}',v):
                        result[k]=v;continue
                    if _SENSITIVE_KEY.search(k) and isinstance(v,str) and v:
                        if path and path[0]=='models':result[k]=''
                        elif any(s and len(s)>=4 and s in v for s in known):raise ValueError('active secret reference unsupported')
                        else:result[k]=v
                    else:result[k]=sanitize(v,path+(k,))
                return result
            if isinstance(value,list):return [sanitize(v,path) for v in value]
            if isinstance(value,str) and any(s and len(s)>=4 and s in value for s in known):raise ValueError('unclassified secret in config')
            if value is None or isinstance(value,(str,int,float,bool)):return value
            raise ValueError('unsupported config value')
        config=sanitize(config)
        config_bytes=(json.dumps(config,ensure_ascii=False,sort_keys=True,allow_nan=False)+'\n').encode()
    except (OSError,ValueError,TypeError,yaml.YAMLError) as exc:
        logger.warning('build_fresh_source config rejected: %s',_safe_exc_reason(exc))
        raise LabError('EQUIPMENT_UNKNOWN','模板配置无法安全冻结') from None
    base=Path(data_root).resolve()/'sources';base.mkdir(parents=True,exist_ok=True)
    source=Path(tempfile.mkdtemp(prefix='fresh_',dir=base))
    try:
        excluded_examples=[]
        def copy_tree(src,dst,*,drop_examples=False):
            if src.is_symlink() or not src.is_dir():raise ValueError('source tree unavailable')
            for p in src.rglob('*'):
                if p.is_symlink():raise ValueError('symlink')
                if drop_examples and p.is_file() and p.name in ('.env.example','.env.template'):
                    excluded_examples.append('runtime/'+p.relative_to(src).as_posix())
            ignore_globs = ['__pycache__', '.pytest_cache', '.DS_Store', '*.pyc', '*.pyo']
            if drop_examples:
                ignore_globs.extend(['.env.example', '.env.template'])
            shutil.copytree(src,dst,ignore=shutil.ignore_patterns(*ignore_globs))
            for p in dst.rglob('*'):
                if p.is_symlink():raise ValueError('symlink')
                if p.is_dir():p.chmod(0o700)
                elif p.is_file():
                    if p.name=='.env' or p.name.startswith('.env.') or p.suffix.lower() in {'.pem','.key','.p12','.pfx'}:
                        raise ValueError('sensitive source file')
                    raw=p.read_bytes()
                    if any(s and len(s)>=4 and s.encode() in raw for s in known):raise ValueError('secret in source')
                    p.chmod(0o700 if pfs.is_executable_mode(p, p.stat().st_mode) else 0o600)
                else:raise ValueError('unsupported file')
        for name in ('jiuwenswarm','openjiuwen'):
            if not (template/'runtime'/name/'__init__.py').is_file():raise ValueError('runtime incomplete')
        if b'offline native probe forbids non-loopback' in (template/'runtime/jiuwenswarm/__init__.py').read_bytes():
            raise ValueError('offline probe template is not a real runtime')
        copy_tree(template/'runtime',source/'runtime',drop_examples=True)
        for name in ('prompts',):
            if (template/name).is_dir():copy_tree(template/name,source/name)
        if (template/'components.yaml').is_file():
            if (template/'components.yaml').is_symlink():raise ValueError('symlink')
            raw=(template/'components.yaml').read_bytes()
            if any(s and len(s)>=4 and s.encode() in raw for s in known):raise ValueError('secret in source')
            (source/'components.yaml').write_bytes(raw);(source/'components.yaml').chmod(0o600)
        (source/'config.yaml').write_bytes(config_bytes);(source/'config.yaml').chmod(0o600)
        copy_tree(staged['snapshot_root'],source/'plugin_snapshot')
        (source/'skills').mkdir(mode=0o700)
        for skill in staged['skills']:
            if not re.fullmatch(r'[A-Za-z0-9_-]+',skill):raise ValueError('invalid skill')
            copy_tree(source/'plugin_snapshot'/'skills'/skill,source/'skills'/skill)
        info={'excluded_examples':sorted(excluded_examples),'model_credentials':'stdin_only',
              'scope':'fresh_batch_template_not_historical'}
        (source/'source-freeze-info.json').write_text(json.dumps(info,ensure_ascii=False,sort_keys=True),encoding='utf-8')
        (source/'source-freeze-info.json').chmod(0o600)
        env={'schema':'workswarm.execution-environment.v1','source_digest':source_digest(source),
             'mode':'agent.work.normal','model_ref':model_ref,
             'plugins':[{'id':staged['plugin_id'],'version':staged['version'],'root':'plugin_snapshot'}],
             'skills':list(staged['skills']),'configuration':{'system_prompt':'host_default','tools':'host_default',
             'permissions':'from_source_config','subagents':'host_default'},'connectors':[],'expert':None,'runtime':runtime}
        return source,env
    except Exception as exc:
        pfs.rmtree_robust(source,ignore_errors=True)
        logger.warning('build_fresh_source rejected: %s',_safe_exc_reason(exc))
        raise LabError('EQUIPMENT_UNKNOWN','模板或插件无法安全冻结') from None


def verify_fresh_source(runner_python,source,environment,*,runner_env=None):
    """Use the actual runner's read-only verifier; this is not a load receipt."""
    pproc = load_platform_proc()
    runner=Path(runner_python)
    if not runner.is_absolute() or not runner.is_file():raise LabError('RUNTIME_NOT_READY','运行器不可用')
    with tempfile.TemporaryDirectory(prefix='rsi-env-verify-') as temp:
        run=Path(temp);target=run/'inputs/execution-environment';target.mkdir(parents=True,mode=0o700)
        raw=json.dumps(environment,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
        (target/'manifest.json').write_bytes(raw)
        script='''import json,sys
from pathlib import Path
from workswarm_rsi_flash.snapshots import _manifest
from workswarm_rsi_flash.task_environment import verify_environment
run=Path(sys.argv[1]);source=Path(sys.argv[2]);ref=json.loads(sys.argv[3]);model=sys.argv[4]
verify_environment(run,ref,_manifest(source),model_ref=model)
'''
        ref={'relative_path':'inputs/execution-environment/manifest.json','sha256':hashlib.sha256(raw).hexdigest()}
        plugin_root = Path(__file__).resolve().parent.parent
        env = pproc.utf8_env(runner_env)
        extra_paths = [str(plugin_root / "runner"), str(plugin_root / "flashrsi_vendor"), str(plugin_root / "vendor_host_helpers")]
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = os.pathsep.join(extra_paths + ([existing_pp] if existing_pp else []))
        try:
            if pproc.is_frozen_executable(runner) and _BOOTSTRAP_ENTRY.is_file():
                cmd = [str(runner), str(_BOOTSTRAP_ENTRY), '--mode', 'verify_env', '--',
                       str(run), str(source), json.dumps(ref), environment['model_ref']]
            else:
                cmd = [str(runner), '-X', 'utf8', '-c', script, str(run), str(source), json.dumps(ref), environment['model_ref']]
            extra_kw = {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)} if pproc.is_windows() else {}
            subprocess.run(cmd, capture_output=True, timeout=120, check=True, env=env, **extra_kw)
        except (OSError,subprocess.SubprocessError):raise LabError('EQUIPMENT_UNKNOWN','运行器无法验证冻结环境') from None
    return True
