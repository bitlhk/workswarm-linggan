"""Conservative experimental export screening; eligibility is not a secrecy proof."""
from pathlib import PurePosixPath
import re
import io
import zipfile
import xml.etree.ElementTree as ET

_EXTENSIONS = {'.md', '.html', '.css', '.json', '.txt', '.py', '.mjs', '.js', '.yaml', '.yml'}
_SENSITIVE_NAME = re.compile(r'(?:^|[._-])(secret|credential|password|token|private[_-]?key)(?:[._-]|$)', re.I)
_SENSITIVE_KEY = re.compile(r'(?:^|[_-])(api[_-]?key|password|passwd|secret|token|authorization|credential|cookie)(?:$|[_-])', re.I)
_LITERAL = re.compile(r'''(?ix)
    (?:["']?(?:api[_-]?key|password|passwd|secret|access[_-]?token|refresh[_-]?token|credential)["']?[ \t]*(?::|=(?!=))[ \t]*["']?[ \t]*(?!\$\{|<|\{\{|\[|none\b|null\b|undefined\b|true\b|false\b|process\.env\b|os\.environ\b|os\.getenv\b)[^\s"',;}{]+)
    |(?:authorization[ \t]*:[ \t]*(?:bearer|basic)[ \t]+(?!\$\{)[^\s]+)
    |(?:-----BEGIN[ \t]+(?:[A-Z ]+[ \t]+)?PRIVATE KEY-----)
''')

try:
    from jiuwenswarm.common.model_config_validation import PLACEHOLDER_API_KEYS as _MODEL_PLACEHOLDER_API_KEYS
except ImportError:
    _MODEL_PLACEHOLDER_API_KEYS = frozenset({'sk-xxxxxxxxx'})

# WorkSwarm ships non-secret template placeholders (e.g. .env.template's API_KEY="sk-xxxxxxxxx")
# that also appear verbatim in runtime validation source code. Excluding those known placeholders
# prevents false positives when screening runtime trees while keeping every real secret blocked.
_PLACEHOLDER_SECRETS = frozenset({
    *(str(v).strip().lower() for v in _MODEL_PLACEHOLDER_API_KEYS if isinstance(v, str) and v.strip()),
    'your-api-key',
})


def collect_sensitive_values(config,environment,connectors):
    """Collect only known credential fields in memory; never log or serialize them."""
    values=set()
    def visit(value,key='',sensitive=False,allow_refs=False):
        if isinstance(value,dict):
            for k,v in value.items():visit(v,str(k),sensitive or str(k).lower() in ('custom_headers','auth_headers'),allow_refs)
        elif isinstance(value,(tuple,list)):
            for v in value:visit(v,key,sensitive,allow_refs)
        elif isinstance(value,str) and len(value)>=4 and (sensitive or _SENSITIVE_KEY.search(key)):
            # Config references identify where credentials are resolved; their
            # names/paths are not themselves credential values. Environment
            # entries and authorization headers remain values, never references.
            if allow_refs and not sensitive and ((key.lower().endswith('_env') and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}',value))
                    or (key.lower().endswith('_file') and (value.startswith('/') or value.startswith('~/')))):
                return
            if value.strip().lower() in _PLACEHOLDER_SECRETS:
                return
            if value.lower().startswith(('bearer ','basic ')):
                token=value.split(' ',1)[1]
                if token.strip().lower() in _PLACEHOLDER_SECRETS:
                    return
                values.add(value)
                values.add(token)
                return
            values.add(value)
    visit(config,allow_refs=True);visit(environment);visit(connectors,allow_refs=True)
    return tuple(sorted(values))


def read_host_sensitive_values():
    """Read available configured values into memory; no output or completeness claim."""
    import os
    from pathlib import Path
    from jiuwenswarm.common.config import get_config,get_default_models
    from jiuwenswarm.common.utils import get_workspace_dir
    config=get_config();models=get_default_models(config)
    root=Path(get_workspace_dir())/'mcp'/'credentials';connectors=[]
    if root.exists():
        if root.is_symlink() or not root.is_dir():raise ValueError('invalid credential source')
        paths=list(root.iterdir())
        if len(paths)>1000:raise ValueError('too many credential entries')
        from jiuwenswarm.server.runtime.mcp.credential import CredentialStore
        store=CredentialStore()
        for path in paths:
            if path.is_symlink() or path.suffix!='.json' or not path.is_file():raise ValueError('invalid credential entry')
            connectors.append(store.get_all(path.stem))
    return collect_sensitive_values([config,models],dict(os.environ),connectors)


def _xlsx_eligible(data,known_secrets):
    if known_secrets is None:return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            files=archive.infolist()
            if not 1<=len(files)<=1000 or len({x.filename for x in files})!=len(files):return False
            if '[Content_Types].xml' not in {x.filename for x in files} or 'xl/workbook.xml' not in {x.filename for x in files}:return False
            if sum(x.file_size for x in files)>64*1024*1024:return False
            for item in files:
                name=item.filename
                if (item.flag_bits & 1 or name.startswith('/') or '\\' in name or '..' in name.split('/')
                        or item.file_size>16*1024*1024 or (item.file_size>1024*1024 and item.file_size>max(item.compress_size,1)*200)
                        or name.lower().startswith(('xl/externallinks/','xl/embeddings/'))):return False
                if item.is_dir():continue
                if not (name.endswith('.xml') or name.endswith('.rels')):return False
                raw=archive.read(item)
                if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():return False
                element=ET.fromstring(raw)
                if any(str(v).lower()=='external' and str(k).lower().endswith('targetmode') for e in element.iter() for k,v in e.attrib.items()):return False
                text=raw.decode('utf-8-sig')+' '+''.join(element.itertext())
                if _LITERAL.search(text) or any(isinstance(secret,str) and len(secret)>=4 and secret in text for secret in known_secrets):return False
        return True
    except (ValueError,zipfile.BadZipFile,RuntimeError,UnicodeError,ET.ParseError,OverflowError):
        return False


def classify_export(relative_path, data, *, known_secrets=None):
    """Return only eligible_unverified or unknown; never emit file contents."""
    if not isinstance(relative_path,str) or not isinstance(data,bytes) or not relative_path or '\\' in relative_path:
        return 'unknown'
    parts=relative_path.split('/')
    if any(p in ('','.','..') for p in parts) or PurePosixPath(relative_path).is_absolute():
        return 'unknown'
    name=parts[-1]
    extension=PurePosixPath(name).suffix.lower()
    if name.startswith('.env') or _SENSITIVE_NAME.search(name) or extension not in _EXTENSIONS|{'.xlsx'}:
        return 'unknown'
    if len(data)>16*1024*1024:
        return 'unknown'
    if extension=='.xlsx':
        return 'eligible_unverified' if _xlsx_eligible(data,known_secrets) else 'unknown'
    if b'\x00' in data:return 'unknown'
    try:
        text=data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return 'unknown'
    return 'unknown' if _LITERAL.search(text) or (known_secrets is not None and any(isinstance(secret,str) and len(secret)>=4 and secret in text for secret in known_secrets)) else 'eligible_unverified'
