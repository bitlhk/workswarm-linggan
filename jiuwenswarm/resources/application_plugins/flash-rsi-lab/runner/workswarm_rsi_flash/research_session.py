"""Host-operated, source-only research session; not an acceptance authority."""
import hashlib
import base64
import json
import os
import secrets
import shutil
import subprocess
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from .benchmark_draft import _valid_request,research_sandbox_profile,verify_appointment_announcement,verify_research_evidence
from .discovery_cninfo import discover_cninfo,fetch_cninfo
from .restricted_https import fetch_https
from .restricted_proxy import FixedModelUpstream,create_handler
from ._platform_compat import platform_fs, platform_proc

_CHILD='''import json,os,subprocess,sys
from pathlib import Path
from jiuwenswarm.extensions.trace_rsi.trial import configure
w=Path(sys.argv[1]);port=int(sys.argv[2]);timeout=int(sys.argv[3])
model={"model_id":"research","model_client_config":{"client_provider":"OpenAI","api_base":f"http://127.0.0.1:{port}/v1","api_key":os.environ["RSI_RESEARCH_TOKEN"],"model_name":"research-model"},"model_config_obj":{}}
configure(w/"host",model)
wire={"schema_version":"0.1","type":"run","input":"请使用 read_file 工具读取工作目录 source.txt，提取财务总监任命相关的原文，说明这是公告中的历史事件，不要推断现任。","mode":"agent.work.normal","mcp":[],"timeout_seconds":timeout}
r=subprocess.run([sys.executable,"-m","jiuwenswarm.channels.process_cli.main","--run-json","-"],input=json.dumps(wire,ensure_ascii=False),capture_output=True,text=True,cwd=w,timeout=timeout)
(w/"events.jsonl").write_text(r.stdout);print("PROCESS_EXIT",r.returncode)
'''

_GENERIC_CHILD='''import json,os,subprocess,sys
from pathlib import Path
from jiuwenswarm.extensions.trace_rsi.trial import configure
w=Path(sys.argv[1]);port=int(sys.argv[2]);timeout=int(sys.argv[3])
model={"model_id":"research","model_client_config":{"client_provider":"OpenAI","api_base":f"http://127.0.0.1:{port}/v1","api_key":os.environ["RSI_RESEARCH_TOKEN"],"model_name":"research-model"},"model_config_obj":{}}
configure(w/"host",model)
wire={"schema_version":"0.1","type":"run","input":(w/"research-prompt.txt").read_text(),"mode":"agent.work.normal","mcp":[],"timeout_seconds":timeout}
r=subprocess.run([sys.executable,"-m","jiuwenswarm.channels.process_cli.main","--run-json","-"],input=json.dumps(wire,ensure_ascii=False),capture_output=True,text=True,cwd=w,timeout=timeout)
(w/"events.jsonl").write_text(r.stdout);print("PROCESS_EXIT",r.returncode)
'''


def _private_write(path,content):
    fd=platform_fs.open_private_create_excl(Path(path))
    with os.fdopen(fd,'wb') as stream:stream.write(content)


def _choose_subject(upstream,task_prompt):
    request={'messages':[{'role':'system','content':'从任务中提取唯一研究主体的原文名称。仅输出 JSON {"subject":"名称"}；主体不明确时名称为空。不得引入任务没有的名称。'},
                         {'role':'user','content':task_prompt}],'stream':False,'max_tokens':256}
    content=b''.join(upstream.open(request));data=json.loads(content)
    answer=data['choices'][0]['message']['content'];value=_model_json(answer)
    subject=value.get('subject') if isinstance(value,dict) else None
    if not isinstance(subject,str) or not subject or len(subject)>40 or subject not in task_prompt:raise ValueError('task subject unavailable')
    return subject


def _model_json(text):
    if not isinstance(text,str):raise ValueError('model output unavailable')
    text=text.strip()
    if text.startswith('```') and text.endswith('```'):
        text=text[3:-3].strip();text=text[4:].lstrip() if text.startswith('json') else text
    return json.loads(text)


def _choose_sources(upstream,subject,task_prompt,rubric_text,rows):
    """Plan a bounded selection from observed source titles and rubric needs."""
    if not isinstance(rows,list) or not 1<=len(rows)<=120:raise ValueError('source candidates unavailable')
    candidates=[{'index':i,'title':row['title'],'published_date':row.get('reported_date')} for i,row in enumerate(rows)]
    message=('根据任务与原量表选择最有助于独立核对各评价子项的公开来源；兼顾不同评价需要和来源类型，'
             '只从候选索引中选择，最多 8 项。只返回 JSON {"indices":[整数索引,...]}，不要编造索引。\n'
             +'主体：'+subject+'\n任务：'+task_prompt+'\n原始量表：'+rubric_text+'\n候选：'+json.dumps(candidates,ensure_ascii=False))
    request={'messages':[{'role':'system','content':'选择用于独立研究的来源，不读取或推断报告。'},{'role':'user','content':message}],
             'stream':False,'max_tokens':512}
    data=json.loads(b''.join(upstream.open(request)));selected=_model_json(data['choices'][0]['message']['content'])
    values=selected.get('indices') if isinstance(selected,dict) and set(selected)=={'indices'} else None
    if not isinstance(values,list) or not 1<=len(values)<=8 or any(type(i) is not int or not 0<=i<len(rows) for i in values) or len(set(values))!=len(values):raise ValueError('source plan invalid')
    return values


def run_generic_research(*,run_id,task_prompt,rubric_text,task_started_at,task_timezone,timeout_seconds,workspace,report_path,native_python,runtime_roots,model):
    """Build a host-owned independent known sample for one fresh batch.

    The available discovery adapter currently covers listed-company disclosures;
    unsupported subjects fail closed. Fact categories are model-selected from
    source evidence, not a built-in event whitelist.
    """
    from datetime import datetime,timezone
    from .benchmark_draft import resolve_task_cutoff,verify_research_read
    from .sample_manifest import freeze_known_sample,prepare_known_sample_read
    if not isinstance(run_id,str) or not run_id or not isinstance(task_prompt,str) or not task_prompt.strip() or not isinstance(rubric_text,str) or not rubric_text.strip():raise ValueError('research input invalid')
    if type(timeout_seconds) is not int or not 1<=timeout_seconds<=1200:raise ValueError('research timeout invalid')
    if not isinstance(model,dict) or set(model)!={'base_url','api_key','model_name'}:raise ValueError('model invalid')
    root=Path(workspace)
    if not platform_fs.is_private_dir(root):raise ValueError('workspace invalid')
    resolved=resolve_task_cutoff(task_prompt,task_started_at=task_started_at,task_timezone=task_timezone)
    if resolved['cutoff'] is None:raise ValueError('cutoff unavailable')
    upstream=FixedModelUpstream(model['base_url'].rstrip('/')+'/chat/completions',api_key=model['api_key'],model=model['model_name'],timeout=timeout_seconds)
    subject=_choose_subject(upstream,task_prompt)
    pages=[];rows=[];seen_urls=set()
    for page in range(1,5):
        page_bytes=fetch_cninfo(subject,page=page);document=json.loads(page_bytes)
        announcements=document.get('announcements') if isinstance(document,dict) else None
        if not isinstance(announcements,list):raise ValueError('source search invalid')
        pages.append(base64.b64encode(page_bytes).decode('ascii'))
        found=discover_cninfo(subject=subject,cutoff=resolved['cutoff'],fetch=lambda _,data=page_bytes:data)
        for row in found['sources']:
            if row['url'] not in seen_urls and (resolved['source']!='task_start_local' or row['reported_date']<resolved['cutoff']):
                rows.append(row);seen_urls.add(row['url'])
        if len(announcements)<30:break
    if not rows:raise ValueError('independent sources unavailable')
    indexes=_choose_sources(upstream,subject,task_prompt,rubric_text,rows)
    rows=[rows[index] for index in indexes]
    raw=json.dumps({'schema':'workswarm.cninfo-pages.v1','pages':pages},ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    (root/'sources').mkdir(mode=0o700);(root/'texts').mkdir(mode=0o700)
    _private_write(root/'search.json',raw);source_files={};sources=[];metadata=[]
    extractor=shutil.which('pdftotext')
    if not extractor:raise ValueError('PDF extractor unavailable')
    for row in rows:
        try:
            fetched=fetch_https(row['url'],allowed_hosts={'static.cninfo.com.cn'},timeout=15);pdf=fetched['content']
            if fetched.get('status')!=200 or fetched.get('url')!=row['url'] or not isinstance(pdf,bytes) or not pdf.startswith(b'%PDF-'):continue
            source=subprocess.run([extractor,'-layout','-','-'],input=pdf,capture_output=True,timeout=20,check=True).stdout
            if not source or len(source)>4*1024*1024 or subject not in source.decode('utf-8'):continue
            digest=hashlib.sha256(pdf).hexdigest()
            if digest in source_files:continue
            source_files[digest]=pdf;_private_write(root/'sources'/digest,pdf);_private_write(root/'texts'/f'{digest}.txt',source)
            sources.append({'sha256':digest,'url':row['url'],'media_type':'application/pdf','subject':subject,'published_date':row['reported_date']})
            metadata.append({'source_sha256':digest,'path':str(root/'texts'/f'{digest}.txt'),'published_date':row['reported_date'],'title':row['title']})
        except (OSError,ValueError,UnicodeError,subprocess.SubprocessError,KeyError):continue
    if not sources:raise ValueError('independent source extraction failed')
    prompt=('根据以下任务与原评价标准，从公开来源提取可核验的已知事实样本，先逐个调用 read_file 读取提供的来源文件。'
            '不得读取或推断任何待评分报告。输出唯一 JSON 对象 {"facts":[...]}，每项字段严格为 '
            'id、subject、statement、event_date（YYYY-MM-DD）、business_status、source_sha256、locator（{"kind":"page","page":页码}）、'
            'original_excerpt（来源页内逐字原文）、applicability（applicable、pending、not_applicable）。'
            '事实类别不限；只能使用给定主体与来源，不确定的适用性标 pending，无法确认原文不列入；不声称样本穷尽。\n'
            +'任务：'+task_prompt+'\n原评价标准：'+rubric_text+'\n来源：'+json.dumps(metadata,ensure_ascii=False))
    _private_write(root/'research-prompt.txt',prompt.encode())
    token=secrets.token_urlsafe(40);server=ThreadingHTTPServer(('127.0.0.1',0),create_handler(token=token,allowed_hosts={'static.cninfo.com.cn'},model_upstream=upstream))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        if os.name == 'posix' and Path('/usr/bin/sandbox-exec').is_file():
            profile=research_sandbox_profile(root,runtime_roots,report_path,server.server_port);_private_write(root/'profile.sb',profile.encode())
            env={'PATH':'/usr/bin:/bin','HOME':str(root),'TMPDIR':str(root),'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':os.pathsep.join(map(str,runtime_roots)),
                 'NO_PROXY':'127.0.0.1,localhost','no_proxy':'127.0.0.1,localhost','JIUWENSWARM_DATA_DIR':str(root/'host'),'RSI_RESEARCH_TOKEN':token}
            cmd=['/usr/bin/sandbox-exec','-p',profile,str(native_python),'-X','utf8','-c',_GENERIC_CHILD,str(root),str(server.server_port),str(timeout_seconds)]
        else:
            profile='isolated-workspace-no-seatbelt';_private_write(root/'profile.sb',profile.encode())
            env=platform_proc.utf8_env({'PATH':os.environ.get('PATH',''),'HOME':str(root),'USERPROFILE':str(root),'TMPDIR':str(root),'TEMP':str(root),'TMP':str(root),'PYTHONDONTWRITEBYTECODE':'1',
                 'PYTHONPATH':os.pathsep.join(map(str,runtime_roots)),'NO_PROXY':'127.0.0.1,localhost','no_proxy':'127.0.0.1,localhost','JIUWENSWARM_DATA_DIR':str(root/'host'),'RSI_RESEARCH_TOKEN':token})
            cmd=[str(native_python),'-X','utf8','-c',_GENERIC_CHILD,str(root),str(server.server_port),str(timeout_seconds)]
        proc=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',cwd=root,env=env,timeout=timeout_seconds,**platform_proc.popen_isolated_kwargs())
        if proc.returncode!=0 or 'PROCESS_EXIT 0' not in proc.stdout:raise ValueError('research session failed')
        event_path=root/'events.jsonl';events_raw=event_path.read_bytes()
        if token.encode() in events_raw or model['api_key'].encode() in events_raw:raise ValueError('sensitive event content')
        events=[json.loads(line) for line in events_raw.splitlines() if line.strip()];terminal=[x for x in events if x.get('type')=='result' and x.get('status')=='completed']
        if len(terminal)!=1:raise ValueError('research session incomplete')
        text=terminal[0].get('output')
        if not isinstance(text,str):raise ValueError('research output unavailable')
        text=text.strip()
        if text.startswith('```') and text.endswith('```'):
            text=text[3:-3].strip();text=text[4:].lstrip() if text.startswith('json') else text
        payload=json.loads(text)
        if not isinstance(payload,dict) or set(payload)!={'facts'}:raise ValueError('research output invalid')
        req={'run_id':run_id,'task_sha256':hashlib.sha256(task_prompt.encode()).hexdigest(),'rubric_sha256':hashlib.sha256(rubric_text.encode()).hexdigest(),
             'subject':subject,'cutoff':resolved['cutoff'],'cutoff_source':resolved['source']}
        sample=freeze_known_sample(req,sources,payload['facts'],source_files)
        if sample['denominator']<1:raise ValueError('no applicable known samples')
        source_reads=[];session=None;request_id=None
        for fact in sample['facts']:
            if fact['applicability']!='applicable':continue
            source_path=str(root/'texts'/f"{fact['source_sha256']}.txt")
            read=verify_research_read(events,source_path=source_path,excerpt=fact['original_excerpt'])
            if session is not None and (read['session_id'],read['request_id'])!=(session,request_id):raise ValueError('research session mismatch')
            session,request_id=read['session_id'],read['request_id']
            if not any(x['source_sha256']==fact['source_sha256'] for x in source_reads):source_reads.append({'source_sha256':fact['source_sha256'],'source_path':source_path})
        sample_bytes=json.dumps(sample,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode();_private_write(root/'sample.json',sample_bytes)
        receipt={'schema':'workswarm.known-sample-host-receipt.v2','run_id':run_id,'task_sha256':req['task_sha256'],'rubric_sha256':req['rubric_sha256'],'cutoff':req['cutoff'],
                 'sample_sha256':hashlib.sha256(sample_bytes).hexdigest(),'research_events_sha256':hashlib.sha256(events_raw).hexdigest(),
                 'source_discovery_sha256':hashlib.sha256(raw).hexdigest(),
                 'sandbox_profile_sha256':hashlib.sha256(profile.encode()).hexdigest(),'research_session_id':session,'research_request_id':request_id,
                 'frozen_at_utc':datetime.now(timezone.utc).isoformat(),'source_reads':source_reads}
        receipt_bytes=json.dumps(receipt,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode();_private_write(root/'receipt.json',receipt_bytes)
        prepared=prepare_known_sample_read(sample_bytes,receipt_bytes,events_raw,profile.encode(),raw,source_files,run_id=run_id,task_sha256=req['task_sha256'],rubric_sha256=req['rubric_sha256'])
        event_path.chmod(0o600)
        return {'sample':sample,'receipt':receipt,'benchmark':prepared['benchmark'],'benchmark_sha256':prepared['benchmark_sha256'],'pending_count':prepared['pending_count']}
    finally:
        server.shutdown();server.server_close();thread.join()


def run_research(host_request,*,workspace,report_path,native_python,runtime_roots,model):
    """Discover a narrow event, research it in a sandbox and bind actual read events.

    The host owns inputs and authenticates the returned evidence; this function does
    not grant a formal score or accept a caller's claim that isolation succeeded.
    """
    keys={'schema','material_submission_id','material_digest','session_id','request_id','model_ref','report_sha256','cutoff_source','task_start_sha256','research_timeout_seconds','collection'}
    if not isinstance(host_request,dict) or set(host_request)!=keys or host_request['schema']!='workswarm.rsi-research-host-request.v1':raise ValueError('host binding invalid')
    req=host_request['collection']
    timeout=host_request['research_timeout_seconds']
    if type(timeout) is not int or not 1<=timeout<=1200:raise ValueError('research timeout invalid')
    if not _valid_request(req) or req['cutoff'] is None or host_request['cutoff_source'] not in ('task_explicit','task_start_local'):raise ValueError('cutoff unavailable')
    if not isinstance(model,dict) or set(model)!={'base_url','api_key','model_name'}:raise ValueError('model invalid')
    root=Path(workspace)
    if not platform_fs.is_private_dir(root):raise ValueError('workspace invalid')
    report=Path(report_path)
    if not report.is_file() or hashlib.sha256(report.read_bytes()).hexdigest()!=host_request['report_sha256']:raise ValueError('report changed')
    raw=fetch_cninfo(req['subject']);found=discover_cninfo(subject=req['subject'],cutoff=req['cutoff'],fetch=lambda _:raw)
    rows=[row for row in found['sources'] if '财务总监' in row['title'] and row['reported_date']<req['cutoff']]
    if len(rows)!=1:raise ValueError('no unique supported source')
    url=rows[0]['url'];fetched=fetch_https(url,allowed_hosts={'static.cninfo.com.cn'},timeout=15)
    if not isinstance(fetched,dict) or fetched.get('status')!=200 or fetched.get('url')!=url:raise ValueError('source fetch failed')
    pdf=fetched['content'];fact=verify_appointment_announcement(subject=req['subject'],cutoff=req['cutoff'],search_bytes=raw,pdf_url=url,pdf_bytes=pdf)
    extractor=shutil.which('pdftotext')
    if not extractor:raise ValueError('PDF extractor unavailable')
    source=subprocess.run([extractor,'-layout','-','-'],input=pdf,capture_output=True,timeout=20,check=True).stdout
    _private_write(root/'search.json',raw);_private_write(root/'source.pdf',pdf);_private_write(root/'source.txt',source)
    token=secrets.token_urlsafe(40)
    upstream=FixedModelUpstream(model['base_url'].rstrip('/')+'/chat/completions',api_key=model['api_key'],model=model['model_name'],timeout=timeout)
    server=ThreadingHTTPServer(('127.0.0.1',0),create_handler(token=token,allowed_hosts={'static.cninfo.com.cn'},model_upstream=upstream))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        if os.name == 'posix' and Path('/usr/bin/sandbox-exec').is_file():
            profile=research_sandbox_profile(root,runtime_roots,report,server.server_port)
            env={'PATH':'/usr/bin:/bin','HOME':str(root),'TMPDIR':str(root),'PYTHONDONTWRITEBYTECODE':'1',
                 'PYTHONPATH':os.pathsep.join(map(str,runtime_roots)),'NO_PROXY':'127.0.0.1,localhost','no_proxy':'127.0.0.1,localhost',
                 'JIUWENSWARM_DATA_DIR':str(root/'host'),'RSI_RESEARCH_TOKEN':token}
            cmd=['/usr/bin/sandbox-exec','-p',profile,str(native_python),'-X','utf8','-c',_CHILD,str(root),str(server.server_port),str(timeout)]
        else:
            profile='isolated-workspace-no-seatbelt'
            env=platform_proc.utf8_env({'PATH':os.environ.get('PATH',''),'HOME':str(root),'USERPROFILE':str(root),'TMPDIR':str(root),'TEMP':str(root),'TMP':str(root),'PYTHONDONTWRITEBYTECODE':'1',
                 'PYTHONPATH':os.pathsep.join(map(str,runtime_roots)),'NO_PROXY':'127.0.0.1,localhost','no_proxy':'127.0.0.1,localhost',
                 'JIUWENSWARM_DATA_DIR':str(root/'host'),'RSI_RESEARCH_TOKEN':token})
            cmd=[str(native_python),'-X','utf8','-c',_CHILD,str(root),str(server.server_port),str(timeout)]
        proc=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',cwd=root,env=env,timeout=timeout,**platform_proc.popen_isolated_kwargs())
        if proc.returncode!=0 or 'PROCESS_EXIT 0' not in proc.stdout:raise ValueError('research session failed')
        event_path=root/'events.jsonl';events_raw=event_path.read_bytes()
        if token.encode() in events_raw or model['api_key'].encode() in events_raw:raise ValueError('sensitive event content')
        events=[json.loads(line) for line in events_raw.splitlines() if line.strip()]
        proof=verify_research_evidence(events=events,source_path=str(root/'source.txt'),source_before=source,source_after=(root/'source.txt').read_bytes(),subject=req['subject'],cutoff=req['cutoff'],search_bytes=raw,pdf_url=url,pdf_bytes=pdf)
        event_path.chmod(0o600)
        result={'schema':'workswarm.research-session.v1','status':'research_complete_pending_host_certification',
                'host_request':host_request,'proof':proof,'events_sha256':hashlib.sha256(events_raw).hexdigest(),
                'profile_sha256':hashlib.sha256(profile.encode()).hexdigest()}
        _private_write(root/'result.json',json.dumps(result,ensure_ascii=False,sort_keys=True).encode())
        return result
    finally:
        server.shutdown();server.server_close();thread.join()


def verify_research_output(*,workspace,host_request,rubric_bytes):
    """Recheck stored evidence and fix the supported sample denominator.

    Only the calling host can attest it actually launched the process and fetched
    sources; the returned sample is not itself a formal score or host certificate.
    """
    root=Path(workspace)
    if not platform_fs.is_private_dir(root):raise ValueError('workspace invalid')
    def read(name,limit):
        path=root/name
        if path.is_symlink() or not path.is_file():raise ValueError('research evidence missing')
        data=path.read_bytes()
        if len(data)>limit:raise ValueError('research evidence too large')
        return data
    if not isinstance(rubric_bytes,bytes) or hashlib.sha256(rubric_bytes).hexdigest()!=host_request['collection']['rubric_sha256']:raise ValueError('rubric changed')
    try:rubric=rubric_bytes.decode('utf-8')
    except UnicodeDecodeError:raise ValueError('rubric unavailable') from None
    if any(term not in rubric for term in ('关键商业情报','组织变化','情报覆盖与深度')):raise ValueError('applicability unverified')
    doc=json.loads(read('result.json',4*1024*1024));events_raw=read('events.jsonl',16*1024*1024)
    search=read('search.json',2*1024*1024);pdf=read('source.pdf',16*1024*1024);source=read('source.txt',4*1024*1024)
    if (doc.get('schema')!='workswarm.research-session.v1' or doc.get('host_request')!=host_request
            or doc.get('status')!='research_complete_pending_host_certification'
            or doc.get('events_sha256')!=hashlib.sha256(events_raw).hexdigest()):raise ValueError('session changed')
    events=[json.loads(line) for line in events_raw.splitlines() if line.strip()]
    source_url=doc.get('proof',{}).get('fact',{}).get('source_url')
    req=host_request['collection']
    proof=verify_research_evidence(events=events,source_path=str(root/'source.txt'),source_before=source,source_after=source,
        subject=req['subject'],cutoff=req['cutoff'],search_bytes=search,pdf_url=source_url,pdf_bytes=pdf)
    if proof!=doc.get('proof'):raise ValueError('research proof changed')
    fact=proof['fact']
    sample={'schema':'workswarm.known-sample.rechecked.v1','material_submission_id':host_request['material_submission_id'],
            'material_digest':host_request['material_digest'],'session_id':host_request['session_id'],'request_id':host_request['request_id'],
            'task_sha256':req['task_sha256'],'rubric_sha256':req['rubric_sha256'],'report_sha256':host_request['report_sha256'],
            'cutoff':req['cutoff'],'cutoff_source':host_request['cutoff_source'],'task_start_sha256':host_request['task_start_sha256'],
            'model_ref':host_request['model_ref'],'scope':'企业与经营情报：组织变化中的财务负责人历史任命公告',
            'facts':[fact],'denominator':1,'other_subitems_status':'unknown','score_status':'not_evaluated',
            'events_sha256':doc['events_sha256'],'profile_sha256':doc['profile_sha256'],
            'research_read':proof['read'],'host_attestation':'required'}
    encoded=json.dumps(sample,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    return {**sample,'sha256':hashlib.sha256(encoded).hexdigest()}
