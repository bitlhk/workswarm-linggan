from __future__ import annotations

import io
import json
from urllib.error import HTTPError

import pytest
import yaml

from scripts import build_config, linggan_release as delivery
from jiuwenswarm.common import linggan_release as releases, version, updater


def test_mainline_merge_keeps_independent_edition_version(tmp_path, monkeypatch):
    path = tmp_path / "pyproject.toml"
    text = (build_config.PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    path.write_text(text.replace('version = "0.2.9"', 'version = "0.3.0"', 1), encoding="utf-8")
    config = build_config.load_build_config(tmp_path)
    assert config.version == "0.3.0"
    assert config.release_version == "0.3.0-linggan-0.0.1"
    assert config.setup_filename == "WorkSwarm-0.3.0-linggan-0.0.1-windows-x64.exe"
    monkeypatch.setattr(build_config.platform, "machine", lambda: "arm64")
    assert config.dmg_filename == "WorkSwarm-0.3.0-linggan-0.0.1-macos-arm64.dmg"
    monkeypatch.setattr(build_config.platform, "machine", lambda: "x86_64")
    assert config.dmg_filename.endswith("-macos-x64.dmg")
    assert config.app_bundle_name == "WorkSwarm.app"
    assert config.executable_name_windows == "workswarm.exe"


def test_release_identity_is_not_overridden_by_distribution_metadata(monkeypatch):
    monkeypatch.setattr(version.metadata, "version", lambda _: "0.2.9")
    monkeypatch.setattr(version, "get_runtime_build_date", lambda: "")
    assert version.get_runtime_version() == "0.2.9"
    assert version.get_runtime_version_label() == "0.2.9-linggan-0.0.1"


@pytest.mark.parametrize("newer,older", [
    ("0.2.9-linggan-0.0.10", "0.2.9-linggan-0.0.9"),
    ("0.3.0-linggan-0.0.1", "0.2.9-linggan-9.0.0"),
])
def test_release_order_keeps_both_versions(newer, older):
    assert releases.version_key(newer) > releases.version_key(older)


@pytest.mark.parametrize("value", ["0.2.9", "0.2.9-linggan-0.0.1-extra", "Other-0.2.9-linggan-0.0.1"])
def test_invalid_release_tag_is_rejected(value):
    with pytest.raises(ValueError):
        releases.version_key(value)


def test_private_release_uses_only_explicit_read_token(monkeypatch):
    monkeypatch.setenv("GITCODE_TOKEN", "unrelated-default")
    monkeypatch.setenv("GITCODE_RELEASE_READ_TOKEN", "specific-reader")
    requests = []

    def respond(request, timeout):
        requests.append(request)
        return io.BytesIO(json.dumps({"tag_name": "0.2.9-linggan-0.0.2", "body": "changes"}).encode())

    monkeypatch.setattr(releases, "urlopen", respond)
    assert releases.fetch_latest_release()["latest_version"] == "0.2.9-linggan-0.0.2"
    assert requests[0].get_header("Private-token") == "specific-reader"
    assert "token" not in requests[0].full_url


@pytest.mark.parametrize("code", [401, 403, 404])
def test_private_release_failure_directs_user_to_browser(monkeypatch, code):
    def denied(request, timeout):
        raise HTTPError(request.full_url, code, "denied", {}, None)

    monkeypatch.setattr(releases, "urlopen", denied)
    service = updater.UpdaterService()
    result = service.check()
    assert result["state"] == "browser_required"
    assert result["has_update"] is False
    assert result["update_mode"] == "browser"
    assert "hw_finance_cicd/WorkSwarm-linggan" in result["release_page_url"]
    assert service.start_download()["state"] == "browser_required"
    assert service.start_upgrade()["state"] == "browser_required"


def test_browser_channel_never_resolves_mainline_config(monkeypatch):
    monkeypatch.setattr(updater.UpdaterService, "_load_config", lambda: pytest.fail("mainline source loaded"))
    config = updater.UpdaterService().get_runtime_config()
    assert config["release_api_type"] == "gitcode"
    assert "access_token" not in config


def test_anonymous_read_does_not_reuse_global_gitcode_token(monkeypatch):
    monkeypatch.delenv("GITCODE_RELEASE_READ_TOKEN", raising=False)
    monkeypatch.setenv("GITCODE_TOKEN", "must-not-use")

    def respond(request, timeout):
        assert not request.has_header("Private-token")
        return io.BytesIO(b'{"tag_name":"0.2.9-linggan-0.0.1"}')

    monkeypatch.setattr(releases, "urlopen", respond)
    assert releases.fetch_latest_release()["latest_version"] == "0.2.9-linggan-0.0.1"


def test_collect_prepare_and_validate_real_files(tmp_path, monkeypatch):
    monkeypatch.setattr(delivery, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(delivery, "source_commit", lambda: "a" * 40)
    dist = tmp_path / "dist"
    dist.mkdir()
    for name in delivery.expected_packages().values():
        (dist / name).write_bytes(b"package fixture " + name.encode())
    delivery.collect("windows", tmp_path / "input/windows")
    delivery.collect("macos", tmp_path / "input/macos")
    delivery.prepare(tmp_path / "input", tmp_path / "output")
    manifest = delivery.validate_delivery(tmp_path / "output")
    assert len(manifest["packages"]) == 3
    assert manifest["release_id"] == "0.2.9-linggan-0.0.1"
    package = tmp_path / "output" / manifest["packages"][0]["name"]
    package.write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="verification"):
        delivery.validate_delivery(tmp_path / "output")


@pytest.mark.parametrize("failure", ["missing", "commit", "checksum"])
def test_prepare_rejects_incomplete_or_mismatched_builds(tmp_path, monkeypatch, failure):
    monkeypatch.setattr(delivery, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(delivery, "source_commit", lambda: "b" * 40)
    (tmp_path / "dist").mkdir()
    for name in delivery.expected_packages().values():
        (tmp_path / "dist" / name).write_bytes(b"test-package")
    delivery.collect("windows", tmp_path / "input/windows")
    if failure != "missing":
        delivery.collect("macos", tmp_path / "input/macos")
        receipt_path = tmp_path / "input/macos/package-receipt.json"
        receipt = json.loads(receipt_path.read_text())
        if failure == "commit":
            receipt["source_commit"] = "c" * 40
        else:
            receipt["packages"][0]["sha256"] = "0" * 64
        receipt_path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError):
        delivery.prepare(tmp_path / "input", tmp_path / "output")


def test_publish_uploads_only_verified_prerelease_without_forwarding_token(tmp_path, monkeypatch):
    monkeypatch.setattr(delivery, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(delivery, "source_commit", lambda: "d" * 40)
    monkeypatch.setenv("GITCODE_RELEASE_TOKEN", "publisher-secret")
    (tmp_path / "dist").mkdir()
    for name in delivery.expected_packages().values():
        (tmp_path / "dist" / name).write_bytes(b"package")
    delivery.collect("windows", tmp_path / "input/windows")
    delivery.collect("macos", tmp_path / "input/macos")
    output = tmp_path / "output"
    delivery.prepare(tmp_path / "input", output)
    calls = []
    uploaded = []
    exists = False

    def api(base, token, route, method="GET", payload=None):
        nonlocal exists
        assert token == "publisher-secret"
        assert "hw_finance_cicd/WorkSwarm-linggan" in base
        calls.append((method, route, payload))
        if route.startswith("/commits/"):
            return {"sha": "d" * 40}
        if route.startswith("/releases/tags/"):
            if not exists:
                raise HTTPError(base + route, 404, "missing", {}, None)
            return {"assets": [{"name": name, "size": (output / name).stat().st_size} for name in uploaded]}
        if route == "/releases":
            exists = True
            return {"release_status": "pre"}
        return {"url": "https://storage.example.test/upload", "headers": {"x-obs-meta-project-id": "test"}}

    class Storage:
        def open(self, request, timeout):
            assert not request.has_header("Private-token")
            assert not request.has_header("Authorization")
            assert request.get_header("X-obs-meta-project-id") == "test"
            assert int(request.get_header("Content-length")) == len(request.data.read())
            uploaded.append(request.data.name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1])
            return io.BytesIO(b"")

    monkeypatch.setattr(delivery, "api_request", api)
    monkeypatch.setattr(delivery, "build_opener", lambda _: Storage())
    delivery.publish(output)
    created = next(payload for method, route, payload in calls if method == "POST")
    assert created["release_status"] == "pre"
    assert len(uploaded) == 5
    assert all(method != "PATCH" for method, _, _ in calls)


def test_existing_mainline_build_keeps_its_updater(monkeypatch):
    monkeypatch.setattr(updater, "release_identity", lambda: {})
    service = updater.UpdaterService()
    monkeypatch.setattr(service, "_load_config", lambda: {"enabled": True})
    observed = []
    monkeypatch.setattr(service, "_check", lambda config: observed.append(config))
    service.check()
    assert observed == [{"enabled": True}]


def test_private_api_redirect_does_not_forward_credentials():
    assert releases._NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.test") is None


def test_gitcode_no_latest_response_is_not_reported_as_up_to_date(monkeypatch):
    def missing(request, timeout):
        body = io.BytesIO(b'{"error_message":"No latest release found"}')
        raise HTTPError(request.full_url, 400, "missing latest", {}, body)

    monkeypatch.setattr(releases, "urlopen", missing)
    service = updater.UpdaterService()
    service._update_status(latest_version="0.2.9-linggan-0.0.2")
    result = service.check()
    assert result["state"] == "no_release"
    assert result["has_update"] is False
    assert result["error"] == ""
    assert result["latest_version"] == ""


@pytest.mark.parametrize("latest,has_update", [
    ("0.2.9-linggan-0.0.1", False),
    ("0.2.9-linggan-0.0.0", False),
    ("0.2.9-linggan-0.0.2", True),
    ("0.2.10-linggan-0.0.1", True),
])
def test_check_preserves_full_release_identity_without_automatic_download(monkeypatch, latest, has_update):
    monkeypatch.setattr(updater, "fetch_latest_release", lambda: {"latest_version": latest})
    result = updater.UpdaterService().check()
    assert result["latest_version"] == latest
    assert result["has_update"] is has_update
    assert result["state"] == ("update_available" if has_update else "up_to_date")
    assert result["download_url"] == ""


def test_release_workflow_waits_for_both_builds_and_gates_publish():
    root = build_config.PROJECT_ROOT
    workflow = yaml.load((root / ".github/workflows/release.yml").read_text(), Loader=yaml.BaseLoader)
    jobs = workflow["jobs"]
    assert set(jobs["prepare"]["needs"]) == {"windows", "macos"}
    assert jobs["publish"]["needs"] == "prepare"
    assert jobs["publish"]["environment"] == "gitcode-release"
    assert jobs["publish"]["if"] == "inputs.publish"
    for target in ("windows", "macos"):
        child = yaml.load((root / jobs[target]["uses"].removeprefix("./")).read_text(), Loader=yaml.BaseLoader)
        assert "workflow_call" in child["on"]
        commands = "\n".join(step.get("run", "") for step in child["jobs"]["build"]["steps"])
        assert "linggan_release.py collect" in commands
        assert "verify_desktop_tls_bundle.py" not in commands
        assert "verify_attachment_bundle.py" not in commands
