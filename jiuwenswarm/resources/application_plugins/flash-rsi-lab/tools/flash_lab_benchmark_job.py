"""Background provisional source collection for one frozen material submission."""
import hashlib
import base64
import json
import os
import re
import secrets
import subprocess
import threading
from datetime import date,datetime,timezone
from pathlib import Path, PureWindowsPath
from zoneinfo import ZoneInfo

from flash_lab_models import LabError
from flash_lab_benchmark import _private_dir,register_generated_candidate
from runtime_capture_binding import _read_private
from vendor_compat import load_platform_fs, load_platform_proc

_LOCK=threading.Lock()
_ACTIVE=set()
_RESEARCH_ACTIVE=set()


class CollectionNotApplicable(Exception):
    def __init__(self,status):self.status=status


def _id(value):
    if not isinstance(value,str) or re.fullmatch(r'material_[A-Za-z0-9_-]+',value) is None:
        raise LabError('BENCHMARK_INVALID','材料编号无效')
    return value


def _dirs(root,mid):
    pfs = load_platform_fs()
    if pfs.is_windows() or not hasattr(os, 'O_DIRECTORY') or not hasattr(os, 'O_NOFOLLOW'):
        cur = Path(root)
        for name in ('benchmark-candidates', _id(mid), 'collection'):
            cur = _private_dir(cur, name)
        return cur
    fds=[]
    try:
        fds.append(os.open(Path(root),os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW))
        for name in ('benchmark-candidates',_id(mid),'collection'):
            fds.append(_private_dir(fds[-1],name))
    finally:
        for fd in reversed(fds):os.close(fd)
    return Path(root)/'benchmark-candidates'/mid/'collection'


def _win_no_window_kwargs() -> dict:
    pproc = load_platform_proc()
    if pproc.is_windows():
        return {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)}
    return {}


def _write_status(workspace,status):
    pfs = load_platform_fs()
    path=workspace/'status.json';tmp=workspace/('.status-'+os.urandom(12).hex())
    fd=pfs.open_private_create_excl(tmp)
    with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as f:json.dump(status,f,ensure_ascii=False)
    pfs._replace_with_retry(tmp,path)


def get_job_status(root,mid):
    _id(mid)
    try:
        data=_read_private(Path(root),f'benchmark-candidates/{mid}/collection/status.json',65536)
        result=json.loads(data)
        if not isinstance(result,dict) or result.get('material_submission_id')!=mid or result.get('official_ready') is not False:
            raise ValueError('invalid status')
        if result.get('status')=='running' and (str(Path(root).resolve()),mid) not in _ACTIVE:
            return {**result,'status':'interrupted'}
        return result
    except FileNotFoundError:return {'material_submission_id':mid,'status':'not_started','official_ready':False}
    except (OSError,ValueError,TypeError,UnicodeError):raise LabError('BENCHMARK_INVALID','基准采集状态不可读取') from None


def _subject(prompt):
    for pattern in (r'为\s*([\u4e00-\u9fffA-Za-z0-9]{2,30}?)\s*生成',
                    r'生成\s*([\u4e00-\u9fffA-Za-z0-9]{2,30}?)(?:的)?(?:对公|营销|企业)?画像'):
        found=set(re.findall(pattern,prompt))
        if len(found)>1:raise ValueError('SUBJECT_UNAVAILABLE')
        if found:
            subject=next(iter(found))
            if subject.startswith(('一份','一篇','一个','该公司','该企业')):raise ValueError('SUBJECT_UNAVAILABLE')
            return subject
    raise ValueError('SUBJECT_UNAVAILABLE')


def _request(root,mid):
    manifest=json.loads(_read_private(Path(root),f'material-submissions/{mid}/manifest.json',4*1024*1024))
    keys=('session_id','request_ids','records_sha256','equipment','rubric','supplements','execution_models','reports','runtime_capture')
    if manifest.get('schema_version')!=2 or manifest.get('submission_id')!=mid or manifest.get('records_file')!='selected-records.json':raise ValueError('MATERIAL_INVALID')
    binding={k:manifest[k] for k in keys}
    digest=hashlib.sha256(json.dumps(binding,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if digest!=manifest.get('digest'):raise ValueError('MATERIAL_INVALID')
    reqs=manifest['request_ids']; captures=manifest['runtime_capture']
    if not isinstance(reqs,list) or not reqs or not isinstance(captures,list) or len(reqs)!=len(captures):raise ValueError('MATERIAL_INVALID')
    req=reqs[0];capture=captures[0]
    if capture.get('request_id')!=req or capture.get('session_id')!=manifest['session_id']:raise ValueError('MATERIAL_INVALID')
    raw=_read_private(Path(root),f'material-submissions/{mid}/selected-records.json',8*1024*1024)
    if hashlib.sha256(raw).hexdigest()!=manifest['records_sha256']:raise ValueError('MATERIAL_INVALID')
    prompts=[r.get('content') for r in json.loads(raw) if isinstance(r,dict) and r.get('request_id')==req and r.get('role') in ('user','human') and isinstance(r.get('content'),str)]
    if len(prompts)!=1:raise ValueError('TASK_UNAVAILABLE')
    prompt=prompts[0];rubric=manifest['rubric']
    if not isinstance(rubric,dict) or rubric.get('status')!='found':raise ValueError('RUBRIC_UNAVAILABLE')
    value=rubric.get('value');raw_rubric=value.encode() if isinstance(value,str) else json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    if hashlib.sha256(raw_rubric).hexdigest()!=rubric.get('sha256'):raise ValueError('RUBRIC_UNAVAILABLE')
    rubric_text=raw_rubric.decode('utf-8')
    if re.search(r'(?:无需|不需要|不要求|不必).{0,8}独立.{0,12}(?:基准|清单|证据)',rubric_text):
        raise CollectionNotApplicable('requirement_unknown')
    if not re.search(r'独立.{0,24}(?:基准|清单|证据)|(?:基准|清单|证据).{0,24}独立',rubric_text,re.S):
        raise CollectionNotApplicable('requirement_unknown')
    if not re.search(r'企业|对公|客户',rubric_text) or '画像' not in prompt:
        raise CollectionNotApplicable('unsupported')
    try:subject=_subject(prompt)
    except ValueError:raise CollectionNotApplicable('unsupported') from None
    cutoff=None;source='unknown'
    explicit=list(re.finditer(r'(?:截至|截止)(?:日期|时间|日|至|到|为|于|[:：]|\s)*([0-9]{4})\s*(?:年|[-/])\s*([0-9]{1,2})\s*(?:月|[-/])\s*([0-9]{1,2})\s*日?',prompt))
    if len(re.findall(r'截至|截止',prompt))!=len(explicit):raise ValueError('CUTOFF_AMBIGUOUS')
    dates={date(int(m[1]),int(m[2]),int(m[3])).isoformat() for m in explicit}
    if len(dates)>1:raise ValueError('CUTOFF_AMBIGUOUS')
    if dates:cutoff=next(iter(dates));source='task_explicit'
    elif capture.get('task_start'):
        start=capture['task_start'];rel=start.get('snapshot_path')
        if rel!='runtime-captures/000-task-start.json':raise ValueError('CLOCK_INVALID')
        clock=_read_private(Path(root),f'material-submissions/{mid}/{rel}',16384)
        if len(clock)!=start.get('size') or hashlib.sha256(clock).hexdigest()!=start.get('sha256'):raise ValueError('CLOCK_INVALID')
        doc=json.loads(clock)
        if (doc.get('schema')!='workswarm.task-start-observation.v1' or doc.get('session_id')!=manifest['session_id'] or doc.get('request_id')!=req
                or doc.get('source')!='host_adapter_admission_clock' or any(doc.get(k)!=start.get(k) for k in ('source','task_started_at_utc','task_timezone'))):raise ValueError('CLOCK_INVALID')
        instant=datetime.fromisoformat(doc['task_started_at_utc'].replace('Z','+00:00'))
        if instant.tzinfo is None or instant.utcoffset().total_seconds()!=0:raise ValueError('CLOCK_INVALID')
        cutoff=instant.astimezone(ZoneInfo(doc['task_timezone'])).date().isoformat();source='task_start_local'
    request={'schema':'workswarm.rsi-benchmark-request.v1','subject':subject,'task_sha256':hashlib.sha256(prompt.encode()).hexdigest(),
             'cutoff':cutoff,'cutoff_status':'unknown' if cutoff is None else 'supplied_unverified','rubric_sha256':rubric['sha256']}
    return request,prompt,source,manifest['session_id'],req


def _validate_result(root,mid,request,data):
    """Verify frozen search/source/excerpt bytes; not their trust or semantics."""
    prefix=f'benchmark-candidates/{mid}/collection/artifacts'
    def read(relative,limit):return _read_private(Path(root),prefix+'/'+relative,limit)
    search=read('search-response.json',2*1024*1024)
    if hashlib.sha256(search).hexdigest()!=data.get('search_sha256'):raise ValueError('SEARCH_CHANGED')
    source=json.loads(read('source-manifest.json',4*1024*1024));sample=json.loads(read('sample.json',4*1024*1024))
    if (not isinstance(source,dict) or set(source)!={'schema','request','sources','verification_status','official_ready','sha256'}
            or source.get('schema')!='workswarm.rsi-source-artifacts.v1' or source.get('request')!=request
            or source.get('verification_status')!='unverified' or source.get('official_ready') is not False
            or source.get('sha256')!=data.get('source_manifest_sha256') or sample!=data.get('sample')):raise ValueError('SOURCE_INVALID')
    digest=hashlib.sha256(json.dumps({k:v for k,v in source.items() if k!='sha256'},ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    rows=source['sources'];facts=sample.get('facts') if isinstance(sample,dict) else None
    if (digest!=source['sha256'] or not isinstance(rows,list) or not 1<=len(rows)<=3 or len(rows)!=data.get('source_count')
            or not isinstance(facts,list) or len(facts)!=len(rows) or sample.get('denominator')!=0 or sample.get('pending_count')!=len(rows)):
        raise ValueError('SOURCE_INVALID')
    for i,(row,fact) in enumerate(zip(rows,facts)):
        if not isinstance(row,dict) or row.get('path')!=f'sources/{i:03d}.bin' or not isinstance(fact,dict):raise ValueError('SOURCE_INVALID')
        pdf=read(row['path'],16*1024*1024);text=read(f'extracted/{i:03d}.txt',2*1024*1024).decode('utf-8')
        if (len(pdf)!=row.get('size') or hashlib.sha256(pdf).hexdigest()!=row.get('sha256')
                or fact.get('source_sha256')!=row.get('sha256') or fact.get('source_url')!=row.get('url')
                or fact.get('subject')!=request['subject'] or fact.get('pdf_page')!=1
                or fact.get('applicability')!='pending' or fact.get('verification_status')!='unverified'
                or not isinstance(fact.get('original_excerpt'),str) or not fact['original_excerpt']
                or fact['original_excerpt'] not in text.split('\f')[0]):raise ValueError('SOURCE_INVALID')
    return sample


def prepare_research_request(root,mid,*,model_ref,report_sha256,timeout_seconds=1200):
    """Create host-only bindings, with no report or prompt in the child request."""
    request,_prompt,source,session,req=_request(root,mid)
    if request['cutoff'] is None or source not in ('task_explicit','task_start_local'):
        raise ValueError('CUTOFF_UNAVAILABLE')
    if not isinstance(model_ref,str) or not model_ref or len(model_ref)>200:
        raise ValueError('MODEL_UNAVAILABLE')
    if type(timeout_seconds) is not int or not 1<=timeout_seconds<=1200:raise ValueError('RESEARCH_TIMEOUT_INVALID')
    if not isinstance(report_sha256,str) or re.fullmatch(r'[a-f0-9]{64}',report_sha256) is None:
        raise ValueError('REPORT_INVALID')
    manifest=json.loads(_read_private(Path(root),f'material-submissions/{_id(mid)}/manifest.json',4*1024*1024))
    reports=manifest.get('reports')
    if not isinstance(reports,list) or len(reports)!=1 or not isinstance(reports[0],dict):raise ValueError('REPORT_INVALID')
    report=reports[0];path=report.get('snapshot_path')
    if (report.get('sha256')!=report_sha256 or req not in report.get('request_ids',[])
            or not isinstance(path,str) or path.startswith('/') or '\\' in path
            or bool(PureWindowsPath(path).drive) or '..' in Path(path).parts):raise ValueError('REPORT_INVALID')
    report_bytes=_read_private(Path(root),f'material-submissions/{mid}/{path}',64*1024*1024)
    if hashlib.sha256(report_bytes).hexdigest()!=report_sha256:raise ValueError('REPORT_INVALID')
    capture=manifest['runtime_capture'][0]
    start_sha=capture.get('task_start',{}).get('sha256') if source=='task_start_local' else None
    return {'schema':'workswarm.rsi-research-host-request.v1','material_submission_id':mid,
            'material_digest':manifest['digest'],'session_id':session,'request_id':req,
            'model_ref':model_ref,'report_sha256':report_sha256,'cutoff_source':source,
            'task_start_sha256':start_sha,'research_timeout_seconds':timeout_seconds,'collection':request}


def _research_runtime_roots(native_python):
    import sys
    import jiuwenswarm
    pproc = load_platform_proc()
    if pproc.is_frozen_executable(native_python):
        prefixes = [sys.prefix, sys.base_prefix]
    else:
        result = subprocess.run(
            [str(native_python), '-I', '-X', 'utf8', '-c', 'import json,sys;print(json.dumps([sys.prefix,sys.base_prefix]))'],
            capture_output=True, text=True, encoding='utf-8', timeout=15, check=True, env=pproc.utf8_env(),
            **_win_no_window_kwargs(),
        )
        prefixes = json.loads(result.stdout)
    if not isinstance(prefixes,list) or len(prefixes)!=2 or any(not isinstance(p,str) or not Path(p).is_absolute() for p in prefixes):raise ValueError('RUNTIME_INVALID')
    return list(dict.fromkeys([str(Path(jiuwenswarm.__file__).resolve().parent.parent),*prefixes]))


def certify_research_job(services,root,mid,*,model_ref,report_sha256,timeout_seconds=1200,attempt_workspace=None):
    """Host-only receipt after the host launched the source-restricted runner."""
    root=Path(root);host=prepare_research_request(root,mid,model_ref=model_ref,report_sha256=report_sha256,timeout_seconds=timeout_seconds)
    job_dir=_research_dir(root,mid,model_ref);workspace=Path(attempt_workspace) if attempt_workspace is not None else job_dir
    if workspace!=job_dir and (workspace.parent!=job_dir or re.fullmatch(r'attempt-[a-f0-9]{16}',workspace.name) is None):raise ValueError('RESEARCH_INVALID')
    prefix=workspace.relative_to(root).as_posix()
    result=json.loads(_read_private(root,prefix+'/result.json',4*1024*1024))
    if result.get('host_request')!=host or result.get('status')!='research_complete_pending_host_certification':raise ValueError('RESEARCH_INVALID')
    manifest=json.loads(_read_private(root,f'material-submissions/{mid}/manifest.json',4*1024*1024));value=manifest['rubric']['value']
    raw=value.encode() if isinstance(value,str) else json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    verify={'host_request':host,'workspace':str(workspace),'rubric_base64':base64.b64encode(raw).decode('ascii')}
    subcmd_builder = getattr(services, 'runner_subcommand', None)
    cmd = subcmd_builder('benchmark-research-verify') if callable(subcmd_builder) else [str(services.runner_python), '-m', 'workswarm_rsi_flash', 'benchmark-research-verify']
    env_builder = getattr(services, 'runner_env', None)
    env = env_builder() if callable(env_builder) else load_platform_proc().utf8_env()
    process=subprocess.run(cmd,input=json.dumps(verify,ensure_ascii=False),capture_output=True,text=True,encoding='utf-8',timeout=60,env=env,**_win_no_window_kwargs())
    if process.returncode!=0 or len(process.stdout)>4*1024*1024:raise ValueError('RESEARCH_VERIFY_FAILED')
    sample=json.loads(process.stdout)
    digest=hashlib.sha256(json.dumps({k:v for k,v in sample.items() if k!='sha256'},ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    req=host['collection']
    if (sample.get('schema')!='workswarm.known-sample.rechecked.v1' or sample.get('sha256')!=digest
        or any(sample.get(k)!=host[k] for k in ('material_submission_id','material_digest','session_id','request_id','report_sha256','model_ref'))
        or any(sample.get(k)!=req[k] for k in ('task_sha256','rubric_sha256','cutoff'))
        or sample.get('denominator')!=1 or sample.get('other_subitems_status')!='unknown' or sample.get('score_status')!='not_evaluated'
        or sample.get('host_attestation')!='required' or sample.get('events_sha256')!=result.get('events_sha256')
        or sample.get('profile_sha256')!=result.get('profile_sha256') or len(sample.get('facts',[]))!=1
        or sample['facts'][0].get('source_sha256')!=result.get('proof',{}).get('fact',{}).get('source_sha256')):raise ValueError('RESEARCH_VERIFY_FAILED')
    encoded=json.dumps(sample,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    receipt={'schema':'workswarm.research-host-receipt.v1','material_submission_id':mid,'material_digest':host['material_digest'],
             'session_id':host['session_id'],'request_id':host['request_id'],'task_sha256':req['task_sha256'],'rubric_sha256':req['rubric_sha256'],
             'report_sha256':report_sha256,'model_ref':model_ref,'sample_sha256':hashlib.sha256(encoded).hexdigest(),
             'sample_denominator':1,'other_subitems_status':'unknown','score_status':'not_evaluated',
             'created_at_utc':datetime.now(timezone.utc).isoformat()}
    pfs = load_platform_fs()
    for name,data in (('known-sample.json',encoded),('host-receipt.json',json.dumps(receipt,ensure_ascii=False,sort_keys=True).encode())):
        fd=pfs.open_private_create_excl(workspace/name)
        with os.fdopen(fd,'wb') as stream:stream.write(data)
    return receipt


def _research_dir(root,mid,model_ref):
    if not isinstance(model_ref,str) or not model_ref or len(model_ref)>200:raise ValueError('MODEL_UNAVAILABLE')
    return _dirs(root,mid)/('research-'+hashlib.sha256(model_ref.encode()).hexdigest()[:24])


def get_research_status(root,mid,model_ref):
    workspace=_research_dir(root,mid,model_ref)
    try:
        rel=(workspace.relative_to(Path(root))/'status.json').as_posix()
        status=json.loads(_read_private(Path(root),rel,65536))
        if not isinstance(status,dict) or status.get('material_submission_id')!=mid or status.get('model_ref')!=model_ref or status.get('official_ready') is not False:raise ValueError('status invalid')
        key=(str(Path(root).resolve()),mid,model_ref)
        if status.get('status')=='running' and key not in _RESEARCH_ACTIVE:return {**status,'status':'interrupted'}
        return status
    except FileNotFoundError:return {'material_submission_id':mid,'model_ref':model_ref,'status':'not_started','official_ready':False}


def start_research_job(services,root,mid,*,model_ref,report_sha256,timeout_seconds=1200):
    try:host=prepare_research_request(root,mid,model_ref=model_ref,report_sha256=report_sha256,timeout_seconds=timeout_seconds)
    except CollectionNotApplicable as error:return {'material_submission_id':mid,'model_ref':model_ref,'status':error.status,'official_ready':False}
    except ValueError as error:
        if str(error)=='CUTOFF_UNAVAILABLE':return {'material_submission_id':mid,'model_ref':model_ref,'status':'cutoff_unavailable','official_ready':False}
        raise
    root=Path(root);workspace=_research_dir(root,mid,model_ref);key=(str(root.resolve()),mid,model_ref)
    with _LOCK:
        if key in _RESEARCH_ACTIVE:return get_research_status(root,mid,model_ref)
        existing=get_research_status(root,mid,model_ref)
        if existing['status'] not in ('not_started','failed','interrupted'):return existing
        _RESEARCH_ACTIVE.add(key)
    initial={'material_submission_id':mid,'model_ref':model_ref,'status':'running','official_ready':False}
    pfs = load_platform_fs()
    try:
        workspace.mkdir(mode=0o700,exist_ok=True)
        if not pfs.is_private_dir(workspace):raise ValueError('research directory invalid')
        attempt=workspace/('attempt-'+secrets.token_hex(8));attempt.mkdir(mode=0o700)
        _write_status(workspace,{**initial,'attempt':attempt.name})
    except Exception:
        with _LOCK:_RESEARCH_ACTIVE.discard(key)
        raise
    def worker():
        try:
            refs={role:model_ref for role in ('target','optimizer','judge')}
            config=services.resolve_role_configs(refs)['judge']
            model={key:config[key] for key in ('base_url','api_key','model_name')}
            native=services.runtime_configuration()['native_runtime']['runtime_python']
            roots=_research_runtime_roots(native)
            manifest=json.loads(_read_private(root,f'material-submissions/{mid}/manifest.json',4*1024*1024))
            report=root/'material-submissions'/mid/manifest['reports'][0]['snapshot_path']
            payload={'host_request':host,'workspace':str(attempt),'report_path':str(report),'native_python':native,'runtime_roots':roots,'model':model}
            subcmd_builder = getattr(services, 'runner_subcommand', None)
            cmd = subcmd_builder('benchmark-research') if callable(subcmd_builder) else [str(services.runner_python), '-m', 'workswarm_rsi_flash', 'benchmark-research']
            env_builder = getattr(services, 'runner_env', None)
            env = env_builder() if callable(env_builder) else load_platform_proc().utf8_env()
            result=subprocess.run(cmd,input=json.dumps(payload,ensure_ascii=False),capture_output=True,text=True,encoding='utf-8',timeout=timeout_seconds,env=env,**_win_no_window_kwargs())
            if result.returncode!=0 or len(result.stdout)>4*1024*1024:raise ValueError('RESEARCH_FAILED')
            data=json.loads(result.stdout);prefix=attempt.relative_to(root).as_posix()
            persisted=json.loads(_read_private(root,prefix+'/result.json',4*1024*1024))
            event=_read_private(root,prefix+'/events.jsonl',16*1024*1024);source=_read_private(root,prefix+'/source.pdf',16*1024*1024)
            if (data!=persisted or data.get('host_request')!=host or data.get('status')!='research_complete_pending_host_certification'
                    or hashlib.sha256(event).hexdigest()!=data.get('events_sha256')
                    or hashlib.sha256(source).hexdigest()!=data.get('proof',{}).get('fact',{}).get('source_sha256')):raise ValueError('RESEARCH_INVALID')
            status={**initial,'status':'research_complete_pending_host_certification','attempt':attempt.name,
                    'session_id':host['session_id'],'request_id':host['request_id'],
                    'task_sha256':host['collection']['task_sha256'],'rubric_sha256':host['collection']['rubric_sha256']}
            try:
                receipt=certify_research_job(services,root,mid,model_ref=model_ref,report_sha256=report_sha256,timeout_seconds=timeout_seconds,attempt_workspace=attempt)
                status={**status,'status':'research_sample_verified_pending_scoring','sample_sha256':receipt['sample_sha256'],
                        'sample_denominator':receipt['sample_denominator'],'other_subitems_status':receipt['other_subitems_status']}
            except Exception:pass
            _write_status(workspace,status)
        except Exception:
            _write_status(workspace,{**initial,'status':'failed','reason':'独立研究未完成，来源、时点或模型仍需核验'})
        finally:
            with _LOCK:_RESEARCH_ACTIVE.discard(key)
    try:threading.Thread(target=worker,daemon=True).start()
    except Exception:
        with _LOCK:_RESEARCH_ACTIVE.discard(key)
        _write_status(workspace,{**initial,'status':'failed','reason':'独立研究未能启动'})
    return get_research_status(root,mid,model_ref)


def start_job(services,root,mid):
    _id(mid);root=Path(root);key=(str(root.resolve()),mid)
    with _LOCK:
        if key in _ACTIVE:return get_job_status(root,mid)
        existing=get_job_status(root,mid)
        if existing['status'] not in ('not_started','interrupted'):return existing
        _ACTIVE.add(key)
    try:
        workspace=_dirs(root,mid)
        initial={'material_submission_id':mid,'status':'running','official_ready':False,'independence_status':'unverified'}
        _write_status(workspace,initial)
        (workspace/'artifacts').mkdir(mode=0o700,exist_ok=True)
    except Exception:
        with _LOCK:_ACTIVE.discard(key)
        raise
    def worker():
        try:
            request,prompt,cutoff_source,session,req=_request(root,mid)
            python=getattr(services,'runner_python',None)
            if not python:raise ValueError('RUNNER_UNAVAILABLE')
            subcmd_builder = getattr(services, 'runner_subcommand', None)
            cmd = subcmd_builder('benchmark-collect') if callable(subcmd_builder) else [str(python), '-m', 'workswarm_rsi_flash', 'benchmark-collect']
            env_builder = getattr(services, 'runner_env', None)
            env = env_builder() if callable(env_builder) else load_platform_proc().utf8_env()
            result=subprocess.run(cmd,
              input=json.dumps({'request':request,'workspace':str(workspace/'artifacts')},ensure_ascii=False),capture_output=True,text=True,encoding='utf-8',timeout=180,env=env,**_win_no_window_kwargs())
            if result.returncode!=0 or len(result.stdout)>4*1024*1024:raise ValueError('COLLECTION_FAILED')
            data=json.loads(result.stdout)
            if not isinstance(data,dict) or data.get('request')!=request or data.get('official_ready') is not False:
                raise ValueError('COLLECTION_INVALID')
            if data.get('status')=='sources_ready':
                sample=_validate_result(root,mid,request,data);encoded=json.dumps(sample,ensure_ascii=False,sort_keys=True).encode()
                info=register_generated_candidate(root,mid,prompt,request['rubric_sha256'],encoded)
                status={**initial,'status':'sources_ready','source_count':data.get('source_count'),'pending_count':sample['pending_count'],
                        'denominator':sample['denominator'],'cutoff':request['cutoff'],'cutoff_source':cutoff_source,
                        'sample_sha256':info['sample_sha256'],'session_id':session,'request_id':req}
            elif data.get('status')=='no_sources':status={**initial,'status':'no_sources','session_id':session,'request_id':req}
            else:raise ValueError('COLLECTION_INVALID')
            _write_status(workspace,status)
        except CollectionNotApplicable as error:
            _write_status(workspace,{**initial,'status':error.status})
        except Exception:
            _write_status(workspace,{**initial,'status':'failed','reason':'采集未完成，来源或任务材料需核验'})
        finally:
            with _LOCK:_ACTIVE.discard(key)
    threading.Thread(target=worker,daemon=True).start()
    return get_job_status(root,mid)
