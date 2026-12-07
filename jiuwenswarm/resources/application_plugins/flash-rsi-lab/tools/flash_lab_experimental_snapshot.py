"""Inspect experimental snapshot bytes; never establish provenance/equivalence."""
import hashlib
import json
import re
import os
import shutil
import stat
import tempfile
from pathlib import Path, PurePosixPath

from runtime_capture_binding import _read_private
from vendor_compat import load_platform_fs


def _read_request_snapshot(root, relative, *, session_id, request_id, expected_digest):
    try:
        if (not isinstance(relative,str) or not relative or '\\' in relative
                or PurePosixPath(relative).is_absolute() or any(x in ('','.','..') for x in relative.split('/'))
                or not isinstance(expected_digest,str) or re.fullmatch(r'[a-f0-9]{64}',expected_digest) is None):
            raise ValueError('invalid diagnostic input')
        doc=json.loads(_read_private(Path(root),relative+'/manifest.json'))
        if (not isinstance(doc,dict) or set(doc)!={'schema','session_id','request_id','status','files'}
                or doc['schema']!='workswarm.rsi-skill-snapshot-experiment.v1'
                or doc['session_id']!=session_id or doc['request_id']!=request_id
                or doc['status']!='partial_untrusted' or not isinstance(doc['files'],dict)
                or not 0<len(doc['files'])<=2000 or 'manifest.json' not in doc['files']):
            raise ValueError('unbound snapshot')
        base=Path(root)/relative/'files'
        paths=list(base.rglob('*'))
        if (not base.is_dir() or base.is_symlink() or any(p.is_symlink() for p in paths)
                or {p.relative_to(base).as_posix() for p in paths if p.is_file()}!=set(doc['files'])):
            raise ValueError('file set changed')
        entries=[]; plugin=None; total=0; payload={}
        for path,metadata in sorted(doc['files'].items()):
            if (not isinstance(path,str) or not path or '\\' in path or PurePosixPath(path).is_absolute()
                    or any(x in ('','.','..') for x in path.split('/')) or not isinstance(metadata,dict)
                    or set(metadata)!={'sha256','size'} or not isinstance(metadata['sha256'],str)
                    or re.fullmatch(r'[a-f0-9]{64}',metadata['sha256']) is None
                    or type(metadata['size']) is not int or not 0<=metadata['size']<=16*1024*1024):
                raise ValueError('invalid entry')
            total+=metadata['size']
            if total>64*1024*1024: raise ValueError('budget exceeded')
            data=_read_private(Path(root),relative+'/files/'+path,16*1024*1024)
            if len(data)!=metadata['size'] or hashlib.sha256(data).hexdigest()!=metadata['sha256']:
                raise ValueError('file identity mismatch')
            payload[path]=data
            if path=='manifest.json': plugin=json.loads(data)
            entries.append({'path':path,'size':len(data),'sha256':metadata['sha256']})
        if (not isinstance(plugin,dict) or plugin.get('package_type')!='plugin'
                or not isinstance(plugin.get('id'),str) or not plugin['id']
                or not isinstance(plugin.get('version'),str) or not plugin['version']):
            raise ValueError('plugin identity unavailable')
        aggregate=[{'id':plugin['id'],'version':plugin['version'],'files':entries}]
        digest=hashlib.sha256(json.dumps(aggregate,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        if digest != expected_digest: raise ValueError('host digest mismatch')
        return ({'status':'partial_untrusted','plugin_id':plugin['id'],'version':plugin['version'],
                'file_count':len(entries),'sha256':digest}, payload)
    except (OSError,ValueError,TypeError,KeyError,UnicodeError):
        raise ValueError('unverifiable experimental snapshot') from None


def inspect_request_snapshot(root, relative, *, session_id, request_id, expected_digest):
    return _read_request_snapshot(root, relative, session_id=session_id, request_id=request_id,
                                  expected_digest=expected_digest)[0]


def materialize_request_snapshot(root, relative, destination, *, session_id, request_id, expected_digest):
    """Materialize verified bytes privately; this is not provenance or replay proof.

    The caller must independently establish the source of expected_digest and the
    safety of all captured plugin bytes before invoking this experimental API.
    """
    info, payload = _read_request_snapshot(root, relative, session_id=session_id,
                                           request_id=request_id, expected_digest=expected_digest)
    pfs = load_platform_fs()
    destination=Path(destination)
    try:
        if not destination.is_absolute() or not pfs.is_private_dir(destination):
            raise ValueError('private destination required')
        target=Path(tempfile.mkdtemp(prefix='rsi-plugin-',dir=destination))
        try:
            for path,data in payload.items():
                file_path=target/path
                file_path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                fd=pfs.open_private_create_excl(file_path)
                with os.fdopen(fd,'wb') as stream: stream.write(data)
            return {**info,'path':str(target)}
        except BaseException:
            pfs.rmtree_robust(target,ignore_errors=True)
            raise
    except (OSError,ValueError,TypeError):
        raise ValueError('cannot materialize experimental snapshot') from None
