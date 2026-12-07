"""Bridge to the runner's read-only preflight, never a positive attestation."""
import json
import re
import subprocess
from pathlib import Path
from vendor_compat import load_platform_proc

_LABELS={'model':'执行模型完整配置','mode':'运行模式','system_prompt':'系统提示配置','plugins':'插件完整版本',
         'skills':'技能完整版本','expert':'专家配置','tools':'全部可用工具','permissions':'权限配置',
         'connectors':'连接器身份与授权','subagents':'子代理环境','trusted_host_capture':'可信宿主采集',
         'native_restore_capability':'宿主等价恢复能力','source_material_integrity':'来源材料完整性'}


def check_preflight(services,data_root,submission_id,source_task):
    fallback={'verified':False,'missing':['宿主环境核验不可用或材料不完整']}
    try:
        python=getattr(services,'runner_python',None)
        if (not python or not Path(python).is_absolute() or not isinstance(submission_id,str)
                or re.fullmatch(r'material_[A-Za-z0-9_-]+',submission_id) is None or not isinstance(source_task,dict)):
            return fallback
        session=source_task.get('session_id');request=source_task.get('request_id')
        if not all(isinstance(x,str) and x and len(x)<=200 for x in (session,request)):return fallback
        root=Path(data_root).resolve();material=(root/'material-submissions'/submission_id).resolve()
        if material.parent!=(root/'material-submissions').resolve():return fallback
        subcmd_builder = getattr(services, 'runner_subcommand', None)
        if callable(subcmd_builder):
            cmd = subcmd_builder('equivalence', '--material', str(material), '--session-id', session, '--request-id', request)
        else:
            cmd = [str(python), '-m', 'workswarm_rsi_flash', 'equivalence', '--material', str(material), '--session-id', session, '--request-id', request]
        pproc = load_platform_proc()
        env_builder = getattr(services, 'runner_env', None)
        env = env_builder() if callable(env_builder) else pproc.utf8_env()
        extra_kw = {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)} if pproc.is_windows() else {}
        result=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',timeout=10,env=env,**extra_kw)
        if result.returncode!=0 or len(result.stdout)>65536:return fallback
        record=json.loads(result.stdout)
        if (not isinstance(record,dict) or record.get('schema')!='workswarm.rsi-equivalence-preflight.v1'
                or record.get('verified') is not False or not isinstance(record.get('missing'),list)
                or any(k not in _LABELS for k in record['missing'])):return fallback
        # No complete trusted producer exists yet. Even a forged positive
        # response must not turn the production gate green.
        missing=[_LABELS[k] for k in record['missing']] or fallback['missing']
        return {'verified':False,'missing':missing,'request_capture_binding_valid':record.get('request_capture_binding_valid') is True}
    except (OSError,ValueError,TypeError,subprocess.SubprocessError):
        return fallback
