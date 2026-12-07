"""First-stage official-source discovery. No report access or score certification."""
import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime,timezone
from pathlib import Path, PureWindowsPath

from .benchmark_draft import _valid_request, freeze_source_artifacts
from .discovery_cninfo import discover_cninfo,fetch_cninfo
from .restricted_https import fetch_https
from .sample_manifest import freeze_sample
from ._platform_compat import platform_fs, platform_proc


def _extract(pdf):
    binary=shutil.which('pdftotext')
    if not binary:raise ValueError('PDF_EXTRACTOR_UNAVAILABLE')
    try:
        extra = {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)} if platform_proc.is_windows() else {}
        proc=subprocess.run([binary,'-f','1','-l','1','-layout','-','-'],input=pdf,capture_output=True,timeout=20,check=True,**extra)
        if not proc.stdout or len(proc.stdout)>2*1024*1024:raise ValueError('PDF_EXTRACT_FAILED')
        return proc.stdout
    except (OSError,subprocess.SubprocessError):raise ValueError('PDF_EXTRACT_FAILED') from None


def _write(root,name,data):
    if (not isinstance(name,str) or not name or name.startswith('/') or '\\' in name
            or bool(PureWindowsPath(name).drive) or '..' in Path(name).parts):
        raise ValueError('invalid job path')
    target=root/name;target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if target.parent.is_symlink():raise ValueError('invalid job directory')
    fd=platform_fs.open_private_create_excl(target)
    with os.fdopen(fd,'wb') as f:f.write(data)


def collect_sources_only(request,workspace,*,search=fetch_cninfo,fetch=None,extract=_extract,clock=None):
    if not _valid_request(request):raise ValueError('invalid collection request')
    root=Path(workspace)
    if not root.is_dir() or root.is_symlink():raise ValueError('invalid job workspace')
    if fetch is None:fetch=lambda url:fetch_https(url,allowed_hosts={'static.cninfo.com.cn'},timeout=15)
    if clock is None:clock=lambda:datetime.now(timezone.utc).isoformat()
    found=discover_cninfo(subject=request['subject'],cutoff=request['cutoff'],fetch=search)
    raw=found.pop('response_bytes');_write(root,'search-response.json',raw)
    if not found['sources']:
        return {'status':'no_sources','request':request,'official_ready':False,'sample':None,'source_count':0}
    sources=[];entries=[];failures=[]
    for item in found['sources'][:3]:
        try:
            res=fetch(item['url'])
            if not isinstance(res,dict) or res.get('url')!=item['url'] or res.get('status')!=200 or not isinstance(res.get('content'),bytes):raise ValueError('FETCH_FAILED')
            text=extract(res['content'])
            if not isinstance(text,bytes) or not text or len(text)>2*1024*1024:raise ValueError('EXTRACT_FAILED')
            page=text.decode('utf-8').split('\f')[0]
            excerpt=next((line.strip() for line in page.splitlines() if 8<=len(line.strip())<=500),None)
            if not excerpt:raise ValueError('EXCERPT_UNAVAILABLE')
            sources.append({'url':item['url'],'content':res['content'],'fetched_at':clock()})
            entries.append((item,text,excerpt))
        except (OSError,UnicodeError,ValueError,TypeError):failures.append('source_unavailable')
    if not sources:
        return {'status':'failed','request':request,'official_ready':False,'sample':None,'source_count':0,'failures':failures}
    source_manifest,files=freeze_source_artifacts(request,sources)
    for name,data in files.items():_write(root,name,data)
    facts=[]
    for i,(item,text,excerpt) in enumerate(entries):
        _write(root,f'extracted/{i:03d}.txt',text)
        facts.append({'id':str(i+1),'subject':request['subject'],'statement':'公告候选：'+item['title'],
          'event_date':item['reported_date'],'business_status':'公告内容及适用性待核','source_url':item['url'],
          'source_sha256':source_manifest['sources'][i]['sha256'],'pdf_page':1,'original_excerpt':excerpt,
          'applicability':'pending','verification_status':'unverified'})
    sample=freeze_sample({k:request[k] for k in ('subject','task_sha256','rubric_sha256','cutoff')},facts)
    _write(root,'source-manifest.json',json.dumps(source_manifest,ensure_ascii=False,sort_keys=True).encode())
    _write(root,'sample.json',json.dumps(sample,ensure_ascii=False,sort_keys=True).encode())
    return {'status':'sources_ready','request':request,'official_ready':False,'sample':sample,'source_count':len(sources),
            'failures':failures,'source_manifest_sha256':source_manifest['sha256'],'search_sha256':hashlib.sha256(raw).hexdigest()}
