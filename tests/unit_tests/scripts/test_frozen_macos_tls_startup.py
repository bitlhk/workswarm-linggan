"""Exercise the real entry prelude before application or HTTP initialization."""

from pathlib import Path
import runpy
import sys
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("failure", [False, True])
def test_actual_frozen_macos_entry_initializes_tls_before_starting_services(monkeypatch, failure):
    class TlsInitialized(Exception):
        pass

    calls = []

    def configure():
        calls.append("tls")
        if failure:
            raise RuntimeError("TLS_CA_CONFIG_INVALID: test configuration")
        raise TlsInitialized

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", ["workswarm", "--desktop-run-agent"])
    monkeypatch.setitem(sys.modules, "jiuwenswarm.common.desktop_tls", SimpleNamespace(configure_macos_tls=configure))
    monkeypatch.setitem(sys.modules, "jiuwenswarm.common.windows_upgrade_config", SimpleNamespace(
        RESTORE_CONFIG_FLAG="--unused-restore", is_windows_installer_restore=lambda: False,
    ))
    entry = Path(__file__).resolve().parents[3] / "scripts/jiuwenswarm_exe_entry.py"
    expected = RuntimeError if failure else TlsInitialized
    with pytest.raises(expected):
        runpy.run_path(str(entry), run_name="__main__")
    assert calls == ["tls"]
