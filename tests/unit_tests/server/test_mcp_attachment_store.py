"""Host consent and real loopback read security contracts."""

import json
import os
import stat
import socket
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

import pytest

from jiuwenswarm.common.verified_download_assets import VerifiedDownloadAssetOwner
from jiuwenswarm.server.runtime.attachments.mcp_attachment_store import HostAttachmentStore


@pytest.fixture
def store(tmp_path):
    instance = HostAttachmentStore(tmp_path / "assets", max_bytes=32, max_chunk_bytes=8)
    yield instance
    instance.close()


def _register(store, tmp_path, user="u", session="s", content=b"0123456789"):
    path = tmp_path / "source.txt"
    path.write_bytes(content)
    descriptor = store.register(user, session, path)
    refs = [{key: descriptor[key] for key in ("resource_id", "version")}]
    return path, descriptor, refs


def _mint(store, refs, server="plugin"):
    store.approve("u", "s", server, refs)
    return store.mint("u", "s", server, refs)["workswarm_attachment"]


def _read(meta, *, method="GET", **changes):
    resource = meta["resources"][0]
    url = urlsplit(meta["url"])
    query = dict(parse_qsl(url.query))
    query.update(resource_id=resource["resource_id"], version=resource["version"], offset="0", length="8")
    query.update(changes)
    request = Request(urlunsplit(url._replace(query=urlencode(query))), method=method,
                      headers={"Authorization": "Bearer " + meta["token"]})
    with urlopen(request, timeout=3) as response:
        return response.read()


def test_read_consent_and_private_descriptors(store, tmp_path):
    _, descriptor, refs = _register(store, tmp_path)
    assert set(descriptor) == {"resource_id", "version", "filename", "size_bytes"}
    assert not store.is_approved("u", "s", "plugin", refs)
    with pytest.raises(PermissionError):
        store.mint("u", "s", "plugin", refs)
    meta = _mint(store, refs)
    assert store.is_approved("u", "s", "plugin", refs)
    assert _read(meta) == b"01234567"
    assert _read(meta, offset="8") == b"89"
    assert _read(meta, offset="10") == b""
    assert store.descriptors("u", "s") == [descriptor]
    assert store.descriptors("other", "s") == []


@pytest.mark.parametrize("field", ["user", "session", "server", "resource_id", "version"])
def test_cross_scope_http_denied(store, tmp_path, field):
    _, _, refs = _register(store, tmp_path)
    meta = _mint(store, refs)
    with pytest.raises(HTTPError) as error:
        _read(meta, **{field: "other"})
    assert error.value.code == 403


@pytest.mark.parametrize("scope", [("other", "s", "plugin"), ("u", "other", "plugin"), ("u", "s", "other")])
def test_cross_scope_mint_denied(store, tmp_path, scope):
    _, _, refs = _register(store, tmp_path)
    _mint(store, refs)
    assert not store.is_approved(*scope, refs)
    with pytest.raises(PermissionError):
        store.mint(*scope, refs)


def test_revoke_invalidates_old_token_even_after_reapproval(store, tmp_path):
    _, descriptor, refs = _register(store, tmp_path)
    meta = _mint(store, refs)
    other = _mint(store, refs, "other")
    store.revoke("u", "s", "plugin", descriptor["resource_id"])
    assert not store.is_approved("u", "s", "plugin", refs)
    _mint(store, refs)
    with pytest.raises(HTTPError):
        _read(meta)
    assert _read(other) == b"01234567"


def test_expiry_and_token_limit(tmp_path):
    now = [100.0]
    store = HostAttachmentStore(tmp_path / "assets", token_ttl=2, max_tokens=1, now_fn=lambda: now[0])
    try:
        _, _, refs = _register(store, tmp_path)
        meta = _mint(store, refs)
        with pytest.raises(ValueError, match="token_limit"):
            store.mint("u", "s", "plugin", refs)
        now[0] += 2
        with pytest.raises(HTTPError) as error:
            _read(meta)
        assert error.value.code == 403
        assert _read(_mint(store, refs)) == b"01234567"
    finally:
        store.close()


@pytest.mark.parametrize("alteration", ["content", "grow", "symlink", "hardlink", "parent_symlink"])
def test_altered_source_preserves_frozen_snapshot(store, tmp_path, alteration):
    directory = tmp_path / "files"
    directory.mkdir()
    source, _, refs = _register(store, directory)
    meta = _mint(store, refs)
    if alteration == "content":
        source.write_bytes(b"9876543210")
    elif alteration == "grow":
        source.write_bytes(b"x" * 100)
    elif alteration == "hardlink":
        os.link(source, tmp_path / "alias")
    elif alteration == "parent_symlink":
        directory.rename(tmp_path / "moved")
        directory.symlink_to(tmp_path / "moved", target_is_directory=True)
    else:
        source.unlink()
        source.symlink_to(tmp_path / "missing")
    assert _read(meta) == b"01234567"


@pytest.mark.parametrize("kind", ["symlink", "parent_symlink", "hardlink", "fifo"])
def test_registration_rejects_links_and_special_files(store, tmp_path, kind):
    directory = tmp_path / "files"
    directory.mkdir()
    path = directory / "file"
    path.write_bytes(b"bytes")
    if kind == "hardlink":
        os.link(path, tmp_path / "alias")
    elif kind == "parent_symlink":
        directory.rename(tmp_path / "moved")
        directory.symlink_to(tmp_path / "moved")
    else:
        path.unlink()
        if kind == "fifo":
            os.mkfifo(path)
        else:
            path.symlink_to(tmp_path / "missing")
    with pytest.raises((OSError, ValueError)):
        store.register("u", "s", path)
    assert store.descriptors("u", "s") == []


def test_multidir_unicode_and_session_cleanup(store, tmp_path):
    for name in ("one", "two"):
        directory = tmp_path / name
        directory.mkdir()
        path = directory / "\u62a5\u544a.txt"
        path.write_bytes(name.encode())
        store.register("u", "s", path)
    descriptors = store.descriptors("u", "s")
    assert len({d["resource_id"] for d in descriptors}) == 2
    assert all(d["filename"] == "\u62a5\u544a.txt" for d in descriptors)
    refs = [{key: d[key] for key in ("resource_id", "version")} for d in descriptors]
    meta = _mint(store, refs)
    assert _read(meta) == b"one"
    assert _read(meta, resource_id=refs[1]["resource_id"], version=refs[1]["version"]) == b"two"
    store.close_session("u", "s")
    assert store.descriptors("u", "s") == []
    assert path.exists()
    with pytest.raises(HTTPError):
        _read(meta)


@pytest.mark.parametrize("changes", [{"length": "9"}, {"length": "0"}, {"offset": "-1"}, {"offset": "11"}, {"method": "POST"}])
def test_http_read_limits(store, tmp_path, changes):
    _, _, refs = _register(store, tmp_path)
    with pytest.raises(HTTPError) as error:
        _read(_mint(store, refs), **changes)
    assert error.value.code == 400


def test_registration_and_approval_limits(tmp_path):
    store = HostAttachmentStore(tmp_path / "assets", max_resources=1, max_bytes=8, max_approvals=1)
    try:
        with pytest.raises(ValueError, match="too_large"):
            _register(store, tmp_path)
        _, _, refs = _register(store, tmp_path, content=b"12345678")
        with pytest.raises(ValueError, match="resource_limit"):
            store.register("u", "s", tmp_path / "source.txt")
        _mint(store, refs)
        with pytest.raises(ValueError, match="approval_limit"):
            store.approve("u", "s", "other", refs)
    finally:
        store.close()


def test_http_request_and_concurrency_bounds(tmp_path):
    store = HostAttachmentStore(tmp_path / "assets", max_concurrency=1, request_timeout=.2)
    try:
        address = store._server.server_address
        with socket.create_connection(address, timeout=2) as client:
            client.sendall(b"GET /read HTTP/1.1\r\nX: " + b"x" * 8200)
            try:
                assert b"400" in client.recv(1024)
            except ConnectionResetError:
                pass
        assert store._server.slots.acquire(timeout=2)
        try:
            with socket.create_connection(address, timeout=2) as client:
                assert client.recv(1) == b""
        finally:
            store._server.slots.release()
    finally:
        store.close()


@pytest.mark.parametrize("reference", [True, False])
def test_owner_bounded_copy_rejects_growth(tmp_path, monkeypatch, reference):
    source = tmp_path / "source"
    source.write_bytes(b"1234")
    owner = VerifiedDownloadAssetOwner(root=tmp_path / "assets", start_sweeper=False)
    original_read = os.read
    reads = []

    def growing_read(fd, size):
        reads.append(size)
        with source.open("ab") as stream:
            stream.write(b"xxxx")
        return original_read(fd, size)

    monkeypatch.setattr(os, "read", growing_read)
    with pytest.raises(ValueError, match="too_large"):
        owner.stage(source, file_name="source", reference_only=reference,
                    expires_at=0 if reference else 10**12, max_bytes=8)
    assert len(reads) <= 3
    assert list(owner.root.iterdir()) == []


def test_directory_swap_uses_pinned_descriptor(store, tmp_path, monkeypatch):
    directory = tmp_path / "files"
    directory.mkdir()
    source, _, _ = _register(store, directory)
    original_open = os.open
    swapped = []

    def racing_open(path, flags, mode=0o777, *, dir_fd=None):
        fd = original_open(path, flags, mode, dir_fd=dir_fd)
        if path == "files" and not swapped:
            swapped.append(True)
            directory.rename(tmp_path / "original")
            directory.mkdir()
            (directory / "source.txt").write_bytes(b"secret!!!!")
        return fd

    monkeypatch.setattr(os, "open", racing_open)
    descriptor = store.register("u", "s", source)
    refs = [{key: descriptor[key] for key in ("resource_id", "version")}]
    meta = _mint(store, refs)
    assert _read(meta) == b"01234567"
    assert swapped
    assert source.read_bytes() == b"secret!!!!"


def test_same_name_same_bytes_are_distinct_resources(store, tmp_path):
    refs = []
    for name in ("one", "two"):
        directory = tmp_path / name
        directory.mkdir()
        _, _, selected = _register(store, directory)
        refs.extend(selected)
    assert refs[0]["version"] == refs[1]["version"]
    assert refs[0]["resource_id"] != refs[1]["resource_id"]
    _mint(store, refs[:1])
    assert not store.is_approved("u", "s", "plugin", refs[1:])


def test_empty_file_and_close(store, tmp_path):
    path, _, refs = _register(store, tmp_path, content=b"")
    assert _read(_mint(store, refs)) == b""
    store.close()
    store.close()
    assert path.exists()
    assert not store._thread.is_alive()
    with pytest.raises(RuntimeError):
        store.descriptors("u", "s")


@pytest.mark.parametrize("bad_refs", [[], [{}], [{"resource_id": "unknown", "version": "unknown"}]])
def test_invalid_refs_never_approved(store, bad_refs):
    assert not store.is_approved("u", "s", "plugin", bad_refs)
    with pytest.raises((ValueError, PermissionError)):
        store.approve("u", "s", "plugin", bad_refs)


def test_root_symlink_rejected(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    link = tmp_path / "link"
    link.symlink_to(root)
    with pytest.raises((OSError, ValueError)):
        HostAttachmentStore(link)


def test_exact_version_approval_is_not_inherited(store, tmp_path):
    path, _, old_refs = _register(store, tmp_path)
    _mint(store, old_refs)
    path.write_bytes(b"new bytes")
    descriptor = store.register("u", "s", path)
    new_refs = [{key: descriptor[key] for key in ("resource_id", "version")}]
    assert not store.is_approved("u", "s", "plugin", new_refs)
    with pytest.raises(PermissionError):
        store.mint("u", "s", "plugin", new_refs)


@pytest.mark.parametrize("alteration", ["content", "grow", "symlink", "hardlink", "owner_revoked"])
def test_tampered_snapshot_denied(store, tmp_path, alteration):
    source, descriptor, refs = _register(store, tmp_path)
    meta = _mint(store, refs)
    asset = store._resources[descriptor["resource_id"]].asset
    sealed = asset.sealed_path
    assert sealed != source
    assert stat.S_IMODE(sealed.stat().st_mode) == 0o400
    if alteration in {"content", "grow"}:
        sealed.chmod(0o600)
        sealed.write_bytes(b"9876543210" if alteration == "content" else b"x" * 100)
    elif alteration == "hardlink":
        alias = tmp_path / "alias"
        os.link(sealed, alias)
    elif alteration == "owner_revoked":
        store._owner.revoke(asset)
    else:
        sealed.unlink()
        sealed.symlink_to(source)
    with pytest.raises(HTTPError):
        _read(meta)
    assert source.read_bytes() == b"0123456789"


def test_snapshot_total_quota_and_cleanup(tmp_path):
    store = HostAttachmentStore(tmp_path / "assets", max_total_bytes=10)
    try:
        source, descriptor, _ = _register(store, tmp_path)
        original_mode = stat.S_IMODE(source.stat().st_mode)
        sealed = store._resources[descriptor["resource_id"]].asset.sealed_path
        assert store._total_bytes == 10
        with pytest.raises(ValueError, match="too_large"):
            store.register("u", "other", source)
        assert store._total_bytes == 10
        assert len(list(store._owner.root.iterdir())) == 2
        store.close_session("u", "s")
        assert store._total_bytes == 0
        assert not sealed.exists()
        assert source.read_bytes() == b"0123456789"
        assert stat.S_IMODE(source.stat().st_mode) == original_mode
        store.register("u", "other", source)
    finally:
        store.close()
    assert not store._owner.root.exists()
    assert store._total_bytes == 0


def test_snapshot_expiry_reclaims_quota_and_consent(tmp_path):
    now = [100.0]
    store = HostAttachmentStore(tmp_path / "assets", wall_time_fn=lambda: now[0], max_total_bytes=10)
    try:
        source, descriptor, refs = _register(store, tmp_path)
        meta = _mint(store, refs)
        asset = store._resources[descriptor["resource_id"]].asset
        assert asset.expires_at == 1900.0
        now[0] = 1900.0
        with pytest.raises(HTTPError) as error:
            _read(meta)
        assert error.value.code == 403
        assert not asset.sealed_path.exists()
        assert not store.is_approved("u", "s", "plugin", refs)
        assert store.descriptors("u", "s") == []
        assert store._total_bytes == 0
        store.register("u", "s", source)
    finally:
        store.close()


def test_snapshot_commit_failure_reclaims_copy(store, tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.write_bytes(b"bytes")

    def fail_commit(asset):
        raise OSError("commit failed")

    monkeypatch.setattr(store._owner, "commit", fail_commit)
    with pytest.raises(OSError):
        store.register("u", "s", source)
    assert store._total_bytes == 0
    assert list(store._owner.root.iterdir()) == []
    assert source.read_bytes() == b"bytes"


def test_json_filename_not_confused_with_owner_sidecars(store, tmp_path):
    source = tmp_path / "\u62a5\u544a.json"
    source.write_bytes(b'{"ok":true}')
    descriptor = store.register("u", "s", source)
    assert descriptor["filename"] == source.name
    refs = [{key: descriptor[key] for key in ("resource_id", "version")}]
    meta = _mint(store, refs)
    store._owner.prune()
    assert _read(meta) == b'{"ok":tr'


def test_audit_is_bounded_detached_and_contains_no_secrets(tmp_path):
    store = HostAttachmentStore(tmp_path / "assets", max_audit_events=12)
    try:
        source, descriptor, refs = _register(store, tmp_path, content=b"private body")
        with pytest.raises(PermissionError):
            store.mint("u", "s", "plugin", refs)
        meta = _mint(store, refs)
        _read(meta)
        store.revoke("u", "s", "plugin", descriptor["resource_id"])
        with pytest.raises(HTTPError):
            _read(meta)
        store.close_session("u", "s")
        events = store.audit_events()
        assert {"register", "approve", "mint", "read", "deny", "revoke", "close_session"} <= {e["event"] for e in events}
        encoded = json.dumps(events)
        assert all(secret not in encoded for secret in (meta["token"], str(source), "private body", descriptor["filename"]))
        for _ in range(20):
            store.revoke("u", "s", "plugin", descriptor["resource_id"])
        events = store.audit_events()
        assert len(events) == 12
        events[0]["event"] = "modified"
        assert store.audit_events()[0]["event"] == "revoke"
    finally:
        store.close()
    assert store.audit_events()[-1]["event"] == "close"


def test_shared_readable_root_rejected(tmp_path):
    root = tmp_path / "root"
    root.mkdir(mode=0o755)
    with pytest.raises(ValueError, match="root_not_private"):
        HostAttachmentStore(root)


def test_discard_rolls_back_one_snapshot_and_all_its_grants(store, tmp_path):
    source, old, old_refs = _register(store, tmp_path)
    old_meta = _mint(store, old_refs)
    new = store.register("u", "s", source)
    new_refs = [{key: new[key] for key in ("resource_id", "version")}]
    new_meta = _mint(store, new_refs)
    other_plugin_meta = _mint(store, new_refs, "other-plugin")
    batch_meta = _mint(store, old_refs + new_refs)
    asset = store._resources[new["resource_id"]].asset
    store.discard("u", "s", new["resource_id"])
    assert not asset.sealed_path.exists()
    assert not (store._owner.root / (asset.asset_id + ".json")).exists()
    assert store.descriptors("u", "s") == [old]
    assert store._total_bytes == old["size_bytes"]
    assert not store.is_approved("u", "s", "plugin", new_refs)
    assert not store.is_approved("u", "s", "other-plugin", new_refs)
    assert store.is_approved("u", "s", "plugin", old_refs)
    for meta in (new_meta, other_plugin_meta, batch_meta):
        with pytest.raises(HTTPError) as error:
            _read(meta)
        assert error.value.code == 403
    assert _read(old_meta) == b"01234567"
    assert source.read_bytes() == b"0123456789"
    store.discard("u", "s", new["resource_id"])
    assert store._total_bytes == old["size_bytes"]
    assert store.audit_events()[-1]["event"] == "discard"


@pytest.mark.parametrize("user,session", [("other", "s"), ("u", "other")])
def test_discard_denies_cross_scope_without_mutation(store, tmp_path, user, session):
    _, descriptor, refs = _register(store, tmp_path)
    meta = _mint(store, refs)
    with pytest.raises(PermissionError):
        store.discard(user, session, descriptor["resource_id"])
    assert store.descriptors("u", "s") == [descriptor]
    assert store._total_bytes == descriptor["size_bytes"]
    assert _read(meta) == b"01234567"
    assert any(e["event"] == "deny" and e["operation"] == "discard" for e in store.audit_events())
