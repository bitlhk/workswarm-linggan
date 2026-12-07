"""Supervise one owned runner per frozen run; credentials travel over stdin."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import signal
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psutil

from flash_lab_models import LabError
from vendor_compat import load_platform_fs, load_platform_proc

_PLATFORM_FS = load_platform_fs()
_PLATFORM_PROC = load_platform_proc()

_TERMINAL = {"completed", "failed", "terminated", "incomplete"}
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_PROCESSES: dict[str, tuple[subprocess.Popen, str]] = {}


@contextmanager
def run_lock(root: Path, name: str = "process.lock"):
    """Serialize threads and host processes using the same durable run."""
    root = Path(root)
    key = str(root.resolve() / name)
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(key, threading.RLock())
    with lock:
        with _PLATFORM_FS.run_file_lock(root / name):
            yield


def start_run(run_id: str, *, expected_plan_digest: str | None, services: Any) -> dict[str, Any]:
    root = _run_root(run_id, services)
    with run_lock(root):
        plan_path = root / "plan.json"
        plan = _load(plan_path)
        if plan is None:
            raise LabError("RUN_NOT_FOUND", f"运行不存在: {run_id}")
        digest = plan_digest(plan)
        if expected_plan_digest and expected_plan_digest != digest:
            raise LabError("PLAN_CHANGED", "冻结计划摘要已变化")
        terminal = _final_state(_load(root / "final.json"))
        state = _load(root / "process.json")
        if terminal:
            return {"started": False, "state": terminal}
        if state:
            if state.get("state") in _TERMINAL:
                return {"started": False, "state": state["state"]}
            if _owned(state, root):
                return {"started": False, "state": "running", "pid": state["pid"]}
            return {"started": False, "state": "incomplete", "code": "EXECUTION_UNCONFIRMED"}

        if plan.get("baseline_input") is not None or plan.get("material_submission_id"):
            from flash_lab_equivalence import check_preflight
            checked=check_preflight(services,root.parent.parent,plan.get('material_submission_id'),
                                    (plan.get('task_input') or {}).get('source_task'))
            detail='、'.join(checked.get('missing',[])[:4])
            raise LabError("ENVIRONMENT_NOT_VERIFIED", "原任务运行环境尚未证明可以等价重放，不能启动候选优化"+(f"；待核：{detail}" if detail else ''))

        if plan.get("source_digest"):
            from flash_lab_preparation import _source_digest
            source = Path(plan.get("source_root") or "")
            if not source.is_dir() or _source_digest(source) != plan["source_digest"]:
                raise LabError("SOURCE_CHANGED", "源材料自创建后已变化，请重新预览并创建")
        resolver = getattr(services, "resolve_role_configs", None)
        roles = resolver((plan.get("effective_config") or {}).get("model_refs") or {}) if resolver else {}
        sampling = (plan.get("effective_config") or {}).get("sampling") or {}
        for role, private in roles.items():
            values = sampling.get(role) or {}
            if not isinstance(values, dict) or set(values) - {"temperature", "top_p", "max_tokens", "seed"}:
                raise LabError("MODEL_BACKEND_UNSUPPORTED", "角色采样参数不受支持")
            roles[role] = {**private, **values}
        command = services.runner_command(plan_path)
        token = secrets.token_hex(16)
        env_builder = getattr(services, "runner_env", None)
        child_env = env_builder(roles) if callable(env_builder) else _PLATFORM_PROC.ensure_direct_no_proxy(
            _PLATFORM_PROC.utf8_env(),
            [str(cfg.get("base_url") or "") for cfg in roles.values() if isinstance(cfg, dict)],
        )
        with (root / "runner.stdout.jsonl").open("ab") as stdout, (root / "runner.stderr.log").open("ab") as stderr:
            process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=stdout, stderr=stderr,
                env=child_env,
                **_PLATFORM_PROC.popen_isolated_kwargs(),
            )
        try:
            identity = _identity(process.pid)
            state = {**identity, "owner_token": token, "run_root": str(root),
                     "started_at": time.time(), "plan_digest": digest,
                     "state": "running", "exit_confirmed": False}
            _PROCESSES[str(root)] = (process, token)
            _save(root / "process.json", state)
            initialize = {"type": "initialize", "schema_version": 1,
                          "task_id": plan.get("task_id"), "run_id": plan.get("run_id"),
                          "experiment_id": plan.get("experiment_id"), "role_configs": roles}
            assert process.stdin is not None
            process.stdin.write(json.dumps(initialize, ensure_ascii=False).encode("utf-8") + b"\n")
            process.stdin.flush()
        except Exception:
            _PLATFORM_PROC.stop_process_group(process.pid, force=False, grace_seconds=0.5)
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                _PLATFORM_PROC.stop_process_group(process.pid, force=True, grace_seconds=0.0)
                process.wait(timeout=2)
            if process.stdin:
                process.stdin.close()
            _PROCESSES.pop(str(root), None)
            _save(root / "process.json", {"state": "failed", "exit_confirmed": True})
            raise LabError("RUNNER_START_FAILED", "运行器初始化失败") from None
        threading.Thread(target=_monitor, args=(root, process, token), daemon=True).start()
        return {"started": True, "state": "running", "pid": process.pid}


def stop_run(run_id: str, *, services: Any) -> dict[str, Any]:
    root = _run_root(run_id, services)
    with run_lock(root):
        state = _load(root / "process.json")
        if state and state.get("state") in _TERMINAL and state.get("exit_confirmed") is True:
            return {"requested": True, "exit_confirmed": True, "state": state["state"]}
        process = _owned(state, root) if state else None
        if process is None:
            return {"requested": True, "exit_confirmed": False,
                    "state": "incomplete", "code": "EXECUTION_UNCONFIRMED"}
        owned = [_identity(process.pid)]
        try:
            owned.extend(_identity(child.pid) for child in process.children(recursive=True))
        except psutil.Error:
            pass
        state["cancel_requested"] = True
        _save(root / "process.json", state)
        local = _PROCESSES.get(str(root))
        if local and local[1] == state["owner_token"]:
            pipe = local[0].stdin
            try:
                if pipe is not None and not pipe.closed:
                    pipe.write(json.dumps({"type": "cancel", "schema_version": 1,
                                           "run_id": run_id}).encode("utf-8") + b"\n")
                    pipe.flush()
            except (OSError, ValueError):
                pass
        # Give the runner time to cancel and reap separately grouped native children.
        alive = _wait_owned(owned, .75)
        for force, grace in ((False, .75), (True, 1.5)):
            if not alive:
                break
            for identity in reversed(alive):
                target = _matching(identity)
                if target is None:
                    continue
                try:
                    _PLATFORM_PROC.stop_process_group(target.pid, force=force, grace_seconds=0.0)
                except (ProcessLookupError, psutil.Error, OSError):
                    pass
            alive = _wait_owned(owned, grace)
        confirmed = not alive
        state.update(state="terminated" if confirmed else "incomplete", exit_confirmed=confirmed)
        _save(root / "process.json", state)
        return {"requested": True, "exit_confirmed": confirmed, "state": state["state"],
                **({} if confirmed else {"code": "EXECUTION_UNCONFIRMED"})}


def _monitor(root, process, token):
    returncode = process.wait()
    if process.stdin:
        process.stdin.close()
    with run_lock(root):
        state = _load(root / "process.json")
        if state and state.get("owner_token") == token:
            final = _load(root / "final.json")
            terminal = _final_state(final)
            if state.get("cancel_requested"):
                terminal = terminal or "terminated"
            confirmed = _group_exited(state.get("process_group"))
            if (final and final.get("execution_failed") is True
                    and (final.get("failure") or {}).get("exit_confirmed") is not True):
                confirmed = False
            if state.get("cancel_requested") and state.get("exit_confirmed") is False:
                confirmed = False
            state.update(state=(terminal or ("failed" if returncode else "incomplete")) if confirmed else "incomplete",
                         exit_confirmed=confirmed, returncode=returncode)
            _save(root / "process.json", state)
        local = _PROCESSES.get(str(root))
        if local and local[1] == token:
            _PROCESSES.pop(str(root), None)


def _identity(pid):
    process = psutil.Process(pid)
    return {"pid": pid, "create_time": process.create_time(),
            "command_digest": plan_digest({"argv": process.cmdline()}),
            "process_group": os.getpgid(pid) if not _PLATFORM_PROC.is_windows() else pid}


def _group_exited(group):
    if _PLATFORM_PROC.is_windows():
        return not _alive(group)
    for process in psutil.process_iter():
        try:
            if process.status() != psutil.STATUS_ZOMBIE and os.getpgid(process.pid) == group:
                return False
        except (psutil.NoSuchProcess, ProcessLookupError):
            continue
        except (psutil.AccessDenied, PermissionError):
            continue
    return True


def _matching(identity):
    try:
        process = psutil.Process(identity["pid"])
        if not process.is_running() or process.status() == psutil.STATUS_ZOMBIE:
            return None
        current = _identity(process.pid)
        if all(current.get(key) == identity.get(key)
               for key in ("pid", "create_time", "command_digest", "process_group")):
            return process
    except (psutil.Error, KeyError, OSError, ValueError):
        pass
    return None


def _same_run_root(recorded: Any, root: Path) -> bool:
    if not isinstance(recorded, str) or not recorded:
        return False
    expected = str(root)
    if recorded == expected:
        return True
    if _PLATFORM_PROC.is_windows():
        norm_a = recorded.replace("\\", "/").rstrip("/").lower()
        norm_b = expected.replace("\\", "/").rstrip("/").lower()
        return norm_a == norm_b
    return False


def _owned(state, root):
    if not state or not _same_run_root(state.get("run_root"), root) or not state.get("owner_token"):
        return None
    local = _PROCESSES.get(str(root))
    if local and local[1] != state["owner_token"]:
        return None
    return _matching(state)


def _wait_owned(identities, seconds):
    deadline = time.monotonic() + seconds
    while True:
        alive = [identity for identity in identities if _same_process_alive(identity)]
        if not alive or time.monotonic() >= deadline:
            return alive
        time.sleep(.02)


def _same_process_alive(identity):
    """A changed argv prevents signaling, but does not prove a process has exited."""
    try:
        process = psutil.Process(identity["pid"])
        return (process.create_time() == identity["create_time"]
                and process.is_running() and process.status() != psutil.STATUS_ZOMBIE)
    except psutil.NoSuchProcess:
        return False
    except (psutil.Error, KeyError, ValueError, OSError):
        return True  # Unknown state cannot confirm that cleanup completed.


def _final_state(final):
    if not final:
        return None
    if final.get("execution_failed") is True:
        return "failed"
    if "CANCELLED" in (final.get("reason_codes") or []):
        return "terminated"
    return final.get("status") or ("completed" if final.get("outcome") else None)


def plan_digest(plan: dict) -> str:
    return hashlib.sha256(json.dumps(plan, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def _run_root(run_id: str, services: Any) -> Path:
    data_root = getattr(services, "data_root", None)
    if data_root is None:
        raise LabError("RUNTIME_NOT_READY", "未配置 lab_data_root")
    if (not isinstance(run_id, str) or not run_id or "/" in run_id
            or "\\" in run_id or ".." in run_id):
        raise LabError("RUN_NOT_FOUND", "run_id 无效")
    data = Path(data_root).resolve()
    runs = data / "runs"
    root = (runs / run_id).resolve()
    if (not root.is_relative_to(data) or root.parent != runs
            or not (root / "plan.json").is_file()):
        raise LabError("RUN_NOT_FOUND", "运行不存在或目录越界")
    return root


def _save(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    _PLATFORM_FS.write_utf8_lf(temporary, json.dumps(value, ensure_ascii=False))
    _PLATFORM_FS._replace_with_retry(temporary, path)


def _load(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _alive(pid: Any) -> bool:
    try:
        process = psutil.Process(pid)
        return process.is_running() and process.status() != psutil.STATUS_ZOMBIE
    except (psutil.Error, TypeError, ValueError):
        return False
