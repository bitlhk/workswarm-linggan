"""Fail a private Mac build if its frozen backend omits the reviewed bridge."""

import hashlib
import json
import marshal
from pathlib import Path
import subprocess

from PyInstaller.archive.readers import CArchiveReader


ROOT = Path(__file__).resolve().parents[1]
MODULES = (
    "jiuwenswarm.common.desktop_tls",
    "jiuwenswarm.common.mcp_attachment_contract",
    "jiuwenswarm.common.mcp_config",
    "jiuwenswarm.server.runtime.attachments.mcp_attachment_controller",
    "jiuwenswarm.server.runtime.attachments.mcp_attachment_store",
    "jiuwenswarm.server.runtime.mcp.attachment_context",
    "jiuwenswarm.server.runtime.mcp.registry",
    "jiuwenswarm.server.runtime.mcp.state_store",
    "jiuwenswarm.server.runtime.agent_adapter.interface_deep",
    "jiuwenswarm.agents.harness.common.rails.mcp_attachment_approval_rail",
)


def main():
    apps = list((ROOT / "dist").glob("*-Electron/*.app"))
    if len(apps) != 1:
        raise RuntimeError(f"Expected one Electron app, found {len(apps)}")
    resources = apps[0] / "Contents/Resources"
    sso = resources / "app/linggan_sso.cjs"
    original_sso = ROOT / "jiuwenswarm/channels/desktop/electron/linggan_sso.cjs"
    assert sso.read_bytes() == original_sso.read_bytes(), "SSO source mismatch"
    assert (resources / "app/main.cjs").read_bytes() == (
        ROOT / "jiuwenswarm/channels/desktop/electron/main.cjs"
    ).read_bytes(), "Electron menu source mismatch"
    archives = []
    for path in (resources / "backend").iterdir():
        # python/python3 are app-local aliases to the same frozen backend.
        # Inspect the real archive once instead of counting each symlink as a
        # separate packaged executable.
        if path.is_symlink() or not path.is_file() or path.name == "openjiuwen-team-mcp":
            continue
        try:
            archive = CArchiveReader(str(path))
        except Exception:
            continue
        if "PYZ.pyz" in archive.toc:
            archives.append((path, archive))
    if len(archives) != 1:
        raise RuntimeError(f"Expected one backend archive, found {len(archives)}")
    executable, archive = archives[0]
    tls_check = subprocess.run(
        [str(executable), str(ROOT / "scripts/verify_desktop_tls_bundle.py")],
        check=True, capture_output=True, text=True, timeout=90,
    )
    pyz = archive.open_embedded_archive("PYZ.pyz")
    results = []
    for name in MODULES:
        source = ROOT / (name.replace(".", "/") + ".py")
        assert name in pyz.toc, f"Missing frozen module: {name}"
        frozen = pyz.extract(name)
        expected = compile(source.read_bytes(), frozen.co_filename, "exec", optimize=0)
        assert frozen == expected, f"Frozen code differs from checkout: {name}"
        results.append({"module": name, "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                        "frozen_code_sha256": hashlib.sha256(marshal.dumps(frozen)).hexdigest()})
    receipt = {"status": "PASS", "scope": "packaged code identity; not Mac GUI authorization acceptance",
               "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
               "backend": str(executable.relative_to(ROOT)), "modules": results,
               "tls_probe_stdout": tls_check.stdout,
               "sso_sha256": hashlib.sha256(sso.read_bytes()).hexdigest()}
    (ROOT / "dist/attachment-bundle-check.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
