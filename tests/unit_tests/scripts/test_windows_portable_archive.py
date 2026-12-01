from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest


def test_zip_with_seven_zip_preserves_long_paths_and_release_identity(tmp_path):
    if sys.platform != "win32":
        pytest.skip("Windows portable packaging integration")
    seven_zip = os.getenv("JIUWENSWARM_TEST_7ZIP") or shutil.which("7z")
    if not seven_zip:
        pytest.skip("Set JIUWENSWARM_TEST_7ZIP to a local 7z.exe or 7za.exe")
    app = tmp_path / "app with spaces"
    required = [
        "WorkSwarm.exe", "resources/app/main.cjs", "resources/app/package.json",
        "resources/backend/workswarm.exe",
        "resources/backend/_internal/jiuwenswarm/channels/web/frontend/dist/index.html",
    ]
    for entry in required:
        path = app / entry
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture", encoding="utf-8")
    archive_name = "WorkSwarm-0.2.9-linggan-0.0.1-windows-x64-portable"
    (app / "resources/app/package.json").write_text(json.dumps({
        "version": "0.2.9", "portableBaseName": archive_name,
    }), encoding="utf-8")
    relative = Path("resources") / "嵌套依赖" / ("dependency-" * 6) / ("module-" * 10) / ("nested-" * 10) / "内容.txt"
    long_path = app / relative
    assert len(str(long_path)) > 260
    long_path.parent.mkdir(parents=True)
    long_path.write_text("long path payload", encoding="utf-8")
    script = Path(__file__).resolve().parents[3] / "scripts/build-electron-portable.ps1"
    result = subprocess.run([
        shutil.which("powershell.exe"), "-NoProfile", "-File", str(script),
        "-AppDirectory", str(app), "-OutputDirectory", str(tmp_path / "output"),
        "-Format", "zip", "-SevenZipPath", seven_zip,
    ], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    with zipfile.ZipFile(tmp_path / "output" / f"{archive_name}.zip") as archive:
        assert archive.testzip() is None
        assert all(entry in archive.namelist() for entry in required)
        assert archive.read(relative.as_posix()).decode() == "long path payload"
