// External adapter experiment. No changes to the frozen Finance Core sources.
import {createHash} from 'node:crypto';
import {pathToFileURL} from 'node:url';
import {join} from 'node:path';
import {mkdirSync, readFileSync} from 'node:fs';

const request = JSON.parse(readFileSync(0, 'utf8'));
const {DocumentService} = await import(pathToFileURL(join(
  process.env.FINANCE_CORE_CHECKOUT, 'core/finance-core/src/modules/documents/service.js',
)));
const provider = {
  async acquire({attachment_id, version}) {
    const chunks = [];
    let offset = 0;
    let name;
    for (let page = 0; page < 128; page += 1) {
      const url = new URL(`/v1/attachments/${attachment_id}`, process.env.WORKSWARM_ATTACHMENT_URL);
      url.search = new URLSearchParams({offset: String(offset), limit: '65536', version});
      const response = await fetch(url, {
        headers: {Authorization: `Bearer ${process.env.WORKSWARM_ATTACHMENT_TOKEN}`},
        redirect: 'error', signal: AbortSignal.timeout(3000),
      });
      if (!response.ok) throw new Error(`ATTACHMENT_HTTP_${response.status}`);
      const body = await response.json();
      const chunk = Buffer.from(body.data_base64, 'base64');
      if (body.resource_id !== attachment_id || body.version !== version || body.offset !== offset
          || body.chunk_size !== chunk.length || chunk.length > 65536) throw new Error('INVALID_CHUNK');
      chunks.push(chunk);
      name = body.filename;
      offset += chunk.length;
      if (body.eof) {
        const bytes = Buffer.concat(chunks);
        if (bytes.length !== body.size_bytes || `sha256:${createHash('sha256').update(bytes).digest('hex')}` !== version) {
          throw new Error('CONTENT_MISMATCH');
        }
        return {bytes, identity: `workswarm:${attachment_id}:${name}`, version,
          receipt: {protocol: 'attachment-bridge-experiment.v1', attachment_id, version, byte_length: bytes.length}};
      }
      if (!chunk.length) throw new Error('EMPTY_NONFINAL_CHUNK');
    }
    throw new Error('ATTACHMENT_TOO_LARGE');
  },
};
// dev.9 eagerly initializes a workspace source even for BUSINESS_ATTACHMENT.
// Authorize only an empty test directory, never the user's source directories.
const emptyWorkspace = join(process.env.CORE_PROBE_ASSETS, 'empty-workspace');
mkdirSync(emptyWorkspace, {recursive: true, mode: 0o700});
const service = new DocumentService(process.env.CORE_PROBE_ASSETS, {
  hostWorkspaceDirectory: emptyWorkspace,
  attachmentProviders: new Map([['workswarm-experiment', provider]]),
});
try {
  const result = await service.call('document_inspect', {
    request_key: 'attachment-bridge-probe', format_hint: 'CSV',
    source: {type: 'BUSINESS_ATTACHMENT', provider_id: 'workswarm-experiment',
      attachment_id: request.resource_id, version: request.version},
  }, {principal: 'test-user', workspace: 'test-session', package: 'test-core'});
  process.stdout.write(JSON.stringify(result));
} finally {
  await service.dispose();
}
