"""Verification of an explicit same-batch native execution environment."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .contracts import InputError, SourceManifest
from .snapshots import _manifest
from ._platform_compat import platform_fs


_FIELDS={'schema','source_digest','mode','model_ref','plugins','skills','configuration','connectors','expert','runtime'}
_CONFIG={'system_prompt':'host_default','tools':'host_default','permissions':'from_source_config','subagents':'host_default'}
_ID=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}\Z')


def _invalid(reason):
    raise InputError('EXECUTION_ENVIRONMENT_INVALID',reason)


def verify_environment(run_root,ref,source,*,model_ref):
    """Verify bundle bytes and capability declarations; no equivalence attestation."""
    try:
        root=Path(run_root)
        if (not isinstance(ref,dict) or set(ref)!={'relative_path','sha256'}
                or ref['relative_path']!='inputs/execution-environment/manifest.json'
                or not isinstance(ref['sha256'],str) or re.fullmatch(r'[a-f0-9]{64}',ref['sha256']) is None):
            _invalid('执行环境引用无效')
        path=root/ref['relative_path']
        if any(p.is_symlink() for p in (path,path.parent,path.parent.parent)) or not path.is_file():
            _invalid('执行环境文件不存在或路径无效')
        raw=path.read_bytes()
        if len(raw)>1024*1024 or hashlib.sha256(raw).hexdigest()!=ref['sha256']:_invalid('执行环境摘要不匹配')
        env=json.loads(raw)
        if not isinstance(env,dict) or set(env)!=_FIELDS or env.get('schema')!='workswarm.execution-environment.v1':_invalid('执行环境格式无效')
        if not isinstance(source,SourceManifest) or env['source_digest']!=source.digest:_invalid('执行环境源摘要不匹配')
        src=Path(source.root_ref)
        if not src.is_dir() or any(p.is_symlink() for p in src.rglob('*')) or _manifest(src).digest!=source.digest:_invalid('执行环境源文件已改变')
        if env['mode'] not in ('agent.work.normal','agent.code.normal') or env['model_ref']!=model_ref or not isinstance(model_ref,str) or not model_ref.strip():_invalid('执行模型或模式不匹配')
        if env['configuration']!=_CONFIG:_invalid('任务配置不可恢复')
        if env['connectors']!=[] or env['expert'] is not None:_invalid('连接器或专家的恢复能力尚不可用')
        runtime=env['runtime']
        if (not isinstance(runtime,dict) or set(runtime)!={'python_version','python_executable_sha256','distributions','distributions_sha256'}
            or not isinstance(runtime['python_version'],str) or not re.fullmatch(r'\d+\.\d+\.\d+',runtime['python_version'])
            or not isinstance(runtime['python_executable_sha256'],str) or not re.fullmatch(r'[a-f0-9]{64}',runtime['python_executable_sha256'])
            or not isinstance(runtime['distributions'],list) or not 1<=len(runtime['distributions'])<=5000):_invalid('执行依赖清单无效')
        distributions=runtime['distributions']
        if any(not isinstance(item,dict) or set(item)!={'name','version'} or not isinstance(item['name'],str)
               or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*',item['name']) or not isinstance(item['version'],str) or not item['version'] for item in distributions):_invalid('执行依赖条目无效')
        if distributions!=sorted(distributions,key=lambda item:(item['name'],item['version'])) or len({item['name'] for item in distributions})!=len(distributions):_invalid('执行依赖清单重复或未排序')
        digest=hashlib.sha256(json.dumps(distributions,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        if digest!=runtime['distributions_sha256']:_invalid('执行依赖摘要不匹配')
        if not (src/'config.yaml').is_file() or not all((src/'runtime'/name/'__init__.py').is_file() for name in ('jiuwenswarm','openjiuwen')):_invalid('宿主运行源码不完整')
        # JSON is a YAML subset and avoids adding a parser to the isolated runner.
        native_config=json.loads((src/'config.yaml').read_text(encoding='utf-8'))
        if not isinstance(native_config,dict) or not isinstance(native_config.get('permissions'),dict) or type(native_config['permissions'].get('enabled')) is not bool:_invalid('任务权限配置不可确认')
        if not model_ref.startswith('workswarm:') or not model_ref[len('workswarm:'):]:_invalid('任务模型引用不可恢复')
        catalog=native_config.get('models');defaults=catalog.get('defaults') if isinstance(catalog,dict) else None
        matches=[x for x in defaults if isinstance(x,dict) and x.get('model_id')==model_ref[len('workswarm:'):]] if isinstance(defaults,list) else []
        if len(matches)!=1 or not isinstance(matches[0].get('model_client_config'),dict):_invalid('任务模型配置不可确认')
        plugins=env['plugins'];skills=env['skills']
        if not isinstance(plugins,list) or len(plugins)!=1 or not isinstance(skills,list) or not skills or len(set(skills))!=len(skills):_invalid('插件或技能配置不可恢复')
        plugin=plugins[0]
        if (not isinstance(plugin,dict) or set(plugin)!={'id','version','root'} or plugin['root']!='plugin_snapshot'
                or not isinstance(plugin['id'],str) or not _ID.fullmatch(plugin['id']) or not isinstance(plugin['version'],str) or not plugin['version']):_invalid('插件身份无效')
        package=json.loads((src/'plugin_snapshot/manifest.json').read_bytes())
        if (package.get('id')!=plugin['id'] or package.get('version')!=plugin['version'] or package.get('package_type')!='plugin'
                or any(package.get(k) for k in ('mcp','connectors','hooks','rails','agents','entrypoint','commands'))):_invalid('插件内容或能力不可恢复')
        declared_tools=package.get('tools')
        if declared_tools is not None:
            if not isinstance(declared_tools,list):_invalid('插件工具声明无效')
            for item in declared_tools:
                if not isinstance(item,dict):_invalid('插件工具声明无效')
                for path_key in ('file','dir'):
                    if path_key in item:
                        raw_p=item[path_key]
                        if not isinstance(raw_p,str) or not raw_p or '\\' in raw_p or raw_p.startswith('/') or '..' in raw_p.split('/'):_invalid('插件工具路径无效')
                        if path_key=='file' and not (src/'plugin_snapshot'/raw_p).is_file():_invalid('插件工具文件缺失')
                        if path_key=='dir' and not (src/'plugin_snapshot'/raw_p).is_dir():_invalid('插件工具目录缺失')
        declared=package.get('skills')
        if not isinstance(declared,list):_invalid('插件技能声明无效')
        def _is_cache(rel: Path) -> bool:
            return (
                '__pycache__' in rel.parts
                or '.pytest_cache' in rel.parts
                or rel.name == '.DS_Store'
                or rel.suffix.lower() in ('.pyc', '.pyo')
            )
        for skill in skills:
            if not isinstance(skill,str) or not re.fullmatch(r'[A-Za-z0-9_-]+',skill):_invalid('技能身份无效')
            matches=[item['dir'] for item in declared if isinstance(item,dict) and isinstance(item.get('dir'),str) and item['dir'].removeprefix('./')==f'skills/{skill}']
            if len(matches)!=1:_invalid('插件技能无法唯一确认')
            plugin_dir=src/'plugin_snapshot/skills'/skill;runtime_dir=src/'skills'/skill
            if not (plugin_dir/'SKILL.md').is_file() or not runtime_dir.is_dir():_invalid('技能文件缺失')
            a={p.relative_to(plugin_dir).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in plugin_dir.rglob('*') if p.is_file() and not _is_cache(p.relative_to(plugin_dir))}
            b={p.relative_to(runtime_dir).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in runtime_dir.rglob('*') if p.is_file() and not _is_cache(p.relative_to(runtime_dir))}
            if a!=b:_invalid('技能副本与冻结插件不一致')
        return env
    except InputError:raise
    except (OSError,ValueError,TypeError,KeyError,UnicodeError):_invalid('执行环境文件无效')


def verify_target_receipt(call_root,result,environment,expected_plugin):
    """Check host registration receipt against actual per-call installed bytes."""
    try:
        root=Path(call_root);data=root/'native/data';receipt_path=data/'task-environment-receipt.json'
        if result.status!='completed' or result.exit_confirmed is not True or receipt_path.is_symlink() or str(receipt_path.resolve(strict=True)) not in result.artifact_refs:return None
        raw=receipt_path.read_bytes()
        if len(raw)>4*1024*1024:return None
        receipt=json.loads(raw)
        if not isinstance(receipt,dict) or set(receipt)!={'schema','environment_sha256','native_config_sha256','plugin'} or receipt['schema']!='workswarm.task-environment-receipt.v1':return None
        env_raw=json.dumps(environment,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
        if receipt['environment_sha256']!=hashlib.sha256(env_raw).hexdigest():return None
        config=data/'config/config.yaml'
        if config.is_symlink() or hashlib.sha256(config.read_bytes()).hexdigest()!=receipt['native_config_sha256']:return None
        plugin=receipt['plugin']
        if (not isinstance(plugin,dict) or set(plugin)!={'id','version','files','status','installed_relative_path'}
            or plugin['status']!='registered' or plugin['id']!=expected_plugin['id'] or plugin['version']!=expected_plugin['version']
            or plugin['files']!=expected_plugin['files']):return None
        relative=plugin['installed_relative_path']
        if not isinstance(relative,str) or not relative or '\\' in relative or relative.startswith('/') or any(part in ('','.','..') for part in relative.split('/')):return None
        installed=data/relative
        if any(p.is_symlink() for p in (installed,*installed.parents) if p.is_relative_to(data)) or not installed.is_dir():return None
        entries=list(installed.rglob('*'))
        if any(p.is_symlink() for p in entries):return None
        actual_files={
            p.relative_to(installed).as_posix()
            for p in entries
            if p.is_file()
            and '__pycache__' not in p.relative_to(installed).parts
            and '.pytest_cache' not in p.relative_to(installed).parts
            and p.name != '.DS_Store'
            and p.suffix.lower() not in ('.pyc', '.pyo')
        }
        if actual_files!=set(plugin['files']):return None
        for name,item in plugin['files'].items():
            p=installed/name
            if not isinstance(item,dict) or set(item)!={'sha256','executable'} or type(item['executable']) is not bool:return None
            content=p.read_bytes()
            if hashlib.sha256(content).hexdigest()!=item['sha256'] or platform_fs.is_executable_mode(p, p.stat().st_mode)!=item['executable']:return None
        return {'environment_sha256':receipt['environment_sha256'],'native_config_sha256':receipt['native_config_sha256'],
                'plugin_id':plugin['id'],'plugin_version':plugin['version'],'files':plugin['files']}
    except (OSError,ValueError,TypeError,KeyError,AttributeError,UnicodeError):return None


def compare_target_receipts(baseline,candidate,*,editable):
    if not isinstance(baseline,dict) or not isinstance(candidate,dict):return False
    if any(baseline.get(key)!=candidate.get(key) for key in ('environment_sha256','native_config_sha256','plugin_id','plugin_version')):return False
    old,new=baseline.get('files'),candidate.get('files')
    if not isinstance(old,dict) or not isinstance(new,dict) or set(old)!=set(new):return False
    changed={name for name in old if old[name]!=new[name]}
    return changed.issubset(set(editable))
