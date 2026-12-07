"""Read and install a hash-bound full plugin inside a fresh native data directory."""
import hashlib
import importlib.util
import json
import os
import re
import stat
import sys
from pathlib import Path, PurePosixPath


def _platform_fs():
    mod = sys.modules.get("_flashrsi_runtime_platform_fs")
    if mod is not None:
        return mod
    plugin_root = Path(__file__).resolve().parents[4]
    target = plugin_root / "runtime" / "platform_fs.py"
    spec = importlib.util.spec_from_file_location("_flashrsi_runtime_platform_fs", target)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load platform_fs from {target}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_flashrsi_runtime_platform_fs"] = mod
    spec.loader.exec_module(mod)
    return mod


def _is_runtime_cache(rel: Path) -> bool:
    return (
        '__pycache__' in rel.parts
        or '.pytest_cache' in rel.parts
        or rel.name == '.DS_Store'
        or rel.suffix.lower() in ('.pyc', '.pyo')
    )


def read_frozen_plugin(spec, call_root):
    pfs = _platform_fs()
    if not isinstance(spec,dict) or set(spec)!={'id','version','path','files'}:raise ValueError('invalid task plugin')
    ident=spec['id'];root=Path(spec['path']);base=Path(call_root)
    if (not isinstance(ident,str) or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}',ident) is None
        or not isinstance(spec['version'],str) or not spec['version'] or not root.is_absolute()
        or root.is_symlink() or root.resolve()!=base.resolve()/'task-plugin'):
        raise ValueError('invalid task plugin location')
    if not pfs.is_private_dir(root, allow_root=base):
        raise ValueError('task plugin must be private')
    files=spec['files']
    if not isinstance(files,dict) or not files or len(files)>2000 or 'manifest.json' not in files:raise ValueError('invalid task plugin files')
    entries=list(root.rglob('*'))
    if any(p.is_symlink() for p in entries) or {p.relative_to(root).as_posix() for p in entries if p.is_file() and not _is_runtime_cache(p.relative_to(root))}!=set(files):raise ValueError('task plugin file set mismatch')
    output={};total=0
    for name,entry in files.items():
        if (not isinstance(name,str) or not name or '\\' in name or PurePosixPath(name).is_absolute()
            or any(p in ('','.','..') for p in name.split('/')) or not isinstance(entry,dict)
            or set(entry)!={'sha256','executable'} or type(entry['executable']) is not bool
            or not isinstance(entry['sha256'],str) or re.fullmatch(r'[a-f0-9]{64}',entry['sha256']) is None):raise ValueError('invalid task plugin file')
        path=root/name
        fd=pfs.open_nofollow_read(path, root=root)
        try:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size>16*1024*1024 or pfs.is_executable_mode(path, info.st_mode)!=entry['executable']:raise ValueError('invalid task plugin mode')
            with os.fdopen(fd,'rb',closefd=False) as stream:data=stream.read(16*1024*1024+1)
        finally:os.close(fd)
        total+=len(data)
        if total>64*1024*1024 or len(data)!=info.st_size or hashlib.sha256(data).hexdigest()!=entry['sha256']:raise ValueError('task plugin file mismatch')
        output[name]=data
    meta=json.loads(output['manifest.json'])
    if not isinstance(meta,dict) or meta.get('package_type')!='plugin' or meta.get('id')!=ident or meta.get('version')!=spec['version']:raise ValueError('task plugin identity mismatch')
    return output


def install_frozen_plugin(workspace,spec,call_root):
    pfs = _platform_fs()
    from jiuwenswarm.common.utils import get_user_workspace_dir
    from jiuwenswarm.server.runtime.extension_package_manager import get_local_root,install_plugin_package
    root=Path(workspace)
    if not root.is_absolute() or root.is_symlink() or root.resolve()!=Path(get_user_workspace_dir()).resolve():raise ValueError('invalid isolated native workspace')
    contents=read_frozen_plugin(spec,call_root)
    shelf=get_local_root('plugin_packages')
    if not shelf.resolve().is_relative_to(root.resolve()):raise ValueError('plugin shelf outside native workspace')
    shelf.mkdir(mode=0o700,parents=True,exist_ok=True);target=shelf/spec['id'];os.mkdir(target,0o700)
    for name,data in sorted(contents.items()):
        path=target/name;path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        fd=pfs.open_private_create_excl(path, executable=bool(spec['files'][name]['executable']))
        with os.fdopen(fd,'wb') as stream:stream.write(data)
    install_plugin_package({'id':spec['id']})
    installed=list(target.rglob('*'))
    if any(p.is_symlink() for p in installed) or {p.relative_to(target).as_posix() for p in installed if p.is_file() and not _is_runtime_cache(p.relative_to(target))}!=set(spec['files']):
        raise ValueError('installed task plugin file set changed')
    for name,expected in spec['files'].items():
        path=target/name;data=path.read_bytes();info=path.stat()
        if hashlib.sha256(data).hexdigest()!=expected['sha256'] or pfs.is_executable_mode(path, info.st_mode)!=expected['executable']:
            raise ValueError('installed task plugin file changed')
    data_dir=Path(os.environ['JIUWENSWARM_DATA_DIR']).resolve()
    if not target.resolve().is_relative_to(data_dir):raise ValueError('installed plugin outside native data')
    return {'id':spec['id'],'version':spec['version'],'files':spec['files'],'status':'registered',
            'installed_relative_path':target.resolve().relative_to(data_dir).as_posix()}
