"""Experimental materializer; this does not prove provenance or loading.

The caller must authenticate and classify the bytes. Not connected to the
production adapter or environment-equivalence gate.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path, PurePosixPath

_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}\Z')
_HASH = re.compile(r'[0-9a-f]{64}\Z')


def materialize_equipment(destination, *, kind, equipment_id, listing, contents):
    if kind not in ('plugin','agent_template') or not isinstance(equipment_id,str) or not _ID.fullmatch(equipment_id):
        raise ValueError('invalid equipment identity')
    if (not isinstance(listing,dict) or not isinstance(contents,dict) or not listing
            or len(listing)>2000 or set(listing)!=set(contents) or 'manifest.json' not in listing):
        raise ValueError('invalid equipment file list')
    total=0
    for name,digest in listing.items():
        if (not isinstance(name,str) or not name or '\\' in name or PurePosixPath(name).is_absolute()
                or any(part in ('','.','..') for part in name.split('/')) or not isinstance(digest,str)
                or not _HASH.fullmatch(digest) or not isinstance(contents[name],bytes)):
            raise ValueError('invalid equipment file')
        total+=len(contents[name])
        if len(contents[name])>16*1024*1024 or total>64*1024*1024 or hashlib.sha256(contents[name]).hexdigest()!=digest:
            raise ValueError('equipment file mismatch or limit exceeded')
    try: manifest=json.loads(contents['manifest.json'])
    except (ValueError,UnicodeError): raise ValueError('invalid equipment manifest') from None
    if (not isinstance(manifest,dict) or manifest.get('package_type')!=kind
            or (kind=='plugin' and manifest.get('id')!=equipment_id)
            or (kind=='agent_template' and (not isinstance(manifest.get('name'),str) or not manifest['name'].strip()))):
        raise ValueError('equipment manifest identity mismatch')
    dest=Path(destination)
    if not dest.is_absolute() or dest.name in ('','.','..'):
        raise ValueError('destination must be an absolute new directory')
    # Same-user concurrent mutation requires stronger OS isolation.
    for parent in (dest.parent,*dest.parent.parents):
        if parent.is_symlink() or not parent.is_dir():
            raise ValueError('invalid destination parent')
    try: os.mkdir(dest,0o700)
    except OSError: raise ValueError('destination unavailable') from None
    try:
        for name in sorted(contents):
            path=dest.joinpath(*name.split('/'))
            path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,'O_NOFOLLOW',0),0o600)
            with os.fdopen(fd,'wb') as stream: stream.write(contents[name])
    except Exception:
        shutil.rmtree(dest,ignore_errors=True)
        raise
    return {'kind':kind,'id':equipment_id,'file_count':len(contents),'files':dict(listing),
            'status':'materialized_unverified_source'}
