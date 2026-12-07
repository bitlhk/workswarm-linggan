"""Experimental official-disclosure search; never a benchmark attestation."""
from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import date, datetime, timezone
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from zoneinfo import ZoneInfo

_ENDPOINT='https://www.cninfo.com.cn/new/hisAnnouncement/query'


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def fetch_cninfo(subject,*,page=1):
    """Query a fixed endpoint; raw bytes are untrusted source evidence."""
    if not isinstance(subject,str) or not re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9（）()·._-]{1,40}',subject) or type(page) is not int or not 1<=page<=100:
        raise ValueError('invalid subject')
    body=urlencode({'pageNum':str(page),'pageSize':'30','searchkey':subject,'column':'szse','tabName':'fulltext'}).encode()
    req=Request(_ENDPOINT,data=body,headers={'Content-Type':'application/x-www-form-urlencoded',
               'Referer':'https://www.cninfo.com.cn/new/disclosure'},method='POST')
    try:
        with build_opener(_NoRedirect()).open(req,timeout=15) as response:
            if response.status!=200: raise ValueError('search status')
            content=response.read(2*1024*1024+1)
            if len(content)>2*1024*1024: raise ValueError('search too large')
            return content
    except Exception: raise ValueError('official search failed') from None


def discover_cninfo(*,subject,cutoff,fetch=fetch_cninfo):
    if not isinstance(subject,str) or not re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9（）()·._-]{1,40}',subject):
        raise ValueError('invalid subject')
    if cutoff is not None:
        if not isinstance(cutoff,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',cutoff):raise ValueError('invalid cutoff')
        try:date.fromisoformat(cutoff)
        except ValueError:raise ValueError('invalid cutoff') from None
    raw=fetch(subject)
    if not isinstance(raw,bytes) or not raw or len(raw)>2*1024*1024:raise ValueError('invalid search response')
    try:doc=json.loads(raw)
    except (ValueError,UnicodeError):raise ValueError('invalid search response') from None
    if not isinstance(doc,dict) or not isinstance(doc.get('announcements'),list) or len(doc['announcements'])>100:
        raise ValueError('invalid search response')
    rows=[]
    for item in doc['announcements']:
        if not isinstance(item,dict) or item.get('secName')!=subject:continue
        path=item.get('adjunctUrl'); stamp=item.get('announcementTime'); title=item.get('announcementTitle'); code=item.get('secCode')
        if (not isinstance(path,str) or not re.fullmatch(r'finalpage/\d{4}-\d{2}-\d{2}/[A-Za-z0-9_-]+\.[Pp][Dd][Ff]',path)
                or type(stamp) is not int or not isinstance(title,str) or len(title)>500
                or not isinstance(code,str) or not re.fullmatch(r'\d{6}',code)):continue
        try:published=datetime.fromtimestamp(stamp/1000,timezone.utc).astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat()
        except (ValueError,OverflowError,OSError):continue
        if cutoff is not None and published>cutoff:continue
        title=html.unescape(re.sub(r'<[^>]*>','',title))
        rows.append({'url':'https://static.cninfo.com.cn/'+path,'title':title,'security_code':code,
                     'reported_date':published,'date_status':'unverified'})
    return {'schema':'workswarm.cninfo-discovery-poc.v1','subject':subject,'cutoff':cutoff,
            'cutoff_status':'unknown' if cutoff is None else 'supplied_unverified',
            'response_sha256':hashlib.sha256(raw).hexdigest(),'response_bytes':raw,'sources':rows,
            'source_authenticity_status':'unverified','independence_status':'unverified','official_ready':False}
