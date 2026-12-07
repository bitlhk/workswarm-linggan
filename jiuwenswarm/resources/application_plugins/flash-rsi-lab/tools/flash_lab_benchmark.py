"""Stage only host-registered provisional benchmark candidates, never certify them."""
import hashlib
import json
import os
import re
import stat
from pathlib import Path

from flash_lab_models import LabError
from runtime_capture_binding import _read_private
from vendor_compat import load_platform_fs


def _read(root,submission,prompt,rubric_sha):
    if not isinstance(submission,str) or re.fullmatch(r'material_[A-Za-z0-9_-]+',submission) is None:
        raise LabError('BENCHMARK_INVALID','材料编号无效')
    try:
        data=_read_private(Path(root),f'benchmark-candidates/{submission}/sample.json',4*1024*1024)
    except FileNotFoundError:
        return None,None
    except (OSError,ValueError):raise LabError('BENCHMARK_INVALID','基准候选不可读取') from None
    return _validate(data,prompt,rubric_sha),data


def _validate(data,prompt,rubric_sha):
    if not isinstance(data,bytes) or not 0<len(data)<=4*1024*1024:
        raise LabError('BENCHMARK_INVALID','基准候选不可读取')
    try:
        sample=json.loads(data)
        fields={'schema','request','facts','denominator','pending_count','denominator_status','independence_status','source_authenticity_status','official_ready','sha256'}
        if not isinstance(sample,dict) or set(sample)!=fields or sample['schema']!='workswarm.rsi-known-sample.poc.v1':raise ValueError()
        request=sample['request']
        if (not isinstance(request,dict) or not isinstance(prompt,str) or not isinstance(rubric_sha,str)
                or request.get('task_sha256')!=hashlib.sha256(prompt.encode()).hexdigest()
                or request.get('rubric_sha256')!=rubric_sha or not isinstance(request.get('subject'),str)
                or not request['subject'] or request['subject'] not in prompt or sample['official_ready'] is not False
                or sample['denominator_status']!='provisional' or sample['independence_status']!='unverified'
                or sample['source_authenticity_status']!='unverified' or not isinstance(sample['facts'],list)
                or type(sample['denominator']) is not int or sample['denominator']!=sum(isinstance(x,dict) and x.get('applicability')=='applicable' for x in sample['facts'])
                or type(sample['pending_count']) is not int or sample['pending_count']!=sum(isinstance(x,dict) and x.get('applicability')=='pending' for x in sample['facts'])):
            raise ValueError()
        body={k:v for k,v in sample.items() if k!='sha256'}
        digest=hashlib.sha256(json.dumps(body,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
        if digest!=sample['sha256']:raise ValueError()
        return {'sha256':hashlib.sha256(data).hexdigest(),'sample_sha256':digest,
                'denominator':sample['denominator'],'denominator_status':'provisional',
                'independence_status':'unverified','source_authenticity_status':'unverified','official_ready':False}
    except (ValueError,TypeError,UnicodeError,KeyError):
        raise LabError('BENCHMARK_INVALID','基准候选与任务或量表不匹配') from None


def inspect_candidate(root,submission,prompt,rubric_sha):
    return _read(root,submission,prompt,rubric_sha)[0]


def _private_dir(parent,name):
    pfs = load_platform_fs()
    if isinstance(parent, Path):
        target = parent / name
        target.mkdir(mode=0o700, exist_ok=True)
        if not pfs.is_private_dir(target, allow_root=parent):
            raise ValueError('private directory required')
        return target
    try:os.mkdir(name,0o700,dir_fd=parent)
    except FileExistsError:pass
    fd=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent)
    st=os.fstat(fd)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)&0o077:
        os.close(fd);raise ValueError('private directory required')
    return fd


def register_generated_candidate(root,submission,prompt,rubric_sha,data):
    """Register one generated provisional sample; existing bytes are immutable."""
    pfs = load_platform_fs()
    if not isinstance(submission,str) or re.fullmatch(r'material_[A-Za-z0-9_-]+',submission) is None:
        raise LabError('BENCHMARK_INVALID','材料编号无效')
    candidate=_validate(data,prompt,rubric_sha)
    if pfs.is_windows() or not hasattr(os, 'O_DIRECTORY') or not hasattr(os, 'O_NOFOLLOW'):
        try:
            cur = Path(root)
            for name in ('benchmark-candidates', submission):
                cur = _private_dir(cur, name)
            target = cur / 'sample.json'
            if target.exists():
                existing, _ = _read(root, submission, prompt, rubric_sha)
                if existing != candidate:
                    raise LabError('BENCHMARK_CHANGED', '已有基准候选不可覆盖')
                return candidate
            temp = cur / ('.sample-' + os.urandom(16).hex())
            fd = pfs.open_private_create_excl(temp)
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                if target.exists():
                    existing, _ = _read(root, submission, prompt, rubric_sha)
                    if existing != candidate:
                        raise LabError('BENCHMARK_CHANGED', '已有基准候选不可覆盖')
                else:
                    pfs._replace_with_retry(temp, target)
            finally:
                if temp.exists():
                    try:
                        temp.unlink()
                    except OSError:
                        pass
            return candidate
        except LabError:
            raise
        except (OSError, ValueError):
            raise LabError('BENCHMARK_INVALID', '基准候选无法安全登记') from None
    descriptors=[];temp_name=None
    try:
        descriptors.append(os.open(Path(root),os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW))
        for name in ('benchmark-candidates',submission):descriptors.append(_private_dir(descriptors[-1],name))
        parent=descriptors[-1];temp_name='.sample-'+os.urandom(16).hex()
        fd=os.open(temp_name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=parent)
        with os.fdopen(fd,'wb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
        try:os.link(temp_name,'sample.json',src_dir_fd=parent,dst_dir_fd=parent,follow_symlinks=False)
        except FileExistsError:
            existing,_=_read(root,submission,prompt,rubric_sha)
            if existing!=candidate:raise LabError('BENCHMARK_CHANGED','已有基准候选不可覆盖')
        return candidate
    except (OSError,ValueError):raise LabError('BENCHMARK_INVALID','基准候选无法安全登记') from None
    finally:
        if temp_name is not None and descriptors:
            try:os.unlink(temp_name,dir_fd=descriptors[-1])
            except OSError:pass
        for fd in reversed(descriptors):os.close(fd)


def stage_candidate(root,run_root,submission,expected,prompt,rubric_sha):
    pfs = load_platform_fs()
    candidate,data=_read(root,submission,prompt,rubric_sha)
    if candidate is None or candidate!=expected:
        raise LabError('BENCHMARK_CHANGED','基准候选在预览后发生变化')
    run_root=Path(run_root);inputs=run_root/'inputs'
    inputs.mkdir(mode=0o700,exist_ok=False)
    fd=pfs.open_private_create_excl(inputs/'known-sample.json')
    with os.fdopen(fd,'wb') as stream:stream.write(data)
    return {'relative_path':'inputs/known-sample.json','sha256':candidate['sha256']}
