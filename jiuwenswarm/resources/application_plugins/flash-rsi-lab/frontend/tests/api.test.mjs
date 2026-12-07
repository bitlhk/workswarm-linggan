import test from 'node:test';
import assert from 'node:assert/strict';

import { createLabApi, HTTP_RPC, META_RPC } from '../src/flashLabApi.js';

function recorder() {
  const calls = [];
  const api = createLabApi(async (payload) => {
    calls.push(payload);
    return { success: true };
  });
  return { api, calls };
}

test('bootstrap and meta use only the plugin namespace', async () => {
  const { api, calls } = recorder();
  await api.bootstrap();
  await api.meta();
  assert.equal(calls[0].rpc, HTTP_RPC);
  assert.deepEqual(calls[0].params, { method: 'GET', path: '/api/bootstrap', query: {}, body: {} });
  assert.equal(calls[1].rpc, META_RPC);
});

test('preview and create carry the action and the body', async () => {
  const { api, calls } = recorder();
  await api.preview({ task_input: { name: 't' } });
  await api.create({ draft_id: 'd', expected_revision: 'r', idempotency_key: 'k' });
  assert.equal(calls[0].params.body.action, 'preview');
  assert.equal(calls[1].params.body.action, 'create');
  assert.equal(calls[1].params.path, '/api/experiment');
});

test('start, stop and export use explicit POST bodies', async () => {
  const { api, calls } = recorder();
  await api.start('run_1', 'digest');
  await api.stop('run_1');
  await api.exportCandidate('run_1', 'v1', 'key-1');
  assert.deepEqual(calls[0].params.body, { run_id: 'run_1', expected_plan_digest: 'digest' });
  assert.equal(calls[1].params.path, '/api/stop');
  assert.deepEqual(calls[2].params.body, {
    run_id: 'run_1', version_ref: 'v1', idempotency_key: 'key-1',
  });
});

test('events and artifacts are GET queries with paging parameters', async () => {
  const { api, calls } = recorder();
  await api.events('run_1', 7, 20);
  await api.artifact('run_1', 'report.txt', { offset: 3, limit: 10 });
  await api.callRecord('run_1', 'call_1');
  assert.deepEqual(calls[0].params.query, { run_id: 'run_1', after_seq: 7, limit: 20 });
  assert.deepEqual(calls[1].params.query, {
    run_id: 'run_1', artifact_id: 'report.txt', offset: 3, limit: 10,
  });
  assert.equal(calls[2].params.query.call_id, 'call_1');
  assert.ok(calls.every((call) => !call.rpc.startsWith('plugin.rsi_lab')));
});

test('benchmark status is scoped to the frozen material', async () => {
  const {api,calls}=recorder();await api.benchmarkStatus('material_1');
  assert.deepEqual(calls[0].params,{method:'GET',path:'/api/benchmark/status',query:{submission_id:'material_1'},body:{}});
});

test('research status is scoped to both material and selected model', async () => {
  const {api,calls}=recorder();await api.researchStatus('material_1','workswarm:model');
  assert.deepEqual(calls[0].params,{method:'GET',path:'/api/research/status',query:{submission_id:'material_1',model_ref:'workswarm:model'},body:{}});
});
