"""Run a selected JiuwenSwarm source tree through its native Process SDK."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import uuid
from collections.abc import Mapping
from pathlib import Path

import yaml

from flashrsi._records import _redact, _secrets
from flashrsi.agents.jiuwenswarm._platform_compat import platform_fs, platform_proc
from flashrsi.agents.jiuwenswarm._runtime import execution_root, python_entry
from flashrsi.agents.jiuwenswarm._sdk import Client
from flashrsi.agents.jiuwenswarm._tools import load_tools, run_tool
from flashrsi.core import Agent, Trajectory

_ENTRY = Path(__file__).with_name("_entry.py")
_BOOTSTRAP_ENTRY = Path(__file__).resolve().parents[4] / "runtime" / "bootstrap_entry.py"


def _plain(value):
    if isinstance(value,Mapping):return {key:_plain(item) for key,item in value.items()}
    if isinstance(value,list):return [_plain(item) for item in value]
    return value


def _extract_user_facing_output(result: Mapping[str, object]) -> str:
    """Prefer Process CLI final_answer (excluding pre-tool preambles); fall back to output if blank."""
    final_answer = result.get("final_answer")
    if isinstance(final_answer, str) and final_answer.strip():
        return final_answer
    output = result.get("output")
    return output if isinstance(output, str) else ""


_HTTP_MCP_TRANSPORTS = frozenset({"streamable-http", "streamable_http", "http", "sse"})


def _task_plugin_uses_http_mcp(plugin_contents: Mapping[str, bytes] | None) -> bool:
    if not isinstance(plugin_contents, Mapping):
        return False
    raw = plugin_contents.get("manifest.json")
    if not isinstance(raw, (bytes, bytearray)):
        return False
    try:
        meta = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        return False
    mcps = meta.get("mcps") if isinstance(meta, dict) else None
    if not isinstance(mcps, list):
        return False
    for entry in mcps:
        if not isinstance(entry, dict):
            continue
        transport = str(entry.get("transport") or "").strip().lower()
        url = entry.get("url")
        if transport in _HTTP_MCP_TRANSPORTS and isinstance(url, str) and url.startswith("https://"):
            return True
    return False


def _uag_loopback_bridge_env(
    environ: Mapping[str, str],
    *,
    task_plugin_contents: Mapping[str, bytes] | None,
) -> dict[str, str]:
    """Forward Electron's loopback-only UAG SSO bridge env only when a plugin uses HTTPS MCPs."""
    if not _task_plugin_uses_http_mcp(task_plugin_contents):
        return {}
    endpoint = str(environ.get("JIUWENSWARM_SSO_BRIDGE_URL") or "").strip()
    token = str(environ.get("JIUWENSWARM_SSO_BRIDGE_TOKEN") or "").strip()
    if not endpoint or not token:
        return {}
    from urllib.parse import urlsplit

    parsed = urlsplit(endpoint)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in ("127.0.0.1", "localhost")
        or parsed.port is None
        or parsed.username
        or parsed.password
        or parsed.path != "/credential"
        or parsed.query
        or parsed.fragment
    ):
        return {}
    forwarded = {
        "JIUWENSWARM_SSO_BRIDGE_URL": endpoint,
        "JIUWENSWARM_SSO_BRIDGE_TOKEN": token,
    }
    for key, value in environ.items():
        if key.startswith("JIUWENSWARM_UAG_") or key == "JIUWENSWARM_SSO_ENABLED":
            forwarded[key] = value
    return forwarded


class JiuwenSwarm(Agent):
    """Keep native execution and skills; version files independently of sessions."""

    name = "jiuwenswarm"
    instruction_file = "prompts/system.md"
    description = "JiuwenSwarm single Agent with versioned native source and skills."

    def _check_container(self) -> None:
        wheels = self.config.get("container_wheels")
        if not wheels or (
            not hasattr(self, "_container_source_dir")
            and not any(Path(wheels).glob("workswarm-*.whl"))
        ):
            raise ValueError(
                "JiuwenSwarm requires agent.container_wheels with a workswarm wheel"
            )

    def set_cancel(self, event) -> None:
        """Bind a host cancellation event for the next and later calls."""
        self._cancel_event = event

    async def _run(self, prompt: str, working_dir: Path | None = None) -> Trajectory:
        config = self.config
        llm = config.get("llm", {})
        # Never fall back to the user's native model catalog or environment keys.
        if not all(llm.get(key) for key in ("model_name", "base_url", "api_key")):
            raise ValueError(
                "JiuwenSwarm requires explicit llm.model_name, base_url and api_key"
            )
        mode = config.get("mode", "agent.work.normal")
        if mode not in ("agent.work.normal", "agent.code.normal"):
            raise ValueError("JiuwenSwarm supports only single-Agent normal modes")
        equipment_id = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$")
        if "plugin_names" in config:
            plugins = config["plugin_names"]
            if (not isinstance(plugins, list) or any(not isinstance(name, str) or not equipment_id.fullmatch(name) for name in plugins)
                    or len(plugins) != len(set(plugins))):
                raise ValueError("JiuwenSwarm plugin_names must contain unique equipment identifiers")
        expert = config.get("agent_template_name")
        if expert is not None and (not isinstance(expert, str) or (expert and not equipment_id.fullmatch(expert))):
            raise ValueError("JiuwenSwarm agent_template_name must be an equipment identifier")
        if expert and ("system_instructions" in config or "allowed_tools" in config):
            raise ValueError("agent_template_name cannot be combined with custom agent instructions or tools")
        experiment=config.get('experimental_frozen_plugin')
        task_plugin=_plain(config.get('task_plugin'))
        task_environment=_plain(config.get('task_environment'))
        if isinstance(experiment,Mapping):
            experiment=dict(experiment)
            if isinstance(experiment.get('listing'),Mapping):experiment['listing']=dict(experiment['listing'])
        task_plugin_contents = None
        if task_plugin is not None:
            if (not isinstance(task_environment,dict) or config.get('plugin_names')!=[task_plugin.get('id')]
                or expert or task_environment.get('connectors')!=[] or config.get('mcp')!=[]):
                raise ValueError('task equipment configuration is unsupported')
            from .frozen_plugin import read_frozen_plugin
            task_plugin_contents = read_frozen_plugin(task_plugin,config.get('call_dir'))
        elif config.get("plugin_names") or expert or experiment is not None:
            if (os.environ.get('FLASHRSI_ISOLATED_EQUIPMENT_POC')!='1' or not isinstance(experiment,dict)
                    or expert or config.get('mcp',[])!=[] or config.get('plugin_names')!=[experiment.get('id')]
                    or not config.get('call_dir') or not Path(config['call_dir']).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())):
                raise ValueError("equipment replay requires a verified snapshot and native installation receipt")
            from .experimental_frozen_plugin import load_plugin
            load_plugin(experiment)
        files = self.files_dir
        secrets = sorted(
            set(_secrets(os.environ) + _secrets(config)), key=len, reverse=True
        )
        timeout = config.get("timeout", 300)
        python = (
            sys.executable
            if hasattr(self, "_container_source_dir")
            else python_entry(config.get("python"))
        )
        with execution_root(config.get("call_dir")) as root:
            task_dir = working_dir or root / "task"
            task_dir.mkdir(parents=True, exist_ok=True)
            data_dir = root / "data"
            data_dir.mkdir(mode=0o700)
            replay_input=config.get('experimental_system_input')
            if replay_input is not None:
                if os.environ.get('FLASHRSI_ISOLATED_EQUIPMENT_POC')!='1' or config.get('experimental_frozen_plugin') is None:
                    raise ValueError('experimental system replay requires isolated equipment')
                fd = platform_fs.open_private_create_excl(data_dir / 'rsi-system-replay.json')
                with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as stream:json.dump(dict(replay_input),stream,ensure_ascii=False)
            native = yaml.safe_load((files / "config.yaml").read_text(encoding="utf-8"))
            if "execution_permissions" in config:
                native["permissions"] = _redact(config["execution_permissions"], ())
            if config.get("trusted_judge_evidence") is not None:
                native["active_harness_packages"] = []
            active = native.pop("active_harness_packages", [])
            if (
                not isinstance(active, list)
                or any(
                    not isinstance(name, str) or not name.isidentifier()
                    for name in active
                )
                or len(active) != len(set(active))
            ):
                raise ValueError(
                    "active_harness_packages must list unique Python package names"
                )
            if active and not (files / "runtime/openjiuwen/__init__.py").is_file():
                raise ValueError(
                    "active_harness_packages requires a full-runtime Snapshot"
                )
            manifests = []
            for name in active:
                package = files / "runtime/openjiuwen/extensions/harness" / name
                manifest = package / "harness_config.yaml"
                if not (package / "__init__.py").is_file() or not manifest.is_file():
                    raise ValueError(f"Incomplete Snapshot harness package: {name}")
                manifests.append(str(manifest.resolve()))
            if active:
                registry = data_dir / "infra/auto-harness/harness-packages.json"
                registry.parent.mkdir(parents=True)
                registry.write_text(
                    json.dumps(
                        {
                            "active_package_ids": active,
                            "packages": [
                                {
                                    "id": name,
                                    "extension_name": name,
                                    "config_path": path,
                                }
                                for name, path in zip(active, manifests)
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
            # Connection state belongs to this invocation, never to the Snapshot.
            fresh_catalog = {
                "defaults": [
                    {
                        "model_id": "flashrsi",
                        "is_default": True,
                        "model_client_config": {
                            "model_name": llm["model_name"],
                            "api_base": llm["base_url"],
                            "api_key": "${FLASHRSI_JIUWEN_API_KEY}",
                            "client_provider": llm.get("provider", "OpenAI"),
                            "endpoint_profile": llm.get(
                                "endpoint_profile", "openai_compatible"
                            ),
                            "supports_vision": False,
                        },
                        "model_config_obj": {
                            key: value
                            for key, value in llm.items()
                            if key
                            not in {
                                "model_name",
                                "base_url",
                                "api_key",
                                "provider",
                                "endpoint_profile",
                            }
                        },
                    }
                ],
                "groups": [],
                "agentos": [],
            }
            if task_environment is None:
                native['models']=fresh_catalog
            else:
                ref=task_environment.get('model_ref')
                if not isinstance(ref,str) or not ref.startswith('workswarm:') or not ref[len('workswarm:'):]:
                    raise ValueError('task model reference cannot be restored')
                model_id=ref[len('workswarm:'):]
                catalog=native.get('models');defaults=catalog.get('defaults') if isinstance(catalog,dict) else None
                matches=[item for item in defaults if isinstance(item,dict) and item.get('model_id')==model_id] if isinstance(defaults,list) else []
                if len(matches)!=1 or not isinstance(matches[0].get('model_client_config'),dict):
                    raise ValueError('task model configuration cannot be restored')
                model_index=defaults.index(matches[0])
                client_config=matches[0]['model_client_config']
                if (client_config.get('model_name')!=llm['model_name']
                    or str(client_config.get('api_base','')).rstrip('/')!=str(llm['base_url']).rstrip('/')
                    or client_config.get('client_provider','OpenAI')!=llm.get('provider','OpenAI')
                    or client_config.get('api_key') not in ('',None,'${FLASHRSI_JIUWEN_API_KEY}')):
                    raise ValueError('task model configuration mismatch')
                client_config['api_key']='${FLASHRSI_JIUWEN_API_KEY}'
            config_dir = data_dir / "infra/config"
            config_dir.mkdir(parents=True)
            (config_dir / "config.yaml").write_text(
                yaml.safe_dump(native, allow_unicode=True), encoding="utf-8"
            )
            # Current native utils.get_config_file() reads data/config; older
            # snapshots used data/infra/config. Both hold only key placeholders.
            current_config = data_dir / "config"
            current_config.mkdir(parents=True)
            (current_config / "config.yaml").write_text(
                yaml.safe_dump(native, allow_unicode=True), encoding="utf-8"
            )
            (current_config / ".env").write_text("", encoding="utf-8")
            messages = []

            async def observe(event):
                record = _redact(event, secrets)
                messages.append(record)
                # Append as received so deadline/cancellation does not erase
                # evidence already observed from the owned native process.
                descriptor = platform_fs.open_private_create_excl(root / 'events.jsonl', append=True)
                with os.fdopen(descriptor,'a',encoding='utf-8',newline='\n') as stream:
                    stream.write(json.dumps(record, ensure_ascii=False) + "\n")

            command = platform_proc.build_python_cmd(
                python,
                _ENTRY,
                str(files),
                bootstrap_entry=_BOOTSTRAP_ENTRY if _BOOTSTRAP_ENTRY.is_file() else None,
                bootstrap_mode="entry",
                cwd=str(task_dir),
            )
            if replay_input is not None:
                from urllib.parse import urlparse
                from flashrsi.agents.jiuwenswarm.experimental_sandbox import candidate_sandbox_profile
                endpoint=urlparse(llm.get('base_url',''))
                if endpoint.hostname not in ('127.0.0.1','localhost') or endpoint.port is None:
                    raise ValueError('experimental system sandbox requires a local model broker')
                sandbox_root=Path(config['call_dir'])
                runtime_roots=[str(files),str(Path(python).parent.parent),str(Path(python).resolve().parent.parent),str(_ENTRY.parent)]
                profile=candidate_sandbox_profile(sandbox_root,runtime_roots,endpoint.port)
                command=['/usr/bin/sandbox-exec','-p',profile,*command]
            client = Client(command, cwd=str(task_dir))
            # The SDK's constructor merges env with os.environ. Supply its
            # process env explicitly so old credentials cannot reach tools.
            tool_env = {
                key: value
                for key, value in os.environ.items()
                if not _secrets({key: value})
                and not key.startswith("FLASHRSI_")
                and key not in {"API_BASE", "MODEL_NAME", "MODEL_PROVIDER"}
            }
            client.env = platform_proc.utf8_env({
                **tool_env,
                **_uag_loopback_bridge_env(os.environ, task_plugin_contents=task_plugin_contents),
                "PYTHONDONTWRITEBYTECODE": "1",
                "JIUWENSWARM_DATA_DIR": str(data_dir),
                "FLASHRSI_JIUWEN_API_KEY": llm["api_key"],
            })
            platform_proc.ensure_direct_no_proxy(client.env, [llm["base_url"]])
            if experiment is not None:
                client.env['FLASHRSI_EXPERIMENTAL_EQUIPMENT_JSON']=json.dumps(experiment,ensure_ascii=False,separators=(',',':'))
            if task_plugin is not None:
                client.env['FLASHRSI_TASK_EQUIPMENT_JSON']=json.dumps({'plugin':task_plugin,'call_root':str(config['call_dir']),
                    'environment':task_environment},ensure_ascii=False,separators=(',',':'))
            if replay_input is not None:
                client.env['FLASHRSI_ISOLATED_EQUIPMENT_POC']='1'
                client.env['FLASHRSI_RSI_SYSTEM_REPLAY']='1'
                client.env['WORKSWARM_RSI_FINAL_INPUT_OBSERVER']='1'
                client.env['WORKSWARM_RSI_SYSTEM_INPUT_POC']='1'
                client.env['WORKSWARM_RSI_FULL_TOOL_POC']='1'
                client.env['WORKSWARM_RSI_REGISTRY_LEASE_POC']='1'
                client.env['TMPDIR']=str(sandbox_root)
                client.env['HOME']=str(task_dir)
            if active:
                receipt = root / "loaded-packages.json"
                client.env["FLASHRSI_JIUWEN_PACKAGE_RECEIPT"] = str(receipt)
            request = {
                "input": prompt,
                "mode": mode,
                "model": (llm['model_name']+'#'+str(model_index) if task_environment is not None else llm["model_name"]),
                "workspace": {
                    "cwd": str(task_dir),
                    "project_dir": str(task_dir),
                    "trusted_dirs": [str(task_dir)],
                },
                "timeout_seconds": timeout,
                "max_turns": config.get("max_turns", 10),
            }
            if "plugin_names" in config or "agent_template_name" in config:
                # Equipment identifiers are protocol inputs, not evidence of
                # installation, loaded versions, or equivalent replay.
                request["schema_version"] = "0.2"
                if "plugin_names" in config:
                    request["plugin_names"] = list(config["plugin_names"])
                if "agent_template_name" in config:
                    request["agent_template_name"] = expert
            skills = config.get("skills")
            if skills is None:
                skills = sorted(
                    path.parent.name for path in (files / "skills").glob("*/SKILL.md")
                )
            if skills or "skills" in config:
                request["skills"] = list(skills)
            if "mcp" in config:
                request["mcp"] = list(config["mcp"])
            # Older Snapshots predate the prompt component and use the native default.
            instruction_path = files / self.instruction_file
            instructions = config.get("system_instructions")
            if instructions is None and task_environment is None and instruction_path.is_file():
                instructions = instruction_path.read_text(encoding="utf-8").strip()
            if not expert and (instructions or "allowed_tools" in config):
                request["agent"] = {
                    "name": "jiuwenswarm",
                    "instructions": instructions or "Complete the supplied request.",
                    "skills": list(skills),
                }
                if "allowed_tools" in config:
                    tools = config["allowed_tools"]
                    if not isinstance(tools, list) or any(not isinstance(tool, str) for tool in tools):
                        raise ValueError("JiuwenSwarm allowed_tools must be a list of names")
                    request["agent"]["tools"] = list(tools)
            trusted_evidence = None
            if config.get("trusted_judge_evidence") is not None:
                from flashrsi.agents.jiuwenswarm.evidence_reader import EvidenceReader
                from flashrsi.agents.jiuwenswarm.trusted_host_tool import TrustedEvidenceHostTool

                request["request_id"] = str(uuid.uuid4())
                trusted_evidence = TrustedEvidenceHostTool(
                    EvidenceReader(task_dir / ".rsi-judge", config["trusted_judge_evidence"]),
                    request_id=request["request_id"],
                )
                request["agent"]["tools"] = [trusted_evidence.name]
                definitions, scripts = [trusted_evidence.definition], {}
            else:
                definitions, scripts = (
                    load_tools(files / "tools")
                    if config.get("host_tools_enabled", True)
                    else ([], {})
                )
            if definitions:
                request["host_tools"] = definitions
            permissions = config.get("permissions")
            if permissions is not None:
                if not isinstance(permissions, Mapping):
                    raise ValueError("JiuwenSwarm permissions must be a mapping")
                request["permissions"] = _redact(permissions, ())

            async def invoke_tool(event):
                payload = event["payload"]
                try:
                    if trusted_evidence is not None:
                        return await trusted_evidence.invoke(event)
                    return await run_tool(
                        scripts[payload["name"]],
                        payload["arguments"],
                        python=python,
                        cwd=task_dir,
                        env=tool_env,
                    )
                except Exception as error:
                    messages.append(
                        _redact(
                            {
                                "type": "HostToolError",
                                "name": payload["name"],
                                "call_id": payload["call_id"],
                                "error": str(error),
                            },
                            secrets,
                        )
                    )
                    raise

            raw_turns = config.get("turns")
            turn_prompts = (
                list(raw_turns)
                if isinstance(raw_turns, list) and raw_turns
                else [prompt]
            )
            multi_turn = len(turn_prompts) > 1
            turn_outputs: list[dict] = []
            total_usage: dict[str, int | float] = {}
            session_id: str | None = None
            result: dict = {}
            try:
                for turn_index, turn_prompt in enumerate(turn_prompts, 1):
                    turn_request = dict(request, input=turn_prompt)
                    if turn_index > 1:
                        client.env.pop("FLASHRSI_TASK_EQUIPMENT_JSON", None)
                        client.env.pop("FLASHRSI_EXPERIMENTAL_EQUIPMENT_JSON", None)
                        turn_request["session_id"] = session_id
                        turn_request["request_id"] = str(uuid.uuid4())
                    turn_result = await client.run(
                        turn_request,
                        on_event=observe,
                        on_tool_call=invoke_tool if definitions else None,
                        cancel=getattr(self, "_cancel_event", None),
                        deadline_seconds=timeout + 60,
                    )
                    turn_result = _redact(turn_result, secrets)
                    result = turn_result
                    for key, value in (turn_result.get("usage") or {}).items():
                        if isinstance(value, (int, float)) and not isinstance(value, bool):
                            total_usage[key] = total_usage.get(key, 0) + value
                    turn_outputs.append({
                        "turn_index": turn_index,
                        "request_id": turn_result.get("request_id"),
                        "prompt": turn_prompt,
                        "output": _extract_user_facing_output(turn_result),
                    })
                    if turn_result.get("status") != "completed":
                        break
                    if turn_result.get("session_id"):
                        session_id = turn_result["session_id"]
                    elif multi_turn and turn_index < len(turn_prompts):
                        result = {
                            **turn_result,
                            "status": "failed",
                            "error": {"code": "SESSION_CONTINUATION_UNAVAILABLE", "message": "Native session_id missing for multi-turn continuation"},
                        }
                        break
            except Exception as error:
                return Trajectory(
                    status="error",
                    messages=messages,
                    error_message=_redact(
                        f"JiuwenSwarm {type(error).__name__}: {error}", secrets
                    ),
                )
            finally:
                if trusted_evidence is not None:
                    trusted_evidence.reader.close()
            if trusted_evidence is not None:
                receipt = trusted_evidence.receipt()
                messages.append({"type": "TrustedJudgeReadReceipt", **receipt})
                if receipt["complete"] is not True:
                    return Trajectory(status="error", messages=messages,
                                      error_message="JUDGE_EVIDENCE_NOT_READ")
            if multi_turn:
                messages.append({"type": "TurnOutputs", "turns": turn_outputs})
            # The SDK returns only after checking the terminal envelope AND
            # collecting its owned child. Keep that fact separate from intent.
            messages.append({**result, "type": "NativeProcessResult", "exit_confirmed": True})
            success = result.get("status") == "completed"
            if success and active:
                loaded = (
                    json.loads(receipt.read_text(encoding="utf-8"))
                    if receipt.is_file()
                    else {}
                )
                if list(loaded) != manifests:
                    return Trajectory(
                        status="error",
                        messages=messages,
                        error_message=f"Native activation not confirmed for {active}",
                    )
                messages.append(
                    {
                        "type": "HarnessPackagesLoaded",
                        "packages": active,
                        "resources": {
                            name: loaded[path] for name, path in zip(active, manifests)
                        },
                    }
                )
            usage = dict(total_usage) if multi_turn else dict(result.get("usage", {}))
            # Native model_calls is a count; FlashRSI uses that name for a list.
            if "model_calls" in usage:
                usage["model_call_count"] = usage.pop("model_calls")
            return Trajectory(
                status="finished" if success else "error",
                output=_extract_user_facing_output(result),
                messages=messages,
                usage=usage,
                error_message=None
                if success
                else json.dumps(result.get("error"), ensure_ascii=False),
            )
