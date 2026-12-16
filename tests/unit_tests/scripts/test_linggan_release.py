from __future__ import annotations

import io
import json
from urllib.error import HTTPError

import pytest
import yaml

from scripts import build_config, linggan_release as delivery
from jiuwenswarm.common import linggan_release as releases, version, linggan_updater as updater


def test_mainline_merge_keeps_independent_edition_version(tmp_path, monkeypatch):
    path = tmp_path / "pyproject.toml"
    text = (build_config.PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    path.write_text(text.replace('version = "0.2.10"', 'version = "0.3.0"', 1), encoding="utf-8")
    config = build_config.load_build_config(tmp_path)
    assert config.version == "0.3.0"
    assert config.release_version == "0.3.0-linggan-0.0.9"
    assert config.setup_filename == "WorkSwarm-0.3.0-linggan-0.0.9-windows-x64.exe"
    monkeypatch.setattr(build_config.platform, "machine", lambda: "arm64")
    assert config.dmg_filename == "WorkSwarm-0.3.0-linggan-0.0.9-macos-arm64.dmg"
    monkeypatch.setattr(build_config.platform, "machine", lambda: "x86_64")
    assert config.dmg_filename.endswith("-macos-x64.dmg")
    assert config.app_bundle_name == "WorkSwarm-Linggan.app"
    assert config.bundle_identifier == "com.workswarm.desktop.linggan"
    dev_manifest = json.loads(
        (build_config.PROJECT_ROOT / "jiuwenswarm/channels/desktop/electron/package.json").read_text(encoding="utf-8")
    )
    assert dev_manifest["appId"] == config.bundle_identifier
    assert dev_manifest["productName"] == config.desktop_product_name == "WorkSwarm-Linggan"
    assert dev_manifest["displayName"] == config.desktop_display_name == "WorkSwarm 灵感版"
    assert dev_manifest["workspaceDirName"] == config.workspace_dir_name == ".jiuwenswarm-linggan"
    assert config.executable_name_windows == "workswarm.exe"


def test_release_identity_is_not_overridden_by_distribution_metadata(monkeypatch):
    monkeypatch.setattr(version.metadata, "version", lambda _: "0.2.10")
    monkeypatch.setattr(version, "get_runtime_build_date", lambda: "")
    assert version.get_runtime_version() == "0.2.10"
    assert version.get_runtime_version_label() == "0.2.10-linggan-0.0.9"


@pytest.mark.parametrize("newer,older", [
    ("0.2.10-linggan-0.0.10", "0.2.10-linggan-0.0.9"),
    ("0.3.0-linggan-0.0.1", "0.2.10-linggan-9.0.0"),
])
def test_release_order_keeps_both_versions(newer, older):
    assert releases.version_key(newer) > releases.version_key(older)


@pytest.mark.parametrize("value", ["0.2.10", "0.2.10-linggan-0.0.1-extra", "Other-0.2.10-linggan-0.0.1"])
def test_invalid_release_tag_is_rejected(value):
    with pytest.raises(ValueError):
        releases.version_key(value)


def test_private_release_uses_only_explicit_read_token(monkeypatch):
    monkeypatch.setenv("GITCODE_TOKEN", "unrelated-default")
    monkeypatch.setenv("GITCODE_RELEASE_READ_TOKEN", "specific-reader")
    requests = []

    def respond(request, timeout):
        requests.append(request)
        return io.BytesIO(json.dumps({"tag_name": "0.2.10-linggan-0.0.2", "body": "changes"}).encode())

    monkeypatch.setattr(releases, "urlopen", respond)
    assert releases.fetch_latest_release()["latest_version"] == "0.2.10-linggan-0.0.2"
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
        return io.BytesIO(b'{"tag_name":"0.2.10-linggan-0.0.1"}')

    monkeypatch.setattr(releases, "urlopen", respond)
    assert releases.fetch_latest_release()["latest_version"] == "0.2.10-linggan-0.0.1"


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
    assert manifest["release_id"] == "0.2.10-linggan-0.0.9"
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
    service._update_status(latest_version="0.2.10-linggan-0.0.2")
    result = service.check()
    assert result["state"] == "no_release"
    assert result["has_update"] is False
    assert result["error"] == ""
    assert result["latest_version"] == ""


@pytest.mark.parametrize("latest,has_update", [
    ("0.2.10-linggan-0.0.1", False),
    ("0.2.10-linggan-0.0.0", False),
    ("0.2.10-linggan-0.0.2", False),
    ("0.2.10-linggan-0.0.3", False),
    ("0.2.10-linggan-0.0.4", False),
    ("0.2.10-linggan-0.0.5", False),
    ("0.2.10-linggan-0.0.6", False),
    ("0.2.10-linggan-0.0.7", False),
    ("0.2.10-linggan-0.0.8", False),
    ("0.2.10-linggan-0.0.9", False),
    ("0.2.10-linggan-0.0.10", True),
    ("0.2.11-linggan-0.0.1", True),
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
    assert jobs["publish"]["if"] == "github.event_name == 'push' || inputs.publish"
    for target in ("windows", "macos"):
        child = yaml.load((root / jobs[target]["uses"].removeprefix("./")).read_text(), Loader=yaml.BaseLoader)
        assert "workflow_call" in child["on"]
        commands = "\n".join(step.get("run", "") for step in child["jobs"]["build"]["steps"])
        assert "linggan_release.py collect" in commands
        assert "verify_desktop_tls_bundle.py" not in commands
        assert "verify_attachment_bundle.py" not in commands


def test_branch_dispatch_can_probe_credentials_without_building():
    workflow = yaml.load((build_config.PROJECT_ROOT / ".github/workflows/windows-build.yml").read_text(),
                         Loader=yaml.BaseLoader)
    assert workflow["on"]["workflow_dispatch"]["inputs"]["verify_gitcode"]["default"] == "false"
    assert workflow["jobs"]["build"]["if"] == "github.event_name != 'workflow_dispatch' || !inputs.verify_gitcode"
    probe = workflow["jobs"]["verify-gitcode"]
    assert probe["environment"] == "gitcode-release"
    assert probe["if"] == "github.event_name == 'workflow_dispatch' && inputs.verify_gitcode"
    assert probe["steps"][-1]["run"] == "python scripts/linggan_release.py probe-publish"


def test_publish_probe_requires_explicit_secret(monkeypatch):
    monkeypatch.delenv("GITCODE_RELEASE_TOKEN", raising=False)
    with pytest.raises(ValueError, match="GITCODE_RELEASE_TOKEN is required"):
        delivery.probe_publish()


def test_publish_probe_stops_when_credentials_are_denied(monkeypatch):
    monkeypatch.setenv("GITCODE_RELEASE_TOKEN", "denied-secret")
    calls = []

    def denied(base, token, route, method="GET", payload=None):
        calls.append(method)
        raise HTTPError(base + route, 403, "denied", {}, None)

    monkeypatch.setattr(delivery, "api_request", denied)
    with pytest.raises(HTTPError):
        delivery.probe_publish()
    assert calls == ["GET"]


@pytest.mark.parametrize("changed", [None, "metadata", "attachment"])
def test_publish_probe_preserves_existing_release_and_attachments(monkeypatch, changed):
    monkeypatch.setenv("GITCODE_RELEASE_TOKEN", "probe-secret")
    release = {"tag_name": "test", "name": "Release", "body": "Notes", "release_status": "pre",
               "target_commitish": "a" * 40, "prerelease": True,
               "assets": [{"name": "installer.exe", "size": 123}]}
    calls = []

    def api(base, token, route, method="GET", payload=None):
        assert token == "probe-secret"
        calls.append((method, route, payload))
        result = json.loads(json.dumps(release))
        if len(calls) == 3 and changed == "metadata":
            result["body"] = "Changed"
        if len(calls) == 3 and changed == "attachment":
            result["assets"][0]["size"] = 456
        return result

    monkeypatch.setattr(delivery, "api_request", api)
    if changed:
        with pytest.raises(ValueError, match="changed|unexpectedly"):
            delivery.probe_publish()
    else:
        delivery.probe_publish()
    assert [method for method, _, _ in calls] == ["GET", "PATCH", "GET"]
    assert calls[1][2] == {"name": "Release", "body": "Notes", "release_status": "pre"}


@pytest.mark.parametrize("header,expected", [("120", 120), ("invalid", None), ("", None),
    ("Tue, 01 Dec 2026 00:02:00 GMT", 120)])
def test_rate_limit_retry_after_is_preserved(monkeypatch, header, expected):
    monkeypatch.setattr(releases.time, "time", lambda: 1796083200)

    def limited(request, timeout):
        raise HTTPError(request.full_url, 429, "p_repoRobot", {"Retry-After": header}, None)

    monkeypatch.setattr(releases, "urlopen", limited)
    with pytest.raises(releases.ReleaseRateLimitedError) as failure:
        releases.fetch_latest_release()
    assert failure.value.retry_after == expected
    assert "p_repoRobot" not in str(failure.value)


def test_release_backoff_blocks_manual_requests_and_resets_after_success(monkeypatch):
    now = [1000.0]
    calls = []
    monkeypatch.setattr(updater.time, "time", lambda: now[0])

    def limited():
        calls.append(now[0])
        raise releases.ReleaseRateLimitedError()

    monkeypatch.setattr(updater, "fetch_latest_release", limited)
    service = updater.UpdaterService()
    service._update_status(latest_version="0.2.10-linggan-0.0.1", has_update=True)
    for delay in (60, 300, 900, 900):
        result = service.check(manual=True)
        assert result["check_unavailable_reason"] == "rate_limited"
        assert result["retry_at"] == now[0] + delay
        assert result["latest_version"] == result["error"] == ""
        count = len(calls)
        assert service.check(manual=True) == result
        assert len(calls) == count
        now[0] += delay
    monkeypatch.setattr(updater, "fetch_latest_release", lambda: {"latest_version": "0.2.10-linggan-0.0.10"})
    assert service.check()["state"] == "update_available"
    now[0] += 10
    monkeypatch.setattr(updater, "fetch_latest_release", limited)
    assert service.check()["retry_at"] == now[0] + 60


def test_server_retry_after_overrides_default_backoff(monkeypatch):
    monkeypatch.setattr(updater.time, "time", lambda: 1000)

    def limited():
        raise releases.ReleaseRateLimitedError(1800)

    monkeypatch.setattr(updater, "fetch_latest_release", limited)
    assert updater.UpdaterService().check()["retry_at"] == 2800


def test_concurrent_release_checks_do_not_duplicate_requests(monkeypatch):
    service = updater.UpdaterService()
    calls = []

    def respond():
        calls.append(True)
        assert service.check(manual=True)["state"] == "checking"
        return {"latest_version": "0.2.10-linggan-0.0.1"}

    monkeypatch.setattr(updater, "fetch_latest_release", respond)
    assert service.check()["state"] == "up_to_date"
    assert len(calls) == 1


def test_network_failure_clears_stale_release_without_exposing_details(monkeypatch):
    def fail():
        raise RuntimeError("internal proxy error")

    monkeypatch.setattr(updater, "fetch_latest_release", fail)
    service = updater.UpdaterService()
    service._update_status(latest_version="0.2.10-linggan-0.0.1", has_update=True)
    result = service.check()
    assert result["state"] == "check_unavailable"
    assert result["check_unavailable_reason"] == "unavailable"
    assert result["error"] == result["latest_version"] == ""
    assert result["has_update"] is False


def test_settings_version_uses_release_identity_with_stale_installed_metadata(monkeypatch, tmp_path):
    from jiuwenswarm.server.control import config_service

    config_path = tmp_path / "config.yaml"
    config_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(version.metadata, "version", lambda _: "0.2.8")
    monkeypatch.setattr(config_service, "get_config_file", lambda: config_path)
    monkeypatch.setattr(config_service, "get_env_file", lambda: tmp_path / ".env")
    assert version.get_runtime_version() == "0.2.8"
    assert config_service.get_panel()["app_version"] == "0.2.10-linggan-0.0.9"


@pytest.mark.asyncio
async def test_gateway_registered_updater_handlers_use_linggan_composition(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    import agent_gateway.common.updater as gateway_updater
    from agent_gateway.channel_manager.web.app_web_handlers import WebHandlersBindParams, _register_web_handlers
    from jiuwenswarm.server.gateway_entry import configure_release_updater

    monkeypatch.setattr(gateway_updater, "UpdaterService", gateway_updater.UpdaterService)
    configure_release_updater()
    service = gateway_updater.UpdaterService()
    methods = {}
    channel = SimpleNamespace(
        channel_id="web", register_method=lambda name, handler, **options: methods.update({name: handler}),
        on_connect=Mock(), on_disconnect=Mock(), send_response=AsyncMock(),
    )
    _register_web_handlers(WebHandlersBindParams(channel=channel, updater_service=service))
    for name in ("updater.get_status", "updater.get_conf", "updater.download", "updater.upgrade"):
        await methods[name](None, "release-check", {}, None)
        payload = channel.send_response.call_args.kwargs["payload"]
        assert payload["edition"] == "linggan"
        assert payload["update_mode"] == "browser"
        assert payload["release_version"] == "0.2.10-linggan-0.0.9"
        assert payload["release_page_url"] == "https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan/releases"
        assert not payload.get("download_url")


def test_gateway_composition_preserves_non_linggan_updater(monkeypatch):
    import agent_gateway.common.updater as gateway_updater
    from jiuwenswarm.server.gateway_entry import configure_release_updater

    original = gateway_updater.UpdaterService
    monkeypatch.setattr(releases, "release_identity", lambda: {})
    configure_release_updater()
    assert gateway_updater.UpdaterService is original
