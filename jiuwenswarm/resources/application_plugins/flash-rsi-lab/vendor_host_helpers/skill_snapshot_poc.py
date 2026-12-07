"""Unwired opt-in Skill-only snapshot experiment; not a trusted replay mechanism.

It does not classify credentials, establish OS isolation or prove historical
identity. Callers must not use it as production evidence or a gate input.
"""
from __future__ import annotations

import json
import hashlib
import os
import shutil
import stat
import tempfile
from pathlib import Path, PurePosixPath

_ALLOWED = {'avatar','category','default_init_input','description','display_description',
            'display_name','id','mcps','name','package_type','prompt_sections','quick_inputs','skills','source','tags','tools','version'}
_SKIP_DIR_NAMES = frozenset({'__pycache__', '.pytest_cache'})
_SKIP_FILE_NAMES = frozenset({'.DS_Store'})
_SKIP_FILE_SUFFIXES = frozenset({'.pyc', '.pyo'})


class SkillSnapshot:
    def __init__(self, path: Path):
        self.path = path

    def close(self) -> None:
        try:
            shutil.rmtree(self.path)
        except FileNotFoundError:
            pass


def export_request_snapshot_experiment(snapshot, *, session_id, request_id, destination, allowed_files):
    """Test-only request package. Caller must classify every byte; no provenance claim."""
    if not all(isinstance(v,str) and v.strip() for v in (session_id,request_id)):
        raise ValueError('request identity required')
    if not isinstance(snapshot,SkillSnapshot) or not isinstance(allowed_files,set) or not allowed_files:
        raise ValueError('explicit file classification required')
    root=snapshot.path
    actual={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() and not p.is_symlink()}
    if any(p.is_symlink() for p in root.rglob('*')) or actual != allowed_files:
        raise ValueError('incomplete file classification')
    bundle=snapshot_skill_only(root,Path(destination))
    try:
        files={}
        for relative in sorted(actual):
            path=bundle.path/relative
            data=path.read_bytes()
            files[relative]={'sha256':hashlib.sha256(data).hexdigest(),'size':len(data)}
        staging=bundle.path.with_name(bundle.path.name+'-bundle')
        os.mkdir(staging,0o700)
        try:
            os.rename(bundle.path,staging/'files')
            manifest={'schema':'workswarm.rsi-skill-snapshot-experiment.v1','session_id':session_id,
                      'request_id':request_id,'status':'partial_untrusted','files':files}
            from runtime.platform_fs import open_private_create_excl
            fd=open_private_create_excl(staging/'manifest.json')
            with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as stream:json.dump(manifest,stream,ensure_ascii=False,sort_keys=True)
            return SkillSnapshot(staging)
        except BaseException:
            shutil.rmtree(staging,ignore_errors=True)
            raise
    except BaseException:
        bundle.close()
        raise


def verify_request_snapshot_experiment(path, *, session_id, request_id):
    """Check identity and bytes, never authenticity, completeness or replay equivalence."""
    root=Path(path)
    try:
        if root.is_symlink() or not root.is_dir() or (root/'manifest.json').is_symlink():raise ValueError('invalid package')
        doc=json.loads((root/'manifest.json').read_text(encoding='utf-8'))
        if (not isinstance(doc,dict) or set(doc)!={'schema','session_id','request_id','status','files'}
                or doc['schema']!='workswarm.rsi-skill-snapshot-experiment.v1' or doc['status']!='partial_untrusted'
                or doc['session_id']!=session_id or doc['request_id']!=request_id or not isinstance(doc['files'],dict)):
            raise ValueError('package identity mismatch')
        base=root/'files'
        if base.is_symlink() or not base.is_dir():raise ValueError('invalid files')
        paths=list(base.rglob('*'))
        if any(p.is_symlink() for p in paths):raise ValueError('symlink')
        actual={p.relative_to(base).as_posix() for p in paths if p.is_file()}
        if actual!=set(doc['files']):raise ValueError('file set mismatch')
        for relative,entry in doc['files'].items():
            p=PurePosixPath(relative)
            if p.is_absolute() or '\\' in relative or any(x in ('','.','..') for x in relative.split('/')) or not isinstance(entry,dict) or set(entry)!={'sha256','size'}:raise ValueError('bad file entry')
            data=(base/relative).read_bytes()
            if len(data)!=entry['size'] or hashlib.sha256(data).hexdigest()!=entry['sha256']:raise ValueError('file changed')
        return doc
    except (OSError,ValueError,TypeError,KeyError):
        raise ValueError('unverifiable request snapshot') from None


def export_bound_skill_experiment(request, adapter, requested):
    """Opt-in test-only exporter; no claim that supplied file classification is trusted."""
    export_root=os.environ.get('WORKSWARM_RSI_SKILL_SNAPSHOT_EXPORT_POC_DIR')
    allow_raw=os.environ.get('WORKSWARM_RSI_SKILL_SNAPSHOT_EXPORT_ALLOWLIST_JSON')
    if not export_root or not allow_raw:
        return None
    try:
        if not isinstance(requested,list) or len(requested)!=1 or not all(isinstance(v,str) and v for v in (request.session_id,request.request_id)):
            return None
        name=requested[0]
        snapshots=adapter._skill_snapshot_poc
        if set(snapshots)!={name} or set(adapter._loaded_plugins)!={name}:
            return None
        snap=snapshots[name];record,version=adapter._loaded_plugins[name]
        if getattr(record,'source_uri',None)!=str(snap.path/'manifest.json'):
            return None
        manifest=json.loads((snap.path/'manifest.json').read_text(encoding='utf-8-sig'))
        if manifest.get('id')!=name or str(manifest.get('version','')).strip()!=version:
            return None
        allowed=json.loads(allow_raw)
        if not isinstance(allowed,list) or not allowed or not all(isinstance(item,str) for item in allowed) or len(set(allowed))!=len(allowed):
            return None
        root=Path(export_root)
        if not root.is_absolute() or any(p.is_symlink() for p in (root,*root.parents)):
            return None
        from runtime.platform_fs import is_private_dir
        root.mkdir(mode=0o700,parents=True,exist_ok=True)
        if not is_private_dir(root):return None
        session=root/hashlib.sha256(request.session_id.encode()).hexdigest()
        session.mkdir(mode=0o700,exist_ok=True)
        if session.is_symlink() or not is_private_dir(session):return None
        destination=session/hashlib.sha256(request.request_id.encode()).hexdigest()
        try:destination.mkdir(mode=0o700)
        except FileExistsError:return None
        try:
            bundle=export_request_snapshot_experiment(snap,session_id=request.session_id,request_id=request.request_id,destination=destination,allowed_files=set(allowed))
            return bundle.path
        except BaseException:
            shutil.rmtree(destination,ignore_errors=True)
            raise
    except Exception:
        return None


def snapshot_skill_only(source: Path, private_root: Path, *, known_secrets=None) -> SkillSnapshot:
    """Copy a narrowly supported source to an owner-only disposable tree."""
    source, private_root = Path(source), Path(private_root)
    if source.is_symlink() or not source.is_dir() or not private_root.is_absolute():
        raise ValueError('unsupported source')
    if any(parent.is_symlink() for parent in (private_root, *private_root.parents)):
        raise ValueError('private root has symlink ancestor')
    if private_root.resolve().is_relative_to(source.resolve()):
        raise ValueError('snapshot destination is inside source')
    from runtime.platform_fs import is_private_dir, open_nofollow_read, open_private_create_excl
    private_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not is_private_dir(private_root):
        raise ValueError('private root required')
    destination=Path(tempfile.mkdtemp(prefix='snapshot-',dir=private_root))
    try:
        total=0; count=0; dirs_seen=[]; files_seen=[]
        def walk_error(error): raise error
        for directory, dirs, names in os.walk(source,followlinks=False,onerror=walk_error):
            parent=Path(directory); st=parent.stat(follow_symlinks=False)
            if not stat.S_ISDIR(st.st_mode): raise ValueError('unsupported directory')
            dirs_seen.append((parent,st.st_ino,st.st_mtime_ns))
            dirs[:] = [name for name in dirs if name not in _SKIP_DIR_NAMES]
            for name in dirs:
                if (parent/name).is_symlink(): raise ValueError('symlink')
                target=destination/(parent/name).relative_to(source);target.mkdir(mode=0o700,parents=True,exist_ok=True)
            for name in names:
                path=parent/name
                if name in _SKIP_FILE_NAMES or path.suffix.lower() in _SKIP_FILE_SUFFIXES:
                    continue
                if name == '.env' or name.startswith('.env.') or path.suffix.lower() in {'.pem','.key','.p12','.pfx'}:
                    raise ValueError('unsupported sensitive file')
                if path.is_symlink(): raise ValueError('symlink')
                fd=open_nofollow_read(path, root=source)
                try:
                    before=os.fstat(fd)
                    if not stat.S_ISREG(before.st_mode) or before.st_size>16*1024*1024: raise ValueError('unsupported file')
                    total+=before.st_size;count+=1
                    if total>64*1024*1024 or count>2000: raise ValueError('size limit')
                    with os.fdopen(fd,'rb',closefd=False) as stream: data=stream.read(16*1024*1024+1)
                    after=os.fstat(fd)
                    if len(data)!=before.st_size or (before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns):raise ValueError('source changed')
                    files_seen.append((path,before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns))
                finally: os.close(fd)
                if known_secrets is not None:
                    from vendor_host_helpers.rsi_capture_export_policy import classify_export
                    if classify_export(path.relative_to(source).as_posix(),data,known_secrets=known_secrets)!='eligible_unverified':
                        raise ValueError('unsupported or sensitive snapshot content')
                target=destination/path.relative_to(source);target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                dst=open_private_create_excl(target)
                with os.fdopen(dst,'wb') as stream:stream.write(data)
        if any((d.stat(follow_symlinks=False).st_ino,d.stat(follow_symlinks=False).st_mtime_ns)!=(ino,mtime) for d,ino,mtime in dirs_seen):raise ValueError('source changed')
        for path,dev,ino,size,mtime,ctime in files_seen:
            current=path.stat(follow_symlinks=False)
            if not stat.S_ISREG(current.st_mode) or (current.st_dev,current.st_ino,current.st_size,current.st_mtime_ns,current.st_ctime_ns)!=(dev,ino,size,mtime,ctime):raise ValueError('source changed')
        manifest=json.loads((destination/'manifest.json').read_text(encoding='utf-8-sig'))
        if not isinstance(manifest,dict) or set(manifest)-_ALLOWED or manifest.get('package_type')!='plugin': raise ValueError('not skill-only')
        prompt_sections = manifest.get('prompt_sections')
        if prompt_sections is not None:
            if not isinstance(prompt_sections, list) or any(not isinstance(item, dict) for item in prompt_sections):
                raise ValueError('unsupported prompt_sections')
        mcps = manifest.get('mcps')
        if mcps is not None:
            if not isinstance(mcps, list):
                raise ValueError('unsupported mcps')
            for item in mcps:
                if not isinstance(item, dict) or 'command' in item or 'args' in item:
                    raise ValueError('unsupported mcp entry')
                for path_key in ('file', 'dir'):
                    if path_key in item:
                        raw_p = item[path_key]
                        if not isinstance(raw_p, str) or '\\' in raw_p or PurePosixPath(raw_p).is_absolute() or '..' in PurePosixPath(raw_p).parts:
                            raise ValueError('invalid mcp path')
        tools = manifest.get('tools')
        if tools is not None:
            if not isinstance(tools, list):
                raise ValueError('unsupported tools')
            for item in tools:
                if not isinstance(item, dict):
                    raise ValueError('unsupported tool entry')
                for path_key in ('file', 'dir'):
                    if path_key in item:
                        raw_p = item[path_key]
                        if not isinstance(raw_p, str) or not raw_p or '\\' in raw_p or PurePosixPath(raw_p).is_absolute() or '..' in PurePosixPath(raw_p).parts:
                            raise ValueError('invalid tool path')
                        if path_key == 'file' and not (destination / raw_p).is_file():
                            raise ValueError('tool file missing')
                        if path_key == 'dir' and not (destination / raw_p).is_dir():
                            raise ValueError('tool dir missing')
        skills=manifest.get('skills')
        if not isinstance(skills,list) or not skills:raise ValueError('skills missing')
        for skill in skills:
            if not isinstance(skill,dict) or set(skill)-{'dir','mode'}:raise ValueError('unsupported skill')
            name=skill.get('dir')
            if not isinstance(name,str) or not name or '\\' in name or PurePosixPath(name).is_absolute() or '..' in PurePosixPath(name).parts:raise ValueError('invalid skill path')
            if not (destination/name/'SKILL.md').is_file():raise ValueError('skill missing')
        return SkillSnapshot(destination)
    except Exception:
        shutil.rmtree(destination,ignore_errors=True)
        raise
