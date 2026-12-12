# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

import base64
import hashlib
import io
import tarfile
import zipfile
from urllib.parse import quote

import httpx
import pytest

from jiuwenswarm.server.runtime.marketplace import npm_plugin_source
from jiuwenswarm.common import uag_identity


SPEC = "@test/wealth-plugin@1.0.0"
TARBALL_URL = f"{npm_plugin_source.REGISTRY}/@test/wealth-plugin/-/wealth-plugin-1.0.0.tgz"


@pytest.mark.parametrize("missing", [False, True])
@pytest.mark.asyncio
async def test_import_reports_download_code_without_installing(tmp_path, monkeypatch, missing):
    async def fail(client, url, limit):
        request = httpx.Request("GET", url)
        if missing:
            httpx.Response(404, request=request).raise_for_status()
        raise httpx.ConnectError("offline", request=request)

    monkeypatch.setattr(npm_plugin_source, "_read_response", fail)
    destination = tmp_path / "workswarm.zip"
    with pytest.raises(ValueError) as caught:
        await npm_plugin_source.download_workswarm_zip(SPEC, destination, linggan=True)
    assert caught.value.code == ("PLUGIN_NPM_NOT_FOUND" if missing else "PLUGIN_NPM_DOWNLOAD_FAILED")
    assert not destination.exists()


@pytest.mark.parametrize("source", ["local", "built_in", "resources"])
def test_plugin_conflict_code_distinguishes_local_and_reserved_ids(tmp_path, source):
    from jiuwenswarm.server.runtime import extension_package_manager as packages

    (tmp_path / source / "demo").mkdir(parents=True)
    with pytest.raises(ValueError, match=f"plugin package already exists in {source}: demo") as caught:
        packages._assert_package_id_available(
            "demo", local_root=tmp_path / "local", built_in_root=tmp_path / "built_in",
            resources_root=tmp_path / "resources", kind="plugin",
        )
    assert caught.value.code == ("PLUGIN_LOCAL_ID_CONFLICT" if source == "local" else "PLUGIN_BUILTIN_ID_CONFLICT")


@pytest.mark.asyncio
async def test_missing_version_reaches_the_import_rpc_with_legacy_message(monkeypatch):
    from jiuwenswarm.common.schema.agent import AgentRequest
    from jiuwenswarm.common.schema.message import ReqMethod
    from jiuwenswarm.server.runtime.agent_adapter.interface import JiuWenSwarm

    async def missing(client: httpx.AsyncClient, url: str, limit: int) -> bytes:
        httpx.Response(404, request=httpx.Request("GET", url)).raise_for_status()
        raise AssertionError("a missing version must fail")

    monkeypatch.setattr(npm_plugin_source, "_read_response", missing)
    request = AgentRequest(
        request_id="import-missing", channel_id="web", session_id="test",
        req_method=ReqMethod.PLUGIN_PACKAGES_IMPORT_LOCAL, params={"path": f"npm:linggan:{SPEC}"},
    )
    response = await JiuWenSwarm._handle_package_catalog_request(None, request)
    assert response.ok is False
    assert response.payload == {
        "error": "The npm package or version was not found.",
        "code": "PLUGIN_NPM_NOT_FOUND",
    }


@pytest.fixture(autouse=True)
def isolated_desktop_sso(monkeypatch):
    for name in ("JIUWENSWARM_SSO_ENABLED", "JIUWENSWARM_SSO_BRIDGE_URL", "JIUWENSWARM_SSO_BRIDGE_TOKEN"):
        monkeypatch.delenv(name, raising=False)


def tarball_with_plugin(member_name="package/workswarm.zip"):
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as bundle:
        bundle.writestr("README.md", "# Plugin")
    content = zip_buffer.getvalue()
    tar_buffer = io.BytesIO()
    with tarfile.open(fileobj=tar_buffer, mode="w:gz") as archive:
        member = tarfile.TarInfo(member_name)
        member.size = len(content)
        archive.addfile(member, io.BytesIO(content))
    return tar_buffer.getvalue()


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (None, None),
        ("version", "does not match"),
        ("integrity", "integrity verification failed"),
        ("external", "selected npm registry"),
        ("missing_zip", "one regular"),
    ],
)
@pytest.mark.asyncio
async def test_registry_import(monkeypatch, tmp_path, failure, message):
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "1")
    tarball = tarball_with_plugin(
        "package/other.zip" if failure == "missing_zip" else "package/workswarm.zip"
    )
    integrity = "sha512-" + base64.b64encode(hashlib.sha512(tarball).digest()).decode("ascii")
    metadata = {
        "name": "@test/wealth-plugin",
        "version": "1.0.1" if failure == "version" else "1.0.0",
        "dist": {
            "tarball": "https://elsewhere.test/wealth.tgz" if failure == "external" else TARBALL_URL,
            "integrity": "sha512-invalid" if failure == "integrity" else integrity,
        },
    }
    requests = []

    def registry(request):
        assert uag_identity.IDENTITY_HEADER not in request.headers
        requests.append(str(request.url))
        if len(requests) == 1:
            assert request.url.raw_path == b"/%40test%2Fwealth-plugin/1.0.0"
            return httpx.Response(200, json=metadata)
        assert str(request.url) == TARBALL_URL
        return httpx.Response(200, content=tarball)

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient",
        lambda **options: async_client(transport=httpx.MockTransport(registry), **options),
    )
    destination = tmp_path / "workswarm.zip"
    if message:
        with pytest.raises(ValueError, match=message):
            await npm_plugin_source.download_workswarm_zip(SPEC, destination)
        assert not destination.exists()
        if failure in {"version", "external"}:
            assert len(requests) == 1
    else:
        await npm_plugin_source.download_workswarm_zip(SPEC, destination)
        with zipfile.ZipFile(destination) as bundle:
            assert bundle.read("README.md") == b"# Plugin"


@pytest.mark.parametrize("spec", ["latest", "name@latest", "name@^1.0.0", "https://example.com/p.tgz"])
@pytest.mark.asyncio
async def test_registry_import_requires_an_exact_version(tmp_path, spec):
    with pytest.raises(ValueError, match="exact version"):
        await npm_plugin_source.download_workswarm_zip(spec, tmp_path / "workswarm.zip")


@pytest.mark.parametrize(
    ("name", "linggan"),
    [
        ("@linggan/workswarm-wealth-assistant", False),
        ("@linggan-studio-872/workswarm-wealth-assistant", True),
        ("@example/workswarm-wealth-assistant", True),
        ("workswarm-wealth-assistant", True),
        ("@studio/wealth-assistant", True),
    ],
)
@pytest.mark.asyncio
async def test_linggan_registry(monkeypatch, tmp_path, name, linggan):
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "1")
    registry = "https://registry.linggan.top"
    tarball_url = f"{registry}/{name}/-/workswarm-wealth-assistant-1.0.0.tgz"
    tarball = tarball_with_plugin()
    integrity = "sha512-" + base64.b64encode(hashlib.sha512(tarball).digest()).decode("ascii")

    def fetch(request):
        assert uag_identity.IDENTITY_HEADER not in request.headers
        assert request.url.host == "registry.linggan.top"
        if str(request.url) == tarball_url:
            return httpx.Response(200, content=tarball)
        assert request.url.raw_path == f"/{quote(name, safe='')}/1.0.0".encode()
        return httpx.Response(200, json={
            "name": name,
            "version": "1.0.0",
            "dist": {"integrity": integrity, "tarball": tarball_url},
        })

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient",
        lambda **options: async_client(transport=httpx.MockTransport(fetch), **options),
    )
    destination = tmp_path / "workswarm.zip"
    await npm_plugin_source.download_workswarm_zip(f"{name}@1.0.0", destination, linggan=linggan)
    assert zipfile.is_zipfile(destination)


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        ("@any/workswarm-wealth-assistant@latest", "exact version"),
        ("@any/workswarm-wealth-assistant@^1.0.0", "exact version"),
        ("@any/workswarm-wealth-assistant", "exact version"),
    ],
)
@pytest.mark.asyncio
async def test_invalid_linggan_reference_fails_before_fetch(monkeypatch, tmp_path, spec, message):
    def unexpected_client(**_):
        pytest.fail("Invalid package references must not contact the registry")

    monkeypatch.setattr(httpx, "AsyncClient", unexpected_client)
    with pytest.raises(ValueError, match=message):
        await npm_plugin_source.download_workswarm_zip(spec, tmp_path / "workswarm.zip", linggan=True)


@pytest.mark.asyncio
async def test_linggan_catalog_reads_platform_cursor_pages(monkeypatch):
    pages = [
        {"packages": [
            {"name": "workswarm-other-platform", "version": "1.0.0", "platforms": ["dsh"]},
            {"name": "@studio/first", "version": "1.2.0", "description": "First", "platforms": ["workswarm"],
             "displayName": " First title ", "catalogLabels": ["course-baseline", None, 42],
             "authorName": " Course Studio ", "authorAccountId": " 28 "},
        ], "total": 4, "hasMore": True, "nextCursor": "snapshot:2/+"},
        {"packages": [
            {"name": "second", "version": "2.0.0", "platforms": ["dsh", "workswarm"],
             "displayName": None, "catalogLabels": "invalid", "authorName": None, "authorAccountId": None},
            {"name": "workswarm-invalid", "version": "latest", "platforms": ["workswarm"]},
        ], "total": 4, "hasMore": False, "nextCursor": None},
    ]
    offsets = []

    def registry(request):
        assert request.url.host == "registry.linggan.top"
        assert request.url.path == "/platform-catalog/api/packages"
        assert request.url.params["platform"] == "workswarm"
        assert request.url.params["limit"] == "50"
        offsets.append(request.url.params.get("cursor"))
        return httpx.Response(200, json=pages.pop(0))

    factory = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: factory(
        transport=httpx.MockTransport(registry), **options
    ))
    result = await npm_plugin_source.list_linggan_plugins()
    assert offsets == [None, "snapshot:2/+"]
    assert result == [
        {"name": "@studio/first", "version": "1.2.0", "description": "First",
         "displayName": "First title", "catalogLabels": ["course-baseline"],
         "authorName": "Course Studio", "authorAccountId": "28"},
        {"name": "second", "version": "2.0.0", "description": "", "displayName": "", "catalogLabels": [],
         "authorName": "", "authorAccountId": ""},
    ]


@pytest.mark.parametrize("payload", [
    {},
    {"packages": [], "total": 1, "hasMore": False},
    {"packages": [], "total": "2", "hasMore": False},
    {"packages": [], "total": 1, "hasMore": True, "nextCursor": "next"},
    {"packages": [{}], "total": 2, "hasMore": True},
    {"packages": [{}], "total": 2, "hasMore": True, "nextCursor": "repeated"},
])
@pytest.mark.asyncio
async def test_linggan_catalog_does_not_report_failed_or_partial_search_as_empty(monkeypatch, payload):
    factory = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: factory(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload)), **options
    ))
    with pytest.raises(ValueError, match="platform catalog"):
        await npm_plugin_source.list_linggan_plugins()


@pytest.mark.asyncio
async def test_linggan_catalog_propagates_registry_failure(monkeypatch):
    factory = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: factory(
        transport=httpx.MockTransport(lambda request: httpx.Response(503)), **options
    ))
    with pytest.raises(httpx.HTTPStatusError):
        await npm_plugin_source.list_linggan_plugins()


@pytest.mark.asyncio
async def test_linggan_catalog_reads_current_desktop_credential_for_each_page(monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_URL", "http://127.0.0.1:19007/credential")
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_TOKEN", "synthetic-secret")
    monkeypatch.setenv("JIUWENSWARM_UAG_ORIGINS", "https://gateway.linggan.top")
    credentials = iter(["first-session", "second-session"])
    identities = []
    bridge_calls = []

    def receive(request):
        if request.url.host == "127.0.0.1":
            assert str(request.url) == "http://127.0.0.1:19007/credential"
            assert request.headers["authorization"] == "Bearer synthetic-secret"
            assert uag_identity.IDENTITY_HEADER not in request.headers
            bridge_calls.append(request)
            return httpx.Response(200, json={"credential": next(credentials)})
        identities.append(request.headers[uag_identity.IDENTITY_HEADER])
        assert "authorization" not in request.headers
        assert "cookie" not in request.headers
        if len(identities) == 1:
            return httpx.Response(200, json={
                "packages": [{"name": "first", "version": "1.0.0", "platforms": ["workswarm"]}],
                "total": 2, "hasMore": True, "nextCursor": "next",
            })
        assert request.url.params["cursor"] == "next"
        return httpx.Response(200, json={
            "packages": [{"name": "second", "version": "1.0.0", "platforms": ["workswarm"]}],
            "total": 2, "hasMore": False,
        })

    factory = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: factory(
        transport=httpx.MockTransport(receive), **options,
    ))
    result = await npm_plugin_source.list_linggan_plugins()
    assert [package["name"] for package in result] == ["first", "second"]
    assert identities == ["first-session", "second-session"]
    assert len(bridge_calls) == 2


@pytest.mark.parametrize("sso_enabled", [None, "0"])
@pytest.mark.asyncio
async def test_linggan_catalog_without_desktop_sso_remains_anonymous(monkeypatch, sso_enabled):
    if sso_enabled is not None:
        monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", sso_enabled)
        monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_URL", "http://127.0.0.1:19007/credential")

    def receive(request):
        assert request.url.host == "registry.linggan.top"
        assert uag_identity.IDENTITY_HEADER not in request.headers
        return httpx.Response(200, json={"packages": [], "total": 0, "hasMore": False})

    factory = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: factory(
        transport=httpx.MockTransport(receive), **options,
    ))
    assert await npm_plugin_source.list_linggan_plugins() == []


@pytest.mark.parametrize("failure", ["missing-bridge", "expired", "invalid"])
@pytest.mark.asyncio
async def test_linggan_catalog_does_not_send_when_desktop_credential_is_unavailable(monkeypatch, failure):
    monkeypatch.setenv("JIUWENSWARM_SSO_ENABLED", "1")
    if failure != "missing-bridge":
        monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_URL", "http://127.0.0.1:19007/credential")
        monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_TOKEN", "synthetic-secret")

    def receive(request):
        assert request.url.host == "127.0.0.1"
        if failure == "expired":
            return httpx.Response(401)
        return httpx.Response(200, json={"credential": "bad\r\ncredential"})

    factory = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: factory(
        transport=httpx.MockTransport(receive), **options,
    ))
    with pytest.raises(RuntimeError, match="Desktop SSO"):
        await npm_plugin_source.list_linggan_plugins()


@pytest.mark.asyncio
async def test_linggan_catalog_does_not_follow_redirects(monkeypatch):
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_URL", "http://127.0.0.1:19007/credential")
    monkeypatch.setenv("JIUWENSWARM_SSO_BRIDGE_TOKEN", "synthetic-secret")
    sent = []

    def receive(request):
        if request.url.host == "127.0.0.1":
            return httpx.Response(200, json={"credential": "test-session"})
        sent.append(request)
        return httpx.Response(307, headers={"location": "https://external.example/catalog"})

    factory = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: factory(
        transport=httpx.MockTransport(receive), **options,
    ))
    with pytest.raises(httpx.HTTPStatusError):
        await npm_plugin_source.list_linggan_plugins()
    assert len(sent) == 1
    assert sent[0].url.host == "registry.linggan.top"
    assert sent[0].headers[uag_identity.IDENTITY_HEADER] == "test-session"
