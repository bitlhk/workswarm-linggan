"""Native execution boundary for the runner."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
from dataclasses import asdict
from typing import Any, Mapping, Protocol

from ._platform_compat import platform_proc as _platform_proc
from .contracts import InputError, NativeCall, NativeResult

logger = logging.getLogger(__name__)


class NativeExecutor(Protocol):
    async def run(self, call: NativeCall) -> NativeResult: ...


class ProcessNative:
    """One adapter per call; private role configuration travels only over stdin."""

    def __init__(self, command: list[str], *, cancel: asyncio.Event | None = None,
                 role_configs: Mapping[str, Any] | None = None,
                 runtime_config: Mapping[str, Any] | None = None) -> None:
        if not command or any(not isinstance(part, str) or not part for part in command):
            raise InputError('RUNTIME_NOT_READY', 'native command 必须是非空 argv')
        self.command = list(command)
        self.cancel = cancel
        self.role_configs = dict(role_configs or {})
        self.runtime_config = dict(runtime_config or {})
        # Runtime settings must not replace the per-call role, prompt,
        # permissions, evidence or private model selected by the runner.
        if set(self.runtime_config) & (set(NativeCall.__dataclass_fields__) | {'model_config'}):
            raise InputError('RUNTIME_NOT_READY', 'native runtime 配置不能覆盖调用边界')

    async def run(self, call: NativeCall) -> NativeResult:
        if self.cancel is not None and self.cancel.is_set():
            raise asyncio.CancelledError()
        private = self.role_configs.get(call.role) or {}
        frame = {**asdict(call), **self.runtime_config}
        for key in ('judge_evidence','task_environment','task_plugin','experimental_frozen_plugin','experimental_manual_permission','experimental_system_input','experimental_permission_disabled','skill_load_evidence','turns'):
            if frame.get(key) is None:
                frame.pop(key,None)
        if private:
            frame['model_config'] = private
        secrets = [value for key, value in private.items()
                   if isinstance(value, str) and value and key in ('api_key', 'token', 'secret')]
        bridge_token = os.environ.get('JIUWENSWARM_SSO_BRIDGE_TOKEN')
        if isinstance(bridge_token, str) and bridge_token:
            secrets.append(bridge_token)
        child_env = _platform_proc.ensure_direct_no_proxy(
            _platform_proc.utf8_env(),
            [str(private.get('base_url') or '')] if isinstance(private, Mapping) else (),
        )
        process = await asyncio.create_subprocess_exec(
            *self.command, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env=child_env,
            **_platform_proc.popen_isolated_kwargs(),
        )
        tree = _ProcessTree(process.pid)
        # Capture the adapter's birth identity before releasing its stdin. A
        # later orphan must never be inferred from its historical PID alone.
        try:
            await tree.observe()
        except asyncio.CancelledError:
            communication = asyncio.create_task(process.communicate())
            cleanup = asyncio.create_task(_stop_group(process, communication, tree))
            confirmed = await asyncio.shield(cleanup)
            if not confirmed:
                return NativeResult(status='failed', error='EXECUTION_UNCONFIRMED', exit_confirmed=False)
            raise
        communication = asyncio.create_task(process.communicate(
            json.dumps(frame, ensure_ascii=False).encode('utf-8') + b'\n'))
        tracking_stop = asyncio.Event()
        tracking = asyncio.create_task(tree.watch(tracking_stop))
        cancellation = asyncio.create_task(self.cancel.wait()) if self.cancel else None
        try:
            waiting = {communication}
            if cancellation:
                waiting.add(cancellation)
            done, _ = await asyncio.wait(waiting, timeout=max(float(call.timeout_seconds), .01) + 1,
                                         return_when=asyncio.FIRST_COMPLETED)
            if cancellation in done and self.cancel and self.cancel.is_set():
                if await _stop_group(process, communication, tree):
                    raise asyncio.CancelledError()
                return NativeResult(status='failed', error='EXECUTION_UNCONFIRMED', exit_confirmed=False)
            if communication not in done:
                confirmed = await _stop_group(process, communication, tree)
                return NativeResult(status='failed', error='EXECUTION_TIMEOUT', exit_confirmed=confirmed)
            stdout, _stderr = communication.result()
            tracking_stop.set()
            await tracking
            current = await tree.observe()
            lingering = bool(tree.alive(current))
            cleaned_lingering = True
            if lingering:
                cleaned_lingering = await _stop_group(process, communication, tree)
            try:
                payload = json.loads(stdout.decode('utf-8'))
                if not isinstance(payload, dict):
                    raise ValueError('native result is not an object')
            except (ValueError, UnicodeDecodeError):
                # Adapter exit alone says nothing about an unobserved native
                # child, especially after a crash or a malformed envelope.
                return NativeResult(status='failed', error='NATIVE_RESULT_INVALID', exit_confirmed=False)
            payload = _redact(payload, secrets)
            status = payload.get('status', 'failed')
            if status not in ('completed', 'failed', 'cancelled') or process.returncode:
                detail = payload.get('error')
                return NativeResult(status='failed',
                                    error='NATIVE_PROCESS_FAILED' + (f': {detail}' if detail else ''),
                                    exit_confirmed=payload.get('exit_confirmed') is True and tree.reliable
                                    and not lingering)
            if (lingering and not cleaned_lingering) or not tree.reliable:
                logger.warning(
                    'ProcessNative execution unconfirmed: lingering=%s cleaned=%s reliable=%s',
                    lingering, cleaned_lingering, tree.reliable,
                )
                return NativeResult(status='failed', error='EXECUTION_UNCONFIRMED', exit_confirmed=False)
            return NativeResult(
                status=status, output=payload.get('output'),
                artifact_refs=tuple(payload.get('artifact_refs') or ()),
                event_refs=tuple(payload.get('event_refs') or ()), usage=payload.get('usage'),
                session_ref=payload.get('session_ref'),
                exit_confirmed=payload.get('exit_confirmed') is True,
                error=payload.get('error'),
                turn_outputs=tuple(payload.get('turn_outputs') or ()),
            )
        except asyncio.CancelledError:
            if await _stop_group(process, communication, tree):
                raise
            return NativeResult(status='failed', error='EXECUTION_UNCONFIRMED', exit_confirmed=False)
        finally:
            tracking_stop.set()
            await asyncio.gather(tracking, return_exceptions=True)
            if cancellation:
                cancellation.cancel()
                await asyncio.gather(cancellation, return_exceptions=True)
            if process.returncode is None:
                await _stop_group(process, communication, tree)
            if not communication.done():
                communication.cancel()
            await asyncio.gather(communication, return_exceptions=True)


class _ProcessTree:
    """Keep only observed descendants and compare their birth identities."""

    def __init__(self, pid):
        self.pid = pid
        self.owned = {}
        self.reliable = True

    async def observe(self):
        try:
            current = await _process_table()
        except (InputError, OSError, ValueError, UnicodeError):
            self.reliable = False
            return {}
        if self.pid not in self.owned:
            if self.pid not in current:
                self.reliable = False
                return current
            self.owned[self.pid] = current[self.pid]
        roots = {pid for pid, identity in self.owned.items()
                 if pid in current and current[pid][2] == identity[2]}
        # Exited descendants cannot come back; drop them so legitimate OS PID
        # wrap-around reuse under our live roots never poisons reliability.
        for stale_pid in [
            pid for pid, identity in self.owned.items()
            if pid != self.pid and (pid not in current or current[pid][2] != identity[2])
        ]:
            del self.owned[stale_pid]
        for pid, identity in _descendants(current, roots).items():
            previous = self.owned.get(pid)
            if previous is not None and previous[2] != identity[2]:
                self.reliable = False
                continue
            self.owned[pid] = identity
        return current

    def alive(self, current):
        return {pid for pid, identity in self.owned.items() if pid in current
                and current[pid][2] == identity[2] and not current[pid][1].startswith('Z')}

    async def watch(self, stop):
        # Fast initial sampling catches short-lived detached children; back off
        # to 0.5s so long-running calls do not exhaust macOS PID space via ps.
        interval = 0.02
        while not stop.is_set():
            await self.observe()
            try:
                await asyncio.wait_for(stop.wait(), interval)
            except TimeoutError:
                interval = min(0.5, interval * 1.5)


async def _stop_group(process, communication, tree=None):
    # Keep communicate alive while reaping: full stderr pipes otherwise deadlock wait().
    tree = tree if tree is not None else _ProcessTree(process.pid)
    initial = await tree.observe()
    _signal_owned(tree.owned, initial, False)
    if process.returncode is None and process.pid not in initial:
        # The unreaped direct child is owned by this subprocess handle even if
        # querying the rest of the process tree is unavailable.
        try:
            process.terminate()
        except (ProcessLookupError, PermissionError, OSError):
            pass
    try:
        await asyncio.wait_for(asyncio.shield(communication), 1)
    except (TimeoutError, asyncio.CancelledError):
        pass
    current = await tree.observe()
    _signal_owned(tree.owned, current, True)
    if process.returncode is None:
        try:
            process.kill()
        except (ProcessLookupError, PermissionError, OSError):
            pass
    try:
        await asyncio.wait_for(asyncio.shield(communication), 3)
    except (TimeoutError, asyncio.CancelledError):
        return False
    deadline = asyncio.get_running_loop().time() + 2
    while True:
        current = await tree.observe()
        alive = tree.alive(current)
        if not alive:
            return tree.reliable
        if asyncio.get_running_loop().time() >= deadline:
            return False
        await asyncio.sleep(.02)


async def _process_table():
    try:
        return await _platform_proc.observe_process_table()
    except InputError:
        raise
    except Exception as exc:
        raise InputError('EXECUTION_UNCONFIRMED', f'无法核验原生进程树: {type(exc).__name__}') from None


def _descendants(table, roots):
    owned = {pid: table[pid] for pid in roots if pid in table}
    while True:
        children = {pid: row for pid, row in table.items() if row[0] in owned and pid not in owned}
        if not children:
            return owned
        owned.update(children)


def _signal_owned(owned, current, sig):
    force = sig is True or (hasattr(signal, 'SIGKILL') and sig == signal.SIGKILL)
    _platform_proc.signal_owned_tree(owned, current, force=force)


def _redact(value, secrets):
    if isinstance(value, str):
        for secret in sorted(secrets, key=len, reverse=True):
            value = value.replace(secret, '[REDACTED]')
        return value
    if isinstance(value, dict):
        return {key: _redact(item, secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item, secrets) for item in value]
    return value
