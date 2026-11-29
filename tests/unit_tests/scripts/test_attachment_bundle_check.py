"""Archive-level checks; Mac GUI behavior remains a separate acceptance gate."""
import importlib.util
from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest
from PyInstaller.archive.writers import CArchiveWriter, ZlibArchiveWriter

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("fault", [None, "missing_module", "stale_code", "stale_sso", "stale_main"])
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
    main_relative = sso_relative.with_name("main.cjs")
    shutil.copyfile(ROOT / main_relative, tmp_path / main_relative)
    shutil.copyfile(ROOT / main_relative, resources / "app/main.cjs")
    if fault == "stale_main":
        (resources / "app/main.cjs").write_text("stale")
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
    (resources / "backend/python").symlink_to("test-backend")
    (resources / "backend/python3").symlink_to("test-backend")
    monkeypatch.setattr(check, "ROOT", tmp_path)
    monkeypatch.setattr(check.subprocess, "check_output", lambda *a, **k: "fixture-commit")
    # This fixture is an archive, not an executable. Mac CI runs the real probe.
    def fixture_probe(command, **kwargs):
        assert command == [str(resources / "backend/test-backend"),
                           str(tmp_path / "scripts/verify_desktop_tls_bundle.py")]
        assert kwargs["check"] is True and kwargs["timeout"] == 90
        return SimpleNamespace(stdout="archive fixture: TLS execution not run")
    monkeypatch.setattr(check.subprocess, "run", fixture_probe)
    if fault:
        with pytest.raises(AssertionError):
            check.main()
        assert not (tmp_path / "dist/attachment-bundle-check.json").exists()
    else:
        check.main()
        assert (tmp_path / "dist/attachment-bundle-check.json").exists()
