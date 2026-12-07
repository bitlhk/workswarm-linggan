"""Fingerprint the executing interpreter and installed distribution versions."""
import hashlib
import importlib.metadata
import json
import platform
import re
import sys
from pathlib import Path


def current_runtime():
    rows=[];seen=set()
    for distribution in importlib.metadata.distributions():
        name=distribution.metadata.get('Name');version=distribution.version
        if not isinstance(name,str) or not name.strip() or not isinstance(version,str) or not version:raise ValueError('invalid distribution metadata')
        name=re.sub(r'[-_.]+','-',name).lower()
        if name in seen:raise ValueError('duplicate distribution name')
        seen.add(name);rows.append({'name':name,'version':version})
    rows.sort(key=lambda row:(row['name'],row['version']))
    data=json.dumps(rows,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    executable=Path(sys.executable).resolve(strict=True)
    return {'python_version':platform.python_version(),'python_executable_sha256':hashlib.sha256(executable.read_bytes()).hexdigest(),
            'distributions':rows,'distributions_sha256':hashlib.sha256(data).hexdigest()}


def validate_runtime(expected):
    actual=current_runtime()
    if actual!=expected:raise ValueError('native runtime dependencies changed')
    return actual


if __name__=='__main__':
    print(json.dumps(current_runtime(),ensure_ascii=False,sort_keys=True,separators=(',',':')))
