"""Experimental loopback-only source broker; no model forwarding or blind attestation."""
from __future__ import annotations

import base64
import hmac
import http.client
import ipaddress
import json
import socket
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit

from .restricted_https import fetch_https, _bounded_resolve, _resolve


class FixedModelUpstream:
    """Experimental fixed HTTPS model target; credentials stay in host memory."""
    def __init__(self, endpoint, *, api_key, model, resolver=None, tls_context=None, timeout=120, max_bytes=16*1024*1024):
        p=urlsplit(endpoint)
        if (p.scheme!='https' or not p.hostname or p.username or p.password or p.query or p.fragment
                or p.port not in (None,443) or p.path!='/v1/chat/completions'
                or not isinstance(api_key,str) or not api_key or '\n' in api_key or '\r' in api_key
                or not isinstance(model,str) or not model or type(timeout) not in (int,float) or not 0<timeout<=1200
                or type(max_bytes) is not int or not 0<max_bytes<=64*1024*1024):
            raise ValueError('invalid fixed model configuration')
        self._host=p.hostname; self._api_key=api_key; self._model=model
        self._resolver=resolver or _resolve; self._tls=tls_context or ssl.create_default_context()
        if self._tls.verify_mode != ssl.CERT_REQUIRED or not self._tls.check_hostname:
            raise ValueError('TLS verification required')
        self._timeout=timeout; self._max_bytes=max_bytes

    def __repr__(self): return '<FixedModelUpstream redacted>'

    def open(self,body):
        """Yield bounded JSON or SSE bytes from the fixed host, route and model."""
        streaming=body.get('stream',False)
        if type(streaming) is not bool: raise ValueError('invalid stream flag')
        request=json.dumps({**body,'model':self._model,'stream':streaming},ensure_ascii=False,separators=(',',':')).encode()
        if len(request)>512*1024: raise ValueError('model request too large')
        deadline=time.monotonic()+self._timeout
        ips=_bounded_resolve(self._resolver,self._host,443,self._timeout)
        if not isinstance(ips,(list,tuple)) or not ips or len(ips)>32: raise ValueError('DNS invalid')
        addresses=[ipaddress.ip_address(ip) for ip in ips]
        if any(not ip.is_global for ip in addresses): raise ValueError('DNS not public')
        remaining=deadline-time.monotonic()
        if remaining<=0: raise ValueError('model timeout')
        raw=socket.create_connection((str(addresses[0]),443),remaining)
        try:
            raw.settimeout(remaining)
            with self._tls.wrap_socket(raw,server_hostname=self._host) as tls:
                conn=http.client.HTTPConnection(self._host,timeout=remaining);conn.sock=tls
                def expire():
                    try: tls.shutdown(socket.SHUT_RDWR)
                    except OSError: pass
                timer=threading.Timer(max(0,deadline-time.monotonic()),expire);timer.daemon=True;timer.start()
                try:
                    conn.request('POST','/v1/chat/completions',request,headers={'Host':self._host,'Authorization':'Bearer '+self._api_key,'Content-Type':'application/json','Accept':'text/event-stream' if streaming else 'application/json','Connection':'close'})
                    response=conn.getresponse()
                finally: timer.cancel()
                if response.status!=200 or not response.getheader('Content-Type','').lower().startswith('text/event-stream' if streaming else 'application/json'):
                    raise ValueError('model upstream rejected')
                total=0
                while not response.isclosed():
                    remaining=deadline-time.monotonic()
                    if remaining<=0: raise ValueError('model timeout')
                    tls.settimeout(remaining)
                    chunk=response.read1(min(65536,self._max_bytes-total+1))
                    if not chunk: break
                    total+=len(chunk)
                    if total>self._max_bytes: raise ValueError('model response too large')
                    yield chunk
                if response.length not in (None,0): raise ValueError('model response incomplete')
        finally: raw.close()


def create_handler(*, token, allowed_hosts, fetcher=fetch_https, model_upstream=None):
    """Create a session broker; caller must protect the token and host policy.

    This broker is deliberately not a model proxy and is not wired to the
    production optimizer. A callback supplied in tests is not a trusted fetcher.
    """
    if not isinstance(token,str) or len(token)<32 or not token.isascii() or not isinstance(allowed_hosts,(set,frozenset)) or not allowed_hosts or not callable(fetcher):
        raise ValueError('invalid proxy configuration')
    hosts=frozenset(allowed_hosts)
    if any(not isinstance(h,str) or not h or h!=h.lower() for h in hosts):
        raise ValueError('invalid host policy')
    if model_upstream is not None and not isinstance(model_upstream,FixedModelUpstream):
        raise ValueError('invalid fixed model upstream')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def _reply(self,status,body):
            raw=json.dumps(body,separators=(',',':')).encode()
            self.send_response(status);self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)

        def do_POST(self):
            try:
                if not ipaddress.ip_address(self.server.server_address[0]).is_loopback:
                    return self._reply(503,{'error':'loopback required'})
                supplied=self.headers.get('Authorization','')
                if not supplied.isascii() or not hmac.compare_digest(supplied,'Bearer '+token):
                    return self._reply(401,{'error':'unauthorized'})
                is_model = self.path == '/v1/chat/completions' and model_upstream is not None
                if self.path!='/fetch' and not is_model:
                    return self._reply(404,{'error':'unsupported'})
                if self.headers.get('Transfer-Encoding') or self.headers.get('Content-Type','').split(';')[0].strip()!='application/json':
                    return self._reply(400,{'error':'invalid request'})
                length=self.headers.get('Content-Length','')
                if not length.isdigit() or not 1<=int(length)<=(512*1024 if is_model else 4096):
                    return self._reply(400,{'error':'invalid request'})
                doc=json.loads(self.rfile.read(int(length)))
                if is_model:
                    allowed={'model','messages','stream','temperature','top_p','max_tokens','tools','tool_choice',
                             'stream_options','reasoning','thinking','enable_thinking'}
                    if (not isinstance(doc,dict) or set(doc)-allowed or not isinstance(doc.get('messages'),list)
                            or type(doc.get('stream',False)) is not bool):
                        return self._reply(400,{'error':'invalid request'})
                    stream=iter(model_upstream.open(doc))
                    if not doc.get('stream',False):
                        chunks=[];size=0
                        for chunk in stream:
                            if not isinstance(chunk,bytes): raise ValueError('invalid model response')
                            size+=len(chunk)
                            if size>16*1024*1024: raise ValueError('model response too large')
                            chunks.append(chunk)
                        data=b''.join(chunks)
                        if not isinstance(json.loads(data),dict): raise ValueError('invalid model response')
                        self.send_response(200);self.send_header('Content-Type','application/json')
                        self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
                        return
                    try: first=next(stream)
                    except StopIteration: return self._reply(502,{'error':'model unavailable'})
                    self.send_response(200);self.send_header('Content-Type','text/event-stream')
                    self.send_header('Connection','close');self.end_headers();self.close_connection=True
                    try:
                        self.wfile.write(first);self.wfile.flush()
                        for chunk in stream: self.wfile.write(chunk);self.wfile.flush()
                    except Exception: pass
                    finally:
                        close=getattr(stream,'close',None)
                        if close: close()
                    return
                if not isinstance(doc,dict) or set(doc)!={'url'} or not isinstance(doc['url'],str):
                    return self._reply(400,{'error':'invalid request'})
                url=doc['url']; p=urlsplit(url)
                if (p.scheme!='https' or not p.hostname or p.hostname not in hosts or p.username or p.password
                        or p.port not in (None,443) or p.query or p.fragment):
                    return self._reply(400,{'error':'invalid request'})
                try: ipaddress.ip_address(p.hostname)
                except ValueError: pass
                else: return self._reply(400,{'error':'invalid request'})
                result=fetcher(url,allowed_hosts=hosts,timeout=15,max_bytes=16*1024*1024)
                if (not isinstance(result,dict) or result.get('url')!=url or result.get('status')!=200
                        or not isinstance(result.get('content'),bytes) or len(result['content'])>16*1024*1024):
                    return self._reply(502,{'error':'fetch failed'})
                return self._reply(200,{'url':url,'content_base64':base64.b64encode(result['content']).decode('ascii')})
            except Exception:
                return self._reply(502,{'error':'fetch failed'})

    return Handler
