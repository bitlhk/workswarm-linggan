"""Collect desktop artifacts and publish a verified GitCode prerelease."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.build_config import PROJECT_ROOT, load_build_config


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_commit() -> str:
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT, text=True).strip()


def expected_packages() -> dict[str, str]:
    config = load_build_config()
    prefix = f"{config.display_name}-{config.release_version}"
    return {
        "windows-x64": config.setup_filename,
        "windows-x64-portable": f"{config.portable_base_name}.zip",
        "macos-arm64": f"{prefix}-macos-arm64.dmg",
    }


def collect(platform: str, output: Path) -> None:
    config = load_build_config()
    output.mkdir(parents=True, exist_ok=False)
    packages = []
    for target, name in expected_packages().items():
        if not target.startswith(platform):
            continue
        path = PROJECT_ROOT / "dist" / name
        if not path.is_file():
            raise ValueError(f"Missing expected package: {name}")
        shutil.copy2(path, output / name)
        packages.append({"target": target, "name": name, "sha256": digest(path), "size": path.stat().st_size})
    receipt = {"release_id": config.release_version, "source_commit": source_commit(), "packages": packages}
    (output / "package-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


def prepare(input_dir: Path, output: Path) -> None:
    config = load_build_config()
    expected = expected_packages()
    packages = {}
    for receipt_path in input_dir.rglob("package-receipt.json"):
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        if receipt["release_id"] != config.release_version or receipt["source_commit"] != source_commit():
            raise ValueError("Package version or source commit does not match this release")
        for item in receipt["packages"]:
            target = item["target"]
            if target in packages or expected.get(target) != item["name"]:
                raise ValueError("Unexpected or duplicate package")
            path = receipt_path.parent / item["name"]
            if digest(path) != item["sha256"] or path.stat().st_size != item["size"]:
                raise ValueError("Package checksum or size mismatch")
            packages[target] = (item, path)
    if set(packages) != set(expected):
        raise ValueError("Both platform builds and the portable package are required")
    output.mkdir(parents=True, exist_ok=False)
    for item, path in packages.values():
        shutil.copy2(path, output / item["name"])
    manifest = {
        "schema_version": 1,
        "edition": config.edition,
        "upstream_version": config.version,
        "edition_version": config.edition_version,
        "release_id": config.release_version,
        "source_commit": source_commit(),
        "packages": [item for item, _ in packages.values()],
    }
    manifest_path = output / "release-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    files = sorted(output.iterdir())
    (output / "SHA256SUMS.txt").write_text(
        "".join(f"{digest(path)}  {path.name}\n" for path in files), encoding="utf-8",
    )


def validate_delivery(input_dir: Path) -> dict:
    config = load_build_config()
    manifest = json.loads((input_dir / "release-manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1 or manifest.get("edition") != "linggan":
        raise ValueError("Invalid release manifest")
    if manifest.get("release_id") != config.release_version or manifest.get("source_commit") != source_commit():
        raise ValueError("Release identity does not match checkout")
    expected = expected_packages()
    found = {}
    for item in manifest["packages"]:
        target = item["target"]
        if target in found or item["name"] != expected.get(target):
            raise ValueError("Invalid package set")
        path = input_dir / item["name"]
        if digest(path) != item["sha256"] or path.stat().st_size != item["size"]:
            raise ValueError("Release package verification failed")
        found[target] = item
    if set(found) != set(expected):
        raise ValueError("Incomplete release")
    sums = (input_dir / "SHA256SUMS.txt").read_text(encoding="utf-8")
    names = list(expected.values()) + ["release-manifest.json"]
    if set(sums.splitlines()) != {f"{digest(input_dir / name)}  {name}" for name in names}:
        raise ValueError("Invalid release checksum file")
    return manifest


def api_request(base: str, token: str, route: str, method: str = "GET", payload: dict | None = None):
    headers = {"PRIVATE-TOKEN": token, "Accept": "application/json", "Content-Type": "application/json"}
    body = json.dumps(payload).encode() if payload is not None else None
    with build_opener(NoRedirect).open(Request(base + route, data=body, headers=headers, method=method), timeout=60) as response:
        return json.load(response)


def probe_publish() -> None:
    """Verify publishing credentials by writing existing metadata back unchanged."""
    config = load_build_config()
    token = os.getenv("GITCODE_RELEASE_TOKEN", "").strip()
    if not token:
        raise ValueError("GITCODE_RELEASE_TOKEN is required in the publishing environment")
    base = f"https://api.gitcode.com/api/v5/repos/{config.release_repo_owner}/{config.release_repo_name}"
    tag = quote(config.release_version, safe="")
    route = f"/releases/tags/{tag}"
    before = api_request(base, token, route)
    payload = {"name": before["name"], "body": before["body"]}
    if before.get("release_status") in {"pre", "latest"}:
        payload["release_status"] = before["release_status"]
    api_request(base, token, f"/releases/{tag}", "PATCH", payload)
    after = api_request(base, token, route)
    for key in ("tag_name", "name", "body", "target_commitish", "release_status", "prerelease"):
        if after.get(key) != before.get(key):
            raise ValueError("GitCode credential probe changed release metadata unexpectedly")
    old_assets = sorted((item["name"], item.get("size")) for item in before.get("assets", []))
    new_assets = sorted((item["name"], item.get("size")) for item in after.get("assets", []))
    if new_assets != old_assets:
        raise ValueError("GitCode credential probe detected changed attachments")
    print("GitCode Release credential probe passed: read/write access verified; metadata and attachments unchanged.")


def publish(input_dir: Path) -> None:
    manifest = validate_delivery(input_dir)
    config = load_build_config()
    token = os.getenv("GITCODE_RELEASE_TOKEN", "").strip()
    if not token:
        raise ValueError("GITCODE_RELEASE_TOKEN is required in the publishing environment")
    base = f"https://api.gitcode.com/api/v5/repos/{config.release_repo_owner}/{config.release_repo_name}"
    tag = quote(config.release_version, safe="")
    # The source/tag must already be synchronized to GitCode by the maintainer.
    commit = api_request(base, token, f"/commits/{tag}")
    if commit.get("sha") != manifest["source_commit"]:
        raise ValueError("Synchronize the exact source tag to GitCode before publishing")
    try:
        api_request(base, token, f"/releases/tags/{tag}")
    except HTTPError as exc:
        if exc.code != 404:
            raise
    else:
        raise ValueError("Release already exists; issue a new version instead of overwriting it")
    created = api_request(base, token, "/releases", "POST", {
        "tag_name": config.release_version,
        "target_commitish": manifest["source_commit"],
        "name": f"{config.display_name}-{config.release_version}",
        "body": f"Source: {manifest['source_commit']}\nTest packages; Windows unsigned, macOS ad-hoc signed.\nVerify before promoting to latest.",
        "release_status": "pre",
    })
    if created.get("release_status") != "pre" and created.get("prerelease") is not True:
        raise ValueError("GitCode did not confirm prerelease status; do not promote this release")
    names = list(expected_packages().values()) + ["release-manifest.json", "SHA256SUMS.txt"]
    for name in names:
        upload = api_request(base, token, f"/releases/{tag}/upload_url?{urlencode({'file_name': name})}")
        upload_url = upload["url"]
        parts = urlsplit(upload_url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ValueError("Invalid upload URL")
        headers = dict(upload["headers"])
        if any(key.lower() in {"private-token", "authorization"} for key in headers):
            raise ValueError("Unexpected upload authentication header")
        path = input_dir / name
        headers["Content-Length"] = str(path.stat().st_size)
        with path.open("rb") as stream:
            with build_opener(NoRedirect).open(
                Request(upload_url, data=stream, headers=headers, method="PUT"), timeout=1800,
            ) as response:
                response.read()
    for _ in range(6):
        release = api_request(base, token, f"/releases/tags/{tag}")
        assets = {item["name"]: item for item in release.get("assets", [])}
        if all(name in assets and int(assets[name].get("size", -1)) == (input_dir / name).stat().st_size for name in names):
            print("GitCode prerelease uploaded and attachment sizes verified; promote manually after acceptance.")
            return
        time.sleep(2)
    raise ValueError("GitCode attachment confirmation failed; prerelease must not be promoted")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["collect", "prepare", "publish", "validate-tag", "probe", "probe-publish"])
    parser.add_argument("--platform", choices=["windows", "macos"])
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--tag", default="")
    parser.add_argument("--ref-type", default="")
    args = parser.parse_args()
    try:
        if args.command == "validate-tag":
            if args.ref_type != "tag" or args.tag != load_build_config().release_version:
                raise ValueError("Select the exact release version tag when dispatching this workflow")
        elif args.command == "collect" and args.platform and args.output:
            collect(args.platform, args.output)
        elif args.command == "prepare" and args.input and args.output:
            prepare(args.input, args.output)
        elif args.command == "publish" and args.input:
            publish(args.input)
        elif args.command == "probe-publish":
            probe_publish()
        elif args.command == "probe":
            from jiuwenswarm.common.linggan_release import NoLatestReleaseError, fetch_latest_release
            try:
                print(json.dumps(fetch_latest_release(), ensure_ascii=True))
            except NoLatestReleaseError as exc:
                raise SystemExit(str(exc)) from None
        else:
            parser.error("Required platform/input/output argument is missing")
    except HTTPError as exc:
        raise SystemExit(f"GitCode request failed (HTTP {exc.code}); no credentials or signed URLs are logged.") from None
    except Exception as exc:
        # HTTP clients may put credentials or signed storage URLs into exception text.
        if isinstance(exc, (ValueError, PermissionError)):
            raise SystemExit(str(exc)) from None
        raise SystemExit(f"Release operation failed ({type(exc).__name__}); inspect configuration and permissions.") from None


if __name__ == "__main__":
    main()
