"""Freeze a provisional known sample; this never attests blind evaluation."""
import hashlib
import json
import re
from datetime import date
from urllib.parse import urlsplit

_SHA=re.compile(r'[a-f0-9]{64}\Z')
_FACT={'id','subject','statement','event_date','business_status','source_url','source_sha256','pdf_page','original_excerpt','applicability','verification_status'}


def _bytes(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')


def _sha(value):return hashlib.sha256(_bytes(value)).hexdigest()


def freeze_known_sample(request,sources,facts,source_files):
    """Validate a generic known sample from host-observed source bytes.

    The host is responsible for authenticating retrieval, date/subject metadata,
    independence and applicability. This function validates bindings and exact
    locators; it cannot certify the truth of those host observations itself.
    """
    import shutil,subprocess
    req_fields={'run_id','task_sha256','rubric_sha256','subject','cutoff','cutoff_source'}
    source_fields={'sha256','url','media_type','subject','published_date'}
    fact_fields={'id','subject','statement','event_date','business_status','source_sha256','locator','original_excerpt','applicability'}
    try:
        if not isinstance(request,dict) or set(request)!=req_fields or not all(isinstance(request[k],str) and request[k] for k in ('run_id','subject')):raise ValueError()
        if any(not isinstance(request[k],str) or not _SHA.fullmatch(request[k]) for k in ('task_sha256','rubric_sha256')):raise ValueError()
        if request['cutoff_source'] not in ('task_explicit','task_start_local'):raise ValueError()
        cutoff=date.fromisoformat(request['cutoff'])
        if cutoff.isoformat()!=request['cutoff'] or not isinstance(sources,list) or not 1<=len(sources)<=1000 or not isinstance(facts,list) or not 1<=len(facts)<=1000 or not isinstance(source_files,dict):raise ValueError()
        by_sha={};texts={}
        for source in sources:
            if not isinstance(source,dict) or set(source)!=source_fields or source['subject']!=request['subject']:raise ValueError()
            sha=source['sha256'];url=urlsplit(source['url']);published=date.fromisoformat(source['published_date'])
            if (not isinstance(sha,str) or not _SHA.fullmatch(sha) or sha in by_sha or url.scheme!='https' or not url.hostname
                    or url.username or url.password or url.fragment or published>cutoff
                    or (request['cutoff_source']=='task_start_local' and published==cutoff)):raise ValueError()
            content=source_files.get(sha)
            if not isinstance(content,bytes) or not content or len(content)>16*1024*1024 or hashlib.sha256(content).hexdigest()!=sha:raise ValueError()
            if source['media_type'] in ('text/plain','text/html'):
                text=content.decode('utf-8')
            elif source['media_type']=='application/pdf':
                binary=shutil.which('pdftotext')
                if not binary or not content.startswith(b'%PDF-'):raise ValueError()
                text=subprocess.run([binary,'-layout','-','-'],input=content,capture_output=True,timeout=20,check=True).stdout.decode('utf-8')
            else:raise ValueError()
            if request['subject'] not in text:raise ValueError()
            by_sha[sha]=source;texts[sha]=text
        seen=set()
        for fact in facts:
            if not isinstance(fact,dict) or set(fact)!=fact_fields or fact['subject']!=request['subject']:raise ValueError()
            if any(not isinstance(fact[k],str) or not fact[k].strip() for k in ('id','statement','business_status','original_excerpt')) or fact['id'] in seen:raise ValueError()
            seen.add(fact['id']);source=by_sha.get(fact['source_sha256']);event=date.fromisoformat(fact['event_date'])
            if source is None or event>cutoff or fact['applicability'] not in ('applicable','pending','not_applicable'):raise ValueError()
            locator=fact['locator'];text=texts[fact['source_sha256']]
            if source['media_type']=='application/pdf':
                if not isinstance(locator,dict) or set(locator)!={'kind','page'} or locator['kind']!='page' or type(locator['page']) is not int or locator['page']<1:raise ValueError()
                pages=text.split('\f');index=locator['page']-1
                if index>=len(pages) or fact['original_excerpt'] not in pages[index]:raise ValueError()
            elif locator!={'kind':'document'} or fact['original_excerpt'] not in text:raise ValueError()
        body={'schema':'workswarm.known-sample.v2','request':request,'sources':sources,'facts':facts,
              'applicable_ids':[x['id'] for x in facts if x['applicability']=='applicable'],
              'pending_ids':[x['id'] for x in facts if x['applicability']=='pending'],
              'not_applicable_ids':[x['id'] for x in facts if x['applicability']=='not_applicable']}
        body['denominator']=len(body['applicable_ids'])
        return {**body,'sha256':_sha(body)}
    except (KeyError,TypeError,ValueError,UnicodeError,OverflowError,subprocess.SubprocessError,OSError):raise ValueError('known sample invalid') from None


def prepare_known_sample_read(sample_bytes,receipt_bytes,events_bytes,profile_bytes,discovery_bytes,source_files,*,run_id,task_sha256,rubric_sha256):
    """Recheck host-produced batch evidence; caller authenticates host ownership.

    This checks bytes, source locators and observed reads. It does not infer
    sandbox enforcement from a self-reported flag or prove semantic entailment.
    """
    from datetime import datetime,timezone
    from .benchmark_draft import verify_research_read
    try:
        if any(not isinstance(x,bytes) or not x or len(x)>16*1024*1024 for x in (sample_bytes,receipt_bytes,events_bytes,profile_bytes,discovery_bytes)):raise ValueError()
        sample=json.loads(sample_bytes);receipt=json.loads(receipt_bytes);request=sample['request']
        expected_fields={'schema','run_id','task_sha256','rubric_sha256','cutoff','sample_sha256','research_events_sha256','sandbox_profile_sha256','source_discovery_sha256','research_session_id','research_request_id','frozen_at_utc','source_reads'}
        if (not isinstance(receipt,dict) or set(receipt)!=expected_fields or receipt['schema']!='workswarm.known-sample-host-receipt.v2'
                or request['run_id']!=run_id or request['task_sha256']!=task_sha256 or request['rubric_sha256']!=rubric_sha256
                or any(receipt[k]!=request[k] for k in ('run_id','task_sha256','rubric_sha256','cutoff'))
                or receipt['sample_sha256']!=hashlib.sha256(sample_bytes).hexdigest()
                or receipt['research_events_sha256']!=hashlib.sha256(events_bytes).hexdigest()
                or receipt['sandbox_profile_sha256']!=hashlib.sha256(profile_bytes).hexdigest()
                or receipt['source_discovery_sha256']!=hashlib.sha256(discovery_bytes).hexdigest()):raise ValueError()
        instant=datetime.fromisoformat(receipt['frozen_at_utc'].replace('Z','+00:00'))
        if instant.tzinfo is None or instant.utcoffset()!=timezone.utc.utcoffset(instant):raise ValueError()
        if sample!=freeze_known_sample(request,sample['sources'],sample['facts'],source_files) or sample['denominator']<1:raise ValueError()
        if all(urlsplit(source['url']).hostname=='static.cninfo.com.cn' for source in sample['sources']):
            import base64
            from .discovery_cninfo import discover_cninfo
            archive=json.loads(discovery_bytes)
            if isinstance(archive,dict) and archive.get('schema')=='workswarm.cninfo-pages.v1':
                if set(archive)!={'schema','pages'} or not isinstance(archive['pages'],list) or not 1<=len(archive['pages'])<=4:raise ValueError()
                pages=[base64.b64decode(x,validate=True) for x in archive['pages']]
            else:pages=[discovery_bytes]
            observed=[]
            for page in pages:observed.extend(discover_cninfo(subject=request['subject'],cutoff=request['cutoff'],fetch=lambda _,data=page:data)['sources'])
            if any(not any(row['url']==source['url'] and row['reported_date']==source['published_date'] for row in observed) for source in sample['sources']):raise ValueError()
        events=[json.loads(line) for line in events_bytes.splitlines() if line.strip()]
        reads=receipt['source_reads']
        if not isinstance(reads,list) or any(not isinstance(x,dict) or set(x)!={'source_sha256','source_path'} for x in reads):raise ValueError()
        for fact in sample['facts']:
            if fact['applicability']!='applicable':continue
            matches=[x for x in reads if x['source_sha256']==fact['source_sha256']]
            if len(matches)!=1:raise ValueError()
            verified=verify_research_read(events,source_path=matches[0]['source_path'],excerpt=fact['original_excerpt'])
            if verified['session_id']!=receipt['research_session_id'] or verified['request_id']!=receipt['research_request_id']:raise ValueError()
        benchmark=_bytes(sample)
        return {'benchmark':benchmark,'benchmark_sha256':hashlib.sha256(benchmark).hexdigest(),
                'denominator':sample['denominator'],'pending_count':len(sample['pending_ids'])}
    except (TypeError,KeyError,ValueError,UnicodeError,OverflowError):raise ValueError('known sample evidence mismatch') from None


def freeze_sample(request,facts):
    if (not isinstance(request,dict) or set(request)!={'subject','task_sha256','rubric_sha256','cutoff'}
            or not isinstance(request['subject'],str) or not request['subject'].strip()
            or any(not isinstance(request[k],str) or not _SHA.fullmatch(request[k]) for k in ('task_sha256','rubric_sha256'))
            or not isinstance(facts,list) or not 1<=len(facts)<=1000):raise ValueError('invalid sample request')
    cutoff=request['cutoff']
    try:
        if cutoff is not None and (not isinstance(cutoff,str) or date.fromisoformat(cutoff).isoformat()!=cutoff):raise ValueError()
        seen=set()
        for item in facts:
            if not isinstance(item,dict) or set(item)!=_FACT:raise ValueError()
            if (any(not isinstance(item[k],str) or not item[k].strip() or len(item[k])>65536 for k in ('id','subject','statement','business_status','original_excerpt'))
                    or item['id'] in seen or item['subject']!=request['subject'] or not _SHA.fullmatch(item['source_sha256'])
                    or type(item['pdf_page']) is not int or not 1<=item['pdf_page']<=10000
                    or item['applicability'] not in ('applicable','pending','not_applicable') or item['verification_status']!='unverified'):
                raise ValueError()
            seen.add(item['id']);url=urlsplit(item['source_url'])
            if url.scheme!='https' or not url.hostname or url.username or url.password or url.query or url.fragment:raise ValueError()
            day=item['event_date']
            if not isinstance(day,str) or date.fromisoformat(day).isoformat()!=day or (cutoff is not None and day>cutoff):raise ValueError()
    except (TypeError,ValueError,KeyError,OverflowError):raise ValueError('invalid sample fact') from None
    body={'schema':'workswarm.rsi-known-sample.poc.v1','request':json.loads(_bytes(request)),
          'facts':json.loads(_bytes(facts)), 'denominator':sum(x['applicability']=='applicable' for x in facts),
          'pending_count':sum(x['applicability']=='pending' for x in facts), 'denominator_status':'provisional',
          'independence_status':'unverified','source_authenticity_status':'unverified','official_ready':False}
    return {**body,'sha256':_sha(body)}


def prepare_sample_read(sample,*,task_sha256,rubric_sha256,report_sha256):
    try:
        if (not isinstance(sample,dict) or freeze_sample(sample['request'],sample['facts'])!=sample
                or sample['request']['task_sha256']!=task_sha256 or sample['request']['rubric_sha256']!=rubric_sha256
                or not isinstance(report_sha256,str) or not _SHA.fullmatch(report_sha256)):
            raise ValueError('sample identity mismatch')
        benchmark=_bytes(sample)
        return {'benchmark':benchmark,'benchmark_sha256':hashlib.sha256(benchmark).hexdigest(),
                'report_sha256':report_sha256,'official_ready':False}
    except (TypeError,KeyError,ValueError):raise ValueError('sample identity mismatch') from None


def prepare_verified_sample_read(sample_bytes,receipt_bytes,*,task_sha256,rubric_sha256,report_sha256):
    """Bind a host-staged sample and receipt for partial scoring only.

    The caller must already have authenticated their host-controlled staging;
    matching JSON alone is not evidence of who created a receipt.
    """
    from datetime import datetime
    try:
        if any(not isinstance(x,bytes) or not x or len(x)>4*1024*1024 for x in (sample_bytes,receipt_bytes)):raise ValueError()
        sample=json.loads(sample_bytes);receipt=json.loads(receipt_bytes)
        if not isinstance(sample,dict) or not isinstance(receipt,dict):raise ValueError()
        if sample.get('schema')!='workswarm.known-sample.rechecked.v1' or receipt.get('schema')!='workswarm.research-host-receipt.v1':raise ValueError()
        if sample.get('sha256')!=_sha({k:v for k,v in sample.items() if k!='sha256'}):raise ValueError()
        if receipt.get('sample_sha256')!=hashlib.sha256(sample_bytes).hexdigest():raise ValueError()
        for key,expected in (('task_sha256',task_sha256),('rubric_sha256',rubric_sha256),('report_sha256',report_sha256)):
            if not isinstance(expected,str) or not _SHA.fullmatch(expected) or sample.get(key)!=expected or receipt.get(key)!=expected:raise ValueError()
        for key in ('material_submission_id','material_digest','session_id','request_id','model_ref'):
            if not isinstance(sample.get(key),str) or not sample[key] or receipt.get(key)!=sample[key]:raise ValueError()
        if (sample.get('denominator')!=1 or receipt.get('sample_denominator')!=1 or sample.get('other_subitems_status')!='unknown'
                or receipt.get('other_subitems_status')!='unknown' or sample.get('score_status')!='not_evaluated'
                or receipt.get('score_status')!='not_evaluated' or sample.get('host_attestation')!='required'):raise ValueError()
        created=datetime.fromisoformat(receipt['created_at_utc'].replace('Z','+00:00'))
        if created.tzinfo is None:raise ValueError()
        cutoff=date.fromisoformat(sample['cutoff']);facts=sample.get('facts')
        if not isinstance(facts,list) or len(facts)!=1 or not isinstance(facts[0],dict):raise ValueError()
        fact=facts[0];url=urlsplit(fact['source_url'])
        if (fact.get('role_current_status')!='unknown' or not isinstance(fact.get('subject'),str) or not fact['subject']
                or not _SHA.fullmatch(fact['source_sha256']) or type(fact.get('page')) is not int or fact['page']<1
                or not isinstance(fact.get('event'),str) or not fact['event'] or fact.get('original_excerpt')!=fact['event']
                or date.fromisoformat(fact['publication_date'])>=cutoff or url.scheme!='https'
                or url.hostname!='static.cninfo.com.cn' or url.username or url.password or url.query or url.fragment):raise ValueError()
        benchmark=_bytes({'host_receipt':receipt,'known_sample':sample})
        return {'benchmark':benchmark,'benchmark_sha256':hashlib.sha256(benchmark).hexdigest(),
                'other_subitems_status':'unknown','official_total_allowed':False}
    except (TypeError,KeyError,ValueError,UnicodeDecodeError,OverflowError):raise ValueError('verified sample identity mismatch') from None


def audit_sample_sources(sample,source_manifest,source_files,extracted_files):
    """Match frozen source bytes and page excerpts; extraction remains untrusted."""
    from .benchmark_draft import verify_source_artifacts
    try:
        if not isinstance(sample,dict) or freeze_sample(sample['request'],sample['facts'])!=sample:
            raise ValueError('sample changed')
        request=source_manifest['request']
        if (any(request.get(k)!=v for k,v in sample['request'].items())
                or not verify_source_artifacts(source_manifest,source_files,request)
                or not isinstance(extracted_files,dict)):raise ValueError('source identity invalid')
        rows=[]
        for fact in sample['facts']:
            matches=[x for x in source_manifest['sources'] if x['url']==fact['source_url'] and x['sha256']==fact['source_sha256']]
            binding='matched' if len(matches)==1 else 'unknown'; status='unknown';extracted_sha=None
            data=extracted_files.get(fact['source_sha256'])
            if binding=='matched' and isinstance(data,bytes) and len(data)<=16*1024*1024:
                extracted_sha=hashlib.sha256(data).hexdigest()
                try:
                    pages=data.decode('utf-8').split('\f'); page=fact['pdf_page']-1
                    status='exact_page' if page<len(pages) and fact['original_excerpt'] in pages[page] else 'missing'
                except UnicodeDecodeError:pass
            rows.append({'id':fact['id'],'source_binding':binding,'excerpt_status':status,'extracted_sha256':extracted_sha})
        body={'schema':'workswarm.rsi-sample-source-audit.poc.v1','sample_sha256':sample['sha256'],
              'source_manifest_sha256':source_manifest['sha256'],'facts':rows,'extraction_provenance':'unverified',
              'source_authenticity':'unverified','independence_status':'unverified','official_ready':False}
        return {**body,'sha256':_sha(body)}
    except (TypeError,ValueError,KeyError,OverflowError):raise ValueError('sample source identity invalid') from None
