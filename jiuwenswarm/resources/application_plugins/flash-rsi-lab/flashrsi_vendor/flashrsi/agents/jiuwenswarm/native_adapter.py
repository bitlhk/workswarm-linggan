"""One-call JSON boundary for the independent FlashRSI runner.

Credentials arrive only in the input frame and remain in memory. This module
does not resolve model references or read the user's model catalogue.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import math
import os
import hashlib
import re
import signal
import subprocess
import sys
from pathlib import Path

from flashrsi._records import _redact, _secrets
from flashrsi.agents.jiuwenswarm import JiuwenSwarm
from flashrsi.agents.jiuwenswarm._platform_compat import platform_fs, platform_proc
from flashrsi.agents.jiuwenswarm._runtime import python_entry

_BOOTSTRAP_ENTRY = Path(__file__).resolve().parents[4] / "runtime" / "bootstrap_entry.py"


def _result(status="failed", *, error=None, exit_confirmed=True):
    return {"status": status, "output": "", "artifact_refs": [], "event_refs": [],
            "usage": None, "session_ref": None, "error": error,
            "exit_confirmed": exit_confirmed}


def _private_json(path, value):
    fd = platform_fs.open_private_create_excl(Path(path))
    with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False)


def _judge_receipt(records, expected):
    receipts = [record for record in records if record.get("type") == "TrustedJudgeReadReceipt"]
    if len(receipts) != 1 or receipts[0].get("complete") is not True:
        return None
    reads = receipts[0].get("reads")
    if not isinstance(reads, list) or {r.get("kind") for r in reads if isinstance(r, dict)} != set(expected):
        return None
    if (any(not isinstance(r, dict) or any(not isinstance(r.get(k), str) or not r[k] for k in ("request_id", "session_id", "call_id")) for r in reads)
            or len({(r["request_id"], r["session_id"]) for r in reads}) != 1
            or len({r["call_id"] for r in reads}) != len(reads)):
        return None
    for read in reads:
        if not isinstance(read, dict) or expected.get(read.get("kind")) != read.get("sha256"):
            return None
        matches = [e for e in records if e.get("type") == "event" and e.get("event_type") == "host_tool.requested"
                   and e.get("request_id") == read.get("request_id") and e.get("session_id") == read.get("session_id")
                   and isinstance(e.get("payload"), dict) and e["payload"].get("call_id") == read.get("call_id")
                   and e["payload"].get("name") == "read_task_evidence"
                   and e["payload"].get("arguments") == {"kind": read.get("kind")}]
        if len(matches) != 1:
            return None
    return receipts[0]


def _read_installed_schema(python: str) -> dict:
    if platform_proc.is_frozen_executable(python):
        import importlib.util
        spec = importlib.util.find_spec("jiuwenswarm")
        assert spec and spec.origin
        return json.loads((Path(spec.origin).parent / "channels/process_cli/protocol/schema.json").read_text(encoding="utf-8"))
    probe = subprocess.run(
        [python, "-I", "-X", "utf8", "-c",
         "import importlib.util,pathlib; s=importlib.util.find_spec('jiuwenswarm'); "
         "assert s and s.origin; "
         "print((pathlib.Path(s.origin).parent/'channels/process_cli/protocol/schema.json').read_text(encoding='utf-8'))"],
        text=True, encoding="utf-8", capture_output=True, timeout=10, check=True,
        env=platform_proc.utf8_env(),
    )
    return json.loads(probe.stdout)


def _check_readonly_protocol(source: Path, python: str) -> None:
    """Fail closed unless the selected runtime defines the known no-tools API."""
    schema_path = source / "runtime/jiuwenswarm/channels/process_cli/protocol/schema.json"
    try:
        if schema_path.is_file():
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
        else:
            schema = _read_installed_schema(python)
        definitions = schema["$defs"]
        tools = definitions["agent"]["properties"]["tools"]
        levels = definitions["permissions"]["properties"]["tools"]["additionalProperties"]["enum"]
        assert schema["x-protocol-revision"] == 1
        assert tools["type"] == "array" and tools.get("minItems", 0) == 0
        assert tools["items"]["type"] == "string"
        assert set(levels) == {"allow", "ask", "deny"}
        run_fields = definitions["run"]["properties"]
        assert {"agent", "permissions", "skills", "mcp", "host_tools"} <= run_fields.keys()
    except (OSError, ValueError, KeyError, AssertionError, TypeError, subprocess.SubprocessError):
        raise ValueError("JUDGE_READONLY_UNSUPPORTED: unknown native tool allowlist/permissions protocol") from None


def _check_equipment_protocol(source: Path, python: str) -> None:
    """Never send 0.2 equipment to a native runtime with the older schema."""
    schema_path = source / "runtime/jiuwenswarm/channels/process_cli/protocol/schema.json"
    try:
        if schema_path.is_file():
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
        else:
            schema = _read_installed_schema(python)
        properties = schema["$defs"]["run"]["properties"]
        assert schema["x-protocol-revision"] == 1 and "0.2" in properties["schema_version"]["enum"]
        assert {"plugin_names", "agent_template_name", "mcp"} <= properties.keys()
    except (OSError, ValueError, KeyError, AssertionError, TypeError, subprocess.SubprocessError):
        raise ValueError("EXPERIMENTAL_EQUIPMENT_UNSUPPORTED: equipment protocol 0.2 unavailable") from None


def _config(frame):
    if not isinstance(frame, dict):
        raise ValueError("INPUT_INVALID: native call must be an object")
    expected = {"role", "prompt", "turns", "snapshot_root", "workspace", "call_root", "model_ref",
                "timeout_seconds", "max_turns", "permissions", "model_config", "runtime_python", "judge_evidence", "target_mode", "skill_load_evidence", "experimental_frozen_plugin", "experimental_manual_permission", "experimental_system_input", "experimental_permission_disabled", "task_environment", "task_plugin"}
    if set(frame) - expected:
        raise ValueError("INPUT_INVALID: unsupported native call field")
    role = frame.get("role")
    if role not in {"target", "judge", "optimizer"}:
        raise ValueError("INPUT_INVALID: unsupported role")
    if "turns" in frame:
        turns = frame["turns"]
        if (role != "target" or not isinstance(turns, list) or not 1 <= len(turns) <= 100
                or any(not isinstance(item, str) or not item.strip() for item in turns)):
            raise ValueError("INPUT_INVALID: turns must be a non-empty list of strings for target")
    if ('task_environment' in frame) != ('task_plugin' in frame):
        raise ValueError('INPUT_INVALID: incomplete task environment')
    if 'task_environment' in frame:
        env=frame['task_environment'];plugin=frame['task_plugin']
        if (role!='target' or not isinstance(env,dict) or set(env)!={'schema','source_digest','mode','model_ref','plugins','skills','configuration','connectors','expert','runtime'}
            or env.get('schema')!='workswarm.execution-environment.v1' or env.get('mode') not in ('agent.work.normal','agent.code.normal')
            or env.get('model_ref')!=frame.get('model_ref') or env.get('connectors')!=[] or env.get('expert') is not None
            or env.get('configuration')!={'system_prompt':'host_default','tools':'host_default','permissions':'from_source_config','subagents':'host_default'}
            or not isinstance(env.get('plugins'),list) or len(env['plugins'])!=1 or not isinstance(plugin,dict)
            or env['plugins'][0].get('id')!=plugin.get('id') or env['plugins'][0].get('version')!=plugin.get('version')
            or not isinstance(env.get('skills'),list) or not env['skills'] or any(not isinstance(x,str) or not x for x in env['skills'])
            or any(key in frame for key in ('target_mode','experimental_frozen_plugin','experimental_manual_permission','experimental_system_input','experimental_permission_disabled'))):
            raise ValueError('INPUT_INVALID: task environment unsupported')
    if "target_mode" in frame and frame["target_mode"] not in ("agent.work.normal", "agent.code.normal"):
        raise ValueError("INPUT_INVALID: unsupported target mode")
    if "skill_load_evidence" in frame:
        from flashrsi.agents.jiuwenswarm.skill_load_receipt import valid_context
        if not valid_context(frame['skill_load_evidence']):
            raise ValueError('INPUT_INVALID: invalid skill load evidence')
    if role=='target' and 'experimental_frozen_plugin' in frame:
        if os.environ.get('FLASHRSI_ISOLATED_EQUIPMENT_POC')!='1':
            raise ValueError('experimental equipment is disabled')
        from flashrsi.agents.jiuwenswarm.experimental_frozen_plugin import load_plugin
        load_plugin(frame['experimental_frozen_plugin'])
    if role=='target' and 'experimental_manual_permission' in frame:
        item=frame['experimental_manual_permission']
        if (os.environ.get('FLASHRSI_ISOLATED_EQUIPMENT_POC')!='1' or 'experimental_frozen_plugin' not in frame
                or not isinstance(item,dict) or set(item)!={'permissions','sha256'} or not isinstance(item['permissions'],dict)
                or item['permissions'].get('mode')!='manual' or item['permissions'].get('enabled') is not True):
            raise ValueError('INPUT_INVALID: experimental manual permission unavailable')
        raw=json.dumps(item['permissions'],sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
        if (len(raw)>1024*1024 or hashlib.sha256(raw).hexdigest()!=item['sha256']
                or re.search(rb'(?i)(api[_-]?key|password|passwd|secret|access[_-]?token|refresh[_-]?token|authorization|credential|cookie)',raw)
                or any(secret.encode() in raw for secret in _secrets(os.environ) if len(secret)>=4)):
            raise ValueError('INPUT_INVALID: experimental manual permission invalid')
    if 'experimental_permission_disabled' in frame:
        if (role!='target' or frame['experimental_permission_disabled'] is not True
            or os.environ.get('FLASHRSI_ISOLATED_EQUIPMENT_POC')!='1'
            or 'experimental_frozen_plugin' not in frame or 'experimental_manual_permission' in frame):
            raise ValueError('INPUT_INVALID: experimental disabled permission invalid')
    if 'experimental_system_input' in frame:
        item=frame['experimental_system_input']
        if (role!='target' or os.environ.get('FLASHRSI_ISOLATED_EQUIPMENT_POC')!='1'
                or os.environ.get('FLASHRSI_SYNTHETIC_SYSTEM_REPLAY')!='1'
                or 'experimental_frozen_plugin' not in frame or not isinstance(item,dict)
                or set(item)!={'content','sha256'} or not isinstance(item['content'],str)
                or item['content']!='Synthetic system: use the supplied skill for this isolated probe.'
                or hashlib.sha256(item['content'].encode()).hexdigest()!=item['sha256']
                or any(secret in item['content'] for secret in _secrets(os.environ)+_secrets(frame.get('model_config',{})) if len(secret)>=4)):
            raise ValueError('INPUT_INVALID: experimental system input invalid')
    evidence = frame.get("judge_evidence")
    if evidence is not None:
        if (role != "judge" or not isinstance(evidence, dict)
                or not {"report", "rubric"}.issubset(set(evidence))
                or not set(evidence).issubset({"report", "rubric", "benchmark", "trace"})
                or any(not isinstance(value, str) or re.fullmatch(r"[a-f0-9]{64}", value) is None
                       for value in evidence.values())):
            raise ValueError("INPUT_INVALID: invalid judge evidence")
    if not isinstance(frame.get("model_ref"), str) or not frame["model_ref"].strip():
        raise ValueError("MODEL_REQUIRED: an explicit model reference is required")
    permissions = frame.get("permissions")
    expected_permissions = ["read_only"] if role == "judge" else ["read_source"]
    if permissions != expected_permissions:
        raise ValueError("PERMISSION_UNSUPPORTED: unknown native execution permissions")
    if not isinstance(frame.get("prompt"), str) or not frame["prompt"].strip():
        raise ValueError("INPUT_INVALID: prompt is required")
    timeout = frame.get("timeout_seconds")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("BUDGET_INVALID: timeout must be positive and finite")
    if type(frame.get("max_turns")) is not int or frame["max_turns"] <= 0:
        raise ValueError("BUDGET_INVALID: max_turns must be a positive integer")
    llm = frame.get("model_config")
    if not isinstance(llm, dict) or not all(isinstance(llm.get(key), str) and llm[key].strip()
            for key in ("model_name", "base_url", "api_key")):
        raise ValueError("MODEL_REQUIRED: explicit model_name, base_url and api_key required")
    if set(llm) - {"model_name", "base_url", "api_key", "provider", "endpoint_profile",
                   "temperature", "top_p", "max_tokens", "seed"}:
        raise ValueError("MODEL_BACKEND_UNSUPPORTED: unsupported model parameter")
    if llm.get("provider", "OpenAI") != "OpenAI" or llm.get("endpoint_profile", "openai_compatible") != "openai_compatible":
        raise ValueError("MODEL_BACKEND_UNSUPPORTED: only explicit OpenAI compatible endpoints supported")
    for key in ("temperature", "top_p"):
        if key in llm and (type(llm[key]) not in (int, float) or not math.isfinite(llm[key])):
            raise ValueError("MODEL_BACKEND_UNSUPPORTED: invalid sampling parameter")
    for key in ("max_tokens", "seed"):
        if key in llm and (type(llm[key]) is not int or (key == "max_tokens" and llm[key] <= 0)):
            raise ValueError("MODEL_BACKEND_UNSUPPORTED: invalid integer model parameter")
    paths = {}
    for key in ("snapshot_root", "workspace", "call_root"):
        value = frame.get(key)
        if not isinstance(value, str) or not Path(value).is_absolute():
            raise ValueError("PATH_INVALID: call paths must be absolute")
        paths[key] = Path(value).resolve(strict=True)
        if not paths[key].is_dir():
            raise ValueError("PATH_INVALID: call paths must be existing directories")
    source, workspace, root = (paths[key] for key in ("snapshot_root", "workspace", "call_root"))
    if (workspace.is_relative_to(source) or root.is_relative_to(source)
            or source.is_relative_to(root) or not workspace.is_relative_to(root) or workspace == root):
        raise ValueError("PATH_INVALID: source, call root and workspace must be isolated")
    if not (source / "config.yaml").is_file() or not (source / "runtime").is_dir():
        raise ValueError("SOURCE_INVALID: native source requires config.yaml and runtime")
    python = python_entry(frame.get("runtime_python"))
    if role=='target' and 'experimental_frozen_plugin' in frame:
        _check_equipment_protocol(source,python)
    if 'task_environment' in frame:
        _check_equipment_protocol(source,python)
        from flashrsi.agents.jiuwenswarm.frozen_plugin import read_frozen_plugin
        read_frozen_plugin(frame['task_plugin'],root)
    config = {"source_dir": str(source), "call_dir": str(root), "llm": dict(llm),
              "timeout": timeout, "max_turns": frame["max_turns"], "python": python,
              # Custom host scripts execute outside native file guards. The
              # runner supports guarded native tools, never that bypass.
              "host_tools_enabled": False,
              "execution_permissions": {
                  "enabled": True, "schema": "tiered_policy", "mode": "manual",
                  "package_builtin_rules": False, "defaults": {"*": "allow"},
                  "tools": {}, "rules": [],
                  "shell_guard": {"unknown_structure": True, "interpreter_sink": True},
                  "file_guard": {
                      "enabled": True,
                      "defaults": {"read": "allow", "write": "deny", "exec": "deny"},
                      "workspace": {"read": "allow", "write": "allow", "exec": "ask"},
                  },
              }}
    if role == "target" and "turns" in frame:
        config["turns"] = list(frame["turns"])
    if role == "target" and "target_mode" in frame:
        config["mode"] = frame["target_mode"]
    if 'task_environment' in frame:
        env=frame['task_environment']
        config.pop('execution_permissions',None)
        config.update(mode=env['mode'],skills=list(env['skills']),plugin_names=[frame['task_plugin']['id']],
                      mcp=list(env['connectors']),task_environment=env,task_plugin=frame['task_plugin'])
    if role == 'target' and 'experimental_frozen_plugin' in frame:
        config['experimental_frozen_plugin']=frame['experimental_frozen_plugin']
        config['plugin_names']=[frame['experimental_frozen_plugin']['id']]
        config['mcp']=[]
    if role=='target' and 'experimental_manual_permission' in frame:
        config['execution_permissions']=frame['experimental_manual_permission']['permissions']
    if role=='target' and 'experimental_system_input' in frame:
        config['experimental_system_input']=frame['experimental_system_input']
    if role=='target' and frame.get('experimental_permission_disabled') is True:
        config['execution_permissions']={'enabled':False}
    if role in {"judge", "optimizer"}:
        _check_readonly_protocol(source, python)
        config.update(allowed_tools=[], skills=[], mcp=[], host_tools_enabled=False,
                      permissions={"tools": {"*": "deny"}},
                      system_instructions="Answer the supplied request using only its provided data. "
                      "Return your answer as text. No tools are available.")
    if role == "judge" and evidence is not None:
        config["trusted_judge_evidence"] = evidence
        config["system_instructions"] = ("Read each frozen evidence kind using read_task_evidence before evaluating: "
                                         + ", ".join(sorted(evidence)) + ".")
        config["permissions"] = {"tools": {"*": "deny", "read_task_evidence": "allow"}}
    return config, workspace, root


async def run_call(frame, *, cancel: asyncio.Event | None = None):
    """Execute a frame and return the NativeResult JSON shape, including failures."""
    secrets = sorted(set(_secrets(frame) + _secrets(os.environ)), key=len, reverse=True)
    diagnostics = io.StringIO()
    started = False
    root = None
    result = _result()
    cancel = cancel if cancel is not None else asyncio.Event()
    try:
        with contextlib.redirect_stdout(diagnostics), contextlib.redirect_stderr(diagnostics):
            if cancel.is_set():
                return _result("cancelled")
            config, workspace, root = _config(frame)
            agent = JiuwenSwarm(config)
            agent.set_cancel(cancel)
            started = True
            turn_count = len(frame["turns"]) if isinstance(frame.get("turns"), list) and frame["turns"] else 1
            async with asyncio.timeout(frame["timeout_seconds"] * turn_count):
                trajectory = await agent.run(frame["prompt"], working_dir=workspace)
            records = _redact(list(trajectory.messages), secrets)
            terminal = next((record for record in reversed(records)
                             if record.get("type") == "NativeProcessResult"), None)
            if frame.get("role") == "judge" and frame.get("judge_evidence") is not None and trajectory.status == "finished" and not (terminal and terminal.get("status") != "completed"):
                read_receipt = _judge_receipt(records, frame["judge_evidence"])
                if read_receipt is None:
                    return _result(error="JUDGE_EVIDENCE_NOT_READ", exit_confirmed=bool(terminal.get("exit_confirmed")) if terminal else False)
                receipt_path = root / "judge-read-receipt.json"
                _private_json(receipt_path,read_receipt)
            result = _result("completed" if trajectory.status == "finished" and (terminal is None or terminal.get("status") == "completed") else "failed",
                             error=trajectory.error_message,
                             exit_confirmed=bool(terminal.get("exit_confirmed")) if terminal else False)
            if terminal and terminal.get("status") == "cancelled":
                result.update(status="cancelled", error=None)
            result.update(output=trajectory.output, usage=dict(trajectory.usage) or None,
                          session_ref=terminal.get("session_id") if terminal else None)
            turn_outputs_record = next((record for record in reversed(records)
                                        if record.get("type") == "TurnOutputs" and isinstance(record.get("turns"), list)), None)
            if turn_outputs_record is not None:
                result["turn_outputs"] = turn_outputs_record["turns"]
            events = [record for record in records if record.get("type") == "event"]
            if events:
                event_path = root / "native" / "events.jsonl"
                if not event_path.is_file():
                    event_path = root / "native-events.jsonl"
                    with event_path.open("x", encoding="utf-8") as stream:
                        for event in events:
                            stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
                result["event_refs"] = [str(event_path)]
            if terminal:
                receipt = root / "native-result.json"
                _private_json(receipt,terminal)
                result["artifact_refs"] = [str(receipt)]
            if frame.get('role')=='target' and frame.get('experimental_frozen_plugin') is not None and result['status']=='completed':
                registration=root/'native/data/rsi-experimental-registration.json'
                expected=frame['experimental_frozen_plugin']
                try:
                    if registration.is_symlink() or not registration.resolve(strict=True).is_relative_to(root.resolve()):raise ValueError('invalid registration path')
                    fd = platform_fs.open_nofollow_read(registration, root=root)
                    with os.fdopen(fd,'rb') as stream:
                        data=stream.read(1024*1024+1)
                    if len(data)>1024*1024:raise ValueError('registration too large')
                    actual=json.loads(data)
                    if actual!={'kind':'plugin','id':expected['id'],'file_count':len(expected['listing']),
                                'files':expected['listing'],'status':'registered_not_loaded'}:raise ValueError('registration mismatch')
                except (OSError,ValueError,TypeError,KeyError):
                    result.update(status='failed',error='EXPERIMENTAL_REGISTRATION_UNPROVEN')
                else:
                    result['artifact_refs'].append(str(registration))
            if frame.get('role') == 'target' and frame.get('skill_load_evidence') is not None and result['status']=='completed':
                from flashrsi.agents.jiuwenswarm.skill_load_receipt import skill_load_receipt
                observation=skill_load_receipt(records,frame['skill_load_evidence'],native_session=result.get('session_ref'))
                if observation is None:
                    result.update(status='failed',error='SKILL_LOAD_UNPROVEN')
                else:
                    observation_path=root/'skill-load-observation.json'
                    _private_json(observation_path,observation)
                    result['artifact_refs'].append(str(observation_path))
            if frame.get('role')=='target' and frame.get('task_environment') is not None and result['status']=='completed':
                receipt_path=root/'native/data/task-environment-receipt.json'
                try:
                    if receipt_path.is_symlink() or not receipt_path.is_file():raise ValueError('missing receipt')
                    doc=json.loads(receipt_path.read_text(encoding='utf-8'))
                    expected=hashlib.sha256(json.dumps(frame['task_environment'],sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
                    if doc.get('schema')!='workswarm.task-environment-receipt.v1' or doc.get('environment_sha256')!=expected:
                        raise ValueError('invalid receipt')
                except (OSError,ValueError,TypeError,AttributeError):
                    result.update(status='failed',error='TASK_ENVIRONMENT_UNPROVEN')
                else:result['artifact_refs'].append(str(receipt_path.resolve()))
            if frame.get("role") == "judge" and frame.get("judge_evidence") is not None and (root / "judge-read-receipt.json").is_file():
                result["artifact_refs"].append(str(root / "judge-read-receipt.json"))
    except asyncio.CancelledError:
        cancel.set()
        result = _result("cancelled", exit_confirmed=not started)
    except TimeoutError:
        cancel.set()
        result = _result(error="EXECUTION_TIMEOUT: native call deadline exceeded", exit_confirmed=not started)
    except Exception as error:
        result = _result(error=f"{type(error).__name__}: {error}", exit_confirmed=not started)
    finally:
        if root is not None and (root / "native/events.jsonl").is_file():
            result["event_refs"] = [str(root / "native/events.jsonl")]
        diagnostic = _redact(diagnostics.getvalue(), secrets)
        if diagnostic:
            print(diagnostic[-65536:], file=sys.stderr, end="" if diagnostic.endswith("\n") else "\n")
    return _redact(result, secrets)


async def _main(frame):
    cancel = asyncio.Event()
    loop = asyncio.get_running_loop()
    platform_proc.install_cancel_handlers(loop, cancel)
    return await run_call(frame, cancel=cancel)


def main():
    platform_proc.reconfigure_utf8_stdio()
    try:
        line = sys.stdin.buffer.readline(1024 * 1024 + 1)
        if len(line) > 1024 * 1024 or not line.endswith(b"\n"):
            raise ValueError("INPUT_INVALID: expected one bounded JSON line")
        frame = json.loads(line)
        result = asyncio.run(_main(frame))
    except Exception:
        # Parsing diagnostics never echo an untrusted frame or credential.
        result = _result(error="INPUT_INVALID: malformed native call frame")
    print(json.dumps(result, ensure_ascii=False, allow_nan=False), flush=True)
    return 0 if result["status"] == "completed" else (130 if result["status"] == "cancelled" else 1)


if __name__ == "__main__":
    raise SystemExit(main())
