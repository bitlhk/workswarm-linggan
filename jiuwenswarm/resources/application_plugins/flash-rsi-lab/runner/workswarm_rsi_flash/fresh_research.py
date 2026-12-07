"""Host-controlled preparation of one independent sample for a fresh run."""
import asyncio
import hashlib
import json
import os
import signal
import subprocess
import sys
from datetime import datetime,timezone
from pathlib import Path, PureWindowsPath
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError

from ._platform_compat import platform_proc as _platform_proc
from .sample_manifest import prepare_known_sample_read


def _is_abs_path(value: str) -> bool:
    return isinstance(value, str) and bool(value) and (
        Path(value).is_absolute() or PureWindowsPath(value).is_absolute()
    )


def _runtime_roots(python):
    if _platform_proc.is_frozen_executable(python):
        import jiuwenswarm
        roots = [str(Path(jiuwenswarm.__file__).resolve().parent.parent), sys.prefix, sys.base_prefix]
        return list(dict.fromkeys(roots))
    code='import json,sys,jiuwenswarm;from pathlib import Path;print(json.dumps([str(Path(jiuwenswarm.__file__).resolve().parent.parent),sys.prefix,sys.base_prefix]))'
    result=subprocess.run(
        [str(python),'-X','utf8','-c',code],
        capture_output=True,text=True,encoding='utf-8',timeout=15,check=True,
        env=_platform_proc.utf8_env(),**_platform_proc.popen_isolated_kwargs(),
    )
    roots=json.loads(result.stdout)
    if not isinstance(roots,list) or len(roots)!=3 or any(not _is_abs_path(x) for x in roots):raise ValueError('research runtime unavailable')
    return list(dict.fromkeys(roots))


def _local_timezone():
    candidates=[os.environ.get('TZ')]
    try:
        tzinfo = datetime.now().astimezone().tzinfo
        tz_key = getattr(tzinfo, 'key', None)
        if isinstance(tz_key, str) and tz_key:
            candidates.append(tz_key)
    except Exception:
        pass
    try:
        path=str(Path('/etc/localtime').resolve())
        if '/zoneinfo/' in path:candidates.append(path.split('/zoneinfo/',1)[1])
    except OSError:pass
    for name in candidates:
        if isinstance(name,str) and name:
            try:ZoneInfo(name);return name
            except (ZoneInfoNotFoundError,ValueError):pass
    return None


async def _stop(proc):
    _platform_proc.stop_process_group(proc.pid, force=False, grace_seconds=0.0)
    try:await asyncio.wait_for(proc.wait(),3)
    except asyncio.TimeoutError:
        _platform_proc.stop_process_group(proc.pid, force=True, grace_seconds=0.0)
        await proc.wait()


class FreshResearch:
    def __init__(self,native):self.native=native

    async def prepare(self,*,run_id,task_prompt,rubric_text,store,timeout,task_started_at,task_timezone):
        if type(timeout) not in (int,float) or not 1<=timeout<=1200 or float(timeout)!=int(timeout):raise ValueError('research timeout invalid')
        timeout=int(timeout);native_python=self.native.runtime_config.get('runtime_python')
        config=self.native.role_configs.get('judge') or {}
        try:model={key:config[key] for key in ('base_url','api_key','model_name')}
        except KeyError:raise ValueError('research model unavailable') from None
        if not _is_abs_path(native_python):raise ValueError('research runtime unavailable')
        roots=_runtime_roots(native_python)
        inputs=store.root/'inputs';inputs.mkdir(mode=0o700,exist_ok=True)
        if inputs.is_symlink():raise ValueError('research workspace invalid')
        workspace=inputs/'research';workspace.mkdir(mode=0o700)
        payload={'run_id':run_id,'task_prompt':task_prompt,'rubric_text':rubric_text,
                 'task_started_at':task_started_at,'task_timezone':task_timezone,
                 'timeout_seconds':timeout,'workspace':str(workspace),'report_path':str(store.root/'calls'/'report-forbidden'),
                 'native_python':native_python,'runtime_roots':roots,'model':model}
        child_env=_platform_proc.ensure_direct_no_proxy(_platform_proc.utf8_env(), [str(model.get('base_url') or '')])
        cmd = (
            [sys.executable, '--_flashrsi-runner', 'benchmark-generic-research']
            if _platform_proc.is_frozen_executable(sys.executable)
            else [sys.executable, '-X', 'utf8', '-m', 'workswarm_rsi_flash', 'benchmark-generic-research']
        )
        process=await asyncio.create_subprocess_exec(*cmd,
          stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,
          env=child_env,**_platform_proc.popen_isolated_kwargs())
        communication=asyncio.create_task(process.communicate(json.dumps(payload,ensure_ascii=False).encode('utf-8')))
        cancelled=asyncio.create_task(self.native.cancel.wait()) if self.native.cancel is not None else None
        try:
            waiters={communication} | ({cancelled} if cancelled else set())
            done,_=await asyncio.wait(waiters,timeout=timeout,return_when=asyncio.FIRST_COMPLETED)
            if cancelled is not None and cancelled in done and self.native.cancel.is_set():
                await _stop(process);await communication;raise asyncio.CancelledError()
            if communication not in done:
                await _stop(process);await communication;raise ValueError('research timed out')
            stdout,_stderr=communication.result()
            if process.returncode!=0 or len(stdout)>1024*1024:raise ValueError('research provider failed')
            response=json.loads(stdout)
            if not isinstance(response,dict):raise ValueError('research provider failed')
        except asyncio.CancelledError:
            if process.returncode is None:await asyncio.shield(_stop(process))
            raise
        finally:
            if cancelled is not None:cancelled.cancel()
        def read(name,limit):
            path=workspace/name
            if path.is_symlink() or not path.is_file():raise ValueError('research evidence missing')
            value=path.read_bytes()
            if len(value)>limit:raise ValueError('research evidence too large')
            return value
        sample_bytes=read('sample.json',4*1024*1024);sample=json.loads(sample_bytes)
        sources={entry['sha256']:read('sources/'+entry['sha256'],16*1024*1024) for entry in sample['sources']}
        prepared=prepare_known_sample_read(sample_bytes,read('receipt.json',4*1024*1024),read('events.jsonl',16*1024*1024),
            read('profile.sb',1024*1024),read('search.json',2*1024*1024),sources,run_id=run_id,task_sha256=hashlib.sha256(task_prompt.encode()).hexdigest(),
            rubric_sha256=hashlib.sha256(rubric_text.encode()).hexdigest())
        if prepared['denominator']!=response.get('denominator') or prepared['benchmark_sha256']!=response.get('benchmark_sha256'):raise ValueError('research result changed')
        return prepared
