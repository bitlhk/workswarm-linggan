"""Fail-closed inspection of actual local source evidence.

Current host observations are partial and do not implement restorable or
authenticated equipment receipts. This module never accepts a caller's
``verified`` claim and does not yet issue a positive equivalence decision.
"""
import hashlib
import json
import os
import stat
import re
from pathlib import Path,PurePosixPath

from ._platform_compat import platform_fs

_FIELDS=('model','mode','system_prompt','plugins','skills','expert','tools','permissions','connectors','subagents')
_BINDING=('session_id','request_ids','records_sha256','equipment','rubric','supplements','execution_models','reports','runtime_capture')


def _read(root,relative,limit=16*1024*1024):
    return platform_fs.safe_read_under(Path(root), relative, max_bytes=limit, require_private=True)


def verify_preflight(root, *, session_id, request_id):
    missing=list(_FIELDS)+['trusted_host_capture','native_restore_capability']
    result={'schema':'workswarm.rsi-equivalence-preflight.v1','verified':False,
            'request_capture_binding_valid':False,'missing':missing,'observations':{}}
    try:
        root=Path(root)
        if not root.is_absolute():raise ValueError('invalid root')
        manifest=json.loads(_read(root,'manifest.json',4*1024*1024))
        if manifest.get('schema_version')!=2 or manifest.get('session_id')!=session_id or not isinstance(manifest.get('request_ids'),list) or not manifest['request_ids'] or manifest['request_ids'][0]!=request_id:raise ValueError('invalid identity')
        binding={k:manifest[k] for k in _BINDING}
        digest=hashlib.sha256(json.dumps(binding,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        if digest!=manifest.get('digest'):raise ValueError('manifest mismatch')
        records=_read(root,manifest['records_file'])
        if hashlib.sha256(records).hexdigest()!=manifest['records_sha256']:raise ValueError('records mismatch')
        rows=manifest['runtime_capture']
        if not isinstance(rows,list) or len(rows)!=len(manifest['request_ids']):raise ValueError('capture list invalid')
        row=rows[0]
        if row.get('session_id')!=session_id or row.get('request_id')!=request_id or row.get('status')!='partial' or row.get('snapshot_path')!='runtime-captures/000.json':raise ValueError('capture mismatch')
        content=_read(root,row['snapshot_path'])
        if len(content)!=row['size'] or hashlib.sha256(content).hexdigest()!=row['sha256']:raise ValueError('capture changed')
        capture=json.loads(content)
        if capture.get('schema')!='workswarm.task-environment.public.v2' or capture.get('session_id')!=session_id or capture.get('request_id')!=request_id or capture.get('completeness')!='partial':raise ValueError('capture invalid')
        fields=row.get('fields') or {}
        result['observations']={k:fields.get(k,'unknown') if fields.get(k) in ('unknown','partial') else 'unknown' for k in _FIELDS}
        result['request_capture_binding_valid']=True
    except (OSError,ValueError,KeyError,TypeError,AttributeError,UnicodeError):
        result['missing']=['source_material_integrity',*missing]
    return result


def load_manual_admission(root, *, session_id, request_id):
    """Load request-bound partial manual policy; never a complete equivalence proof."""
    try:
        root=Path(root)
        if not verify_preflight(root,session_id=session_id,request_id=request_id)['request_capture_binding_valid']:
            return None
        manifest=json.loads(_read(root,'manifest.json',4*1024*1024))
        row=manifest['runtime_capture'][0]
        item=row['manual_admission']
        if item.get('snapshot_path')!='runtime-captures/000-manual-admission.json':return None
        raw=_read(root,item['snapshot_path'],4*1024*1024)
        if len(raw)!=item['size'] or hashlib.sha256(raw).hexdigest()!=item['sha256']:return None
        doc=json.loads(raw)
        if (doc.get('schema')!='workswarm.manual-permission-admission.v1' or doc.get('session_id')!=session_id
            or doc.get('request_id')!=request_id or doc.get('status')!='partial_untrusted'
            or doc.get('scope')!='manual_admission_only' or not isinstance(doc.get('permissions'),dict)):
            return None
        policy=doc['permissions']
        encoded=json.dumps(policy,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
        digest=hashlib.sha256(encoded).hexdigest()
        if (digest!=doc.get('permissions_sha256') or digest!=item.get('permissions_sha256')
            or policy.get('enabled') is not True or policy.get('mode')!='manual'
            or re.search(rb'(?i)(api[_-]?key|password|passwd|secret|token|authorization|credential|cookie)',encoded)):
            return None
        return {'permissions':policy,'sha256':digest}
    except (OSError,ValueError,KeyError,TypeError,AttributeError,UnicodeError):
        return None


def load_disabled_permission(root, *, session_id, request_id):
    """Distinguish observed disabled rail from unavailable permission data."""
    try:
        root=Path(root)
        if not verify_preflight(root,session_id=session_id,request_id=request_id)['request_capture_binding_valid']:return False
        manifest=json.loads(_read(root,'manifest.json',4*1024*1024));row=manifest['runtime_capture'][0]
        item=row['permission_disabled']
        if (item.get('snapshot_path')!='runtime-captures/000-permission-disabled.json'
            or item.get('status')!='observed_disabled_partial' or item.get('scope')!='permission_interrupt_rail_only'):return False
        raw=_read(root,item['snapshot_path'],16384)
        if len(raw)!=item['size'] or hashlib.sha256(raw).hexdigest()!=item['sha256']:return False
        doc=json.loads(raw)
        return doc=={'schema':'workswarm.permission-disabled-observation.v1','session_id':session_id,'request_id':request_id,
                     'status':'observed_disabled_partial','scope':'permission_interrupt_rail_only'}
    except (OSError,ValueError,KeyError,TypeError,AttributeError,UnicodeError):
        return False


def load_system_input(root, *, session_id, request_id):
    """Read a single stable, observed SystemMessage from every captured call."""
    try:
        root=Path(root)
        if not verify_preflight(root,session_id=session_id,request_id=request_id)['request_capture_binding_valid']:return None
        manifest=json.loads(_read(root,'manifest.json',4*1024*1024));row=manifest['runtime_capture'][0]
        systems,calls=row['system_inputs'],row['final_model_calls']
        if not isinstance(systems,list) or not isinstance(calls,list) or not 1<=len(systems)==len(calls)<=128:return None
        def read_items(items,kind):
            result={}
            for item in items:
                ident=item['call_id']
                if not isinstance(ident,str) or re.fullmatch(r'[a-f0-9]{32}',ident) is None or ident in result:return None
                if item['snapshot_path']!=f'runtime-captures/000-{kind}/{ident}.json':return None
                raw=_read(root,item['snapshot_path'],5*1024*1024)
                if len(raw)!=item['size'] or hashlib.sha256(raw).hexdigest()!=item['sha256']:return None
                doc=json.loads(raw)
                if (doc.get('session_id')!=session_id or doc.get('request_id')!=request_id
                    or doc.get('call_id')!=ident or doc.get('status')!='partial_untrusted'):return None
                result[ident]=(item,doc)
            return result
        observed=read_items(systems,'systems');final=read_items(calls,'final')
        if not observed or not final or observed.keys()!=final.keys():return None
        values=[]
        for ident,(item,doc) in observed.items():
            content=doc.get('content')
            if doc.get('schema')!='workswarm.system-input-snapshot-poc.v1' or not isinstance(content,str) or not content:return None
            sha=hashlib.sha256(content.encode()).hexdigest()
            final_doc=final[ident][1]
            if (sha!=doc.get('sha256') or sha!=item.get('content_sha256')
                or final_doc.get('schema') not in ('workswarm.final-model-observation.v1','workswarm.final-model-observation.v2','workswarm.final-model-observation.v3')
                or final_doc.get('system_prompt')!={'status':'partial','sha256':sha}):return None
            values.append((content,sha))
        if any(value!=values[0] for value in values):return None
        return {'content':values[0][0],'sha256':values[0][1]}
    except (OSError,ValueError,KeyError,TypeError,AttributeError,UnicodeError):
        return None


def compare_tool_registry(root, *, session_id, request_id, call_root):
    """Compare observed tool cards and revision transitions, not implementation identity."""
    unknown={'status':'unknown','scope':'observed_tool_definitions_only','implementations':'unknown'}
    try:
        root=Path(root);call_root=Path(call_root)
        if not verify_preflight(root,session_id=session_id,request_id=request_id)['request_capture_binding_valid']:return unknown
        manifest=json.loads(_read(root,'manifest.json',4*1024*1024));row=manifest['runtime_capture'][0]
        receipt=json.loads(_read(call_root,'skill-load-observation.json',16384));ns,nr=receipt['native_session_id'],receipt['native_request_id']
        def original(items,kind,key):
            if not isinstance(items,list) or not 1<=len(items)<=128:raise ValueError('missing observation')
            docs={}
            for item in items:
                ident=item[key]
                if not isinstance(ident,str) or re.fullmatch(r'[a-f0-9]{32}',ident) is None or ident in docs:raise ValueError('invalid observation id')
                relative=f'runtime-captures/000-{kind}/{ident}.json'
                if item['snapshot_path']!=relative:raise ValueError('invalid observation path')
                raw=_read(root,relative)
                if len(raw)!=item['size'] or hashlib.sha256(raw).hexdigest()!=item['sha256']:raise ValueError('changed observation')
                docs[ident]=json.loads(raw)
            return docs
        orig_lease=original(row['registry_leases'],'registry','observation_id')
        orig_full=original(row['tool_full_snapshots'],'full-tools','call_id')
        orig_final=original(row['final_model_calls'],'final','call_id')
        data=call_root/'native/data'
        def candidate(pattern):
            files=list(data.rglob(pattern))
            if not 1<=len(files)<=128:raise ValueError('missing candidate observation')
            docs={}
            for file in files:
                ident=file.stem
                if re.fullmatch(r'[a-f0-9]{32}',ident) is None or ident in docs:raise ValueError('invalid candidate observation')
                docs[ident]=json.loads(_read(call_root,file.relative_to(call_root).as_posix()))
            return docs
        dest_lease=candidate('registry-leases/*.json');dest_full=candidate('tool-full-snapshots/*.json');dest_final=candidate('final-model-calls/*.json')
        def bound(doc,sid,rid):
            return isinstance(doc,dict) and doc.get('session_id')==sid and doc.get('request_id')==rid and doc.get('status')=='partial_untrusted'
        def cards(items,lease):
            if not isinstance(items,list) or not 1<=len(items)<=2000:raise ValueError('missing tools')
            rows={}
            for item in items:
                if not isinstance(item,dict) or item.get('status')!='partial_untrusted':raise ValueError('unknown tool')
                if lease:
                    if item.get('kind')!='tool' or item.get('implementation')!={'status':'unknown'}:raise ValueError('unsupported ability')
                elif item.get('source')!={'status':'unknown'}:raise ValueError('unsupported source')
                card=item.get('card')
                if not isinstance(card,dict) or not isinstance(card.get('name'),str) or not card['name'] or card['name'] in rows:raise ValueError('invalid card')
                rows[card['name']]=json.dumps(card,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)
            return tuple(sorted(rows.items()))
        def timeline(leases,full,final,sid,rid):
            if len(leases)!=1 or not full or full.keys()!=final.keys():raise ValueError('unpaired observations')
            lease=next(iter(leases.values()))
            if not bound(lease,sid,rid) or lease.get('schema')!='workswarm.registry-lease-poc.v1' or lease.get('origin')!='exclusive_session_lease_unverified':raise ValueError('invalid lease')
            events=lease.get('events')
            if not isinstance(events,list) or not 1<=len(events)<=1024:raise ValueError('missing revisions')
            revisions={};states=[];last=-1
            for event in events:
                rev=event.get('revision')
                if event.get('status')!='partial_untrusted' or type(rev) is not int or rev<=last:raise ValueError('unknown revision')
                last=rev;state=cards(event.get('cards'),True);revisions[rev]=state
                if not states or states[-1]!=state:states.append(state)
            for ident,doc in full.items():
                final_doc=final[ident];reg=doc.get('registry') or {}
                if (not bound(doc,sid,rid) or doc.get('schema')!='workswarm.tool-full-snapshot-poc.v2' or doc.get('call_id')!=ident
                    or not bound(final_doc,sid,rid) or final_doc.get('call_id')!=ident
                    or final_doc.get('schema') not in ('workswarm.final-model-observation.v1','workswarm.final-model-observation.v2','workswarm.final-model-observation.v3')
                    or reg.get('scope')!='model_call_observation_only' or reg.get('completeness')!='unknown'
                    or reg.get('unsupported_ability_count')!=0 or reg.get('mcp_server_count')!=0
                    or cards(doc.get('cards'),False)!=revisions.get(reg.get('revision'))):raise ValueError('unmatched registry snapshot')
            return tuple(states)
        old=timeline(orig_lease,orig_full,orig_final,session_id,request_id)
        new=timeline(dest_lease,dest_full,dest_final,ns,nr)
        result={'status':'partial_match' if old==new else 'different','scope':'observed_tool_definitions_only','implementations':'unknown'}
        if old!=new:
            def without_ids(states):
                return tuple(tuple((name,json.dumps({k:v for k,v in json.loads(raw).items() if k!='id'},sort_keys=True,ensure_ascii=False,separators=(',',':'))) for name,raw in state) for state in states)
            result['difference']='tool_ids' if without_ids(old)==without_ids(new) else 'definitions_or_registry_sequence'
        return result
    except (OSError,ValueError,KeyError,TypeError,AttributeError,UnicodeError):return unknown


def disabled_permission_consistent(root, *, session_id, request_id, call_root):
    """Compare disabled rail at admission only, never full permission equivalence."""
    try:
        if not load_disabled_permission(root,session_id=session_id,request_id=request_id):return False
        call_root=Path(call_root);receipt=json.loads(_read(call_root,'skill-load-observation.json',16384))
        data=call_root/'native/data';files=list(data.rglob('permission-disabled.json'))
        if len(files)!=1 or list(data.rglob('manual-admission.json')) or list(data.rglob('manual-permissions/*.json')):return False
        actual=json.loads(_read(call_root,files[0].relative_to(call_root).as_posix(),16384))
        return actual=={'schema':'workswarm.permission-disabled-observation.v1','session_id':receipt['native_session_id'],
                       'request_id':receipt['native_request_id'],'status':'observed_disabled_partial','scope':'permission_interrupt_rail_only'}
    except (OSError,ValueError,KeyError,TypeError,AttributeError,UnicodeError):return False


def system_input_consistent(root, *, session_id, request_id, call_root):
    """Compare SystemMessage in observed model callbacks; not completeness proof."""
    try:
        expected=load_system_input(root,session_id=session_id,request_id=request_id)
        if expected is None:return False
        call_root=Path(call_root);receipt=json.loads(_read(call_root,'skill-load-observation.json',16384))
        sid,rid=receipt['native_session_id'],receipt['native_request_id']
        data=call_root/'native/data'
        systems=list(data.rglob('system-inputs/*.json'));finals=list(data.rglob('final-model-calls/*.json'))
        if not 1<=len(systems)==len(finals)<=128:return False
        def read_all(files):
            out={}
            for file in files:
                ident=file.stem
                if re.fullmatch(r'[a-f0-9]{32}',ident) is None or ident in out:return None
                doc=json.loads(_read(call_root,file.relative_to(call_root).as_posix(),5*1024*1024))
                if (doc.get('session_id')!=sid or doc.get('request_id')!=rid or doc.get('call_id')!=ident
                    or doc.get('status')!='partial_untrusted'):return None
                out[ident]=doc
            return out
        system_docs=read_all(systems);final_docs=read_all(finals)
        if not system_docs or not final_docs or system_docs.keys()!=final_docs.keys():return False
        for ident,doc in system_docs.items():
            content=doc.get('content')
            if (doc.get('schema')!='workswarm.system-input-snapshot-poc.v1' or not isinstance(content,str)
                or hashlib.sha256(content.encode()).hexdigest()!=expected['sha256'] or doc.get('sha256')!=expected['sha256']
                or final_docs[ident].get('schema') not in ('workswarm.final-model-observation.v1','workswarm.final-model-observation.v2','workswarm.final-model-observation.v3')
                or final_docs[ident].get('system_prompt')!={'status':'partial','sha256':expected['sha256']}):return False
        return True
    except (OSError,ValueError,KeyError,TypeError,AttributeError,UnicodeError):
        return False


def manual_admission_consistent(root, *, session_id, request_id, call_root):
    """Compare observed native policies; this does not prove complete equivalence."""
    try:
        expected=load_manual_admission(root,session_id=session_id,request_id=request_id)
        if expected is None:return False
        call_root=Path(call_root)
        receipt=json.loads(_read(call_root,'skill-load-observation.json',16384))
        sid,rid,tool_id=receipt['native_session_id'],receipt['native_request_id'],receipt['native_tool_call_id']
        data=call_root/'native/data'
        admissions=list(data.rglob('manual-admission.json'))
        if len(admissions)!=1:return False
        admission=json.loads(_read(call_root,admissions[0].relative_to(call_root).as_posix()))
        def matches(doc,schema,scope):
            content=json.dumps(doc['permissions'],sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
            return (doc.get('schema')==schema and doc.get('scope')==scope and doc.get('status')=='partial_untrusted'
                    and doc.get('session_id')==sid and doc.get('request_id')==rid
                    and doc.get('permissions_sha256')==expected['sha256']==hashlib.sha256(content).hexdigest())
        if not matches(admission,'workswarm.manual-permission-admission.v1','manual_admission_only'):return False
        files=list(data.rglob('manual-permissions/*.json'))
        if not files or len(files)>1000:return False
        native_calls={}
        for line in _read(call_root,'native/events.jsonl').splitlines():
            event=json.loads(line)
            if not isinstance(event,dict) or event.get('event_type')!='chat.tool_call':continue
            if event.get('type')!='event' or event.get('session_id')!=sid or event.get('request_id')!=rid:return False
            payload=event.get('payload')
            tool=payload.get('tool_call') if isinstance(payload,dict) else None
            if not isinstance(tool,dict):return False
            ident,name=tool.get('tool_call_id'),tool.get('name')
            if (not isinstance(ident,str) or not ident or not isinstance(name,str) or not name
                or ident in native_calls or len(native_calls)>=1000):return False
            native_calls[ident]=name
        if native_calls.get(tool_id)!='skill_tool':return False
        observed={}
        for file in files:
            doc=json.loads(_read(call_root,file.relative_to(call_root).as_posix()))
            if not matches(doc,'workswarm.manual-permission-observation.v1','one_tool_decision_only'):return False
            ident,name=doc.get('tool_call_id'),doc.get('tool_name')
            if (not isinstance(ident,str) or not ident or not isinstance(name,str) or not name
                or ident in observed or doc.get('call_id')!=file.stem):return False
            observed[ident]=name
        return bool(native_calls) and native_calls==observed
    except (OSError,ValueError,KeyError,TypeError,AttributeError,UnicodeError):
        return False


def verify_postrun(root, *, session_id, request_id, call_root):
    result=verify_preflight(root,session_id=session_id,request_id=request_id)
    result['schema']='workswarm.rsi-equivalence-postrun.v1'
    result['partial_skill_event_consistent']=False
    result['partial_manual_permissions_consistent']=False
    result['partial_disabled_permission_consistent']=False
    result['partial_system_input_consistent']=False
    result['tool_registry']={'status':'unknown','scope':'observed_tool_definitions_only','implementations':'unknown'}
    result['missing']=[*result['missing'],'native_skill_observation','native_manual_permission_observation','native_system_input_observation','native_tool_registry_observation','candidate_authorization_and_manifest','full_environment_replay']
    try:
        if not result['request_capture_binding_valid']:raise ValueError('source unavailable')
        root=Path(root);call_root=Path(call_root)
        if not call_root.is_absolute():raise ValueError('invalid call root')
        manifest=json.loads(_read(root,'manifest.json',4*1024*1024))
        capture=json.loads(_read(root,manifest['runtime_capture'][0]['snapshot_path']))
        source_sha=(capture.get('plugins') or {}).get('sha256')
        receipt=json.loads(_read(call_root,'skill-load-observation.json',16384))
        terminal=json.loads(_read(call_root,'native-result.json',16384))
        patch=_read(call_root,'candidate-patch.json')
        if (not isinstance(receipt,dict) or receipt.get('schema')!='workswarm.rsi-skill-load-observation.v1'
                or receipt.get('status')!='partial_untrusted' or receipt.get('binding_source')!='caller_supplied_unverified'
                or receipt.get('source_session_id')!=session_id or receipt.get('source_request_id')!=request_id
                or not isinstance(source_sha,str) or len(source_sha)!=64 or receipt.get('snapshot_sha256')!=source_sha
                or receipt.get('authorized_patch_sha256')!=hashlib.sha256(patch).hexdigest()
                or receipt.get('skill_sha256')!=receipt.get('actual_skill_sha256')
                or not isinstance(receipt.get('skill_sha256'),str) or len(receipt['skill_sha256'])!=64
                or terminal.get('status')!='completed' or terminal.get('exit_confirmed') is not True
                or terminal.get('session_id')!=receipt.get('native_session_id')):raise ValueError('receipt mismatch')
        events=_read(call_root,'native/events.jsonl').splitlines();matches=[]
        for line in events:
            event=json.loads(line);payload=event.get('payload') or {}
            if (event.get('type')!='event' or event.get('event_type')!='chat.tool_result'
                    or event.get('request_id')!=receipt.get('native_request_id') or event.get('session_id')!=receipt.get('native_session_id')
                    or payload.get('tool_call_id')!=receipt.get('native_tool_call_id') or payload.get('tool_name')!='skill_tool'
                    or payload.get('success') is not True or not isinstance(payload.get('rendered_result'),str)):continue
            content,delimiter,_=payload['rendered_result'].rpartition('\n## Directory layout\n```')
            if delimiter and hashlib.sha256(content.encode()).hexdigest()==receipt['skill_sha256']:matches.append(event)
        if len(matches)!=1:raise ValueError('native event mismatch')
        result['partial_skill_event_consistent']=True
        result['missing'].remove('native_skill_observation')
        if manual_admission_consistent(root,session_id=session_id,request_id=request_id,call_root=call_root):
            result['partial_manual_permissions_consistent']=True
            result['missing'].remove('native_manual_permission_observation')
        if disabled_permission_consistent(root,session_id=session_id,request_id=request_id,call_root=call_root):
            result['partial_disabled_permission_consistent']=True
            if 'native_manual_permission_observation' in result['missing']:result['missing'].remove('native_manual_permission_observation')
        if system_input_consistent(root,session_id=session_id,request_id=request_id,call_root=call_root):
            result['partial_system_input_consistent']=True
            result['missing'].remove('native_system_input_observation')
        result['tool_registry']=compare_tool_registry(root,session_id=session_id,request_id=request_id,call_root=call_root)
        if result['tool_registry']['status']=='partial_match':result['missing'].remove('native_tool_registry_observation')
    except (OSError,ValueError,KeyError,TypeError,AttributeError,UnicodeError):
        pass
    return result
