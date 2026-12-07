"""Materialize one full frozen plugin for a target invocation."""
from __future__ import annotations
import hashlib
import os
import shutil
from pathlib import Path
from ._platform_compat import platform_fs as _platform_fs
from .contracts import InputError,SourceManifest
from .snapshots import _manifest


def materialize_task_plugin(environment,baseline,candidate,destination,*,editable):
    try:
        if not isinstance(baseline,SourceManifest) or not isinstance(candidate,SourceManifest):raise ValueError()
        base=Path(baseline.root_ref);src=Path(candidate.root_ref)
        if any(p.is_symlink() for root in (base,src) for p in root.rglob('*')):raise ValueError()
        if _manifest(base).digest!=baseline.digest or _manifest(src).digest!=candidate.digest:raise ValueError()
        before,after=baseline.by_path,candidate.by_path
        if set(before)!=set(after):raise ValueError()
        changed={p for p in before if (before[p].sha256,before[p].size,before[p].executable)!=(after[p].sha256,after[p].size,after[p].executable)}
        if not changed.issubset(set(editable)):raise ValueError()
        skills=environment['skills'];plugin=environment['plugins'][0]
        allowed=tuple('skills/'+s+'/' for s in skills)
        if any(not p.startswith(allowed) for p in changed):raise ValueError()
        plugin_files={p[len('plugin_snapshot/'):]:v for p,v in before.items() if p.startswith('plugin_snapshot/')}
        if not plugin_files or 'manifest.json' not in plugin_files:raise ValueError()
        dest=Path(destination)
        if not dest.is_absolute() or dest.exists():raise ValueError()
        os.mkdir(dest,0o700);listing={}
        try:
            for name,item in sorted(plugin_files.items()):
                mapped=name if name.startswith(allowed) else None
                if mapped and mapped not in before:raise ValueError()
                if mapped and (base/mapped).read_bytes()!=(base/'plugin_snapshot'/name).read_bytes():raise ValueError()
                source=(src/mapped) if mapped else (base/'plugin_snapshot'/name)
                info=after[mapped] if mapped else item
                data=source.read_bytes()
                if len(data)!=info.size or hashlib.sha256(data).hexdigest()!=info.sha256:raise ValueError()
                target=dest/name;target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                fd=_platform_fs.open_private_create_excl(target,executable=bool(info.executable))
                with os.fdopen(fd,'wb') as stream:stream.write(data)
                listing[name]={'sha256':info.sha256,'executable':info.executable}
        except BaseException:
            _platform_fs.rmtree_robust(dest,ignore_errors=True);raise
        return {'id':plugin['id'],'version':plugin['version'],'path':str(dest),'files':listing}
    except (OSError,ValueError,KeyError,TypeError):
        raise InputError('EXECUTION_ENVIRONMENT_INVALID','冻结插件与候选源不一致') from None
