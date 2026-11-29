#!/usr/bin/env python3
"""Verify that the frozen backend executes POSIX shell commands for real."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shlex
import sys
import tempfile


async def _execute(shell, command: str, cwd: Path):
    result = await shell.execute_cmd(command, cwd=str(cwd), timeout=15, shell_type="sh")
    if result.data is None:
        raise RuntimeError(f"shell returned no execution data: {result}")
    return result


async def _verify() -> dict[str, object]:
    if not getattr(sys, "frozen", False):
        raise RuntimeError("frozen shell verification must run inside the packaged backend")

    from openjiuwen.core.sys_operation import LocalWorkConfig, SysOperation, SysOperationCard

    operation = SysOperation(
        SysOperationCard(
            id="frozen-shell-build-probe",
            work_config=LocalWorkConfig(shell_allowlist=None),
        )
    )
    shell = operation.shell()
    with tempfile.TemporaryDirectory(prefix="workswarm-frozen-shell-") as temporary:
        root = Path(temporary).resolve()

        stdout_result = await _execute(shell, "printf 'WS_STDOUT_OK\\n'", root)
        if stdout_result.data.exit_code != 0 or stdout_result.data.stdout != "WS_STDOUT_OK\n":
            raise RuntimeError(f"stdout probe failed: {stdout_result}")

        stderr_result = await _execute(
            shell,
            "/bin/sh -c 'printf \"WS_STDERR_OK\\n\" >&2; exit 7'",
            root,
        )
        if stderr_result.data.exit_code != 7 or stderr_result.data.stderr != "WS_STDERR_OK\n":
            raise RuntimeError(f"stderr/exit probe failed: {stderr_result}")

        shell_file = root / "shell-marker.txt"
        write_result = await _execute(
            shell,
            f"printf 'WS_FILE_OK\\n' > {shlex.quote(str(shell_file))}",
            root,
        )
        if write_result.data.exit_code != 0 or shell_file.read_text(encoding="utf-8") != "WS_FILE_OK\n":
            raise RuntimeError(f"shell file probe failed: {write_result}")

        python_file = root / "python-probe.py"
        python_marker = root / "python-marker.txt"
        python_file.write_text(
            "from pathlib import Path\n"
            f"Path({str(python_marker)!r}).write_text('WS_PYTHON_FILE_OK\\n', encoding='utf-8')\n"
            "print('WS_PYTHON_OK')\n",
            encoding="utf-8",
        )
        python_command = "python3"
        inline_code = "print('WS_PYTHON_INLINE_OK')"
        python_inline_result = await _execute(
            shell,
            f"{python_command} -c {shlex.quote(inline_code + '; import os; print(os.getcwd())')}",
            root,
        )
        if (
            python_inline_result.data.exit_code != 0
            or python_inline_result.data.stdout != f"WS_PYTHON_INLINE_OK\n{root}\n"
        ):
            raise RuntimeError(f"frozen Python inline probe failed: {python_inline_result}")

        stdin_marker = root / "python-stdin-marker.txt"
        stdin_code = (
            "from pathlib import Path\n"
            "Path('python-stdin-marker.txt').write_text('WS_PYTHON_STDIN_OK\\n', encoding='utf-8')\n"
            "print('WS_PYTHON_STDIN_OK')\n"
        )
        python_stdin_result = await _execute(
            shell,
            f"printf %s {shlex.quote(stdin_code)} | {python_command} -",
            root,
        )
        if (
            python_stdin_result.data.exit_code != 0
            or python_stdin_result.data.stdout != "WS_PYTHON_STDIN_OK\n"
            or stdin_marker.read_text(encoding="utf-8") != "WS_PYTHON_STDIN_OK\n"
        ):
            raise RuntimeError(f"frozen Python stdin probe failed: {python_stdin_result}")

        python_result = await _execute(
            shell,
            f"{python_command} {shlex.quote(str(python_file))}",
            root,
        )
        if (
            python_result.data.exit_code != 0
            or python_result.data.stdout != "WS_PYTHON_OK\n"
            or python_marker.read_text(encoding="utf-8") != "WS_PYTHON_FILE_OK\n"
        ):
            raise RuntimeError(f"frozen Python script probe failed: {python_result}")

        return {
            "frozen": True,
            "platform": sys.platform,
            "stdout": "PASS",
            "stderr_exit": "PASS",
            "shell_file": "PASS",
            "frozen_python_inline": "PASS",
            "frozen_python_stdin": "PASS",
            "frozen_python_script": "PASS",
        }


def main() -> int:
    receipt = asyncio.run(_verify())
    print(json.dumps(receipt, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
