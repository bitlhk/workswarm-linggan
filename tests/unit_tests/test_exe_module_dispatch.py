# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Frozen executable's ``-m`` argument contract."""

from __future__ import annotations

import argparse
import io
import importlib.util
from pathlib import Path
import runpy
import sys
import zipfile

import pytest


def test_frozen_module_receives_only_its_own_arguments(monkeypatch) -> None:
    entry_path = Path(__file__).resolve().parents[2] / "scripts" / "jiuwenswarm_exe_entry.py"
    spec = importlib.util.spec_from_file_location("test_exe_module_dispatch_entry", entry_path)
    assert spec is not None and spec.loader is not None
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)

    original_argv = [
        "workswarm.exe",
        "-m",
        "jiuwenswarm.server.worker.main",
        "--socket",
        "worker.pipe",
    ]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", original_argv)
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)

    def run_module(module_name: str, *, run_name: str, alter_sys: bool) -> None:
        assert module_name == "jiuwenswarm.server.worker.main"
        assert run_name == "__main__"
        assert alter_sys is True
        parser = argparse.ArgumentParser()
        parser.add_argument("--socket", required=True)
        assert parser.parse_args(sys.argv[1:]).socket == "worker.pipe"

    monkeypatch.setattr(runpy, "run_module", run_module)
    assert entry._dispatch() == 0
    assert sys.argv is original_argv


def _entry_module():
    entry_path = Path(__file__).resolve().parents[2] / "scripts" / "jiuwenswarm_exe_entry.py"
    spec = importlib.util.spec_from_file_location("test_exe_script_dispatch_entry", entry_path)
    assert spec is not None and spec.loader is not None
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    return entry


@pytest.mark.parametrize("mode", ["script", "command", "stdin", "module"])
@pytest.mark.parametrize("fail_after_import", [False, True])
def test_frozen_dispatch_imports_from_bundled_archive_and_restores_path(
    monkeypatch, tmp_path: Path, mode: str, fail_after_import: bool
) -> None:
    entry = _entry_module()
    archive = tmp_path / "base_library.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("frozen_archive_probe.py", "VALUE = 'bundled-ok'\n")
    work = tmp_path / "work"
    work.mkdir()
    marker = tmp_path / "archive-result.txt"
    code = (
        "import frozen_archive_probe\n"
        "from pathlib import Path\n"
        f"Path({str(marker)!r}).write_text(frozen_archive_probe.VALUE)\n"
    )
    if fail_after_import:
        code += "raise RuntimeError('failure after archive import')\n"
    if mode == "script":
        skill = tmp_path / "skill"
        skill.mkdir()
        script = skill / "probe.py"
        script.write_text(code, encoding="utf-8")
        original_argv = ["python3", str(script)]
    elif mode == "command":
        original_argv = ["python3", "-c", code]
    elif mode == "stdin":
        original_argv = ["python3", "-"]
        monkeypatch.setattr(sys, "stdin", io.StringIO(code))
    else:
        (work / "frozen_archive_module.py").write_text(code, encoding="utf-8")
        original_argv = ["python3", "-m", "frozen_archive_module"]

    runtime_path = [str(archive), *sys.path]
    monkeypatch.setattr(sys, "path", list(runtime_path))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", original_argv)
    monkeypatch.setattr(entry, "_ORIGINAL_CWD", str(work), raising=False)
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)
    monkeypatch.chdir(work)
    try:
        if fail_after_import:
            with pytest.raises(RuntimeError, match="failure after archive import"):
                entry._dispatch()
        else:
            assert entry._dispatch() == 0
    finally:
        sys.modules.pop("frozen_archive_probe", None)

    assert marker.read_text(encoding="utf-8") == "bundled-ok"
    assert sys.path == runtime_path
    assert sys.argv is original_argv


@pytest.mark.parametrize("flag", ["-I", "-P"])
def test_frozen_isolated_dispatch_keeps_archive_without_importing_from_cwd(
    monkeypatch, tmp_path: Path, flag: str
) -> None:
    entry = _entry_module()
    archive = tmp_path / "base_library.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("frozen_isolated_probe.py", "VALUE = 'bundled-ok'\n")
    work = tmp_path / "work"
    work.mkdir()
    (work / "frozen_isolated_probe.py").write_text(
        "raise AssertionError('isolated call imported the working directory')\n", encoding="utf-8"
    )
    marker = tmp_path / "isolated-result.txt"
    code = (
        "import frozen_isolated_probe\n"
        "from pathlib import Path\n"
        f"Path({str(marker)!r}).write_text(frozen_isolated_probe.VALUE)\n"
    )
    runtime_path = [str(archive), *(item for item in sys.path if item)]
    original_argv = ["python3", flag, "-c", code]
    monkeypatch.setattr(sys, "path", list(runtime_path))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", original_argv)
    monkeypatch.setattr(entry, "_ORIGINAL_CWD", str(work), raising=False)
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)
    monkeypatch.chdir(work)
    try:
        assert entry._dispatch() == 0
    finally:
        sys.modules.pop("frozen_isolated_probe", None)

    assert marker.read_text(encoding="utf-8") == "bundled-ok"
    assert sys.path == runtime_path
    assert sys.argv is original_argv


def test_frozen_script_strips_interpreter_options(monkeypatch, tmp_path: Path) -> None:
    entry = _entry_module()
    script = tmp_path / "helper.py"
    script.write_text("pass\n", encoding="utf-8")
    original_argv = [
        "workswarm",
        "-I",
        "-S",
        str(script),
        "/bin/sh",
        "-c",
        "printf ok",
    ]
    observed = {}
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", original_argv)
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)

    def run_path(path: str, *, run_name: str) -> None:
        observed["path"] = path
        observed["run_name"] = run_name
        observed["argv"] = list(sys.argv)

    monkeypatch.setattr(runpy, "run_path", run_path)
    assert entry._dispatch() == 0
    assert observed == {
        "path": str(script),
        "run_name": "__main__",
        "argv": [str(script), "/bin/sh", "-c", "printf ok"],
    }
    assert sys.argv is original_argv


def test_frozen_script_missing_is_an_error(monkeypatch, tmp_path: Path) -> None:
    entry = _entry_module()
    missing = tmp_path / "missing-helper.py"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", ["workswarm", "-I", "-S", str(missing), "/bin/sh"])
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)

    with pytest.raises(FileNotFoundError, match="frozen Python script not found"):
        entry._dispatch()


def test_frozen_unknown_child_arguments_are_an_error(monkeypatch) -> None:
    entry = _entry_module()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", ["workswarm", "--unknown-child-mode"])
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)

    with pytest.raises(ValueError, match="unsupported frozen child arguments"):
        entry._dispatch()


def test_frozen_inline_python_executes_and_restores_argv(monkeypatch, tmp_path: Path) -> None:
    entry = _entry_module()
    marker = tmp_path / "inline.txt"
    code = f"from pathlib import Path; Path({str(marker)!r}).write_text('ok')"
    original_argv = ["python3", "-I", "-c", code, "argument"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", original_argv)
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)

    assert entry._dispatch() == 0
    assert marker.read_text(encoding="utf-8") == "ok"
    assert sys.argv is original_argv


def test_frozen_inline_python_preserves_parent_cwd(monkeypatch, tmp_path: Path) -> None:
    entry = _entry_module()
    parent_cwd = tmp_path / "requested-workdir"
    data_cwd = tmp_path / "workswarm-data"
    parent_cwd.mkdir()
    data_cwd.mkdir()
    original_argv = ["python3", "-c", "from pathlib import Path; Path('cwd.txt').write_text('ok')"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", original_argv)
    monkeypatch.setattr(entry, "_ORIGINAL_CWD", str(parent_cwd), raising=False)
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)
    monkeypatch.chdir(data_cwd)

    assert entry._dispatch() == 0
    assert (parent_cwd / "cwd.txt").read_text(encoding="utf-8") == "ok"
    assert not (data_cwd / "cwd.txt").exists()
    assert sys.argv is original_argv


def test_frozen_stdin_python_executes_in_parent_cwd(monkeypatch, tmp_path: Path) -> None:
    entry = _entry_module()
    parent_cwd = tmp_path / "requested-workdir"
    data_cwd = tmp_path / "workswarm-data"
    parent_cwd.mkdir()
    data_cwd.mkdir()
    original_argv = ["python3", "-I", "-"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", original_argv)
    monkeypatch.setattr(
        sys, "stdin", io.StringIO("from pathlib import Path; Path('stdin.txt').write_text('ok')")
    )
    monkeypatch.setattr(entry, "_ORIGINAL_CWD", str(parent_cwd), raising=False)
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)
    monkeypatch.chdir(data_cwd)

    assert entry._dispatch() == 0
    assert (parent_cwd / "stdin.txt").read_text(encoding="utf-8") == "ok"
    assert not (data_cwd / "stdin.txt").exists()
    assert sys.argv is original_argv


def test_frozen_command_does_not_execute_python_file_argument(monkeypatch, tmp_path: Path) -> None:
    entry = _entry_module()
    argument = tmp_path / "input.py"
    marker = tmp_path / "command.txt"
    argument.write_text("raise AssertionError('must not execute')\n", encoding="utf-8")
    original_argv = [
        "python3",
        "-c",
        f"import sys; from pathlib import Path; Path({str(marker)!r}).write_text(sys.argv[1])",
        str(argument),
    ]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", original_argv)
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)

    assert entry._dispatch() == 0
    assert marker.read_text(encoding="utf-8") == str(argument)
    assert sys.argv is original_argv


def test_frozen_stdin_does_not_execute_python_file_argument(monkeypatch, tmp_path: Path) -> None:
    entry = _entry_module()
    argument = tmp_path / "input.py"
    marker = tmp_path / "stdin-argument.txt"
    argument.write_text("raise AssertionError('must not execute')\n", encoding="utf-8")
    original_argv = ["python3", "-", str(argument)]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", original_argv)
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(
            f"import sys; from pathlib import Path; Path({str(marker)!r}).write_text(sys.argv[1])"
        ),
    )
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)

    assert entry._dispatch() == 0
    assert marker.read_text(encoding="utf-8") == str(argument)
    assert sys.argv is original_argv


def test_frozen_module_keeps_python_file_argument(monkeypatch) -> None:
    entry = _entry_module()
    original_argv = ["python3", "-m", "probe_module", "input.py"]
    observed = {}
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", original_argv)
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)
    monkeypatch.setattr(
        runpy,
        "run_module",
        lambda name, *, run_name, alter_sys: observed.update(
            name=name, run_name=run_name, alter_sys=alter_sys, argv=list(sys.argv)
        ),
    )

    assert entry._dispatch() == 0
    assert observed == {
        "name": "probe_module",
        "run_name": "__main__",
        "alter_sys": True,
        "argv": ["probe_module", "input.py"],
    }
    assert sys.argv is original_argv


def test_frozen_script_keeps_command_and_module_literal_arguments(monkeypatch, tmp_path: Path) -> None:
    entry = _entry_module()
    marker = tmp_path / "script-arguments.txt"
    script = tmp_path / "probe.py"
    script.write_text(
        f"import sys\nfrom pathlib import Path\nPath({str(marker)!r}).write_text('|'.join(sys.argv[1:]))\n",
        encoding="utf-8",
    )
    original_argv = ["python3", str(script), "-c", "literal", "-m", "also-literal"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", original_argv)
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)

    assert entry._dispatch() == 0
    assert marker.read_text(encoding="utf-8") == "-c|literal|-m|also-literal"
    assert sys.argv is original_argv


def test_frozen_script_imports_neighbor_from_script_directory(monkeypatch, tmp_path: Path) -> None:
    entry = _entry_module()
    script_directory = tmp_path / "skill"
    other_cwd = tmp_path / "work"
    script_directory.mkdir()
    other_cwd.mkdir()
    (script_directory / "neighbor.py").write_text("VALUE = 'neighbor-ok'\n", encoding="utf-8")
    marker = tmp_path / "neighbor-result.txt"
    script = script_directory / "probe.py"
    script.write_text(
        f"import neighbor\nfrom pathlib import Path\nPath({str(marker)!r}).write_text(neighbor.VALUE)\n",
        encoding="utf-8",
    )
    original_argv = ["python3", str(script)]
    original_path = list(sys.path)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", original_argv)
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)
    monkeypatch.chdir(other_cwd)

    assert entry._dispatch() == 0
    assert marker.read_text(encoding="utf-8") == "neighbor-ok"
    assert sys.path == original_path
    assert sys.argv is original_argv


@pytest.mark.parametrize("mode", ["command", "stdin", "module"])
def test_frozen_non_script_modes_import_from_working_directory(
    monkeypatch, tmp_path: Path, mode: str
) -> None:
    entry = _entry_module()
    work = tmp_path / "work"
    data = tmp_path / "data"
    work.mkdir()
    data.mkdir()
    (work / "frozen_neighbor_probe.py").write_text("VALUE = 'local-ok'\n", encoding="utf-8")
    marker = tmp_path / f"{mode}.txt"
    code = (
        "import frozen_neighbor_probe\n"
        "from pathlib import Path\n"
        f"Path({str(marker)!r}).write_text(frozen_neighbor_probe.VALUE)\n"
    )
    if mode == "command":
        original_argv = ["python3", "-c", code]
    elif mode == "stdin":
        original_argv = ["python3", "-"]
        monkeypatch.setattr(sys, "stdin", io.StringIO(code))
    else:
        (work / "frozen_module_probe.py").write_text(code, encoding="utf-8")
        original_argv = ["python3", "-m", "frozen_module_probe"]

    original_path = list(sys.path)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", original_argv)
    monkeypatch.setattr(entry, "_ORIGINAL_CWD", str(work), raising=False)
    monkeypatch.setattr(entry, "_ensure_stdio", lambda: None)
    monkeypatch.chdir(data)
    try:
        assert entry._dispatch() == 0
    finally:
        sys.modules.pop("frozen_neighbor_probe", None)
        sys.modules.pop("frozen_module_probe", None)

    assert marker.read_text(encoding="utf-8") == "local-ok"
    assert sys.path == original_path
    assert sys.argv is original_argv
