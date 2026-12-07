"""Test-only private plugin loader; provenance and file classification unverified."""
import hashlib
import importlib.util
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path, PurePosixPath


def _platform_fs():
    mod = sys.modules.get("_flashrsi_runtime_platform_fs")
    if mod is not None:
        return mod
    target = Path(__file__).resolve().parents[4] / "runtime" / "platform_fs.py"
    spec = importlib.util.spec_from_file_location("_flashrsi_runtime_platform_fs", target)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load platform_fs from {target}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_flashrsi_runtime_platform_fs"] = mod
    spec.loader.exec_module(mod)
    return mod


def load_plugin(spec):
    pfs = _platform_fs()
    if not isinstance(spec,dict) or set(spec)!={'path','id','listing'}:
        raise ValueError('invalid experimental plugin specification')
    root=Path(spec['path']); listing=spec['listing'];ident=spec['id']
    if (not root.is_absolute() or root.is_symlink() or not root.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
            or not isinstance(ident,str) or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}',ident) is None
            or not isinstance(listing,dict) or not listing or len(listing)>2000 or 'manifest.json' not in listing):
        raise ValueError('invalid experimental plugin')
    if not pfs.is_private_dir(root):
        raise ValueError('experimental plugin must be private')
    entries=list(root.rglob('*'))
    if any(p.is_symlink() for p in entries) or {p.relative_to(root).as_posix() for p in entries if p.is_file()}!=set(listing):
        raise ValueError('experimental plugin file set mismatch')
    contents={};total=0
    for name,digest in listing.items():
        if (not isinstance(name,str) or not name or '\\' in name or PurePosixPath(name).is_absolute()
            or any(p in ('','.','..') for p in name.split('/')) or not isinstance(digest,str)
            or re.fullmatch('[a-f0-9]{64}',digest) is None): raise ValueError('invalid experimental path')
        path=root/name
        if any(p.is_symlink() for p in (path,*path.parents) if p!=root and p.is_relative_to(root)):
            raise ValueError('invalid experimental path')
        fd=pfs.open_nofollow_read(path, root=root)
        try:
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size>16*1024*1024:raise ValueError('invalid experimental file')
            with os.fdopen(fd,'rb',closefd=False) as stream:data=stream.read(16*1024*1024+1)
            total+=len(data)
            if total>64*1024*1024 or len(data)!=st.st_size or hashlib.sha256(data).hexdigest()!=digest:
                raise ValueError('experimental file mismatch')
            contents[name]=data
        finally:os.close(fd)
    try:manifest=json.loads(contents['manifest.json'])
    except (ValueError,UnicodeError):raise ValueError('invalid experimental manifest') from None
    if not isinstance(manifest,dict) or manifest.get('package_type')!='plugin' or manifest.get('id')!=ident:
        raise ValueError('experimental identity mismatch')
    return contents
