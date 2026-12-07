"""Partial evidence from a native tool result; never an equivalence decision."""
import hashlib
import re

_SHA=re.compile(r'[a-f0-9]{64}\Z')
_ID=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}\Z')
_FIELDS={'source_session_id','source_request_id','snapshot_sha256',
         'authorized_patch_sha256','skill_name','skill_sha256'}


def valid_context(context):
    return not (not isinstance(context,dict) or set(context)!=_FIELDS
            or any(not isinstance(context[k],str) or not _SHA.fullmatch(context[k])
                   for k in ('snapshot_sha256','authorized_patch_sha256','skill_sha256'))
            or any(not isinstance(context[k],str) or not _ID.fullmatch(context[k])
                   for k in ('source_session_id','source_request_id','skill_name')))


def skill_load_receipt(records, context, *, native_session):
    if (not valid_context(context) or not isinstance(records,list)
            or not isinstance(native_session,str) or not _ID.fullmatch(native_session)):
        return None
    matches=[]
    for record in records:
        if not isinstance(record,dict) or record.get('type')!='event' or record.get('event_type')!='chat.tool_result':continue
        payload=record.get('payload')
        if not isinstance(payload,dict) or payload.get('tool_name')!='skill_tool' or payload.get('success') is not True:continue
        rendered=payload.get('rendered_result')
        if not isinstance(rendered,str) or len(rendered.encode())>16*1024*1024:continue
        content,delimiter,_=rendered.rpartition('\n## Directory layout\n```')
        if not delimiter:continue
        digest=hashlib.sha256(content.encode()).hexdigest()
        if digest!=context['skill_sha256']:continue
        request,session,call=record.get('request_id'),record.get('session_id'),payload.get('tool_call_id')
        if (session!=native_session or any(not isinstance(x,str) or not _ID.fullmatch(x)
                                          for x in (request,session,call))):continue
        matches.append((request,call,digest))
    if len(matches)!=1:return None
    request,call,digest=matches[0]
    return {'schema':'workswarm.rsi-skill-load-observation.v1','status':'partial_untrusted',
            'binding_source':'caller_supplied_unverified',**context,
            'native_session_id':native_session,'native_request_id':request,'native_tool_call_id':call,
            'actual_skill_sha256':digest}
