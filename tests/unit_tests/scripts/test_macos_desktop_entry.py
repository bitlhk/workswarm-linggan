# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Default macOS entry delegates to the full Electron desktop build."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[3]


def _bash() -> str:
    if os.name == "nt":
        git_bash = Path("C:/Program Files/Git/bin/bash.exe")
        if git_bash.is_file():
            return str(git_bash)
        pytest.skip("Git Bash is required for the macOS entry delegation test")
    executable = shutil.which("bash")
    if executable is None:
        pytest.skip("Bash is required for the macOS entry delegation test")
    return executable


@pytest.mark.parametrize("exit_code", [0, 7])
def test_macos_entry_forwards_options_signing_environment_and_exit_status(tmp_path, exit_code):
    scripts = tmp_path / "checkout with spaces" / "scripts"
    scripts.mkdir(parents=True)
    entry = scripts / "build-macos.sh"
    entry.write_text((ROOT / "scripts/build-macos.sh").read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    (scripts / "build-electron-exe.sh").write_text(
        '#!/usr/bin/env bash\n'
        'printf "OPTION=<%s>\\n" "$@"\n'
        'printf "SIGN=<%s> NOTARIZE=<%s> NOSIGN=<%s>\\n" "$SIGN_IDENTITY" "$NOTARIZE" "$NOSIGN"\n'
        'exit "$ENTRY_TEST_EXIT"\n',
        encoding="utf-8", newline="\n",
    )
    platform = tmp_path / "platform.sh"
    platform.write_text('uname() { printf "Darwin\\n"; }\n', encoding="utf-8", newline="\n")
    env = dict(os.environ)
    env.pop('JIUWENSWARM_MACOS_LEGACY_PYWEBVIEW', None)
    env.update({
        "BASH_ENV": platform.as_posix(),
        "SIGN_IDENTITY": "Developer ID Application: Test Identity",
        "NOTARIZE": "1", "NOSIGN": "0", "ENTRY_TEST_EXIT": str(exit_code),
    })
    result = subprocess.run(
        [_bash(), entry.as_posix(), "--test", "--frontend-only"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == exit_code, result.stderr
    assert result.stdout.splitlines() == [
        "OPTION=<--test>", "OPTION=<--frontend-only>",
        "SIGN=<Developer ID Application: Test Identity> NOTARIZE=<1> NOSIGN=<0>",
    ]


def test_macos_entry_rejects_other_platforms_before_starting_the_builder(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    entry = scripts / "build-macos.sh"
    entry.write_text((ROOT / "scripts/build-macos.sh").read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    (scripts / "build-electron-exe.sh").write_text('echo BUILDER_STARTED\n', encoding="utf-8", newline="\n")
    platform = tmp_path / "platform.sh"
    platform.write_text('uname() { printf "Linux\\n"; }\n', encoding="utf-8", newline="\n")
    env = dict(os.environ, BASH_ENV=platform.as_posix())
    env.pop('JIUWENSWARM_MACOS_LEGACY_PYWEBVIEW', None)
    result = subprocess.run(
        [_bash(), entry.as_posix()], cwd=tmp_path, env=env,
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 1
    assert "requires macOS" in result.stderr
    assert "BUILDER_STARTED" not in result.stdout


def test_macos_implementation_requires_sso_shell_and_bundles_the_current_backend():
    source = (ROOT / "scripts/build-electron-exe.sh").read_text(encoding="utf-8")
    assert 'cp "$DESKTOP_DIR/linggan_sso.cjs" "$APP_DIR/"' in source
    assert 'cp "$DESKTOP_DIR/linggan_login.cjs" "$APP_DIR/"' in source
    required = source.split("REQUIRED_FILES=(", 1)[1].split(")", 1)[0]
    assert "linggan_sso.cjs" in required
    assert "linggan_login.cjs" in required
    assert "uv sync --locked --extra dev" in source
    assert "ELECTRON=true npm run build" in source
    assert "uv run pyinstaller scripts/jiuwenswarm.spec --noconfirm" in source
    assert 'cp -R "$BACKEND_DIST/"* "$BACKEND_DIR/"' in source


def test_explicit_legacy_mode_keeps_the_original_flow(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    source = (ROOT / "scripts/build-macos.sh").read_text(encoding="utf-8")
    entry = scripts / "build-macos.sh"
    entry.write_text(
        source.split("BUILD_CONFIG_SHELL=", 1)[0] + 'printf "LEGACY_FLOW\\n"\n',
        encoding="utf-8", newline="\n",
    )
    (scripts / "build-electron-exe.sh").write_text('echo ELECTRON_FLOW\n', encoding="utf-8", newline="\n")
    result = subprocess.run(
        [_bash(), entry.as_posix()], cwd=tmp_path,
        env=dict(os.environ, JIUWENSWARM_MACOS_LEGACY_PYWEBVIEW="1"),
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "LEGACY_FLOW"
