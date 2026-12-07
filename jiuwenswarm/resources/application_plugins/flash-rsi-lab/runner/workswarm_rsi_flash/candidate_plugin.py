"""Experimental single-Skill candidate mapping, not an equivalence proof."""
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

from .contracts import InputError, SourceManifest
from .snapshots import _manifest, _normalize_relative, _parse_patch
from ._platform_compat import platform_fs


def _fail():
    raise InputError('EXPERIMENTAL_PLUGIN_INVALID','候选插件文件、补丁或版本映射不可验证')


def materialize_candidate_plugin(baseline, candidate, patch, mapping, destination, *, expected_snapshot_sha256=None):
    """Copy a verified mapped candidate. The producer/source remains untrusted."""
    try:
        if not isinstance(baseline,SourceManifest) or not isinstance(candidate,SourceManifest) or not isinstance(mapping,dict):_fail()
        base=Path(baseline.root_ref);target=Path(candidate.root_ref)
        for root,manifest in ((base,baseline),(target,candidate)):
            if not root.is_dir() or any(p.is_symlink() for p in root.rglob('*')) or _manifest(root).digest!=manifest.digest:_fail()
        runtime=_normalize_relative(mapping['runtime_path']);plugin_path=_normalize_relative(mapping['plugin_path'])
        if not runtime.startswith('skills/') or not runtime.endswith('/SKILL.md') or not plugin_path.endswith('/SKILL.md'):_fail()
        if runtime.split('/')[-2]!=plugin_path.split('/')[-2]:_fail()
        old=baseline.by_path;new=candidate.by_path
        if set(old)!=set(new) or runtime not in old or 'plugin_snapshot/'+plugin_path not in old:_fail()
        changed={name for name in old if (old[name].sha256,old[name].size,old[name].executable)!=(new[name].sha256,new[name].size,new[name].executable)}
        if changed!={runtime} or old[runtime].executable!=new[runtime].executable:_fail()
        original=(base/runtime).read_bytes()
        if original!=(base/'plugin_snapshot'/plugin_path).read_bytes():_fail()
        # Every file in the runtime skill was copied from that exact plugin.
        skill_prefix=plugin_path.rsplit('/',1)[0]+'/'; runtime_prefix=runtime.rsplit('/',1)[0]+'/'
        plugin_files={name[len('plugin_snapshot/'):]:item for name,item in old.items() if name.startswith('plugin_snapshot/')}
        source_skill={name[len(skill_prefix):]:item.sha256 for name,item in plugin_files.items() if name.startswith(skill_prefix)}
        runtime_skill={name[len(runtime_prefix):]:item.sha256 for name,item in old.items() if name.startswith(runtime_prefix)}
        if not source_skill or source_skill!=runtime_skill:_fail()
        text=original.decode('utf-8')
        for edit in _parse_patch(patch):
            if _normalize_relative(edit['path'])!=runtime or not edit['target'] or text.count(edit['target'])!=1:_fail()
            text=text.replace(edit['target'],edit['content'],1)
        if text.encode('utf-8')!=(target/runtime).read_bytes():_fail()
        meta=json.loads((base/'plugin_snapshot/manifest.json').read_bytes())
        ident=mapping['plugin_name']
        if not isinstance(ident,str) or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}',ident) is None or meta.get('id')!=ident or meta.get('package_type')!='plugin' or not isinstance(meta.get('version'),str) or not meta['version']:_fail()
        if any(meta.get(k) for k in ('tools','mcp','connectors','hooks','rails','agents','entrypoint','commands')):_fail()
        entries=[{'path':name,'size':item.size,'sha256':item.sha256} for name,item in sorted(plugin_files.items())]
        aggregate=hashlib.sha256(json.dumps([{'id':ident,'version':meta['version'],'files':entries}],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        if expected_snapshot_sha256 is not None and aggregate!=expected_snapshot_sha256:_fail()
        dest=Path(destination)
        if not dest.is_absolute() or dest.exists() or dest.is_symlink():_fail()
        os.mkdir(dest,0o700)
        try:
            listing={}
            for name in sorted(plugin_files):
                data=(target/runtime).read_bytes() if name==plugin_path else (base/'plugin_snapshot'/name).read_bytes()
                out=dest/name;out.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                fd=platform_fs.open_private_create_excl(out)
                with os.fdopen(fd,'wb') as stream:stream.write(data)
                listing[name]=hashlib.sha256(data).hexdigest()
        except BaseException:
            platform_fs.rmtree_robust(dest,ignore_errors=True);raise
        return {'status':'partial_untrusted','experimental_frozen_plugin':{'path':str(dest),'id':ident,'listing':listing},
                'source_snapshot_sha256':aggregate,
                'candidate_manifest_sha256':candidate.digest,'baseline_manifest_sha256':baseline.digest,
                'authorized_patch_sha256':hashlib.sha256(patch.encode()).hexdigest(),
                'skill_sha256':listing[plugin_path]}
    except InputError:raise
    except (OSError,KeyError,ValueError,TypeError,UnicodeError):_fail()
