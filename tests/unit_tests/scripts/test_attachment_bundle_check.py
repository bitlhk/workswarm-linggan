"""Archive-level checks; Mac GUI behavior remains a separate acceptance gate."""
import importlib.util
from pathlib import Path
import shutil

import pytest
from PyInstaller.archive.writers import CArchiveWriter, ZlibArchiveWriter

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("fault", [None, "missing_module", "stale_code", "stale_sso"])
def test_packaged_bridge_identity(tmp_path, monkeypatch, fault):
    spec = importlib.util.spec_from_file_location("bundle_check", ROOT / "scripts/verify_attachment_bundle.py")
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    resources = tmp_path / "dist/Test-Electron/Test.app/Contents/Resources"
    (resources / "app").mkdir(parents=True)
    (resources / "backend").mkdir()
    sso_relative = Path("jiuwenswarm/channels/desktop/electron/linggan_sso.cjs")
    (tmp_path / sso_relative).parent.mkdir(parents=True)
    shutil.copyfile(ROOT / sso_relative, tmp_path / sso_relative)
    shutil.copyfile(ROOT / sso_relative, resources / "app/linggan_sso.cjs")
    if fault == "stale_sso":
        (resources / "app/linggan_sso.cjs").write_text("stale")
    entries, codes = [], {}
    for index, name in enumerate(check.MODULES):
        relative = Path(name.replace(".", "/") + ".py")
        dest = tmp_path / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, dest)
        if fault == "missing_module" and index == 0:
            continue
        source = "STALE=True" if fault == "stale_code" and index == 0 else dest.read_bytes()
        codes[name] = compile(source, str(dest), "exec")
        entries.append((name, str(dest), "PYMODULE"))
    pyz = tmp_path / "PYZ.pyz"
    ZlibArchiveWriter(str(pyz), entries, codes)
    CArchiveWriter(str(resources / "backend/test-backend"), [("PYZ.pyz", str(pyz), False, "z")], "libpython3.11.so")
    monkeypatch.setattr(check, "ROOT", tmp_path)
    monkeypatch.setattr(check.subprocess, "check_output", lambda *a, **k: "fixture-commit")
    if fault:
        with pytest.raises(AssertionError):
            check.main()
        assert not (tmp_path / "dist/attachment-bundle-check.json").exists()
    else:
        check.main()
        assert (tmp_path / "dist/attachment-bundle-check.json").exists()
