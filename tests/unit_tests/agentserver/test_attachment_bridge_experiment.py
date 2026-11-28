"""Host-injected identities are fixtures, not a desktop authorization claim."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import subprocess
import sys
import time
from contextlib import AsyncExitStack
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from scripts.experiments.attachment_bridge.bridge import AttachmentBridge, HostIdentity, MAX_CHUNK, MAX_FILES
from jiuwenswarm.server.runtime.attachments.document_attachments import persist_and_parse_documents

PROBES = Path(__file__).resolve().parents[3] / 'scripts' / 'experiments' / 'attachment_bridge'
OWNER = HostIdentity('test-user', 'session-a', 'consumer-a')


@pytest.fixture
def bridge(tmp_path):
    instance = AttachmentBridge(tmp_path / 'sealed')
    try:
        yield instance
    finally:
        instance.close()


def selected(tmp_path, directory='first', data=b'id,amount\n1,20\n'):
    parent = tmp_path / directory
    parent.mkdir(exist_ok=True)
    path = parent / 'statement.csv'
    path.write_bytes(data)
    return path


def get(env, resource, *, offset=0, limit=MAX_CHUNK, origin=None):
    query = urlencode({'version': resource['version'], 'offset': offset, 'limit': limit})
    headers = {'Authorization': 'Bearer ' + env['WORKSWARM_ATTACHMENT_TOKEN']}
    if origin:
        headers['Origin'] = origin
    request = Request(
        env['WORKSWARM_ATTACHMENT_URL'] + '/v1/attachments/' + resource['resource_id'] + '?' + query,
        headers=headers,
    )
    with build_opener(ProxyHandler({})).open(request, timeout=3) as response:
        return json.loads(response.read())


def test_existing_document_persist_two_directories_and_sealed_bytes(bridge, tmp_path):
    first = selected(tmp_path)
    second = selected(tmp_path, 'second', b'id,amount\n2,30\n')
    normalized = persist_and_parse_documents({'documents': [
        {'filename': p.name, 'path': str(p)} for p in (first, second)
    ]}, session_id=OWNER.session)
    refs = [bridge.register_selected_file(OWNER, Path(item['path'])) for item in normalized['media_items']]
    assert len(refs) == 2 and refs[0]['resource_id'] != refs[1]['resource_id']
    env = bridge.launch_environment(OWNER, [ref['resource_id'] for ref in refs])
    first.write_bytes(b'changed after upload')
    for ref, expected in zip(refs, (b'id,amount\n1,20\n', b'id,amount\n2,30\n')):
        result = get(env, ref)
        assert base64.b64decode(result['data_base64']) == expected
        assert result['version'] == 'sha256:' + hashlib.sha256(expected).hexdigest()
        assert result['filename'] == 'statement.csv'
    assert env['WORKSWARM_ATTACHMENT_TOKEN'] not in json.dumps(bridge.audit)


@pytest.mark.parametrize('other', [
    HostIdentity('other-user', 'session-a', 'consumer-a'),
    HostIdentity('test-user', 'other-session', 'consumer-a'),
    HostIdentity('test-user', 'session-a', 'other-consumer'),
])
def test_cross_identity_cannot_grant_or_read(bridge, tmp_path, other):
    own = bridge.register_selected_file(OWNER, selected(tmp_path))
    other_ref = bridge.register_selected_file(other, selected(tmp_path, 'other'))
    with pytest.raises(PermissionError):
        bridge.launch_environment(other, [own['resource_id']])
    env = bridge.launch_environment(other, [other_ref['resource_id']])
    with pytest.raises(HTTPError) as exc:
        get(env, own)
    assert exc.value.code == 403


def test_revoke_is_per_file_and_applies_to_existing_channel(bridge, tmp_path):
    refs = [bridge.register_selected_file(OWNER, selected(tmp_path, name)) for name in ('a', 'b')]
    env = bridge.launch_environment(OWNER, [ref['resource_id'] for ref in refs])
    assert get(env, refs[0])['eof']
    bridge.revoke(OWNER, refs[0]['resource_id'])
    with pytest.raises(HTTPError) as exc:
        get(env, refs[0])
    assert exc.value.code == 403
    assert get(env, refs[1])['eof']


def test_chunking_content_version_and_bounds(bridge, tmp_path):
    data = b'id,amount\n' + b'1,20\n' * 20000
    ref = bridge.register_selected_file(OWNER, selected(tmp_path, data=data))
    env = bridge.launch_environment(OWNER, [ref['resource_id']])
    chunks = []
    for offset in range(0, len(data), MAX_CHUNK):
        result = get(env, ref, offset=offset)
        chunks.append(base64.b64decode(result['data_base64']))
    assert b''.join(chunks) == data and result['eof']
    for offset, limit in ((-1, 5), (len(data) + 1, 5), (0, 0), (0, MAX_CHUNK + 1)):
        with pytest.raises(HTTPError) as exc:
            get(env, ref, offset=offset, limit=limit)
        assert exc.value.code == 400
    with pytest.raises(HTTPError):
        get(env, dict(ref, version='sha256:' + '0' * 64))


def test_no_browser_origin_no_invalid_token(bridge, tmp_path):
    ref = bridge.register_selected_file(OWNER, selected(tmp_path))
    env = bridge.launch_environment(OWNER, [ref['resource_id']])
    with pytest.raises(HTTPError) as exc:
        get(env, ref, origin='https://untrusted.example')
    assert exc.value.code == 403
    with pytest.raises(HTTPError) as exc:
        get(dict(env, WORKSWARM_ATTACHMENT_TOKEN='invalid'), ref)
    assert exc.value.code == 403


def test_revocation_linearization(bridge, tmp_path):
    ref = bridge.register_selected_file(OWNER, selected(tmp_path))
    env = bridge.launch_environment(OWNER, [ref['resource_id']])
    bridge.revoke(OWNER, ref['resource_id'])
    for _ in range(5):
        with pytest.raises(PermissionError):
            bridge.read(env['WORKSWARM_ATTACHMENT_TOKEN'], ref['resource_id'], ref['version'], 0, 5)


def test_symlink_and_hardlink_sources_rejected(bridge, tmp_path):
    path = selected(tmp_path)
    symlink = tmp_path / 'link.csv'
    symlink.symlink_to(path)
    with pytest.raises(ValueError):
        bridge.register_selected_file(OWNER, symlink)
    hardlink = tmp_path / 'hard.csv'
    os.link(path, hardlink)
    with pytest.raises(ValueError):
        bridge.register_selected_file(OWNER, hardlink)


def test_expiry_and_close(bridge, tmp_path, monkeypatch):
    ref = bridge.register_selected_file(OWNER, selected(tmp_path))
    env = bridge.launch_environment(OWNER, [ref['resource_id']])
    future = time.time() + 10000
    monkeypatch.setattr('scripts.experiments.attachment_bridge.bridge.time.time', lambda: future)
    with pytest.raises(HTTPError) as exc:
        get(env, ref)
    assert exc.value.code == 403
    bridge.close()
    bridge.close()
    assert not list((tmp_path / 'sealed').iterdir())


def test_resource_limit(bridge, tmp_path):
    source = selected(tmp_path)
    for _ in range(MAX_FILES):
        bridge.register_selected_file(OWNER, source)
    with pytest.raises(ValueError):
        bridge.register_selected_file(OWNER, source)


def test_first_message_media_items_and_unicode_filename(bridge, tmp_path):
    path = tmp_path / '\u6d4b\u8bd5\u9644\u4ef6.csv'
    path.write_bytes(b'id,amount\n1,0\n')
    normalized = persist_and_parse_documents({'media_items': [
        {'type': 'document', 'filename': path.name, 'path': str(path)},
    ]}, session_id=OWNER.session)
    assert len(normalized['media_items']) == 1
    ref = bridge.register_selected_file(OWNER, Path(normalized['media_items'][0]['path']))
    env = bridge.launch_environment(OWNER, [ref['resource_id']])
    assert get(env, ref)['filename'] == path.name


def test_tampered_snapshot_rejected(bridge, tmp_path):
    ref = bridge.register_selected_file(OWNER, selected(tmp_path))
    env = bridge.launch_environment(OWNER, [ref['resource_id']])
    replacement = tmp_path / 'replacement.csv'
    replacement.write_bytes(b'id,amount\n1,99\n')
    replacement.replace(tmp_path / 'sealed' / (ref['resource_id'] + '.csv'))
    with pytest.raises(HTTPError) as exc:
        get(env, ref)
    assert exc.value.code == 400


def test_unknown_resource_and_path_traversal_rejected(bridge, tmp_path):
    ref = bridge.register_selected_file(OWNER, selected(tmp_path))
    env = bridge.launch_environment(OWNER, [ref['resource_id']])
    for resource_id, code in (('0' * 32, 403), ('..%2f..%2fetc%2fpasswd', 400)):
        with pytest.raises(HTTPError) as exc:
            get(env, dict(ref, resource_id=resource_id))
        assert exc.value.code == code


@pytest.mark.asyncio
async def test_two_real_stdio_mcp_consumers(bridge, tmp_path):
    identities = (OWNER, HostIdentity(OWNER.user, OWNER.session, 'consumer-b'))
    refs = [bridge.register_selected_file(identity, selected(tmp_path, str(i)))
            for i, identity in enumerate(identities)]
    async with AsyncExitStack() as stack:
        clients = []
        for identity, ref in zip(identities, refs):
            env = bridge.launch_environment(identity, [ref['resource_id']])
            streams = await stack.enter_async_context(stdio_client(StdioServerParameters(
                command=sys.executable, args=[str(PROBES / 'reader_mcp.py')], env=env,
            )))
            client = await stack.enter_async_context(ClientSession(*streams))
            await asyncio.wait_for(client.initialize(), timeout=15)
            schema = await client.list_tools()
            properties = schema.tools[0].inputSchema['properties']
            assert set(properties) == {'resource_id', 'version', 'offset', 'limit'}
            clients.append(client)
        for index, client in enumerate(clients):
            arguments = {key: refs[index][key] for key in ('resource_id', 'version')}
            result = await asyncio.wait_for(client.call_tool('read_attachment', arguments), timeout=10)
            body = json.loads(result.content[0].text)
            assert base64.b64decode(body['data_base64']) == b'id,amount\n1,20\n'
            other = refs[1 - index]
            denied = await client.call_tool('read_attachment', {
                'resource_id': other['resource_id'], 'version': other['version'],
            })
            assert json.loads(denied.content[0].text)['error'] == 'ACCESS_DENIED'
        bridge.revoke(OWNER, refs[0]['resource_id'])
        result = await clients[0].call_tool('read_attachment', {
            'resource_id': refs[0]['resource_id'], 'version': refs[0]['version'],
        })
        assert json.loads(result.content[0].text)['error'] == 'ACCESS_DENIED'


def test_frozen_core_business_attachment_entry(bridge, tmp_path):
    checkout = os.environ.get('FINANCE_CORE_CHECKOUT')
    if not checkout:
        pytest.skip('external frozen Finance Core checkout not supplied')
    ref = bridge.register_selected_file(OWNER, selected(tmp_path))
    env = {key: os.environ[key] for key in ('PATH', 'HOME', 'FINANCE_CORE_CHECKOUT') if key in os.environ}
    env.update(bridge.launch_environment(OWNER, [ref['resource_id']]))
    env['CORE_PROBE_ASSETS'] = str(tmp_path / 'core-assets')
    completed = subprocess.run(
        ['node', str(PROBES / 'core_probe.mjs')], input=json.dumps(ref), env=env,
        text=True, capture_output=True, timeout=30,
    )
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    assert result['kind'] == 'document_original'
    assert result['summary']['status'] == 'REGISTERED'
    assert result['summary']['format'] == 'CSV'
    assert result['summary']['sha256'] == ref['version'].removeprefix('sha256:')
    assert result['summary']['origin']['kind'] == 'BUSINESS_ATTACHMENT'
    assert result['summary']['byte_length'] == ref['size_bytes']
    assert not list((tmp_path / 'core-assets' / 'empty-workspace').iterdir())
    bridge.revoke(OWNER, ref['resource_id'])
    env['CORE_PROBE_ASSETS'] = str(tmp_path / 'core-after-revoke')
    denied = subprocess.run(
        ['node', str(PROBES / 'core_probe.mjs')], input=json.dumps(ref), env=env,
        text=True, capture_output=True, timeout=30,
    )
    assert denied.returncode != 0 and 'ATTACHMENT_HTTP_403' in denied.stderr


@pytest.mark.asyncio
async def test_shared_mcp_process_per_call_context(bridge, tmp_path):
    identities = (OWNER, HostIdentity(OWNER.user, 'session-b', OWNER.server))
    refs = [bridge.register_selected_file(identity, selected(tmp_path, str(index)))
            for index, identity in enumerate(identities)]
    channels = [bridge.launch_environment(identity, [ref['resource_id']])
                for identity, ref in zip(identities, refs)]
    # No process-wide credential: each call must carry host-owned metadata.
    async with stdio_client(StdioServerParameters(
        command=sys.executable, args=[str(PROBES / 'reader_mcp.py')],
        env={'WORKSWARM_ATTACHMENT_URL': bridge.url},
    )) as streams:
        async with ClientSession(*streams) as client:
            await asyncio.wait_for(client.initialize(), timeout=15)

            async def call(index, target):
                return await client.call_tool('read_attachment', {
                    'resource_id': refs[target]['resource_id'], 'version': refs[target]['version'],
                }, meta={'workswarm_attachment': {'token': channels[index]['WORKSWARM_ATTACHMENT_TOKEN']}})

            results = await asyncio.gather(call(0, 0), call(1, 1), call(0, 1), call(1, 0))
            assert all('data_base64' in json.loads(item.content[0].text) for item in results[:2])
            assert all(json.loads(item.content[0].text)['error'] == 'ACCESS_DENIED' for item in results[2:])
            no_context = await client.call_tool('read_attachment', {
                'resource_id': refs[0]['resource_id'], 'version': refs[0]['version'],
            })
            assert json.loads(no_context.content[0].text)['error'] == 'ACCESS_DENIED'
