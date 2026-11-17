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


SPEC = "@test/wealth-plugin@1.0.0"
TARBALL_URL = f"{npm_plugin_source.REGISTRY}/@test/wealth-plugin/-/wealth-plugin-1.0.0.tgz"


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
    ],
)
@pytest.mark.asyncio
async def test_linggan_registry(monkeypatch, tmp_path, name, linggan):
    registry = "https://registry.linggan.top"
    tarball_url = f"{registry}/{name}/-/workswarm-wealth-assistant-1.0.0.tgz"
    tarball = tarball_with_plugin()
    integrity = "sha512-" + base64.b64encode(hashlib.sha512(tarball).digest()).decode("ascii")

    def fetch(request):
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
        ("@workswarm-team/wealth-assistant@1.0.0", "basename must start with workswarm-"),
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
async def test_linggan_catalog_reads_all_pages_and_filters_package_basename(monkeypatch):
    pages = [
        {"objects": [
            {"package": {"name": "@workswarm/not-a-plugin", "version": "1.0.0"}},
            {"package": {"name": "@studio/workswarm-first", "version": "1.2.0", "description": "First"}},
        ], "total": 4},
        {"objects": [
            {"package": {"name": "workswarm-second", "version": "2.0.0"}},
            {"package": {"name": "workswarm-invalid", "version": "latest"}},
        ], "total": 4},
    ]
    offsets = []

    def registry(request):
        assert request.url.host == "registry.linggan.top"
        offsets.append(request.url.params["from"])
        return httpx.Response(200, json=pages.pop(0))

    factory = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: factory(
        transport=httpx.MockTransport(registry), **options
    ))
    result = await npm_plugin_source.list_linggan_plugins()
    assert offsets == ["0", "2"]
    assert result == [
        {"name": "@studio/workswarm-first", "version": "1.2.0", "description": "First"},
        {"name": "workswarm-second", "version": "2.0.0", "description": ""},
    ]


@pytest.mark.parametrize("payload", [{}, {"objects": [], "total": 1}, {"objects": [], "total": "2"}])
@pytest.mark.asyncio
async def test_linggan_catalog_does_not_report_failed_or_partial_search_as_empty(monkeypatch, payload):
    factory = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: factory(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload)), **options
    ))
    with pytest.raises(ValueError, match="registry search"):
        await npm_plugin_source.list_linggan_plugins()


@pytest.mark.asyncio
async def test_linggan_catalog_propagates_registry_failure(monkeypatch):
    factory = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **options: factory(
        transport=httpx.MockTransport(lambda request: httpx.Response(503)), **options
    ))
    with pytest.raises(httpx.HTTPStatusError):
        await npm_plugin_source.list_linggan_plugins()
