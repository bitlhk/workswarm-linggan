"""Experimental Seatbelt boundary for isolated native candidate probes."""
import json
import os
import sys
from pathlib import Path


def candidate_sandbox_profile(workspace, runtime_roots, proxy_port):
    if sys.platform!='darwin' or not Path('/usr/bin/sandbox-exec').is_file():raise ValueError('candidate sandbox unavailable')
    work=Path(workspace)
    if not work.is_absolute() or work.is_symlink() or not work.is_dir():raise ValueError('invalid candidate sandbox workspace')
    work=work.resolve();info=work.stat()
    if info.st_uid!=os.getuid() or info.st_mode&0o077:raise ValueError('candidate workspace must be private')
    if type(proxy_port) is not int or not 1<=proxy_port<=65535:raise ValueError('invalid sandbox model port')
    if not isinstance(runtime_roots,(list,tuple)):raise ValueError('invalid runtime roots')
    roots=[Path(p).resolve() for p in ['/usr','/System','/bin','/dev','/private/etc','/private/var/db/timezone',*runtime_roots,str(work)]]
    if any(not path.is_absolute() or not path.exists() or path==Path('/') for path in roots):raise ValueError('invalid runtime root')
    def quote(path):return json.dumps(str(path),ensure_ascii=False)
    return ('(version 1)(deny default)(allow process*)(allow mach*)(allow sysctl*)'
            '(allow file-read-metadata)(allow file-read* (literal "/") '
            +''.join('(subpath '+quote(path)+')' for path in roots)+')'
            +'(allow file-write* (subpath "/dev") (subpath '+quote(work)+'))'
            +'(allow network-outbound (remote ip "localhost:'+str(proxy_port)+'"))'
            +'(allow ipc-posix*)(allow file-ioctl)')
