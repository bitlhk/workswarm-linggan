import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmdirSync, unlinkSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { test } from 'node:test';
import { buildSync } from 'esbuild';
import { JSDOM } from 'jsdom';
import React from 'react';
import { createRoot } from 'react-dom/client';
import { createInstance } from 'i18next';
import { I18nextProvider } from 'react-i18next';

const frontend = fileURLToPath(new URL('../', import.meta.url));
const temp = mkdtempSync(path.join(frontend, '.uag-sidebar-test-'));
const outfile = path.join(temp, 'sidebar.mjs');
buildSync({
  stdin: {
    contents: "export { CollapsibleSection } from './CollapsibleSection.tsx'; export { UagAuditPanel } from '../../../../../../extensions/linggan/frontend/UagAuditPanel.tsx';",
    resolveDir: path.join(frontend, 'src/components/ToolPanel'),
    loader: 'ts',
  },
  outfile,
  bundle: true,
  packages: 'external',
  platform: 'node',
  format: 'esm',
  jsx: 'automatic',
  loader: { '.css': 'empty', '.svg': 'dataurl' },
});
const { CollapsibleSection, UagAuditPanel } = await import(pathToFileURL(outfile));
const i18n = createInstance();
await i18n.init({ lng: 'zh', resources: {
  zh: { translation: JSON.parse(readFileSync(path.join(frontend, 'src/i18n/locales/zh.json'))) },
} });

const receipt = (callId) => ({ callId, traceId: `trace-${callId}`, agentId: 'WorkSwarm-Finance',
  agentName: 'WorkSwarm 灵感工作台', appId: null, appName: null, resourceName: 'MCP',
  toolName: 'banking_account_list', outcome: 'released', phase: 'RESPONSE',
  occurredAt: '2026-11-29T03:52:00Z', durationMs: 123 });
const waitFor = async (condition) => {
  for (let attempt = 0; attempt < 40; attempt += 1) {
    if (condition()) return;
    await new Promise(resolve => setTimeout(resolve, 10));
  }
  assert.fail('Timed out waiting for audit sidebar');
};

test.after(() => {
  unlinkSync(outfile);
  rmdirSync(temp);
});

async function withSidebar(fetchReceipts, check) {
  const dom = new JSDOM('<div id="root"></div>', { url: 'http://localhost/' });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  const navigatorDescriptor = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: dom.window.navigator });
  globalThis.fetch = fetchReceipts;
  const root = createRoot(document.getElementById('root'));
  const render = sessionId => root.render(React.createElement(I18nextProvider, { i18n },
    React.createElement(CollapsibleSection, { title: '网关审计', showExpandButton: false },
      React.createElement(UagAuditPanel, { sessionId }))));
  try {
    await check(render);
  } finally {
    root.unmount();
    dom.window.close();
    delete globalThis.fetch;
    delete globalThis.window;
    delete globalThis.document;
    if (navigatorDescriptor) Object.defineProperty(globalThis, 'navigator', navigatorDescriptor);
    else delete globalThis.navigator;
  }
}

test('audit receipts appear in the right sidebar without opening the detail panel', async () => {
  let resolveSecondSession;
  const pending = new Promise(resolve => { resolveSecondSession = resolve; });
  const fetchReceipts = async (url) => {
    const session = new URL(url, 'http://localhost/').searchParams.get('session');
    if (session === 'web_secondtask') return pending;
    return { ok: true, json: async () => ({ rows: [receipt('first-call')] }) };
  };
  await withSidebar(fetchReceipts, async render => {
    render('web_firsttask');
    await waitFor(() => document.querySelector('[data-call-id="first-call"]'));
    assert.equal(document.querySelector('.collapsible-section__content').style.display, '');
    assert.equal(document.querySelector('[data-testid="tool-panel-uag-audit-back"]'), null);
    render('web_secondtask');
    await waitFor(() => document.querySelector('[data-testid="tool-panel-uag-audit-status"]'));
    assert.equal(document.querySelector('[data-call-id="first-call"]'), null);
    resolveSecondSession({ ok: true, json: async () => ({ rows: [receipt('second-call')] }) });
    await waitFor(() => document.querySelector('[data-call-id="second-call"]'));
  });
});

for (const mode of ['status', 'details']) {
  test(mode + ' cards and totals classify each call once by its response', async () => {
    const list = (field, beforeCount, afterCount) => ({
      field, action: beforeCount === afterCount ? 'count' : 'filter', beforeCount, afterCount,
    });
    const remove = { field: 'privateNotes', action: 'remove' };
    const cases = [
      ['request', [list('articles', 10, 10)], undefined, '已放行'],
      ['mixed', [list('articles', 3, 0), list('images', 2, 2)], 'filtered', '安全过滤'],
      ['empty', [list('articles', 0, 0)], 'empty', '无候选结果'],
      ['removed', [list('articles', 3, 0), list('images', 2, 0)], 'blocked', '全部过滤'],
      ['clearedWithEdit', [list('articles', 3, 0), remove], 'blocked', '全部过滤'],
      ['emptyWithEdit', [remove, list('articles', 0, 0)], 'empty', '无候选结果'],
      ['keptWithEdit', [list('articles', 3, 3), remove], 'modified', '安全过滤'],
      ['mask', [{ field: 'phone', action: 'mask' }], 'modified', '安全过滤'],
    ];
    const rows = cases.map(([id, output, status]) => ({
      ...receipt(id),
      ...(mode === 'details'
        ? { parameterChanges: { input: [{ field: 'scope', action: 'add' }], output } }
        : { parameterStatus: { input: 'modified', output: status } }),
    }));
    await withSidebar(async () => ({ ok: true, json: async () => ({ rows }) }), async render => {
      render('web_resultcases');
      await waitFor(() => document.querySelector('[data-call-id="request"]'));
      for (const [id, , , label] of cases) {
        const card = document.querySelector('[data-call-id="' + id + '"]');
        assert.equal(card.querySelector('.uag-audit-outcome').textContent, label);
        assert.equal(Boolean(card.querySelector('details .uag-parameter-changes')), mode === 'details');
      }
      assert.deepEqual(Array.from(document.querySelectorAll('.uag-audit-summary span'), item => item.textContent),
        ['1 笔放行', '3 笔安全过滤', '2 笔全部过滤', '2 笔无结果']);
    });
  });
}
