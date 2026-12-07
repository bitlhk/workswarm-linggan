"""Experimental pinned-IP HTTPS source fetch; not an independence attestation."""
from __future__ import annotations

import http.client
import ipaddress
import queue
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit


def _resolve(host, port):
    return sorted({row[4][0] for row in socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)})


def _bounded_resolve(resolver, host, port, timeout):
    output = queue.Queue(maxsize=1)
    def worker():
        try: output.put((True,resolver(host,port)))
        except Exception: output.put((False,None))
    threading.Thread(target=worker,daemon=True).start()
    try: ok, result = output.get(timeout=timeout)
    except queue.Empty: raise ValueError('DNS timeout') from None
    if not ok: raise ValueError('DNS failed')
    return result


def fetch_https(url, *, allowed_hosts, timeout=15, max_bytes=16*1024*1024,
                resolver=None, tls_context=None):
    """Fetch one exact approved URL using verified TLS and a pinned public IP.

    Host and resolver policies are supplied by a trusted caller; output is raw
    source evidence and is not proof of truth, isolation or scoring readiness.
    """
    if (not isinstance(url,str) or not isinstance(allowed_hosts,(set,frozenset)) or
            not allowed_hosts or type(timeout) not in (int,float) or not 0 < timeout <= 120 or
            type(max_bytes) is not int or not 0 < max_bytes <= 64*1024*1024):
        raise ValueError('invalid fetch configuration')
    try:
        parsed=urlsplit(url); host=parsed.hostname
        if (parsed.scheme!='https' or not host or host not in allowed_hosts or
                parsed.username or parsed.password or parsed.query or parsed.fragment or
                parsed.port not in (None,443) or any(ord(c)<32 or ord(c)==127 for c in url)):
            raise ValueError('URL not permitted')
        if any(not isinstance(h,str) or not h or h != h.lower() for h in allowed_hosts):
            raise ValueError('host policy invalid')
        context=tls_context or ssl.create_default_context()
        if context.verify_mode != ssl.CERT_REQUIRED or context.check_hostname is not True:
            raise ValueError('TLS verification required')
        deadline=time.monotonic()+timeout
        ips=_bounded_resolve(resolver or _resolve,host,443,timeout)
        if not isinstance(ips,(list,tuple)) or not ips or len(ips)>32:
            raise ValueError('DNS answers invalid')
        addresses=[ipaddress.ip_address(ip) for ip in ips]
        if any(not address.is_global for address in addresses):
            raise ValueError('DNS contains non-public address')
        remaining=deadline-time.monotonic()
        if remaining<=0: raise ValueError('fetch timeout')
        raw=socket.create_connection((str(addresses[0]),443),remaining)
        try:
            remaining=deadline-time.monotonic()
            if remaining<=0: raise ValueError('fetch timeout')
            raw.settimeout(remaining)
            with context.wrap_socket(raw,server_hostname=host) as tls:
                conn=http.client.HTTPConnection(host,timeout=remaining)
                conn.sock=tls
                def expire():
                    try: tls.shutdown(socket.SHUT_RDWR)
                    except OSError: pass
                timer=threading.Timer(remaining,expire); timer.daemon=True; timer.start()
                try:
                    conn.request('GET',parsed.path or '/',headers={'Host':host,'Connection':'close','Accept':'*/*'})
                    remaining=deadline-time.monotonic()
                    if remaining<=0: raise ValueError('fetch timeout')
                    tls.settimeout(remaining)
                    response=conn.getresponse()
                finally:
                    timer.cancel()
                if response.status!=200: raise ValueError('source status rejected')
                length=response.getheader('Content-Length')
                if length is not None and (not length.isdigit() or int(length)>max_bytes):
                    raise ValueError('source size exceeded')
                chunks=[]; total=0
                while True:
                    if response.isclosed(): break
                    remaining=deadline-time.monotonic()
                    if remaining<=0: raise ValueError('fetch timeout')
                    tls.settimeout(remaining)
                    chunk=response.read1(min(65536,max_bytes-total+1))
                    if not chunk: break
                    total+=len(chunk)
                    if total>max_bytes: raise ValueError('source size exceeded')
                    chunks.append(chunk)
                if response.length not in (None,0):
                    raise ValueError('source incomplete')
                return {'url':url,'status':200,'content':b''.join(chunks)}
        finally:
            raw.close()
    except (OSError,ValueError,TypeError,ssl.SSLError,http.client.HTTPException,OverflowError):
        raise ValueError('source fetch rejected or failed') from None
