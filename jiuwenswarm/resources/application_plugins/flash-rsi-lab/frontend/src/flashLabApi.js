const HTTP_RPC = 'plugin.flash_rsi_lab.http';
const META_RPC = 'plugin.flash_rsi_lab.meta';

export function createLabApi(call) {
  const send = (method, path, { query = {}, body = {} } = {}) =>
    call({
      rpc: HTTP_RPC,
      params: { method, path, query, body },
    });

  return {
    bootstrap: () => send('GET', '/api/bootstrap'),
    taskSources: () => send('GET', '/api/task-sources'),
    taskTurns: (sessionId) => send('GET', '/api/task-turns', { query: { session_id: sessionId } }),
    checkMaterials: (sessionId, requestIds, supplements = []) => send('POST', '/api/materials/check', { body: { session_id: sessionId, request_ids: requestIds, ...(supplements.length ? { supplements } : {}) } }),
    freezeMaterials: (sessionId, requestIds, digest, supplements = []) => send('POST', '/api/materials/freeze', { body: { session_id: sessionId, request_ids: requestIds, expected_digest: digest, ...(supplements.length ? { supplements } : {}) } }),
    benchmarkStatus: (submissionId) => send('GET', '/api/benchmark/status', { query: { submission_id: submissionId } }),
    researchStatus: (submissionId, modelRef) => send('GET', '/api/research/status', { query: { submission_id: submissionId, model_ref: modelRef } }),
    preview: (body) => send('POST', '/api/experiment', { body: { ...body, action: 'preview' } }),
    create: (body) => send('POST', '/api/experiment', { body: { ...body, action: 'create' } }),
    start: (runId, planDigest) =>
      send('POST', '/api/start', { body: { run_id: runId, expected_plan_digest: planDigest } }),
    runs: (query = {}) => send('GET', '/api/runs', { query }),
    run: (runId) => send('GET', '/api/run', { query: { run_id: runId } }),
    events: (runId, afterSeq = 0, limit) =>
      send('GET', '/api/events', {
        query: { run_id: runId, after_seq: afterSeq, ...(limit ? { limit } : {}) },
      }),
    callRecord: (runId, callId, query = {}) =>
      send('GET', '/api/call-record', {
        query: { run_id: runId, call_id: callId, ...query },
      }),
    stop: (runId) => send('POST', '/api/stop', { body: { run_id: runId } }),
    artifact: (runId, artifactId, { offset = 0, limit } = {}) =>
      send('GET', '/api/artifact', {
        query: { run_id: runId, artifact_id: artifactId, offset, ...(limit ? { limit } : {}) },
      }),
    exportCandidate: (runId, versionRef, idempotencyKey) =>
      send('POST', '/api/artifact/export', {
        body: { run_id: runId, version_ref: versionRef, idempotency_key: idempotencyKey },
      }),
    parseRubric: (body) => send('POST', '/api/rubric/parse', { body }),
    pluginUpgradePreflight: (runId) => send('POST', '/api/plugin-upgrade/preflight', { body: { run_id: runId } }),
    pluginUpgradePreview: (runId) => send('POST', '/api/plugin-upgrade/preflight', { body: { run_id: runId } }),
    pluginUpgradeApply: (runId, idempotencyKey) =>
      send('POST', '/api/plugin-upgrade/apply', { body: { run_id: runId, idempotency_key: idempotencyKey } }),
    pluginUpgradeRollback: (runId, backupId) =>
      send('POST', '/api/plugin-upgrade/rollback', { body: { run_id: runId, ...(backupId ? { backup_id: backupId } : {}) } }),
    pluginUpgradeStatus: (runId) => send('GET', '/api/plugin-upgrade/status', { query: { run_id: runId } }),
    meta: () => call({ rpc: META_RPC, params: {} }),
  };
}

export { HTTP_RPC, META_RPC };
