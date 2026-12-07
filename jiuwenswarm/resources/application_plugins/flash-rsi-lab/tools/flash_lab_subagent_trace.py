"""Capture request-bound child trace bytes without claiming environment replay."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
from pathlib import Path

_MAX_FILE = 16 * 1024 * 1024
_MAX_TOTAL = 64 * 1024 * 1024


def host_context(session_id):
    from jiuwenswarm.common.utils import get_agent_sessions_dir
    from vendor_compat import load_capture_export_policy
    return Path(get_agent_sessions_dir()) / session_id, load_capture_export_policy().read_host_sensitive_values()


def _read(root: Path, parts: tuple[str, ...]) -> bytes:
    from vendor_compat import load_platform_fs
    if not parts or any(not isinstance(p, str) or p in ('', '.', '..') or '/' in p or '\\' in p for p in parts):
        raise ValueError('invalid child evidence path')
    return load_platform_fs().safe_read_under(root, '/'.join(parts), max_bytes=_MAX_FILE, require_private=False)


def _timestamp(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)


def collect_subagent_traces(session_root, session_id, records, selected_ids, *, known_secrets):
    """Bind stored task_tool results and child history; incomplete cases stay unknown.

    Full history is retained only after configured credential screening. Its
    timestamps and host identifiers are evidence, not a replay-equivalence or
    source-authentication guarantee.
    """
    if (not isinstance(session_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,200}',session_id)
            or not isinstance(records,list) or not isinstance(selected_ids,list)
            or not selected_ids or any(not isinstance(x,str) or not x for x in selected_ids)):
        raise ValueError('invalid child evidence request')
    root=Path(session_root)
    selected=set(selected_ids); references={}; unknown=[]
    calls={(r.get('request_id'),(r.get('tool_call') or {}).get('tool_call_id'))
           for r in records if isinstance(r,dict) and r.get('event_type')=='chat.tool_call'
           and isinstance(r.get('tool_call'),dict) and r['tool_call'].get('name')=='task_tool'}
    relevant=[r for r in records if isinstance(r,dict) and r.get('event_type')=='chat.tool_result'
              and r.get('tool_name')=='task_tool' and r.get('success') is True]
    if len(relevant)>1000: raise ValueError('too many child calls')
    for row in relevant:
        request=row.get('request_id');call=row.get('tool_call_id')
        if not isinstance(call,str) or not call or (request,call) not in calls:
            if request in selected:unknown.append({'parent_request_id':request,'status':'unknown'})
            continue
        try:
            refs=row.get('payload_refs') or {}
            if not isinstance(refs,dict):raise ValueError('invalid result references')
            if 'result' in refs:
                ref=refs['result']
                if not isinstance(ref,dict):raise ValueError('result not frozen')
                digest=ref.get('sha256')
                if not isinstance(digest,str) or re.fullmatch(r'[a-f0-9]{64}',digest) is None:raise ValueError('invalid result hash')
                if ref.get('path')!=str(root/'history_payloads'/digest) or ref.get('media_type')!='application/json':raise ValueError('invalid result path')
                payload=_read(root,('history_payloads',digest))
                if len(payload)!=ref.get('bytes') or hashlib.sha256(payload).hexdigest()!=digest:raise ValueError('changed result')
            else:
                value=row.get('result')
                if isinstance(value,dict):payload=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
                elif isinstance(value,str):payload=value.encode('utf-8')
                else:raise ValueError('inline result unavailable')
                if len(payload)>_MAX_FILE:raise ValueError('inline result too large')
                digest=hashlib.sha256(payload).hexdigest()
            data=json.loads(payload)
            child=(data.get('data') or {}).get('resume_task_id') if isinstance(data,dict) and data.get('success') is True and isinstance(data.get('data'),dict) else None
            if not isinstance(child,str) or not child.startswith(session_id+'_sub_') or re.fullmatch(r'[A-Za-z0-9_-]{1,240}',child) is None:raise ValueError('no bound child')
            references.setdefault(child,[]).append((request,call,digest))
        except (OSError,ValueError,TypeError,UnicodeError):
            if request in selected:unknown.append({'parent_request_id':request,'status':'unknown'})
    if len(references)>100:raise ValueError('too many children')
    rows=[]; files=[]; total=0
    for child,refs in sorted(references.items()):
        requests={r for r,_,_ in refs}
        requested=requests & selected
        if not requested:continue
        rid=next(iter(requested))
        try:
            if len(requests)!=1 or len(requested)!=1 or known_secrets is None:raise ValueError('unbound child')
            parent=[r for r in records if isinstance(r,dict) and r.get('request_id')==rid]
            starts=[r['timestamp'] for r in parent if r.get('role') in ('user','human') and _timestamp(r.get('timestamp'))]
            ends=[r['timestamp'] for r in parent if r.get('event_type')=='chat.request_completed' and r.get('status')=='success' and _timestamp(r.get('timestamp'))]
            if len(starts)!=1 or len(ends)!=1 or starts[0]>ends[0]:raise ValueError('invalid parent time bounds')
            raw=_read(root,('subagents',child,'history.jsonl'))
            classify_export = load_capture_export_policy().classify_export
            if classify_export('child-history.txt',raw,known_secrets=known_secrets)!='eligible_unverified':raise ValueError('child history not exportable')
            entries=[json.loads(line) for line in raw.splitlines() if line.strip()]
            if not entries or len(entries)>100000 or not all(isinstance(e,dict) and _timestamp(e.get('timestamp')) and starts[0]<=e['timestamp']<=ends[0] for e in entries):raise ValueError('child history outside parent')
            identities=[e for e in entries if e.get('parent_session_id') is not None or e.get('sub_session_id') is not None]
            if not identities or any(e.get('parent_session_id')!=session_id or e.get('sub_session_id')!=child for e in identities):raise ValueError('child identity mismatch')
            total+=len(raw)
            if total>_MAX_TOTAL:raise ValueError('child evidence too large')
            path=f'subagent-traces/{len(files):03d}/history.jsonl'
            rows.append({'status':'partial_untrusted','session_id':child,'parent_request_id':rid,
                         'call_ids':sorted({call for _,call,_ in refs}),
                         'tool_payload_sha256':sorted({digest for _,_,digest in refs}),
                         'snapshot_path':path,'sha256':hashlib.sha256(raw).hexdigest(),
                         'size':len(raw),'event_count':len(entries)})
            files.append((path,raw))
        except (OSError,ValueError,TypeError,UnicodeError):
            rows.append({'parent_request_id':rid,'status':'unknown'})
    return rows+unknown,files


def verify_subagent_traces(root, manifest):
    """Revalidate material bytes and parent binding before consuming a package."""
    from flash_lab_models import LabError
    equipment=manifest.get('equipment')
    if equipment is not None and not isinstance(equipment,dict):
        raise LabError('HISTORICAL_MATERIAL_INVALID','任务装备清单无效')
    entries=(equipment or {}).get('subagent_traces')
    if entries is None:return  # Older material schema did not capture child traces.
    if not isinstance(entries,list) or len(entries)>1100:
        raise LabError('HISTORICAL_MATERIAL_INVALID','子代理轨迹清单无效')
    index=0
    for row in entries:
        try:
            if not isinstance(row,dict) or row.get('parent_request_id') not in manifest.get('request_ids',[]):raise ValueError()
            if row.get('status')=='unknown':
                if set(row)!={'parent_request_id','status'}:raise ValueError()
                continue
            expected={'status','session_id','parent_request_id','call_ids','tool_payload_sha256','snapshot_path','sha256','size','event_count'}
            child=row.get('session_id');sid=manifest.get('session_id')
            if (set(row)!=expected or row.get('status')!='partial_untrusted' or not isinstance(sid,str)
                    or not isinstance(child,str) or not child.startswith(sid+'_sub_')
                    or re.fullmatch(r'[A-Za-z0-9_-]{1,240}',child) is None
                    or row.get('snapshot_path')!=f'subagent-traces/{index:03d}/history.jsonl'
                    or not isinstance(row.get('call_ids'),list) or not row['call_ids']
                    or any(not isinstance(v,str) or not v for v in row['call_ids'])
                    or not isinstance(row.get('tool_payload_sha256'),list) or not row['tool_payload_sha256']
                    or any(not isinstance(v,str) or re.fullmatch(r'[a-f0-9]{64}',v) is None for v in row['tool_payload_sha256'])
                    or type(row.get('event_count')) is not int or row['event_count']<1):raise ValueError()
            data=_read(Path(root),('subagent-traces',f'{index:03d}','history.jsonl'))
            if len(data)!=row.get('size') or hashlib.sha256(data).hexdigest()!=row.get('sha256'):raise ValueError()
            index+=1
        except (OSError,ValueError,TypeError):
            raise LabError('HISTORICAL_MATERIAL_INVALID','子代理轨迹文件或身份校验失败') from None
