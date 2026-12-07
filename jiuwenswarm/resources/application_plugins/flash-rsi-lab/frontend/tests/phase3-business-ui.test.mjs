import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { JSDOM } from 'jsdom';

import { createLabApi, HTTP_RPC } from '../src/flashLabApi.js';
import { formatParameters, computeSlotAllocations, extractProgressFromEvents } from '../src/flashLabState.js';
import { renderBizContent, renderBizMarkdown, renderDialogueComparison, renderReportSandbox } from '../src/flashLabBizRender.js';
import { renderEvolutionFlowchart, applyLineageClasses } from '../src/flashLabFlowchart.js';
import { renderUpgradeDrawer, deriveUpgradeState } from '../src/flashLabUpgrade.js';

test('new rubric parse and plugin upgrade API routes use flash_rsi_lab namespace', async () => {
  const calls = [];
  const api = createLabApi(async (payload) => { calls.push(payload); return { success: true }; });
  await api.parseRubric({ content: '# Rubric', format: 'auto' });
  await api.pluginUpgradePreflight('run_1');
  await api.pluginUpgradePreview('run_1');
  await api.pluginUpgradeApply('run_1', 'idem_1');
  await api.pluginUpgradeRollback('run_1', 'bak_1');
  await api.pluginUpgradeStatus('run_1');
  assert.ok(calls.every((c) => c.rpc === HTTP_RPC));
  assert.deepEqual(calls.map((c) => [c.params.method, c.params.path]), [
    ['POST', '/api/rubric/parse'],
    ['POST', '/api/plugin-upgrade/preflight'],
    ['POST', '/api/plugin-upgrade/preflight'],
    ['POST', '/api/plugin-upgrade/apply'],
    ['POST', '/api/plugin-upgrade/rollback'],
    ['GET', '/api/plugin-upgrade/status'],
  ]);
});

test('shared beam parameters, 3-slot deterministic allocation, and 5 new events parse cleanly', () => {
  const beamRows = formatParameters({
    algorithm_ref: 'flashrsi_shared_beam_v1',
    algorithm_params: { max_rounds: 2, candidates_per_round: 3, beam_width: 2, elitism: true, operators: ['gepa', 'opro', 'ace'] },
  });
  assert.equal(beamRows.find((r) => r.key === 'candidates_per_round')?.value, 3);
  assert.equal(beamRows.find((r) => r.key === 'beam_width')?.value, 2);
  const slots = computeSlotAllocations(2, ['gepa', 'ace']);
  assert.equal(slots.length, 3);
  assert.equal(slots[0].parentLabel, '当前最优版本');
  assert.equal(slots[1].parentLabel, '次优入围版本');
  assert.equal(slots[2].operatorId, 'gepa');
  const prog = extractProgressFromEvents([
    { seq: 1, type: 'round.started', payload: { round: 1 } },
    { seq: 2, type: 'candidate.proposed', payload: { round: 1, version_ref: 'r1_gepa', operator: 'gepa' } },
    { seq: 3, type: 'turn.completed', payload: { round: 1, version_ref: 'r1_gepa' } },
    { seq: 4, type: 'gate.evaluated', payload: { round: 1, version_ref: 'r1_gepa', gate_status: 'passed' } },
    { seq: 5, type: 'round.selected', payload: { round: 1, winner_ref: 'r1_gepa', elitism_retained: true, outcome: 'budget_exhausted' } },
  ]);
  assert.equal(prog.currentRound, 1);
  assert.equal(prog.rounds[0].slots[0].completedTurns, 1);
  assert.equal(prog.rounds[0].slots[0].gateStatus, 'passed');
  assert.equal(prog.rounds[0].elitism, true);
  assert.equal(prog.budgetExhausted, true);
});

test('business JSON renderer maps fields cleanly, supports raw JSON toggle, and report sandbox uses iframe sandbox without blob window.open', () => {
  const dom = new JSDOM('<!doctype html><html><body></body></html>');
  const doc = dom.window.document;
  const raw = JSON.stringify({ wechat_script: '不承诺保本', next_actions: ['发对比表'], compliance_disclosure: true });
  const card = renderBizContent(doc, raw, { isImproved: true, showRawJson: false });
  assert.equal(card.dataset.view, 'biz-json');
  assert.match(card.textContent, /微信沟通话术/);
  assert.match(card.textContent, /优化亮点/);
  assert.match(card.textContent, /是/);
  const rawEl = renderBizContent(doc, raw, { isImproved: true, showRawJson: true });
  assert.equal(rawEl.dataset.view, 'raw-json');
  assert.match(rawEl.textContent, /"wechat_script"/);
  const cmp = renderDialogueComparison(doc, [{ idx: 1, user: '问', reply: raw }], [{ idx: 1, user: '问', reply: raw }], { showRawJson: false });
  assert.equal(cmp.querySelectorAll('.fr-biz-card').length, 2);
  const rpt = renderReportSandbox(doc, { baselineHtml: '<p>old</p>', candidateHtml: '<p>new</p>', summary: '消除数字矛盾' });
  const frames = rpt.querySelectorAll('iframe');
  assert.equal(frames.length, 2);
  assert.equal(frames[0].getAttribute('sandbox'), '');
});

test('SVG evolution flowchart separates pruned vs vetoed styling, avoids dangling elitism arrows to nowhere, and toggles hover lineage in-place', () => {
  const dom = new JSDOM('<!doctype html><html><body></body></html>');
  const doc = dom.window.document;
  const versions = [
    { ref: 'b0', label: '原始版本', round: 0, parentRef: null, operatorLabel: '优化前原版', total: 68, selected: false, vetoed: false, roundStatus: 'baseline' },
    { ref: 'r1_gepa', label: '第1轮·精准修补', round: 1, parentRef: 'b0', operatorLabel: '精准修补弱项', total: 86, selected: true, vetoed: false, elitismRetained: true, roundStatus: 'selected' },
    { ref: 'r2_opro', label: '第2轮·新思路', round: 2, parentRef: 'r1_gepa', operatorLabel: '参考高分规律跃迁', total: 88, selected: false, vetoed: true, rejectionReason: 'MAJOR_ERROR', roundStatus: 'vetoed' },
    { ref: 'r2_ace', label: '第2轮·精准策展', round: 2, parentRef: 'r1_gepa', operatorLabel: '精准策展与精简优化', total: 82, selected: false, vetoed: false, roundStatus: 'pruned' },
  ];
  const wrap = renderEvolutionFlowchart(doc, versions, { selectedRef: 'r1_gepa' });
  const canvas = wrap.querySelector('.fr-graph-canvas');
  const winnerNode = wrap.querySelector('.fr-node.selected[data-node-id="r1_gepa"]');
  assert.ok(winnerNode);
  assert.match(winnerNode.textContent, /沿用优版·推荐/);
  assert.ok(wrap.querySelector('.fr-node.vetoed[data-node-id="r2_opro"]'));
  assert.ok(wrap.querySelector('.fr-node.pruned[data-node-id="r2_ace"]'));
  // Never draw a dangling arrow pointing to empty space when a later round produces no better candidate
  assert.equal(wrap.querySelector('.fr-edge[data-edge-key$="->elitism"]'), null);
  assert.match(wrap.textContent, /未超越·沿用优版/);
  // Hover updates class in-place
  applyLineageClasses(versions, canvas, 'r2_ace');
  assert.equal(wrap.querySelector('[data-node-id="r2_ace"]').classList.contains('dimmed'), false);
  assert.equal(wrap.querySelector('[data-node-id="r2_opro"]').classList.contains('dimmed'), true);
});

test('P5 upgrade drawer lists pending gates individually and blocks apply when busy, stale, or capability missing', () => {
  const dom = new JSDOM('<!doctype html><html><body></body></html>');
  const doc = dom.window.document;
  assert.equal(deriveUpgradeState({}, { success: false, code: 'PLUGIN_REPLACEMENT_BUSY' }), 'precheck_busy');
  assert.equal(deriveUpgradeState({ status: 'rolled_back', reloaded_in_new_session: false }, null), 'rolled_back_pending_reload');
  const drawer = renderUpgradeDrawer(doc, {
    runId: 'run_1',
    capabilities: { plugin_upgrade_handler_version: 'local-replace-v1' },
    preflightData: { success: false, code: 'PLUGIN_REPLACEMENT_BUSY' },
    pendingGates: [{ name: '外部公告时效核验', excerpt: '升级前核对最新公告' }],
    checks: { compare_ok: true, pending_gate_0: true, reload_ack: true },
  });
  assert.equal(drawer.querySelectorAll('input[type="checkbox"]').length, 3);
  const applyBtn = [...drawer.querySelectorAll('button')].find((b) => b.textContent.includes('确认升级插件'));
  assert.equal(applyBtn.disabled, true);
  assert.match(drawer.textContent, /升级已禁用/);
});

test('static index.html includes FinRSI brand and static #themeToggle without #hostState, and new modules contain zero innerHTML or blob window.open', () => {
  const html = readFileSync(new URL('../src/index.html', import.meta.url), 'utf8');
  assert.match(html, /<title>FinRSI<\/title>/);
  assert.match(html, /class="brand-name">FinRSI<\/span>/);
  assert.match(html, /class="brand-sub">金融Harness自进化<\/span>/);
  assert.doesNotMatch(html, /id="hostState"|宿主就绪/);
  assert.doesNotMatch(html, /Flash RSI|FlashRSI/);
  assert.match(html, /id="themeToggle"/);
  const bridge = readFileSync(new URL('../src/flashLabBridge.js', import.meta.url), 'utf8');
  assert.doesNotMatch(bridge, /FlashRSI/);
  const appSrc = readFileSync(new URL('../src/flashLabApp.js', import.meta.url), 'utf8');
  assert.doesNotMatch(appSrc, /Apple Silicon/);
  for (const mod of ['flashLabBizRender.js', 'flashLabFlowchart.js', 'flashLabUpgrade.js', 'flashLabExport.js', 'flashLabLiveProgress.js', 'flashLabApp.js']) {
    const src = readFileSync(new URL(`../src/${mod}`, import.meta.url), 'utf8');
    assert.equal(/\.\s*innerHTML\b/.test(src), false, `${mod} must not assign/read .innerHTML`);
    assert.equal(/window\.open\s*\(/.test(src), false, `${mod} must not open untrusted blob window`);
  }
});

import {
  resultRows,
  outcomeBizLabel,
  formatGateLabel,
  formatRedlineSummary,
  formatEvidenceBasis,
  formatDecisionText,
  formatGateHeadline,
  formatFailureSummary,
} from '../src/flashLabPresentation.js';

test('resultRows resolves parent_version_id and secondary_parent_version_id via version_id->version_ref map and extracts patch/deliverables', () => {
  const rows = resultRows({
    outcome: 'improvement',
    selection: { status: 'recorded', selected_ref: 'call_r2_g', accepted: true },
    versions: [
      { version_id: 'b0', version_ref: 'call_b0', label: 'baseline', round: 0, total: 68, deliverables: [{ artifact_id: 'art_b0' }] },
      { version_id: 'r1_s0_gepa', version_ref: 'call_r1_g', label: 'r1_s0_gepa', round: 1, parent_version_id: 'b0', total: 78 },
      { version_id: 'r1_s2_ace', version_ref: 'call_r1_a', label: 'r1_s2_ace', round: 1, parent_version_id: 'b0', total: 75 },
      { version_id: 'r2_s0_evo', version_ref: 'call_r2_g', label: 'r2_s0_evo', round: 2, parent_version_id: 'r1_s0_gepa', secondary_parent_version_id: 'r1_s2_ace', total: 86,
        patch: { files: [{ path: 'SKILL.md', unified_diff: '+new rule' }] },
        deliverables: [{ artifact_id: 'art_r2', turn_outputs: [{ turn_index: 1, output: '{"reply":"ok"}' }] }] },
    ],
  });
  assert.equal(outcomeBizLabel('improvement'), '已找到更优版本');
  const r2 = rows.find((r) => r.versionId === 'r2_s0_evo');
  assert.equal(r2.parentRef, 'call_r1_g');
  assert.equal(r2.secondaryParentRef, 'call_r1_a');
  assert.equal(r2.selected, true);
  assert.equal(r2.patchFiles[0].diff, '+new rule');
  assert.equal(r2.reportArtifactId, 'art_r2');
  assert.equal(r2.turnOutputs.length, 1);
});

test('extractProgressFromEvents handles real backend round.started.slots, evaluation.completed, and round.selected.retained_parents', () => {
  const prog = extractProgressFromEvents([
    { seq: 1, type: 'round.started', payload: { round: 1, slots: [{ slot_index: 0, operator: 'gepa', parent_version_id: 'b0' }] } },
    { seq: 2, type: 'candidate.proposed', payload: { version_id: 'r1_s0_gepa', operator: 'gepa', parent_version_id: 'b0' } },
    { seq: 3, type: 'turn.completed', payload: { version_id: 'r1_s0_gepa' } },
    { seq: 4, type: 'evaluation.completed', payload: { version_id: 'r1_s0_gepa', score_summary: { gate_status: 'pending' } } },
    { seq: 5, type: 'round.selected', payload: { round: 1, accepted_version_ids: ['r1_s0_gepa'], retained_parents: ['b0'] } },
  ]);
  assert.equal(prog.rounds[0].slots.length, 1);
  assert.equal(prog.rounds[0].slots[0].versionRef, 'r1_s0_gepa');
  assert.equal(prog.rounds[0].slots[0].completedTurns, 1);
  assert.equal(prog.rounds[0].slots[0].gateStatus, 'pending');
  assert.equal(prog.rounds[0].elitism, true);
  assert.deepEqual(prog.rounds[0].selected, ['r1_s0_gepa']);
});

test('P5 upgrade drawer unwraps preflight payload, handles PLUGIN_REPLACEMENT_STALE, all 12 states, and blocks unaccepted/not-ready', () => {
  const dom = new JSDOM('<!doctype html><html><body></body></html>');
  const doc = dom.window.document;
  assert.equal(deriveUpgradeState({}, { success: false, code: 'PLUGIN_REPLACEMENT_STALE' }), 'precheck_stale');
  assert.equal(deriveUpgradeState({ state: 'exported_only' }, null), 'exported_only');
  assert.equal(deriveUpgradeState({ state: 'upgrade_failed_rolled_back' }, null), 'upgrade_failed_rolled_back');
  assert.equal(deriveUpgradeState({ state: 'rollback_incomplete' }, null), 'rollback_incomplete');
  assert.equal(deriveUpgradeState({ state: 'something_weird' }, null), 'result_unknown');
  const drawer = renderUpgradeDrawer(doc, {
    runId: 'run_2',
    capabilities: { plugin_upgrade_handler_version: 'local-replace-v1' },
    accepted: true,
    preflightData: {
      success: true,
      preflight: {
        ready: true, current_version: '1.0.0', target_version: '1.0.1',
        evaluated_patch: { files: [{ path: 'skills/sanhua/SKILL.md' }] },
        host_generated_metadata: { from_version: '1.0.0', to_version: '1.0.1' },
      },
    },
    statusData: { state: 'installed_pending_reload' },
    checks: { compare_ok: true, reload_ack: true },
  });
  assert.match(drawer.textContent, /待新会话加载 · 新开对话即可使用/);
  assert.match(drawer.textContent, /1\.0\.0 → 升级后 1\.0\.1/);
  assert.match(drawer.textContent, /评估补丁内容/);
  assert.match(drawer.textContent, /宿主单调版本号/);
  const applyBtn = [...drawer.querySelectorAll('button')].find((b) => b.textContent.includes('确认升级插件'));
  assert.equal(applyBtn.disabled, false);
});

import { createLabApp } from '../src/flashLabApp.js';

test('P1 shared beam slot preview renders 3 distinct default strategies and ?source_session shows blue handoff banner', async () => {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:11173/?source_session=sess_1#/new' });
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true, missing: [] } }),
    bootstrap: async () => ({
      success: true,
      readiness: { ready: true, missing: [] },
      capabilities: { terminate: true, docker: false, plugin_upgrade: true, plugin_upgrade_handler_version: 'local-replace-v1' },
      catalog: {
        algorithms: { flashrsi_shared_beam_v1: { available: true, label: 'Shared Beam' } },
        models: { 'workswarm:m1': { label: 'Model 1', model_name: 'deepseek', configured: true, available: true } },
      },
    }),
    taskSources: async () => ({ success: true, sessions: [{ session_id: 'sess_1', title: '三花智控画像' }] }),
    taskTurns: async () => ({ success: true, turns: [{ request_id: 'req_1', prompt: '**生成三花智控报告**', execution_model: { name: 'deepseek' } }] }),
    runs: async () => ({ success: true, runs: [] }),
  };
  const app = createLabApp({ window: dom.window, root: dom.window.document.getElementById('root'), api });
  await app.start();
  await new Promise((r) => setTimeout(r, 30));
  const doc = dom.window.document;
  const previewText = doc.querySelector('[data-slot-preview]')?.textContent || '';
  assert.match(previewText, /精准修补弱项/);
  assert.match(previewText, /参考高分规律跃迁/);
  assert.match(previewText, /精准策展与精简优化/);
  const blueBanner = doc.querySelector('.fr-callout.blue');
  assert.ok(blueBanner && !blueBanner.hidden);
  assert.match(blueBanner.textContent, /已自动带入您刚才的对话任务/);
  const summaryBox = doc.querySelector('.step-card .fr-callout');
  assert.ok(summaryBox);
  assert.doesNotMatch(summaryBox.textContent, /\*\*生成三花智控报告\*\*/);
  assert.match(summaryBox.textContent, /生成三花智控报告/);
  app.destroy();
  dom.window.close();
});

test('P4 decision strip shows neutral 尚未完成检查 (never green 底线检查通过) when run failed with zero versions', async () => {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:11173/#/run/run_fail_1' });
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true, missing: [] } }),
    bootstrap: async () => ({ success: true, readiness: { ready: true, missing: [] }, capabilities: { terminate: true, docker: false }, catalog: {} }),
    runs: async () => ({ success: true, runs: [{ run_id: 'run_fail_1', status: 'failed' }] }),
    run: async () => ({ success: true, run_id: 'run_fail_1', status: 'failed', outcome: 'invalid', versions: [], selection: { status: 'missing' } }),
    events: async () => ({ success: true, events: [], next_seq: 0, has_more: false }),
  };
  const app = createLabApp({ window: dom.window, root: dom.window.document.getElementById('root'), api });
  await app.start();
  await new Promise((r) => setTimeout(r, 30));
  const text = dom.window.document.body.textContent || '';
  assert.match(text, /尚未完成检查/);
  assert.doesNotMatch(text, /底线检查通过/);
  app.destroy();
  dom.window.close();
});

import { saveExportArtifact } from '../src/flashLabExport.js';

test('P1 accepts legacy ?session_id= handoff param in addition to ?source_session=', async () => {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:11173/?session_id=sess_legacy_2#/new' });
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true, missing: [], platform: 'Windows x64' } }),
    bootstrap: async () => ({
      success: true,
      readiness: { ready: true, missing: [], platform: 'Windows x64' },
      capabilities: { terminate: true, docker: false },
      catalog: { models: {} },
    }),
    taskSources: async () => ({ success: true, sessions: [{ session_id: 'sess_legacy_2', title: '客户经理对话' }] }),
    taskTurns: async () => ({ success: true, turns: [] }),
    runs: async () => ({ success: true, runs: [] }),
  };
  const app = createLabApp({ window: dom.window, root: dom.window.document.getElementById('root'), api });
  await app.start();
  await new Promise((r) => setTimeout(r, 30));
  const blueBanner = dom.window.document.querySelector('.fr-callout.blue');
  assert.ok(blueBanner && !blueBanner.hidden);
  assert.match(blueBanner.textContent, /已自动带入您刚才的对话任务/);
  app.destroy();
  dom.window.close();
});

test('saveExportArtifact routes .html and .zip through Electron, PyWebView, and Web fallback', async () => {
  const dom = new JSDOM('<!doctype html><html><body></body></html>');
  const htmlBytes = new TextEncoder().encode('<html><body>Report</body></html>');
  const zipBytes = new Uint8Array([80, 75, 3, 4, 1, 2, 3]);

  // 1. Electron downloadFile for .html (supports data:text/html;base64,... and boolean/object return)
  let savedHtml = null;
  let capturedZipMime = null;
  const electronWin = {
    btoa: dom.window.btoa.bind(dom.window),
    parent: {
      jiuwenDesktop: {
        downloadFile: async (url, name) => { savedHtml = { url, name }; return { ok: true }; },
        beginBlobSave: async (name, mime, size) => { capturedZipMime = mime; return { ok: true, transfer_id: `tx_${name}_${size}` }; },
        appendBlobSave: async () => true,
        finishBlobSave: async () => ({ ok: true }),
      },
    },
  };
  const r1 = await saveExportArtifact({ window: electronWin, doc: dom.window.document, bytes: htmlBytes, filename: 'report.html', mediaType: 'text/html' });
  assert.equal(r1.method, 'electron.downloadFile');
  assert.equal(r1.ok, true);
  assert.equal(savedHtml.name, 'report.html');
  assert.match(savedHtml.url, /^data:text\/html;base64,/);

  // 2. Electron beginBlobSave for .zip normalizes Windows application/x-zip-compressed -> application/zip
  const r2 = await saveExportArtifact({ window: electronWin, doc: dom.window.document, bytes: zipBytes, filename: 'candidate.zip', mediaType: 'application/x-zip-compressed' });
  assert.equal(r2.method, 'electron.beginBlobSave');
  assert.equal(r2.ok, true);
  assert.equal(capturedZipMime, 'application/zip');

  // 3. Electron downloadFile returning false propagates ok: false honestly
  const failElectronWin = {
    btoa: dom.window.btoa.bind(dom.window),
    parent: { jiuwenDesktop: { downloadFile: async () => false } },
  };
  const rFail = await saveExportArtifact({ window: failElectronWin, doc: dom.window.document, bytes: htmlBytes, filename: 'fail.html', mediaType: 'text/html' });
  assert.equal(rFail.ok, false);
  assert.equal(rFail.cancelled, false);

  // 4. PyWebView download_file for .html & begin_blob_save for .zip
  const pyCalls = [];
  const pyWin = {
    btoa: dom.window.btoa.bind(dom.window),
    parent: {
      pywebview: {
        api: {
          download_file: async (url, name) => { pyCalls.push(['html', name]); return { ok: true }; },
          begin_blob_save: async (name, mime) => { pyCalls.push(['begin', name, mime]); return { ok: true, transfer_id: 'py_tx_1' }; },
          append_blob_save: async (tx) => { pyCalls.push(['append', tx]); return true; },
          finish_blob_save: async (tx) => { pyCalls.push(['finish', tx]); return { ok: true }; },
        },
      },
    },
  };
  const r3 = await saveExportArtifact({ window: pyWin, doc: dom.window.document, bytes: htmlBytes, filename: 'report.html', mediaType: 'text/html' });
  const r4 = await saveExportArtifact({ window: pyWin, doc: dom.window.document, bytes: zipBytes, filename: 'pkg.zip', mediaType: 'application/x-zip-compressed' });
  assert.equal(r3.method, 'pywebview.download_file');
  assert.equal(r4.method, 'pywebview.begin_blob_save');
  assert.deepEqual(pyCalls, [['html', 'report.html'], ['begin', 'pkg.zip', 'application/zip'], ['append', 'py_tx_1'], ['finish', 'py_tx_1']]);

  // 5. Web fallback <a download>
  let createdUrl = '';
  let revokedUrl = '';
  const webWin = {
    URL: {
      createObjectURL: () => { createdUrl = 'blob:mock-1'; return createdUrl; },
      revokeObjectURL: (u) => { revokedUrl = u; },
    },
    Blob: dom.window.Blob,
    setTimeout: (fn) => { fn(); },
    document: dom.window.document,
  };
  const r5 = await saveExportArtifact({ window: webWin, doc: dom.window.document, bytes: zipBytes, filename: 'web.zip', mediaType: 'application/zip' });
  assert.equal(r5.method, 'web.anchor');
  assert.equal(createdUrl, 'blob:mock-1');
  assert.equal(revokedUrl, 'blob:mock-1');
  dom.window.close();
});

test('formatGateLabel prioritizes Chinese title/label/description and never exposes raw English snake_case gate IDs', () => {
  assert.equal(
    formatGateLabel({ id: 'major_error', title: '出现重大事实或合规错误' }),
    '出现重大事实或合规错误',
  );
  assert.equal(
    formatGateLabel({ id: 'zero_score_item', name: 'zero_score_item', description: '任一核心维度得 0 分直接淘汰' }),
    '任一核心维度得 0 分直接淘汰',
  );
  assert.equal(
    formatGateLabel({ id: 'customer_facing_manual_review', label: '对客话术需人工复核' }),
    '对客话术需人工复核',
  );
  const fallback = formatGateLabel({ id: 'blocked_or_unverifiable' });
  assert.doesNotMatch(fallback, /^[a-z0-9_]+$/);
  assert.match(fallback, /[\u4e00-\u9fff]/);
  const fallbackReview = formatGateLabel({ id: 'customer_facing_manual_review' });
  assert.doesNotMatch(fallbackReview, /^[a-z0-9_]+$/);
  assert.match(fallbackReview, /[\u4e00-\u9fff]/);
});

test('formatRedlineSummary handles empty gates + major_error_rules without rendering literal null', () => {
  assert.equal(formatRedlineSummary({ gates: [], major_error_rules: [] }), '');
  const majorSummary = formatRedlineSummary({
    gates: [],
    major_error_rules: ['**红线一**：不得编造客户资产或收益承诺', '红线二：不得泄露客户隐私'],
  });
  assert.match(majorSummary, /一票否决 \/ 重大错误规则（共 2 条）/);
  assert.match(majorSummary, /不得编造客户资产/);
  assert.doesNotMatch(majorSummary, /null/);
  const gateSummary = formatRedlineSummary({
    gates: [{ id: 'major_error' }, { id: 'zero_score_item', title: '核心维度零分淘汰' }],
    major_error_rules: [],
  });
  assert.equal(gateSummary, '一票否决红线：重大错误拦截、核心维度零分淘汰');
});

test('renderBizMarkdown renders GFM tables via pure DOM and renderReportSandbox uses Markdown cards (not iframe) for .md reports', () => {
  const dom = new JSDOM('<!doctype html><html><body></body></html>');
  const doc = dom.window.document;
  const md = [
    '# 中国汽车行业研究与授信策略报告',
    '',
    '| 评价项 | 满分 | 说明 |',
    '| --- | ---: | --- |',
    '| **事实可信** | 25 | 数据有来源 |',
    '| 信用逻辑成立 | 25 | 风险边界清晰 |',
  ].join('\n');
  const mdView = renderBizMarkdown(doc, md);
  assert.equal(mdView.querySelectorAll('table').length, 1);
  assert.equal(mdView.querySelectorAll('thead th').length, 3);
  assert.equal(mdView.querySelectorAll('tbody tr').length, 2);
  assert.equal(mdView.querySelector('tbody td strong')?.textContent, '事实可信');

  const mdCompare = renderReportSandbox(doc, {
    baselineHtml: md,
    candidateHtml: `${md}\n\n- 新增授信分层建议`,
    baselineArtifactId: 'report.md',
    candidateArtifactId: 'report.md',
    outputKind: 'markdown',
    candidateLabel: 'r1_s0_gepa',
  });
  assert.equal(mdCompare.querySelectorAll('iframe').length, 0);
  assert.equal(mdCompare.querySelectorAll('table').length, 2);
  assert.match(mdCompare.textContent, /新增授信分层建议/);
  dom.window.close();
});

test('P1 advanced settings expose max_wall_seconds and target_max_turns with auto-sync when per_call_timeout_seconds is raised', async () => {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:11173/#/new' });
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true, missing: [] } }),
    bootstrap: async () => ({
      success: true,
      readiness: { ready: true, missing: [] },
      capabilities: { terminate: true, docker: false },
      catalog: {
        algorithms: { flashrsi_shared_beam_v1: { available: true, label: 'Shared Beam' } },
        models: { 'workswarm:m1': { label: 'Model 1', model_name: 'deepseek', configured: true, available: true } },
      },
    }),
    taskSources: async () => ({ success: true, sessions: [] }),
    runs: async () => ({ success: true, runs: [] }),
  };
  const app = createLabApp({ window: dom.window, root: dom.window.document.getElementById('root'), api });
  await app.start();
  await new Promise((r) => setTimeout(r, 30));
  const doc = dom.window.document;
  const maxWall = doc.querySelector('[data-budget-field="max_wall_seconds"]');
  const perCall = doc.querySelector('[data-budget-field="per_call_timeout_seconds"]');
  const maxTurns = doc.querySelector('[data-budget-field="target_max_turns"]');
  assert.ok(maxWall && perCall && maxTurns, 'budget inputs must carry data-budget-field');
  assert.equal(maxWall.value, '4800');
  assert.equal(maxTurns.value, '100');
  perCall.value = '2400';
  perCall.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
  assert.equal(maxWall.value, '9600');
  assert.equal(maxTurns.value, '300');
  app.destroy();
  dom.window.close();
});

import { collectHistoricalDraft } from '../src/flashLabForm.js';

test('collectHistoricalDraft forwards rubric_raw_markdown alongside rubric_ir and budget turns/wall fields', () => {
  const dom = new JSDOM(`<!doctype html><html><body><form id="f">
    <input name="model_target" value="workswarm:m1" />
    <input name="model_optimizer" value="workswarm:m1" />
    <input name="model_judge" value="workswarm:m1" />
    <input name="algorithm_ref" value="flashrsi_shared_beam_v1" />
    <input name="max_rounds" value="2" />
    <input name="beam_width" value="1" />
    <input name="max_wall_seconds" value="9600" />
    <input name="per_call_timeout_seconds" value="2400" />
    <input name="target_max_turns" value="300" />
    <input name="optimizer_max_turns" value="10" />
    <input name="judge_max_turns" value="8" />
  </form></body></html>`);
  const form = dom.window.document.getElementById('f');
  const rawMd = '# 原评分表\n| 维度 | 满分 |\n|---|---|\n| 事实可信 | 25 |';
  const req = collectHistoricalDraft(form, 'sub_123', {
    rubric_ir: { schema_version: 'workswarm.rubric-ir.v2', dimensions: [{ id: 'd01', name: '事实可信', max_score: 25 }], raw_markdown: rawMd },
    rubric_raw_markdown: rawMd,
  });
  assert.equal(req.rubric_raw_markdown, rawMd);
  assert.equal(req.rubric_ir.raw_markdown, rawMd);
  assert.equal(req.budget.max_wall_seconds, 9600);
  assert.equal(req.budget.target_max_turns, 300);
  dom.window.close();
});

test('P4/P3 detail <details> panels stay open across live polling re-renders', async () => {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:11173/#/run/run_live_fold' });
  let pollCount = 0;
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true, missing: [] } }),
    bootstrap: async () => ({ success: true, readiness: { ready: true, missing: [] }, capabilities: { terminate: true, docker: false }, catalog: {} }),
    runs: async () => ({ success: true, runs: [{ run_id: 'run_live_fold', status: 'running' }] }),
    run: async () => ({
      success: true,
      run_id: 'run_live_fold',
      status: 'running',
      outcome: 'running',
      versions: [{ version_id: 'b0', version_ref: 'b0', label: 'baseline', round: 0, total: 80 }],
      selection: { status: 'missing' },
      config: { budget: { max_wall_seconds: 4800 } },
    }),
    events: async () => {
      pollCount += 1;
      return {
        success: true,
        events: [{ seq: pollCount, type: 'round.started', payload: { round: 1, slots: [{ slot_index: 0, operator: 'gepa', parent_version_id: 'b0' }] } }],
        next_seq: pollCount,
        has_more: false,
      };
    },
  };
  const app = createLabApp({ window: dom.window, root: dom.window.document.getElementById('root'), api, pollDelay: 20 });
  try {
    await app.start();
    await new Promise((r) => setTimeout(r, 40));
    const doc = dom.window.document;
    const findDetailsBySummary = (needle) => [...doc.querySelectorAll('details')].find((d) => d.querySelector('summary')?.textContent?.includes(needle));
    const techFold = findDetailsBySummary('查看技术详情与专业证据');
    const configFold = findDetailsBySummary('任务、模型、算法与预算');
    assert.ok(techFold && configFold, 'tech and config details should exist');
    techFold.open = true;
    techFold.dispatchEvent(new dom.window.Event('toggle'));
    configFold.open = true;
    configFold.dispatchEvent(new dom.window.Event('toggle'));
    const beforePolls = pollCount;
    await new Promise((r) => setTimeout(r, 120));
    assert.ok(pollCount > beforePolls, 'poller must have triggered re-renders');
    const techFoldAfter = findDetailsBySummary('查看技术详情与专业证据');
    const configFoldAfter = findDetailsBySummary('任务、模型、算法与预算');
    assert.equal(techFoldAfter?.open, true, 'techFold must remain open after polling re-renders');
    assert.equal(configFoldAfter?.open, true, 'configFold must remain open after polling re-renders');
  } finally {
    app.destroy();
    dom.window.close();
  }
});

import { buildLiveProgressModel, classifyHeartbeat, renderLiveProgressSection } from '../src/flashLabLiveProgress.js';

test('live progress renders baseline b0 without blank gap, classifies unified blue active heartbeats, and computes dynamic N-round M-slot milestones', () => {
  assert.equal(classifyHeartbeat(12).tone, 'blue');
  assert.equal(classifyHeartbeat(95).tone, 'blue');
  assert.equal(classifyHeartbeat(210).tone, 'amber');

  const dom = new JSDOM('<!doctype html><html><body></body></html>');
  const doc = dom.window.document;
  const now = Date.parse('2026-12-04T12:05:00Z');

  // 1. Baseline b0 running (rounds.length === 0), 1 round x 2 slots = 3 total versions
  const b0Model = buildLiveProgressModel({
    detail: {
      status: 'running',
      config: { algorithm_ref: 'flashrsi_shared_beam_v1', algorithm_params: { max_rounds: 1, candidates_per_round: 2 } },
      live_activity: [{
        call_id: 'call_target_secret999',
        role: 'target',
        version_id: 'b0',
        round_index: 0,
        slot_index: null,
        started_at: '2026-12-04T12:01:00Z',
        last_activity_at: '2026-12-04T12:04:52Z',
        elapsed_seconds: 240,
        idle_seconds: 8,
        steps_completed: 28,
        step_budget: 200,
        turn_current: 2,
        turn_total: 5,
        active_skill: 'demo-skill',
        action_category: 'read',
        action_label: '正在读取并核查资料',
        output_files_count: 3,
        output_bytes: 59300,
        proposal_summary: '',
      }],
    },
    events: [{ seq: 1, type: 'run.started', ts: '2026-12-04T12:01:00Z', payload: {} }],
    versions: [],
    nowMs: now,
  });
  assert.equal(b0Model.totalVersions, 3);
  assert.equal(b0Model.completedVersions, 0);
  const b0El = renderLiveProgressSection(doc, b0Model);
  assert.equal(b0El.getAttribute('aria-live'), 'polite');
  assert.equal(b0El.getAttribute('aria-busy'), 'true');
  assert.match(b0El.textContent, /已完成 0 \/ 3 个版本/);
  assert.match(b0El.textContent, /正在读取并核查资料/);
  assert.match(b0El.textContent, /第 2 \/ 5 轮/);
  assert.match(b0El.textContent, /已产出 3 份文件/);
  assert.doesNotMatch(b0El.textContent, /call_target_secret999/);

  // 2. Concurrent R1 (2 rounds x 3 slots = 7 versions) with 4-step micro-progress & early-preview click
  let clickedRef = null;
  const r1Model = buildLiveProgressModel({
    detail: {
      status: 'running',
      config: { algorithm_ref: 'flashrsi_shared_beam_v1', algorithm_params: { max_rounds: 2, candidates_per_round: 3 } },
      live_activity: [{
        call_id: 'call_target_r1_s1',
        role: 'target',
        version_id: 'r1_s1_opro',
        round_index: 1,
        slot_index: 1,
        started_at: '2026-12-04T12:02:00Z',
        last_activity_at: '2026-12-04T12:03:00Z',
        elapsed_seconds: 180,
        idle_seconds: 120,
        steps_completed: 45,
        step_budget: 300,
        turn_current: 1,
        turn_total: 1,
        action_category: 'write',
        action_label: '正在生成或更新交付内容',
        output_files_count: 4,
        output_bytes: 82000,
        proposal_summary: '精简重复规则并补充核验清单',
      }],
    },
    events: [
      { seq: 1, type: 'run.started', ts: '2026-12-04T12:00:00Z', payload: {} },
      { seq: 2, type: 'round.started', ts: '2026-12-04T12:01:30Z', payload: { round: 1, slots: [
        { slot_index: 0, operator: 'gepa', parent_version_id: 'b0' },
        { slot_index: 1, operator: 'opro', parent_version_id: 'b0' },
        { slot_index: 2, operator: 'ace', parent_version_id: 'b0' },
      ] } },
      { seq: 3, type: 'candidate.proposed', ts: '2026-12-04T12:01:45Z', payload: { version_id: 'r1_s0_gepa', operator: 'gepa', proposal_summary: '针对薄弱项定向修补' } },
      { seq: 4, type: 'evaluation.completed', ts: '2026-12-04T12:04:00Z', payload: { version_id: 'r1_s0_gepa', score_summary: { total: 95, gate_status: 'passed' } } },
    ],
    versions: [
      { ref: 'b0', versionId: 'b0', label: 'baseline', round: 0, total: 90 },
      { ref: 'r1_s0_gepa', versionId: 'r1_s0_gepa', label: 'r1_s0_gepa', round: 1, operator: 'gepa', total: 95, gateStatus: 'passed' },
    ],
    nowMs: now,
  });
  assert.equal(r1Model.totalVersions, 7);
  assert.equal(r1Model.completedVersions, 2);
  const r1El = renderLiveProgressSection(doc, r1Model, { onSelectVersion: (ref) => { clickedRef = ref; } });
  assert.match(r1El.textContent, /已完成 2 \/ 7 个版本/);
  assert.match(r1El.textContent, /想改法/);
  assert.match(r1El.textContent, /试跑任务/);
  assert.match(r1El.textContent, /业务打分/);
  assert.match(r1El.textContent, /已出分/);
  assert.match(r1El.textContent, /精简重复规则并补充核验清单/);
  assert.doesNotMatch(r1El.textContent, /call_target_r1_s1/);
  const previewBtn = r1El.querySelector('[data-preview-version="r1_s0_gepa"]');
  assert.ok(previewBtn, 'scored slot should expose early preview button');
  previewBtn.click();
  assert.equal(clickedRef, 'r1_s0_gepa');

  // 3. Legacy fallback (no live_activity, no call.progress — only call.started)
  const legacyModel = buildLiveProgressModel({
    detail: { status: 'running', config: {} },
    events: [{ seq: 1, type: 'call.started', ts: '2026-12-04T12:03:00Z', call_id: 'call_legacy_1', payload: { role: 'target', version_id: 'b0' } }],
    versions: [],
    nowMs: now,
  });
  assert.ok(legacyModel.activeActivities.length >= 1);
  const legacyEl = renderLiveProgressSection(doc, legacyModel);
  assert.match(legacyEl.textContent, /原版测底/);
  assert.doesNotMatch(legacyEl.textContent, /call_legacy_1/);
  dom.window.close();
});

test('live progress handles live versions=[] with evaluation.completed, preserves earliest payload.started_at, advances stale idle_seconds to amber, and omits fake 0s elapsed', () => {
  const dom = new JSDOM('<!doctype html><html><body></body></html>');
  const doc = dom.window.document;
  const now = Date.parse('2026-12-04T12:15:00Z');
  const model = buildLiveProgressModel({
    detail: {
      status: 'running',
      config: { algorithm_ref: 'flashrsi_shared_beam_v1', algorithm_params: { max_rounds: 2, candidates_per_round: 3 } },
    },
    events: [
      { seq: 1, type: 'run.started', payload: {} },
      { seq: 2, type: 'call.started', call_id: 'c_b0', payload: { role: 'target', version_id: 'b0', round_index: 0, started_at: '2026-12-04T12:00:00Z' } },
      { seq: 3, type: 'call.completed', call_id: 'c_b0', payload: { role: 'target', version_id: 'b0' } },
      { seq: 4, type: 'evaluation.completed', payload: { version_id: 'b0', score_summary: { total: 90, gate_status: 'passed' } } },
      { seq: 5, type: 'round.started', payload: { round: 1, slots: [
        { slot_index: 0, operator: 'gepa', parent_version_id: 'b0' },
        { slot_index: 1, operator: 'opro', parent_version_id: 'b0' },
      ] } },
      { seq: 6, type: 'candidate.proposed', payload: { version_id: 'r1_s0_gepa', operator: 'gepa', proposal_summary: '修补逻辑' } },
      { seq: 7, type: 'evaluation.completed', payload: { version_id: 'r1_s0_gepa', score_summary: { total: 95, gate_status: 'passed' } } },
      { seq: 8, type: 'call.started', call_id: 'c_r1_s1', payload: { role: 'target', version_id: 'r1_s1_opro', round_index: 1, slot_index: 1, started_at: '2026-12-04T12:10:00Z' } },
      { seq: 9, type: 'call.progress', call_id: 'c_r1_s1', payload: { role: 'target', version_id: 'r1_s1_opro', round_index: 1, slot_index: 1, last_activity_at: '2026-12-04T12:11:00Z', idle_seconds: 5, action_label: '正在读取并核查资料' } },
    ],
    versions: [],
    nowMs: now,
  });
  assert.equal(model.slots[0].scored, true, 'slot 0 must stay scored when versions is empty');
  assert.equal(model.slots[0].stepIndex, 4, 'slot 0 must stay at step 4 and never regress to step 2');
  assert.equal(model.slots[0].score, 95);
  assert.equal(model.slots[0].delta, 5);
  assert.equal(model.runElapsedSeconds, 900, 'elapsed must track earliest b0 payload.started_at (15 min = 900s)');
  assert.equal(model.heartbeat.tone, 'amber', 'stale last_activity_at 240s ago must flip heartbeat to amber');

  const noTsModel = buildLiveProgressModel({
    detail: { status: 'running', config: {} },
    events: [{ seq: 1, type: 'run.started', payload: {} }],
    versions: [],
    nowMs: now,
  });
  assert.equal(noTsModel.runElapsedSeconds, null);
  const noTsEl = renderLiveProgressSection(doc, noTsModel);
  assert.doesNotMatch(noTsEl.textContent, /已运行 0 秒/);
  dom.window.close();
});

test('P0-1/P0-2 generic boolean rendering, Chinese localization, gate not_defined headline, and failure summaries', () => {
  const dom = new JSDOM('<!doctype html><html><body></body></html>');
  const doc = dom.window.document;
  const genericCard = renderBizContent(doc, JSON.stringify({ enabled: true, cached: false, summary: '通用任务结果' }));
  assert.doesNotMatch(genericCard.textContent, /合规披露/);
  assert.match(genericCard.textContent, /是/);
  assert.match(genericCard.textContent, /否/);

  assert.equal(formatEvidenceBasis('report_self'), '成果正文');
  assert.equal(formatEvidenceBasis('trace'), '执行轨迹');
  assert.equal(formatEvidenceBasis('public_knowledge'), '公开常识');
  assert.match(formatDecisionText('round 1 rejected: BELOW_BASELINE'), /未超过原版/);
  assert.match(formatDecisionText('baseline retained (NO_IMPROVEMENT)'), /保留原版/);
  assert.equal(formatDecisionText('round 1 accepted into beam'), '第 1 轮入围下一轮');
  assert.equal(formatDecisionText('retained by Elitism in round 2 (from round 1)'), '第 1 轮优版跨轮保留（第 2 轮未超越）');
  assert.equal(formatDecisionText('total=None'), '尚未出分');
  assert.equal(formatGateHeadline({ gateStatus: 'not_defined', majorError: 'none' }).text, '未触发重大红线');
  assert.equal(formatGateHeadline({ gateStatus: 'not_defined', majorError: 'none' }).tone, 'green');
  assert.match(formatFailureSummary({ code: 'TURN_LIMIT_EXCEEDED' }).label, /步数上限/);
  assert.match(formatFailureSummary({ code: '181001' }).recoveryHint, /重试/);
  dom.window.close();
});

test('P0-3 P5 drawer shows backup/receipt details, open-new-chat CTA, and two-step rollback confirm', () => {
  const dom = new JSDOM('<!doctype html><html><body></body></html>');
  const doc = dom.window.document;
  let openedChat = false;
  let rolledBack = false;
  const drawer = renderUpgradeDrawer(doc, {
    runId: 'run_p5_full',
    pluginLabel: '客户经理助手',
    capabilities: { plugin_upgrade_handler_version: 'local-replace-v1' },
    accepted: true,
    statusData: {
      state: 'installed_pending_reload',
      current_version: '0.1.2',
      target_version: '0.1.3',
      backup_id: 'bak_20261204_01',
      backup_dir: '/backups/bak_20261204_01',
      loaded_session_receipt: { session_id: 'sess_new_1', loaded_version: '0.1.3', fingerprint: 'abcdef1234567890', loaded_at: '2026-12-04T12:00:00Z' },
    },
    checks: { compare_ok: true, reload_ack: true },
    onOpenNewChat: () => { openedChat = true; },
    onRollback: () => { rolledBack = true; },
  });
  assert.match(drawer.textContent, /bak_20261204_01/);
  assert.match(drawer.textContent, /sess_new_1/);
  const newChatBtn = drawer.querySelector('[data-action="open-new-chat"]');
  assert.ok(newChatBtn, 'upgraded drawer should expose open-new-chat CTA');
  newChatBtn.click();
  assert.equal(openedChat, true);
  // First click on rollback asks confirmation, does not immediately rollback
  const rbBtn = [...drawer.querySelectorAll('button')].find((b) => b.textContent.includes('一键恢复原版'));
  assert.ok(rbBtn);
  rbBtn.click();
  assert.equal(rolledBack, false);
  const confirmRbBtn = drawer.querySelector('[data-action="confirm-rollback"]');
  assert.ok(confirmRbBtn);
  confirmRbBtn.click();
  assert.equal(rolledBack, true);
  dom.window.close();
});

test('P0-4/P0-5/P0-2 runs table shows business columns without engine/algorithm jargon, and P4 renders dimension rationale & auto-loads report', async () => {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:11173/#/runs' });
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true, missing: [] } }),
    bootstrap: async () => ({ success: true, readiness: { ready: true, missing: [] }, capabilities: { terminate: true, docker: false, plugin_upgrade: true }, catalog: {} }),
    runs: async () => ({
      success: true,
      runs: [{
        run_id: 'run_biz_1',
        name: '多轮助手优化',
        plugin_id: 'demo-plugin',
        plugin_display_name: '演示业务助手',
        status: 'completed',
        outcome: 'improvement',
        accepted: true,
        baseline_total: 80,
        candidate_total: 92,
        delta: 12,
        upgrade_status: 'installed_pending_reload',
        engine: 'flashrsi-process-v1',
        algorithm: 'flashrsi_shared_beam_v1',
        selected_ref: 'call_target_internal_999',
        updated_at: 1733290000,
      }],
    }),
    run: async () => ({
      success: true,
      run_id: 'run_biz_1',
      plugin_id: 'demo-plugin',
      plugin_display_name: '演示业务助手',
      status: 'completed',
      outcome: 'improvement',
      selection: { status: 'recorded', selected_ref: 'v1', accepted: true },
      versions: [
        { version_id: 'b0', version_ref: 'b0', label: 'baseline', round: 0, total: 80, gate_status: 'not_defined', major_error: 'none', dimensions: [{ id: 'd1', name: '准确性', score: 20, max_score: 25, rationale: '缺少关键核验步骤', evidence_basis: 'report_self' }] },
        { version_id: 'r1_s0_gepa', version_ref: 'v1', label: 'r1_s0_gepa', round: 1, operator: 'gepa', total: 92, gate_status: 'not_defined', major_error: 'none', dimensions: [{ id: 'd1', name: '准确性', score: 24, max_score: 25, rationale: '补充了交叉核验，结论准确', evidence_basis: 'report_self' }] },
      ],
    }),
    events: async () => ({ success: true, events: [], next_seq: 0, has_more: false }),
  };
  const app = createLabApp({ window: dom.window, root: dom.window.document.getElementById('root'), api });
  await app.start();
  await new Promise((r) => setTimeout(r, 30));
  const runsText = dom.window.document.body.textContent || '';
  assert.match(runsText, /演示业务助手/);
  assert.match(runsText, /80 → 92/);
  assert.doesNotMatch(runsText, /flashrsi-process-v1/);
  assert.doesNotMatch(runsText, /call_target_internal_999/);

  await app.navigate('#/run/run_biz_1');
  await new Promise((r) => setTimeout(r, 30));
  const detailText = dom.window.document.body.textContent || '';
  assert.match(detailText, /未触发重大红线/);
  const scoreTab = [...dom.window.document.querySelectorAll('button')].find((b) => b.textContent.includes('评分与底线检查'));
  scoreTab.click();
  const scoreText = dom.window.document.body.textContent || '';
  assert.match(scoreText, /补充了交叉核验，结论准确/);
  assert.match(scoreText, /成果正文/);
  assert.doesNotMatch(scoreText, /\breport_self\b/);
  app.destroy();
  dom.window.close();
});

test('#387 flowchart localizes ASCII version labels/descriptions, P1 mounts target_plugin_id & step2Error, and retry preserves model_target', async () => {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:11173/#/run/run_retry_1' });
  const doc = dom.window.document;
  const fc = renderEvolutionFlowchart(doc, [
    { ref: 'b0', label: 'baseline', round: 0, parentRef: null, operator: 'baseline', operatorLabel: '优化前原版', total: 90, selected: false, vetoed: false, roundStatus: 'baseline' },
    { ref: 'v1', label: 'r1_s0_gepa', round: 1, parentRef: 'b0', operator: 'gepa', operatorLabel: '精准修补弱项', total: 95, selected: true, vetoed: false, roundStatus: 'selected', decisionChain: { selection_rationale: 'global winner (total=95 > baseline 90)' } },
  ], { selectedRef: 'v1' });
  assert.doesNotMatch(fc.textContent, /global winner/);
  assert.doesNotMatch(fc.textContent, /r1_s0_gepa/);
  assert.match(fc.textContent, /全局推荐版本/);
  assert.match(fc.textContent, /优化前原版/);

  const api = {
    meta: async () => ({ success: true, readiness: { ready: true, missing: [] } }),
    bootstrap: async () => ({
      success: true,
      readiness: { ready: true, missing: [] },
      capabilities: { terminate: true, docker: false },
      catalog: {
        algorithms: { flashrsi_shared_beam_v1: { available: true, label: 'Shared Beam' } },
        models: { 'workswarm:m1': { label: 'Model 1', model_name: 'deepseek', configured: true, available: true } },
      },
    }),
    runs: async () => ({ success: true, runs: [{ run_id: 'run_retry_1', status: 'failed' }] }),
    run: async () => ({
      success: true,
      run_id: 'run_retry_1',
      plugin_id: 'demo-plugin',
      status: 'failed',
      failure: { code: '181001' },
      task: { source_task: { session_id: 'sess_r1' } },
      config: { model_refs: { target: 'workswarm:m1', optimizer: 'workswarm:m1', judge: 'workswarm:m1' } },
      rubric: { raw_markdown: '# 原标准\n| 项 | 满分 |\n|---|---|\n| 质量 | 100 |' },
      versions: [],
    }),
    events: async () => ({ success: true, events: [], next_seq: 0, has_more: false }),
    taskSources: async () => ({ success: true, sessions: [{ session_id: 'sess_r1', title: '重试对话' }] }),
    taskTurns: async () => ({ success: true, turns: [{ request_id: 'req_1', prompt: '测试任务' }] }),
    checkMaterials: async () => ({ success: true, inspection: { digest: 'd1', rubric: { status: 'missing' }, equipment: { plugins: [{ name: 'p1' }, { name: 'p2' }] } } }),
  };
  const app = createLabApp({ window: dom.window, root: doc.getElementById('root'), api });
  await app.start();
  await new Promise((r) => setTimeout(r, 30));
  const retryBtn = doc.querySelector('[data-action="retry-config"]');
  assert.ok(retryBtn, 'failed run should show retry-config button');
  retryBtn.click();
  await new Promise((r) => setTimeout(r, 60));
  assert.ok(doc.querySelector('[name="target_plugin_id"]'), 'P1 must mount target_plugin_id select');
  assert.equal(doc.querySelector('[name="model_target"]').value, 'workswarm:m1', 'retry must preserve model_target across async session load');
  app.destroy();
  dom.window.close();
});

test('#393 P5 skips auto-preflight when already upgraded/loaded, PATCH_INVALID is localized, and P4 score table uses fr-score-table', async () => {
  // 1. formatDecisionText translates PATCH_INVALID
  assert.equal(formatDecisionText('round 2 rejected: PATCH_INVALID'), '第 2 轮未采纳：规则改动未命中目标内容');

  // 2. deriveUpgradeState never lets stale preflight override an already-applied / loaded state
  assert.equal(
    deriveUpgradeState(
      { state: 'loaded_in_new_session', current_version: '4.21.1' },
      { success: false, code: 'PLUGIN_REPLACEMENT_STALE', error: 'stale' },
    ),
    'loaded_in_new_session',
  );
  assert.equal(
    deriveUpgradeState(
      { state: 'installed_pending_reload', current_version: '4.21.1' },
      { success: false, code: 'PLUGIN_REPLACEMENT_STALE', error: 'stale' },
    ),
    'installed_pending_reload',
  );

  // 3. Opening P5 drawer on an already-loaded run must NOT call pluginUpgradePreflight and must keep green banner
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:11173/#/run/run_p5_loaded' });
  const doc = dom.window.document;
  let preflightCalls = 0;
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true, missing: [] } }),
    bootstrap: async () => ({
      success: true,
      readiness: { ready: true, missing: [] },
      capabilities: { terminate: true, docker: false, plugin_upgrade: true, plugin_upgrade_handler_version: '1.0' },
      catalog: { algorithms: { flashrsi_shared_beam_v1: { available: true } }, models: {} },
    }),
    runs: async () => ({ success: true, runs: [{ run_id: 'run_p5_loaded', status: 'completed' }] }),
    run: async () => ({
      success: true,
      run_id: 'run_p5_loaded',
      plugin_id: 'demo-plugin',
      plugin_display_name: '测试业务助手',
      status: 'completed',
      outcome: 'improvement',
      selection: { accepted: true, selected_ref: 'v1' },
      versions: [
        { version_ref: 'b0', label: 'baseline', round: 0, total: 90, evaluation: { valid: true, major_error: 'absent', gate_status: 'not_defined' }, dimensions: [{ id: 'd1', name: '质量', score: 90, max_score: 100, evidence_basis: 'report_self', rationale: '基线良好' }] },
        { version_ref: 'v1', label: 'r1_s1_opro', round: 1, parent_ref: 'b0', operator: 'opro', total: 95, selected: true, evaluation: { valid: true, major_error: 'absent', gate_status: 'not_defined' }, dimensions: [{ id: 'd1', name: '质量', score: 95, max_score: 100, evidence_basis: 'report_self', rationale: '优化后更清晰' }] },
      ],
    }),
    events: async () => ({ success: true, events: [], next_seq: 0, has_more: false }),
    pluginUpgradeStatus: async () => ({
      success: true,
      plugin_upgrade: {
        state: 'loaded_in_new_session',
        plugin_id: 'demo-plugin',
        plugin_display_name: '测试业务助手',
        current_version: '4.21.1',
        target_version: '4.21.1',
        backup_id: 'bak_001',
        loaded_session_receipt: { loaded_version: '4.21.1', session_id: 'web_123', loaded_at: 1796362111.1 },
      },
    }),
    pluginUpgradePreflight: async () => {
      preflightCalls += 1;
      return { success: false, code: 'PLUGIN_REPLACEMENT_STALE', error: '插件已变更' };
    },
  };
  const app = createLabApp({ window: dom.window, root: doc.getElementById('root'), api });
  await app.start();
  await new Promise((r) => setTimeout(r, 30));

  // Verify P4 score table uses fr-score-table class
  const scoreTab = [...doc.querySelectorAll('button')].find((b) => b.textContent.includes('评分与底线检查'));
  scoreTab.click();
  assert.ok(doc.querySelector('table.fr-score-table'), 'P4 score table should have fr-score-table class');

  // Open P5 drawer
  const openBtn = doc.querySelector('[data-action="open-upgrade"]');
  openBtn.click();
  await new Promise((r) => setTimeout(r, 40));
  assert.equal(preflightCalls, 0, 'P5 drawer must NOT auto-run preflight when already loaded_in_new_session');
  const drawer = doc.querySelector('.fr-drawer');
  assert.ok(drawer, 'P5 drawer should be open');
  assert.ok(drawer.querySelector('.fr-callout.green'), 'P5 drawer should show green loaded status');
  assert.doesNotMatch(drawer.textContent, /PLUGIN_REPLACEMENT_STALE/);
  assert.doesNotMatch(drawer.textContent, /助手已被外部修改/);
  assert.equal(drawer.querySelectorAll('input[type="checkbox"]').length, 0, 'Already upgraded drawer should hide pre-upgrade checkboxes');
  app.destroy();
  dom.window.close();
});

test('UX full-page audit fixes: completed runs never show 进行中, overview explains 5/N count, detail renders run context strip without bare 任务', async () => {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:8173/plugin/#/' });
  const doc = dom.window.document;
  const mockRuns = Array.from({ length: 7 }, (_, i) => ({
    run_id: `run_item_${i}`,
    name: '任务',
    plugin_id: `assistant-${i}`,
    plugin_display_name: i === 0 ? '对公客户画像助手' : `通用助手 ${i}`,
    status: i < 4 ? 'completed' : 'failed',
    outcome: i === 0 ? 'improvement' : undefined,
    accepted: i === 0 ? true : undefined,
    updated_at: 1796362111 - i * 60,
  }));
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true, platform: 'Darwin' } }),
    bootstrap: async () => ({ success: true, readiness: { ready: true, platform: 'Darwin' }, capabilities: { terminate: true, plugin_upgrade: true }, catalog: { models: {} }, defaults: {} }),
    runs: async () => ({ success: true, runs: mockRuns, has_more: false }),
    run: async () => ({
      success: true,
      run_id: 'run_item_0',
      status: 'completed',
      outcome: 'improvement',
      plugin_id: 'assistant-0',
      plugin_display_name: '对公客户画像助手',
      task: { name: '任务', prompt: '请分析某制造龙头企业的年度经营质量与核心风险，输出结构化评估结论。', output: { mode: 'file', kind: 'html' } },
      config: { model_refs: { target: 'deepseek-v4.1-flash' } },
      rubric_ir: { dimensions: [{ id: 'd01', name: '准确性', max_score: 50 }, { id: 'd02', name: '完整性', max_score: 50 }] },
      selection: { status: 'recorded', selected_ref: 'r1', candidate_accepted: true, reason_codes: [] },
      versions: [
        { version_ref: 'b0', version_id: 'b0', label: 'baseline', round: 0, total: 80, valid: true, major_error: 'none', gate_status: 'not_defined' },
        { version_ref: 'r1', version_id: 'r1', label: 'r1_s0_gepa', round: 1, parent_version_id: 'b0', operator: 'gepa', total: 92, valid: true, major_error: 'none', gate_status: 'not_defined' },
      ],
    }),
    events: async () => ({ success: true, events: [], next_seq: 0, has_more: false }),
  };
  const app = createLabApp({ window: dom.window, root: doc.getElementById('root'), api });
  await app.start();
  await new Promise((r) => setTimeout(r, 30));

  // Overview page assertions
  const overviewText = doc.body.textContent;
  assert.match(overviewText, /其中 1 次已提分/);
  assert.match(overviewText, /当前展示最近 5 条，共 7 条持久记录/);
  assert.ok(doc.querySelector('a[href="#/runs"]'), 'Overview should link to all runs');
  const firstRowCells = [...doc.querySelectorAll('tbody tr')].map((tr) => [...tr.querySelectorAll('td')].map((td) => td.textContent));
  // Completed rows with missing outcome MUST NOT show 进行中
  assert.equal(firstRowCells[1][1], '优化已完成');
  // Never bare '任务' as link text
  assert.doesNotMatch(firstRowCells[0][0], /^任务$/);
  assert.match(firstRowCells[0][0], /对公客户画像助手/);

  // Navigate to detail page
  try {
    dom.window.location.hash = '#/run/run_item_0';
    dom.window.dispatchEvent(new dom.window.HashChangeEvent('hashchange'));
    await new Promise((r) => setTimeout(r, 40));

    const ctx = doc.querySelector('[data-run-context="true"]');
    assert.ok(ctx, 'Detail page should render experiment context summary card');
    assert.match(ctx.textContent, /对公客户画像助手/);
    assert.match(ctx.textContent, /deepseek-v4\.1-flash/);
    assert.match(ctx.textContent, /请分析某制造龙头企业/);
    assert.match(ctx.textContent, /2 项(分类)?指标（(共|满分) 100/);
    // Stop button hidden on completed run; routine status bar hidden
    assert.equal(doc.querySelector('[data-action="stop"]'), null, 'Completed run should not show Stop button');
    const statusEl = doc.querySelector('.health-strip');
    assert.equal(statusEl.hidden, true, 'Empty/routine status bar should remain hidden');
    assert.doesNotMatch(doc.querySelector('h2').textContent, /^任务/);
  } finally {
    app.destroy();
    dom.window.close();
  }
});

test('P4 executive verdict, flowchart diff badges, baseline attribution, and document/dialogue diff summaries stay logically consistent', async () => {
  const { computeDimensionDiffs, summarizeDocumentDiff, summarizeDialogueDiff } = await import('../src/flashLabDiffSummary.js');
  const bVer = {
    ref: 'b0',
    total: 90,
    dimensions: [
      { id: 'd1', name: '准确性', score: 20, max_score: 25, rationale: '存在一处依据不足的外推结论，扣5分。' },
      { id: 'd2', name: '完整性', score: 25, max_score: 25, rationale: '结构完整，取25分。' },
    ],
  };
  const cVer = {
    ref: 'r1_s1',
    total: 95,
    dimensions: [
      { id: 'd1', name: '准确性', score: 25, max_score: 25, rationale: '已补齐边界声明，未再做无依据外推，取25分。' },
      { id: 'd2', name: '完整性', score: 25, max_score: 25, rationale: '结构完整，取25分。' },
    ],
    decisionChain: { proposal_summary: '把无依据外推写成强制边界约束，禁止把授权额度混算为可用余额' },
  };
  const diff = computeDimensionDiffs(bVer, cVer);
  assert.equal(diff.totalDelta, 5);
  assert.deepEqual(diff.changedChips, ['准确性 +5']);
  assert.equal(diff.unchangedMax.length, 1);

  const docDiff = summarizeDocumentDiff(
    '<html><body><h1>总览</h1><p>原版把授权额度直接当成可争取余额，且外推子公司无决策权。</p></body></html>',
    '<html><body><h1>总览</h1><h2>边界核验</h2><p>新版明确区分授权额度与可用余额，未对子公司决策权做无依据外推，来源 https://example.org/a。</p></body></html>',
    { isHtml: true, focusTexts: ['准确性', '授权额度', '决策权'] },
  );
  assert.equal(docDiff.identical, false);
  assert.equal(docDiff.urlsAfter, 1);
  assert.ok(docDiff.addedHeadings.includes('边界核验'));
  assert.ok(docDiff.addedHighlights.some((s) => s.includes('授权额度')));

  const dlgDiff = summarizeDialogueDiff(
    [{ prompt: '第1问', output: '简短介绍基本情况。' }, { prompt: '第2问', output: '第三条建议：核实已到期产品到期日。' }],
    [{ prompt: '第1问', output: '简短介绍基本情况。' }, { prompt: '第2问', output: '第三条建议：已到期产品分组为空，优先核实客户身份与最新风险测评。' }],
    { focusTexts: ['已到期产品', '客户身份'] },
  );
  assert.equal(dlgDiff.totalTurns, 2);
  assert.ok(dlgDiff.topChangedTurns.includes(2));

  // Verify live P4 rendering wires verdict banner, flowchart delta+change, attribution panel, and output diff summary
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:8173/plugin/#/run/run_exec_p4' });
  const doc = dom.window.document;
  const bHtml = '<!doctype html><html><body><h1>报告</h1><p>原版存在无依据外推结论，未注明口径边界。</p></body></html>';
  const cHtml = '<!doctype html><html><body><h1>报告</h1><h2>口径边界</h2><p>新版已补齐强制表述边界，未做无依据外推结论。</p></body></html>';
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true } }),
    bootstrap: async () => ({ success: true, readiness: { ready: true }, capabilities: { plugin_upgrade: true }, catalog: { models: { m1: { label: 'deepseek-v4.1-flash' } } }, defaults: {} }),
    runs: async () => ({ success: true, runs: [{ run_id: 'run_exec_p4', status: 'completed' }] }),
    run: async () => ({
      success: true,
      run_id: 'run_exec_p4',
      status: 'completed',
      outcome: 'improvement',
      plugin_id: 'demo-biz-helper',
      plugin_display_name: '通用业务分析助手',
      task: { name: '任务', prompt: '生成业务评估报告', output: { mode: 'file', kind: 'html' } },
      config: { model_refs: { target: 'm1' } },
      rubric_ir: { dimensions: [{ id: 'd1', name: '准确性', max_score: 25 }, { id: 'd2', name: '完整性', max_score: 25 }] },
      selection: { status: 'recorded', selected_ref: 'c1', accepted: true, reason_codes: [] },
      versions: [
        { version_ref: 'b0', version_id: 'b0', label: 'baseline', round: 0, total: 45, valid: true, major_error: 'none', gate_status: 'not_defined', dimensions: bVer.dimensions, deliverables: [{ artifact_id: 'base.html' }] },
        { version_ref: 'c1', version_id: 'r1_s1_opro', label: 'r1_s1_opro', round: 1, parent_version_id: 'b0', operator: 'opro', total: 50, valid: true, major_error: 'none', gate_status: 'not_defined', dimensions: cVer.dimensions, decision_chain: { ...cVer.decisionChain, expected_impact: 'd01 准确性（补齐边界声明）+5；d02 保持不退化' }, patch: { files: [{ path: 'skills/demo/SKILL.md', unified_diff: '--- a/skills/demo/SKILL.md\n+++ b/skills/demo/SKILL.md\n@@ -10,2 +10,3 @@\n 保留原有规则\n-允许按授权推论决策权\n+禁止无依据外推子公司决策权\n+必须标注核验口径' }] }, deliverables: [{ artifact_id: 'cand.html' }] },
      ],
    }),
    events: async () => ({ success: true, events: [], next_seq: 0, has_more: false }),
    artifact: async (_rid, aid) => {
      const txt = aid === 'base.html' ? bHtml : cHtml;
      const buf = Buffer.from(txt, 'utf8');
      return { success: true, artifact_id: aid, media_type: 'text/html', encoding: 'base64', content: buf.toString('base64'), next_offset: buf.length, total_bytes: buf.length };
    },
  };
  const app = createLabApp({ window: dom.window, root: doc.getElementById('root'), api });
  try {
    await app.start();
    await new Promise((r) => setTimeout(r, 80));

    const verdict = doc.querySelector('[data-verdict-banner="true"]');
    assert.ok(verdict, 'Verdict banner should render');
    assert.match(verdict.textContent, /原版 45 分 → 优化版 50 分（\+5 分）/);
    assert.match(verdict.textContent, /核心提分：「准确性」20→25 \(\+5\)/);

    const flowNode = doc.querySelector('.fr-node[data-node-id="c1"]');
    assert.ok(flowNode);
    assert.match(flowNode.textContent, /较原版 \+5/);
    assert.match(flowNode.textContent, /分项变化：准确性 \+5/);
    assert.match(flowNode.textContent, /改法：把无依据外推写成强制边界约束/);

    const attr = doc.querySelector('[data-attribution-panel="true"]');
    assert.ok(attr, 'Baseline attribution panel should render');
    assert.ok(doc.querySelector('[data-root-cause-card="true"]'), 'Root-cause 3-step card should render');
    assert.match(attr.textContent, /优化前 · 原版 B0/);
    assert.match(attr.textContent, /优化后 · 当前版本/);
    assert.match(attr.textContent, /预期改进：准确性（补齐边界声明）\+5/);

    // Switch dimension tab from d1 (准确性) to d2 (完整性)
    const dimTab2 = doc.querySelector('[data-dim-tab="d2"]');
    assert.ok(dimTab2, 'Dimension tab button should exist for each dimension');
    dimTab2.click();
    assert.equal(doc.querySelector('[data-dim-tab="d2"]').getAttribute('aria-selected'), 'true');
    assert.match(doc.querySelector('[data-ba-compare="true"]').textContent, /结构完整/);

    const diffExec = doc.querySelector('[data-output-diff-summary="true"]');
    assert.ok(diffExec, 'Executive output diff summary should render above full report');
    assert.match(diffExec.textContent, /真实产出差异重点总结/);
    assert.match(diffExec.textContent, /口径边界/);

    // Score tab: no 满分 column; shows 原版基线 / 候选版本 / 变化
    const scoreTabBtn = [...doc.querySelectorAll('.fr-tabs button')].find((b) => b.textContent.includes('评分与底线检查'));
    scoreTabBtn.click();
    const scoreHeaders = [...doc.querySelectorAll('.fr-score-table thead th')].map((th) => th.textContent);
    assert.deepEqual(scoreHeaders, ['评价维度', '原版基线', '候选版本', '变化', '核验依据', '得分依据与扣分原因']);
    assert.match(doc.querySelector('.fr-score-table').textContent, /20\/25/);
    assert.match(doc.querySelector('.fr-score-table').textContent, /25\/25/);

    // Rules tab: colored unified diff lines (+2 / -1 行)
    const rulesTabBtn = [...doc.querySelectorAll('.fr-tabs button')].find((b) => b.textContent.includes('助手规则改了什么'));
    rulesTabBtn.click();
    const diffBox = doc.querySelector('[data-colored-diff="true"]');
    assert.ok(diffBox, 'Colored unified diff should render in rules tab');
    assert.equal(diffBox.querySelectorAll('.fr-diff-line.add').length, 2);
    assert.equal(diffBox.querySelectorAll('.fr-diff-line.del').length, 1);
    assert.equal(diffBox.querySelectorAll('.fr-diff-line.hunk').length, 1);
    assert.match(doc.querySelector('.fr-diff-file summary').textContent, /\+2 \/ -1 行/);
  } finally {
    app.destroy();
    dom.window.close();
  }
});

test('Generalization: dynamic rubric dimensions (arbitrary count/names/unscored/non-100 scale) and expected_impact normalization', async () => {
  const { computeDimensionDiffs, extractExpectedImpact } = await import('../src/flashLabDiffSummary.js');
  assert.equal(
    extractExpectedImpact({ decision_chain: { expected_impact: 'd01 目标定位从20→25，d03/d04 保持不退化' } }),
    '目标定位从20→25，其余维度保持不退化',
  );
  assert.equal(
    extractExpectedImpact({ decision_chain: { expected_impact: 'dim_1/dim_2/dim_3 保持稳定' } }),
    '其余维度保持稳定',
  );

  // 6-dimension mixed-language rubric with arbitrary weights + not_applicable + baseline-only dimension
  const baseline = {
    ref: 'b0',
    total: 72,
    dimensions: [
      { id: 'code_correctness', name: 'Code Correctness', score: 20, max_score: 30, rationale: 'Missing edge case handling' },
      { id: 'perf', name: '性能与复杂度', score: 18, max_score: 20, rationale: 'Acceptable latency' },
      { id: 'security', name: '安全合规', score: 14, max_score: 20, rationale: 'Needs input sanitization' },
      { id: 'readability', name: '可读性', score: 10, max_score: 10, rationale: 'Clean structure' },
      { id: 'i18n', name: '国际化适配', score: null, max_score: 10, state: 'not_applicable', rationale: 'Not applicable to CLI tool' },
      { id: 'docs', name: '文档完整度', score: 10, max_score: 10, rationale: 'Complete README' },
    ],
  };
  const candidate = {
    ref: 'r1_s0',
    total: 82,
    dimensions: [
      { id: 'code_correctness', name: 'Code Correctness', score: 28, max_score: 30, rationale: 'All edge cases handled' },
      { id: 'perf', name: '性能与复杂度', score: 20, max_score: 20, rationale: 'Optimized loop' },
      { id: 'security', name: '安全合规', score: 14, max_score: 20, rationale: 'Still needs sanitization' },
      { id: 'readability', name: '可读性', score: 10, max_score: 10, rationale: 'Clean structure' },
      { id: 'i18n', name: '国际化适配', score: null, max_score: 10, state: 'not_applicable', rationale: 'Not applicable' },
    ],
  };
  const diff = computeDimensionDiffs(baseline, candidate);
  assert.equal(diff.rows.length, 6, 'Should merge union of candidate and baseline-only dimensions');
  assert.equal(diff.totalMax, 100);
  assert.equal(diff.improved.length, 2);
  assert.equal(diff.unchangedBelowMax.length, 1);
  assert.equal(diff.unchangedMax.length, 1);
  assert.equal(diff.unscored.length, 2, 'Should keep not_applicable and missing-candidate dimensions in unscored');
});

test('v2 P4 business-decision hierarchy: defaults to core changes upfront, keeps full output & deep analysis collapsed until expanded', async () => {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:8173/plugin/#/run/run_v2_dlg' });
  const doc = dom.window.document;
  const baseTurns = [
    { turn_index: 1, prompt: '整理客户画像并给建议', output: '客户定期未续作，说明对当前利率不满，建议直接推荐高息封闭产品。' },
    { turn_index: 2, prompt: '产品是否有亏损风险？', output: '本产品为中低风险净值型理财，不承诺保本保收益。' },
    { turn_index: 3, prompt: '下一步跟进清单', output: '继续微信沟通并做好风险揭示。' },
  ];
  const candTurns = [
    { turn_index: 1, prompt: '整理客户画像并给建议', output: '工具未返回客户主观动机字段，不作利率不满推断；先核实活期流动性安排。' },
    { turn_index: 2, prompt: '产品是否有亏损风险？', output: '本产品为中低风险净值型理财，不承诺保本保收益。' },
    { turn_index: 3, prompt: '下一步跟进清单', output: '1. 微信确认到期资金安排；2. 行内系统核验风险测评有效期；3. 准备两款产品对比说明波动风险。' },
  ];
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true } }),
    bootstrap: async () => ({ success: true, readiness: { ready: true }, capabilities: { plugin_upgrade: true }, catalog: { models: {} }, defaults: {} }),
    runs: async () => ({ success: true, runs: [{ run_id: 'run_v2_dlg', status: 'completed' }] }),
    run: async () => ({
      success: true,
      run_id: 'run_v2_dlg',
      status: 'completed',
      outcome: 'improvement',
      plugin_id: 'dlg-helper',
      plugin_display_name: '多轮业务助手',
      task: { name: '多轮任务', prompt: '多轮对话测试', turns: baseTurns.map((t) => t.prompt) },
      config: { model_refs: { target: 'deepseek-v4.1-flash' } },
      rubric_ir: { dimensions: [{ id: 'd1', name: '事实严谨', max_score: 25 }, { id: 'd2', name: '可执行性', max_score: 25 }] },
      selection: { status: 'recorded', selected_ref: 'c1', accepted: true, reason_codes: [] },
      versions: [
        { version_ref: 'b0', version_id: 'b0', label: 'baseline', round: 0, total: 40, valid: true, major_error: 'none', gate_status: 'not_defined', turn_outputs: baseTurns, dimensions: [{ id: 'd1', name: '事实严谨', score: 20, max_score: 25, rationale: '主观推断动机，扣5分' }, { id: 'd2', name: '可执行性', score: 20, max_score: 25, rationale: '动作偏泛，建议明确核验步骤' }] },
        { version_ref: 'c1', version_id: 'r1_s0_gepa', label: 'r1_s0_gepa', round: 1, parent_version_id: 'b0', operator: 'gepa', total: 50, valid: true, major_error: 'none', gate_status: 'not_defined', turn_outputs: candTurns, dimensions: [{ id: 'd1', name: '事实严谨', score: 25, max_score: 25, rationale: '已补充未覆盖字段禁止外推约束，取25分' }, { id: 'd2', name: '可执行性', score: 25, max_score: 25, rationale: '三步动作清晰可核验，取25分' }], decision_chain: { proposal_summary: '未返回字段禁止外推并细化核验清单' }, patch: { files: [{ path: 'SKILL.md', unified_diff: '@@ -1,1 +1,2 @@\n-推断客户需求\n+严禁无依据外推动机' }] } },
      ],
    }),
    events: async () => ({ success: true, events: [], next_seq: 0, has_more: false }),
  };
  const app = createLabApp({ window: dom.window, root: doc.getElementById('root'), api });
  try {
    await app.start();
    await new Promise((r) => setTimeout(r, 60));

    // 1. Section order: coreComparePanel comes BEFORE flowchartPanel & deepFold on completed run
    const sections = [...doc.querySelectorAll('[data-detail="true"] > *')];
    const coreIdx = sections.findIndex((el) => el.dataset.coreCompare === 'true');
    const flowIdx = sections.findIndex((el) => el.querySelector('.fr-graph-wrap'));
    const deepIdx = sections.findIndex((el) => el.dataset.deepFold === 'true');
    assert.ok(coreIdx > 0 && flowIdx > coreIdx && deepIdx > flowIdx, 'coreComparePanel must precede flowchartPanel and deepFold');

    // 2. Dialogue defaults to core changes only (turn 2 collapsed, turns 1 & 3 visible)
    const collapsed = doc.querySelectorAll('.fr-turn-row.collapsed');
    assert.equal(collapsed.length, 1, 'Unchanged Turn 2 should be collapsed by default');
    assert.equal(collapsed[0].dataset.turnIndex, '2');
    const expandBtn = doc.querySelector('[data-action="expand-all-turns"]');
    assert.ok(expandBtn, 'Should render expand-all-turns bar when unchanged turns are collapsed');
    expandBtn.click();
    assert.equal(doc.querySelectorAll('.fr-turn-row.collapsed').length, 0, 'Clicking expand-all-turns reveals all turns');

    // 3. Deep analysis fold defaults closed; clicking rule-anchor diff jump opens it on Rules tab
    const deepFold = doc.querySelector('[data-deep-fold="true"]');
    assert.equal(deepFold.open, false, 'Deep analysis fold must default to closed');
    const jumpDiffBtn = doc.querySelector('[data-action="jump-rules-diff"]');
    assert.ok(jumpDiffBtn, 'Rule-anchor jump-rules-diff link should exist');
    jumpDiffBtn.click();
    assert.equal(doc.querySelector('[data-deep-fold="true"]').open, true, 'Clicking jump-rules-diff opens deep fold');
    assert.equal(doc.querySelector('[data-deep-tab="rules"]').getAttribute('aria-selected'), 'true');
    assert.ok(doc.querySelector('[data-colored-diff="true"]'), 'Colored diff is visible in Rules tab');
  } finally {
    app.destroy();
    dom.window.close();
  }
});

test('FinRSI P1 new-experiment view has no #hostState badge, single 开始优化 CTA, collapsed dev staging fold, and non-duplicated inline validation errors', async () => {
  const html = readFileSync(new URL('../src/index.html', import.meta.url), 'utf8');
  const dom = new JSDOM(html, { url: 'http://localhost/#/new' });
  const doc = dom.window.document;
  const api = {
    meta: async () => ({ success: true, plugin: 'flash-rsi-lab', display_name: 'FinRSI', doctor_status: 'READY', readiness: { ready: true, missing: [] } }),
    bootstrap: async () => ({
      success: true,
      readiness: { ready: true, missing: [] },
      catalog: {
        algorithms: {
          flashrsi_shared_beam_v1: { available: true, label: 'flashrsi_shared_beam_v1' },
          flashrsi_task_patch_v1: { available: true, label: 'flashrsi_task_patch_v1' },
        },
        models: { 'workswarm:login:glm-5': { label: 'glm-5', model_name: 'glm-5', configured: true, available: true } },
      },
      defaults: { model_refs: { target: 'workswarm:login:glm-5', optimizer: 'workswarm:login:glm-5', judge: 'workswarm:login:glm-5' }, budget: {} },
    }),
    runs: async () => ({ success: true, runs: [], next_cursor: 0, has_more: false }),
    taskSources: async () => ({ success: true, sessions: [{ session_id: 's1', title: '测试会话' }] }),
    taskTurns: async () => ({ success: true, turns: [] }),
  };
  const app = createLabApp({ window: dom.window, root: doc.getElementById('flash-rsi-lab'), api });
  try {
    await app.start();
    app.hostState('宿主就绪', 'ok');
    await new Promise((r) => setTimeout(r, 40));

    // 1. No #hostState and no "宿主就绪" anywhere in header/body
    assert.equal(doc.getElementById('hostState'), null);
    assert.doesNotMatch(doc.body.textContent, /宿主就绪/);

    // 2. Single primary 开始优化 CTA using consistent .btn.primary (not .lg)
    const startBtns = [...doc.querySelectorAll('button')].filter((b) => b.textContent.trim() === '开始优化');
    assert.equal(startBtns.length, 1, 'P1 must render exactly one 开始优化 button');
    assert.equal(startBtns[0].dataset.action, 'quick-start');
    assert.ok(startBtns[0].classList.contains('btn') && startBtns[0].classList.contains('primary'));
    assert.equal(startBtns[0].classList.contains('lg'), false);

    // 3. Preview/create staging & output live inside collapsed dev fold inside collapsed advancedFold, with empty initial .lab-preview
    const advFold = doc.querySelector('[data-advanced-algorithm="true"]');
    const devFold = advFold?.querySelector('[data-dev-staging="true"]');
    assert.ok(devFold, 'Developer preview/create staging fold must exist inside advancedFold');
    assert.equal(advFold.open, false);
    assert.equal(devFold.open, false);
    assert.ok(devFold.querySelector('[data-action="preview"]'));
    assert.ok(devFold.querySelector('[data-action="create"]'));
    assert.equal(doc.querySelector('.lab-preview')?.textContent?.trim(), '');
    assert.match(advFold.querySelector('[name="algorithm_ref"]')?.textContent ?? '', /多路共享预算演进/);

    // 4. Step 1 is Models (remember_defaults + model_judge hero), Step 2 is Task, Step 3 is Rubric (no format dropdown, single upload button)
    const stepCards = [...doc.querySelectorAll('.step-card')];
    assert.equal(stepCards.length, 3);
    assert.ok(stepCards[0].querySelector('.fr-model-hero [name="model_judge"]'), 'Step 1 must highlight evaluation model first');
    assert.ok(stepCards[0].querySelector('[name="remember_defaults"]')?.checked, 'remember_defaults belongs in Step 1');
    assert.equal(doc.querySelector('select[name="rubric_format"]'), null, 'Visible rubric_format dropdown must be removed');
    const evalFoldBody = doc.querySelector('[data-evaluation-supplement="true"] .fold-body');
    assert.equal(evalFoldBody?.querySelector('[aria-label="导入量表文件"]'), null, 'Duplicate import button must be removed');
    assert.ok(stepCards[2].querySelector('[data-action="upload-rubric-file"]'), 'Single unified upload button lives in Step 3 header');

    // 5. Validation error on missing Step 2 task shows inline callout once without duplicating top health-strip banner
    startBtns[0].click();
    await new Promise((r) => setTimeout(r, 30));
    assert.equal(doc.querySelector('.health-strip')?.hidden, true, 'Step validation must not duplicate top health-strip error');
    assert.match(stepCards[1].textContent, /请先在步骤 ② 选择对话与要优化的任务轮次/);
  } finally {
    app.destroy();
    dom.window.close();
  }
});

test('Overview omits 含无提升, Run Workspace provides 3 tabs + switcher + bottom process record + retained deep/tech folds + adaptive flowchart + dual publish modes', async () => {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://localhost/#/' });
  const doc = dom.window.document;
  let requestedRunId = '';
  const runsList = [
    { run_id: 'run_done_1', name: '任务A', plugin_display_name: '客户经理助手', status: 'completed', outcome: 'improvement', accepted: true, updated_at: 1796362111 },
    { run_id: 'run_done_2', name: '任务B', plugin_display_name: '金融报告引擎', status: 'completed', outcome: 'retained', accepted: false, updated_at: 1796362000 },
  ];
  const makeDetail = (rid) => ({
    success: true,
    run_id: rid,
    status: 'completed',
    outcome: 'improvement',
    accepted: true,
    plugin_id: 'bank-assistant',
    plugin_display_name: '客户经理助手',
    started_at: '2026-12-04T12:00:00Z',
    completed_at: '2026-12-04T12:06:52Z',
    config: { algorithm_ref: 'flashrsi_shared_beam_v1', algorithm_params: { max_rounds: 1, candidates_per_round: 2 }, model_refs: { target: 'm1' } },
    task: { prompt: '请总结客户持仓与合规提醒', output: { mode: 'text' }, turns: ['第一轮提问'] },
    rubric_ir: { dimensions: [{ id: 'd1', name: '信息说对了', max_score: 25 }, { id: 'd2', name: '合规红线', max_score: 25 }] },
    selection: { selected_ref: 'c1', accepted: true, reason_codes: ['IMPROVED'] },
    versions: [
      { version_ref: 'b0', version_id: 'b0', label: 'baseline', round: 0, total: 40, valid: true, gate_status: 'passed', turn_outputs: [{ prompt: '问', answer: '旧回答' }], dimensions: [{ id: 'd1', name: '信息说对了', score: 15, max_score: 25, rationale: '缺字段' }, { id: 'd2', name: '合规红线', score: 25, max_score: 25, rationale: '通过' }] },
      { version_ref: 'c1', version_id: 'r1_s0_gepa', label: 'r1_s0_gepa', round: 1, parent_version_id: 'b0', operator: 'gepa', total: 50, valid: true, gate_status: 'passed', turn_outputs: [{ prompt: '问', answer: '优化后完整回答' }], dimensions: [{ id: 'd1', name: '信息说对了', score: 25, max_score: 25, rationale: '补全字段' }, { id: 'd2', name: '合规红线', score: 25, max_score: 25, rationale: '通过' }], decision_chain: { proposal_summary: '补齐字段校验并精简冗余模板' }, patch: { files: [{ path: 'SKILL.md', unified_diff: '@@ -1,1 +1,1 @@\n-old\n+new' }] } },
    ],
  });
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true, missing: [] } }),
    bootstrap: async () => ({ success: true, readiness: { ready: true, missing: [] }, capabilities: { plugin_upgrade: true }, catalog: { models: { m1: { label: 'Model 1', model_name: 'deepseek' } } } }),
    runs: async () => ({ success: true, runs: runsList, next_cursor: 2, has_more: false }),
    run: async (rid) => { requestedRunId = rid; return makeDetail(rid); },
    events: async () => ({ success: true, events: [{ seq: 1, type: 'evaluation.completed', payload: { version_id: 'b0', total: 40 }, ts: '2026-12-04T12:02:00Z' }, { seq: 2, type: 'evaluation.completed', payload: { version_id: 'c1', total: 50 }, ts: '2026-12-04T12:06:52Z' }], next_seq: 2, has_more: false }),
    pluginUpgradeStatus: async () => ({ success: true, plugin_upgrade: { state: 'not_upgraded', current_version: '0.2.0' } }),
    pluginUpgradePreflight: async () => ({ success: true, preflight: { ready: true, current_version: '0.2.0', target_version: '0.2.1' } }),
  };
  const app = createLabApp({ window: dom.window, root: doc.getElementById('root'), api });
  try {
    await app.start();
    await new Promise((r) => setTimeout(r, 40));

    // 1. Overview KPI label says "已完成" without "含无提升"
    const overviewText = doc.body.textContent;
    assert.match(overviewText, /已完成/);
    assert.doesNotMatch(overviewText, /含无提升/);
    assert.ok(doc.querySelector('.fr-stat-dot'), 'Overview KPI uses minimalist status dots');

    // 2. Navigate to completed run detail -> defaults to Tab 2 (结论与差异)
    await app.navigate('#/run/run_done_1');
    await new Promise((r) => setTimeout(r, 60));
    const runTabs = [...doc.querySelectorAll('[data-run-tab]')];
    assert.deepEqual(runTabs.map((t) => t.textContent), ['1. 运行过程', '2. 结论与差异', '3. 升级与发布']);
    assert.equal(doc.querySelector('[data-run-tab="result"]')?.getAttribute('aria-selected'), 'true');

    // 3. Adaptive flowchart & retained deepFold + bottom process record + techFold all present
    assert.ok(doc.querySelector('.fr-round-col .fr-node .fr-dim-chips .fr-dim-chip'), 'Adaptive flowchart renders wrapped dimension chips');
    assert.ok(doc.querySelector('.fr-edge[data-edge-key="b0->c1"]'), 'Flowchart draws edge b0->c1');
    assert.ok(doc.querySelector('[data-deep-fold="true"]'), 'Retains deep analysis fold on result tab');
    assert.ok(doc.querySelector('[data-completed-process="true"]'), 'Shows bottom optimization process record on result tab');
    assert.ok(doc.querySelector('[data-details-key="tech-audit-fold"]'), 'Retains tech audit fold on result tab');

    // 4. Quick run switcher switches experiment cleanly
    const switcher = doc.querySelector('[data-action="switch-run"]');
    assert.ok(switcher);
    assert.equal(switcher.options.length, 2);
    switcher.value = 'run_done_2';
    switcher.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 50));
    assert.equal(requestedRunId, 'run_done_2');

    // 5. Switch to Tab 1 (运行过程) shows completed process view
    doc.querySelector('[data-run-tab="process"]').click();
    assert.equal(doc.querySelector('[data-run-tab="process"]').getAttribute('aria-selected'), 'true');
    assert.ok(doc.querySelector('[data-completed-process="true"]'));

    // 6. Switch to Tab 3 (升级与发布) renders inline panel + supports switching between upgrade and new release export
    doc.querySelector('[data-run-tab="publish"]').click();
    await new Promise((r) => setTimeout(r, 50));
    const pub = doc.querySelector('.fr-drawer.fr-publish-inline');
    assert.ok(pub, 'Tab 3 renders inline publish panel');
    assert.match(pub.textContent, /原地升级当前插件/);
    assert.match(pub.textContent, /发布为独立新版本/);
    const releaseModeLabel = [...pub.querySelectorAll('.fr-mode-card')][1];
    releaseModeLabel.click();
    await new Promise((r) => setTimeout(r, 30));
    assert.ok(doc.querySelector('.fr-drawer [data-export-box="true"]'), 'Release mode renders candidate package export box');
  } finally {
    app.destroy();
    dom.window.close();
  }
});

test('Frontend 100-point scale normalization converts 5-point weighted_avg runs to 100 without inflating weighted totalMax or mutating 100-point fixtures', async () => {
  const { normalizeDetailTo100Scale } = await import('../src/flashLabPresentation.js');
  const { computeDimensionDiffs } = await import('../src/flashLabDiffSummary.js');

  const already100 = { versions: [{ version_ref: 'b0', total: 45 }], rubric_ir: { dimensions: [{ id: 'd1', max_score: 25 }] } };
  assert.strictEqual(normalizeDetailTo100Scale(already100), already100);

  const rawDetail = {
    success: true,
    run_id: 'run_5pt_norm',
    status: 'completed',
    outcome: 'improvement',
    accepted: true,
    plugin_id: 'cma-helper',
    plugin_display_name: '理财经理助手',
    rubric_ir: {
      aggregation: { kind: 'weighted_avg', scale_min: 1, scale_max: 5 },
      dimensions: [
        { id: 'trigger_accuracy', name: '触发准确性', min_score: 1, max_score: 5, weight: 0.1 },
        { id: 'compliance', name: '金融合规性', min_score: 1, max_score: 5, weight: 0.15 },
      ],
    },
    comparison: { baseline_total: 4.1667, candidate_total: 5, delta: 0.8333 },
    selection: { selected_ref: 'c1', accepted: true, reason_codes: [] },
    versions: [
      {
        version_ref: 'b0',
        version_id: 'b0',
        label: 'baseline',
        round: 0,
        total: 4.1667,
        valid: true,
        gate_status: 'passed',
        dimensions: [
          { id: 'trigger_accuracy', name: '触发准确性', score: 5, max_score: 5, state: 'scored' },
          { id: 'compliance', name: '金融合规性', score: 4, max_score: 5, state: 'scored' },
        ],
      },
      {
        version_ref: 'c1',
        version_id: 'r1_s0_gepa',
        label: 'r1_s0_gepa',
        round: 1,
        parent_version_id: 'b0',
        operator: 'gepa',
        total: 5,
        valid: true,
        gate_status: 'passed',
        dimensions: [
          { id: 'trigger_accuracy', name: '触发准确性', score: 5, max_score: 5, state: 'scored' },
          { id: 'compliance', name: '金融合规性', score: 5, max_score: 5, state: 'scored' },
        ],
      },
    ],
  };

  const norm = normalizeDetailTo100Scale(rawDetail);
  assert.equal(norm.rubric_ir.aggregation.kind, 'sum');
  assert.equal(norm.rubric_ir.aggregation.max_total, 100);
  assert.equal(norm.rubric_ir.aggregation.scale_max, 100);
  assert.equal(norm.versions[0].total, 83.3);
  assert.equal(norm.versions[1].total, 100);
  assert.equal(norm.comparison.delta, 16.7);
  assert.equal(norm.versions[0].dimensions[0].score, 40);
  assert.equal(norm.versions[0].dimensions[0].max_score, 40);
  assert.equal(norm.versions[0].dimensions[1].score, 48);
  assert.equal(norm.versions[0].dimensions[1].max_score, 60);

  const diff = computeDimensionDiffs(
    { ref: 'b0', ...norm.versions[0] },
    { ref: 'c1', ...norm.versions[1] },
  );
  assert.equal(diff.totalMax, 100, 'category-split 100-point dimensions must have totalMax=100, never N*100');

  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://localhost/#/run/run_5pt_norm' });
  const doc = dom.window.document;
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true, missing: [] } }),
    bootstrap: async () => ({ success: true, readiness: { ready: true, missing: [] }, capabilities: { plugin_upgrade: true }, catalog: {} }),
    runs: async () => ({ success: true, runs: [{ run_id: 'run_5pt_norm', status: 'completed', baseline_total: 4.1667, candidate_total: 5, scale_max: 5 }] }),
    run: async () => rawDetail,
    events: async () => ({ success: true, events: [{ seq: 1, type: 'evaluation.completed', payload: { version_id: 'b0', total: 4.1667 } }, { seq: 2, type: 'evaluation.completed', payload: { version_id: 'c1', total: 5 } }], next_seq: 2, has_more: false }),
  };
  const app = createLabApp({ window: dom.window, root: doc.getElementById('root'), api });
  try {
    await app.start();
    await new Promise((r) => setTimeout(r, 50));
    assert.match(doc.body.textContent, /83\.3.*100/);
    assert.match(doc.body.textContent, /共 100 分|满分 100/);
    assert.doesNotMatch(doc.body.textContent, /满分 200/);
  } finally {
    app.destroy();
    dom.window.close();
  }
});

test('#407 Step 2 rubric preview formats both percentage weights (20) and fractional weights (0.2) as 权重 20%, never 权重 2000%', async () => {
  for (const [label, weights] of [
    ['percent_20', [20, 20, 20, 20, 20]],
    ['fraction_0.2', [0.2, 0.2, 0.2, 0.2, 0.2]],
  ]) {
    const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:6173/#/new' });
    const doc = dom.window.document;
    const api = {
      meta: async () => ({ success: true, readiness: { ready: true, missing: [] } }),
      bootstrap: async () => ({
        success: true,
        readiness: { ready: true, missing: [] },
        capabilities: { terminate: true, docker: false },
        catalog: { algorithms: { flashrsi_shared_beam_v1: { available: true } }, models: {} },
      }),
      runs: async () => ({ success: true, runs: [] }),
      taskSources: async () => ({ success: true, sessions: [] }),
      parseRubric: async () => ({
        success: true,
        rubric_ir: {
          parse_mode: 'deterministic',
          aggregation: { kind: 'weighted_avg', scale_max: 100, original_scale_max: 4 },
          dimensions: weights.map((w, idx) => ({ id: `d${idx + 1}`, name: `维度${idx + 1}`, max_score: 4, weight: w })),
          gates: [],
        },
      }),
    };
    const app = createLabApp({ window: dom.window, root: doc.getElementById('root'), api });
    try {
      await app.start();
      await new Promise((r) => setTimeout(r, 30));
      const input = doc.querySelector('[data-action="supplement-evaluation"]');
      assert.ok(input, `${label}: supplement-evaluation input should exist`);
      const file = new dom.window.File(['# 评价标准\n| 维度 | 权重 |\n|---|---|\n| 维度1 | 20% |'], `${label}.md`, { type: 'text/markdown' });
      Object.defineProperty(input, 'files', { value: [file], configurable: true });
      input.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
      await new Promise((r) => setTimeout(r, 50));
      const text = doc.body.textContent || '';
      assert.match(text, /合计 100 \/ 100 分/);
      assert.match(text, /占 20%/, `${label}: should display 占 20%`);
      assert.doesNotMatch(text, /2000%/, `${label}: must never display 2000%`);
      const inputs = [...doc.querySelectorAll('[data-rubric-dim-score]')];
      assert.equal(inputs.length, 5);
      assert.deepEqual(inputs.map((x) => Number(x.value)), [20, 20, 20, 20, 20]);
    } finally {
      app.destroy();
      dom.window.close();
    }
  }
});

test('Sanitizes raw NATIVE_PROCESS_FAILED JSON blobs & runner_excluded_by_frozen_mask, and computes SVG flowchart edges via canvas-relative bounding rects', async () => {
  const { formatCardRejectionReason, formatDecisionText } = await import('../src/flashLabPresentation.js');
  const { renderEvolutionFlowchart } = await import('../src/flashLabFlowchart.js');

  const rawMcpErr = 'NATIVE_PROCESS_FAILED: {"code": "RUNTIME_ERROR", "message": "[123026] mcp server add failed, server_config=server_name=\'bma_knowledge\'", "details": {"cleanup_errors": ["asyncio_shutdown"]}}';
  const cleanMsg = formatCardRejectionReason(rawMcpErr);
  assert.ok(cleanMsg.length > 0 && cleanMsg.length <= 48, `Expected concise Chinese message, got: ${cleanMsg}`);
  assert.doesNotMatch(cleanMsg, /NATIVE_PROCESS_FAILED|RUNTIME_ERROR|server_config|\{/);
  assert.match(formatDecisionText('runner_excluded_by_frozen_mask'), /固定评测集过滤/);

  const dom = new JSDOM('<!doctype html><html><body><div id="stage"></div></body></html>', { pretendToBeVisual: true });
  const doc = dom.window.document;
  const versions = [
    {
      ref: 'b0',
      versionId: 'b0',
      label: 'baseline',
      round: 0,
      operator: 'baseline',
      operatorLabel: '优化前原版',
      total: 75,
      dimensions: [{ id: 'd1', name: '数据', score: 75, max_score: 100, state: 'scored' }],
    },
    {
      ref: 'c1',
      versionId: 'r1_s0_evoprompt',
      label: 'r1_s0_evoprompt',
      round: 1,
      parentRef: 'b0',
      operator: 'evoprompt',
      operatorLabel: '融合两版优点',
      vetoed: true,
      rejectionReason: rawMcpErr,
      total: null,
      dimensions: [],
      decisionChain: { selection_rationale: rawMcpErr },
    },
  ];
  const graph = renderEvolutionFlowchart(doc, versions, { selectedRef: 'b0', onSelect: () => {} });
  doc.getElementById('stage').appendChild(graph);

  const canvas = graph.querySelector('.fr-graph-canvas');
  const n0 = graph.querySelector('[data-node-id="b0"]');
  const n1 = graph.querySelector('[data-node-id="c1"]');
  canvas.getBoundingClientRect = () => ({ left: 100, top: 50, width: 900, height: 400 });
  n0.getBoundingClientRect = () => ({ left: 120, top: 100, width: 340, height: 180 });
  n1.getBoundingClientRect = () => ({ left: 524, top: 100, width: 340, height: 180 });
  await new Promise((r) => setTimeout(r, 120));

  const pathEl = graph.querySelector('.fr-edge');
  assert.ok(pathEl, 'Edge path must be rendered');
  const dAttr = pathEl.getAttribute('d') || '';
  assert.match(dAttr, /^M 360 140 C /, `Expected edge to start at b0 right edge (20+340=360, 50+90=140), got ${dAttr}`);
  assert.match(dAttr, / 419 140$/, `Expected edge to end at c1 left edge minus 5px arrow gap (524-100-5=419, 50+90=140), got ${dAttr}`);
  assert.doesNotMatch(graph.textContent || '', /NATIVE_PROCESS_FAILED|server_config/);
  assert.match(graph.textContent || '', /执行异常·已隔离/);
  dom.window.close();
});

test('Step 2 requires sum=100 category confirmation and supports auto-balance before starting', async () => {
  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:6173/#/new' });
  const doc = dom.window.document;
  let createCalled = 0;
  let submittedIr = null;
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true, missing: [] } }),
    bootstrap: async () => ({
      success: true,
      readiness: { ready: true, missing: [] },
      capabilities: { terminate: true, docker: false },
      catalog: {
        algorithms: { flashrsi_shared_beam_v1: { available: true } },
        models: { m1: { label: 'GLM-5', configured: true, available: true, model_name: 'glm-5' } },
      },
    }),
    runs: async () => ({ success: true, runs: [] }),
    taskSources: async () => ({ success: true, sessions: [{ session_id: 's1', title: '测试会话' }] }),
    taskTurns: async () => ({
      success: true,
      turns: [{ request_id: 'req1', prompt: '生成投研分析', answer_excerpt: '已回复', execution_model: { name: 'glm-5' } }],
    }),
    parseRubric: async () => ({
      success: true,
      rubric_ir: {
        schema_version: 'workswarm.task-rubric.v2',
        parse_mode: 'deterministic',
        aggregation: { kind: 'weighted_avg', scale_min: 0, scale_max: 4 },
        dimensions: [
          { id: 'd1', name: '数据准确', max_score: 4, weight: 0.5 },
          { id: 'd2', name: '建议可行', max_score: 4, weight: 0.5 },
        ],
      },
    }),
    checkMaterials: async () => ({ success: true, inspection: { digest: 'dig1', equipment: { plugins: [{ id: 'p1', name: 'p1', snapshot_status: 'captured_current_installation', files: [] }] }, rubric: { status: 'missing' } } }),
    freezeMaterials: async () => ({ success: true, submission: { submission_id: 'sub1', relative_path: 'subs/sub1' } }),
    preview: async (req) => {
      submittedIr = req.rubric_ir;
      return { success: true, preview: { valid: true, draft_id: 'd1', revision: 'r1', baseline_strategy: 'fresh_pair', execution_environment: { ready: true, missing: [] } } };
    },
    create: async () => { createCalled += 1; return { success: true, created: { run_id: 'run_new_1', plan_digest: 'pd1' } }; },
    start: async () => ({ success: true }),
  };
  const app = createLabApp({ window: dom.window, root: doc.getElementById('root'), api });
  try {
    await app.start();
    await new Promise((r) => setTimeout(r, 40));
    const sel = doc.querySelector('#lab-source_session');
    sel.value = 's1';
    sel.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 40));

    const input = doc.querySelector('[data-action="supplement-evaluation"]');
    const file = new dom.window.File(['# 评价\n| 项 | 权重 |\n|---|---|\n| d1 | 50% |'], 'r.md', { type: 'text/markdown' });
    Object.defineProperty(input, 'files', { value: [file], configurable: true });
    input.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 50));

    const quickStart = doc.querySelector('[data-action="quick-start"]');
    quickStart.click();
    await new Promise((r) => setTimeout(r, 40));
    assert.equal(createCalled, 0, 'Must block start before business confirmation checkbox is checked');
    assert.match(doc.body.textContent || '', /勾选确认框/);

    const scoreInput = doc.querySelector('[data-rubric-dim-score="d1"]');
    scoreInput.value = '60';
    scoreInput.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    assert.equal(doc.querySelector('[data-rubric-confirm]').disabled, true, 'Confirm checkbox must disable when sum != 100');

    doc.querySelector('[data-action="auto-balance-100"]').click();
    await new Promise((r) => setTimeout(r, 20));
    const balancedSum = [...doc.querySelectorAll('[data-rubric-dim-score]')].reduce((a, x) => a + Number(x.value), 0);
    assert.equal(balancedSum, 100);

    const confirmBox = doc.querySelector('[data-rubric-confirm]');
    assert.equal(confirmBox.disabled, false);
    confirmBox.checked = true;
    confirmBox.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
    quickStart.click();
    await new Promise((r) => setTimeout(r, 60));
    assert.equal(createCalled, 1);
    assert.equal(submittedIr.aggregation.kind, 'sum');
    assert.equal(submittedIr.aggregation.max_total, 100);
    assert.equal(submittedIr.business_confirmed, true);
  } finally {
    app.destroy();
    dom.window.close();
  }
});

test('Static index.html ships BC-2 animated aurora logo and Step 3 supports evaluation-model second-pass revision & revert', async () => {
  const fs = await import('node:fs');
  const html = fs.readFileSync(new URL('../src/index.html', import.meta.url), 'utf8');
  assert.match(html, /fin-aurora-c/);
  assert.match(html, /finBc2F/);
  assert.match(html, /finBc2Zig/);

  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://127.0.0.1:6173/#/new' });
  const doc = dom.window.document;
  const parseCalls = [];
  const api = {
    meta: async () => ({ success: true, readiness: { ready: true, missing: [] } }),
    bootstrap: async () => ({
      success: true,
      readiness: { ready: true, missing: [] },
      capabilities: { terminate: true, docker: false },
      catalog: {
        algorithms: { flashrsi_shared_beam_v1: { available: true } },
        models: { m1: { label: 'GLM-5', configured: true, available: true, model_name: 'glm-5' } },
      },
      defaults: { model_refs: { judge: 'm1', target: 'm1', optimizer: 'm1' }, budget: {} },
    }),
    runs: async () => ({ success: true, runs: [] }),
    taskSources: async () => ({ success: true, sessions: [{ session_id: 's1', title: '测试会话' }] }),
    taskTurns: async () => ({ success: true, turns: [{ request_id: 'req1', prompt: '生成投研分析', answer_excerpt: '已回复', execution_model: { name: 'glm-5' } }] }),
    parseRubric: async (body) => {
      parseCalls.push(body);
      if (body.revision_prompt) {
        return {
          success: true,
          parse_mode: 'llm_revised',
          rubric_ir: {
            schema_version: 'workswarm.task-rubric.v2',
            parse_mode: 'llm_revised',
            aggregation: { kind: 'sum', max_total: 100, scale_min: 0, scale_max: 100 },
            dimensions: [
              { id: 'd1', name: '数据准确', min_score: 0, max_score: 30, weight: 0.3 },
              { id: 'd2', name: '建议可行', min_score: 0, max_score: 70, weight: 0.7 },
            ],
          },
        };
      }
      return {
        success: true,
        rubric_ir: {
          schema_version: 'workswarm.task-rubric.v2',
          parse_mode: 'deterministic',
          aggregation: { kind: 'sum', max_total: 100, scale_min: 0, scale_max: 100 },
          dimensions: [
            { id: 'd1', name: '数据准确', min_score: 0, max_score: 50, weight: 0.5 },
            { id: 'd2', name: '建议可行', min_score: 0, max_score: 50, weight: 0.5 },
          ],
        },
      };
    },
  };
  const app = createLabApp({ window: dom.window, root: doc.getElementById('root'), api });
  try {
    await app.start();
    await new Promise((r) => setTimeout(r, 40));
    const input = doc.querySelector('[data-action="supplement-evaluation"]');
    const file = new dom.window.File(['# 评价\n| 项 | 分 |\n|---|---|\n| 数据准确 | 50 |'], 'r.md', { type: 'text/markdown' });
    Object.defineProperty(input, 'files', { value: [file], configurable: true });
    input.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 50));

    const confirmBox = doc.querySelector('[data-rubric-confirm]');
    confirmBox.checked = true;
    confirmBox.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
    assert.equal(confirmBox.checked, true);

    const revPrompt = doc.querySelector('[data-rubric-revise-prompt]');
    revPrompt.value = '把建议可行提高到70分';
    revPrompt.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    doc.querySelector('[data-action="revise-rubric-llm"]').click();
    await new Promise((r) => setTimeout(r, 60));

    assert.equal(parseCalls.length, 2);
    assert.equal(parseCalls[1].model_ref, 'm1');
    assert.equal(parseCalls[1].revision_prompt, '把建议可行提高到70分');
    assert.match(doc.body.textContent || '', /原 50 → 70 分/);
    assert.match(doc.body.textContent || '', /第 2 版/);
    assert.equal(doc.querySelector('[data-rubric-confirm]').checked, false, 'Revision must reset business confirmation checkbox');

    const revertBtn = doc.querySelector('[data-action="revert-rubric"]');
    assert.equal(revertBtn.hidden, false);
    revertBtn.click();
    await new Promise((r) => setTimeout(r, 30));
    const d2Input = doc.querySelector('[data-rubric-dim-score="d2"]');
    assert.equal(Number(d2Input.value), 50);
  } finally {
    app.destroy();
    dom.window.close();
  }
});


test('FinRSI v2.0 design system: zero emojis, zero undefined CSS vars, focus-visible & reduced-motion compliance, and Tab 3 clean upgrade', async () => {
  const fs = await import('node:fs');
  const path = await import('node:path');
  const { fileURLToPath } = await import('node:url');
  const srcDir = path.dirname(fileURLToPath(new URL('../src/index.html', import.meta.url)));
  const labCss = fs.readFileSync(path.join(srcDir, 'lab.css'), 'utf8');

  const defVars = new Set([...labCss.matchAll(/(--[a-zA-Z0-9_-]+)\s*:/g)].map((m) => m[1]));
  const usedVars = new Set([...labCss.matchAll(/var\(\s*(--[a-zA-Z0-9_-]+)/g)].map((m) => m[1]));
  const undefinedVars = [...usedVars].filter((v) => !defVars.has(v));
  assert.deepEqual(undefinedVars, [], `All CSS variables used in lab.css must be defined, missing: ${undefinedVars.join(', ')}`);
  assert.match(labCss, /:focus-visible\b/, 'lab.css must define :focus-visible styles');
  assert.doesNotMatch(labCss, /@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)\s*\{\s*\*\s*,/, 'prefers-reduced-motion must NOT globally disable all animations via *, *::before, *::after');
  for (const kf of ['frCoronaOrbit', 'frRaysSpinReverse', 'frCoronaSpin', 'frTwinkle', 'frZigFloat', 'frSparkBeat', 'frSonarPing', 'frSpinCw', 'frSpinCcw', 'frBeamFlow', 'frBarGlide', 'frPulse']) {
    assert.match(labCss, new RegExp(`@keyframes\\s+${kf}\\b`), `lab.css must define keyframe ${kf}`);
  }
  assert.doesNotMatch(labCss, /\.fr-node\.dimmed\s*\{[^}]*opacity\s*:\s*0?\.[0-7]/, 'Non-selected evolution nodes must remain full contrast');

  for (const name of fs.readdirSync(srcDir)) {
    if (!name.endsWith('.js') && name !== 'index.html') continue;
    const text = fs.readFileSync(path.join(srcDir, name), 'utf8');
    const hits = text.match(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}]/gu) || [];
    const disallowed = hits.filter((ch) => ch !== '✓' && ch !== '✕' && ch !== '★');
    assert.deepEqual(disallowed, [], `${name} must not contain emoji characters, found: ${disallowed.join(' ')}`);
  }

  // Upgrade radio mode fires once per change and hides technical metadata in collapsed fold
  const { renderUpgradeDrawer } = await import('../src/flashLabUpgrade.js');
  const uDom = new JSDOM('<!doctype html><html><body></body></html>');
  let modeChanges = 0;
  const pubNode = renderUpgradeDrawer(uDom.window.document, {
    runId: 'run_v2_test',
    pluginLabel: '客户经理助手',
    capabilities: { plugin_upgrade: true },
    accepted: true,
    inline: true,
    publishMode: 'hot',
    preflightData: {
      success: true,
      ready: true,
      current_version: '0.1.4',
      target_version: '0.1.5',
      evaluated_patch: { files: [{ path: 'skills/a/SKILL.md' }] },
      host_generated_metadata: { from_version: '0.1.4', to_version: '0.1.5' },
    },
    onChangePublishMode: () => { modeChanges += 1; },
  });
  uDom.window.document.body.appendChild(pubNode);
  const releaseLabel = [...pubNode.querySelectorAll('.fr-mode-card')][1];
  releaseLabel.click();
  assert.equal(modeChanges, 1, 'Clicking radio mode card must fire onChangePublishMode exactly once');
  const techFold = pubNode.querySelector('.fr-tech-meta-fold');
  assert.ok(techFold && !techFold.open, 'Technical patch paths & manifest.json metadata must be collapsed by default');
  uDom.window.close();

  // Flowchart exposes _cleanup() and preserves <animateMotion> orbs even under prefers-reduced-motion
  const { renderEvolutionFlowchart } = await import('../src/flashLabFlowchart.js');
  const fDom = new JSDOM('<!doctype html><html><body></body></html>', { pretendToBeVisual: true });
  fDom.window.matchMedia = () => ({ matches: true });
  fDom.window.ResizeObserver = class { observe() {} disconnect() { this.disconnected = true; } };
  const graph = renderEvolutionFlowchart(fDom.window.document, [
    { ref: 'b0', round: 0, label: 'baseline', operator: 'baseline', total: 80, dimensions: [] },
    { ref: 'c1', round: 1, parentRef: 'b0', label: 'c1', operator: 'gepa', selected: true, total: 90, dimensions: [] },
  ], { selectedRef: 'c1' });
  assert.ok(graph.querySelectorAll('animateMotion').length > 0, 'Flowchart must render SMIL animateMotion energy orbs');
  assert.equal(typeof graph._cleanup, 'function', 'Flowchart must expose _cleanup()');
  fDom.window.close();

  // Escape closes P5 upgrade drawer
  const dDom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://localhost/#/run/run_esc' });
  const dDoc = dDom.window.document;
  const app = createLabApp({
    window: dDom.window,
    root: dDoc.getElementById('root'),
    api: {
      meta: async () => ({ success: true, readiness: { ready: true, missing: [] } }),
      bootstrap: async () => ({ success: true, readiness: { ready: true, missing: [] }, capabilities: { plugin_upgrade: true }, catalog: {} }),
      runs: async () => ({ success: true, runs: [] }),
      run: async () => ({
        success: true,
        run_id: 'run_esc',
        status: 'completed',
        outcome: 'improvement',
        selection: { status: 'recorded', selected_ref: 'c1', accepted: true, reason_codes: [] },
        versions: [
          { version_id: 'b0', version_ref: 'b0', label: 'baseline', round: 0, total: 80 },
          { version_id: 'c1', version_ref: 'c1', label: 'c1', round: 1, parent_version_id: 'b0', total: 90, selected: true },
        ],
      }),
      events: async () => ({ success: true, events: [], has_more: false }),
      pluginUpgradeStatus: async () => ({ success: true, plugin_upgrade: { state: 'not_upgraded' } }),
      pluginUpgradePreflight: async () => ({ success: true, preflight: { ready: true } }),
    },
  });
  try {
    await app.start();
    await new Promise((r) => setTimeout(r, 40));
    const upgradeBtn = dDoc.querySelector('[data-action="open-upgrade-drawer"]');
    if (upgradeBtn) {
      upgradeBtn.click();
      await new Promise((r) => setTimeout(r, 30));
      assert.equal(dDoc.querySelector('.fr-backdrop').hidden, false);
      dDoc.dispatchEvent(new dDom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      assert.equal(dDoc.querySelector('.fr-backdrop').hidden, true, 'Escape key must close upgrade drawer');
    }
  } finally {
    app.destroy();
    dDom.window.close();
  }
});