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

test('audit receipts appear in the right sidebar without opening the detail panel', async () => {
  const dom = new JSDOM('<div id="root"></div>', { url: 'http://localhost/' });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  const navigatorDescriptor = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: dom.window.navigator });
  const pending = new Promise(resolve => { globalThis.resolveSecondSession = resolve; });
  globalThis.fetch = async (url) => {
    const session = new URL(url, 'http://localhost/').searchParams.get('session');
    if (session === 'web_secondtask') return pending;
    return { ok: true, json: async () => ({ rows: [receipt('first-call')] }) };
  };
  const root = createRoot(document.getElementById('root'));
  const render = sessionId => root.render(React.createElement(I18nextProvider, { i18n },
    React.createElement(CollapsibleSection, { title: '网关审计', showExpandButton: false },
      React.createElement(UagAuditPanel, { sessionId }))));
  try {
    render('web_firsttask');
    await waitFor(() => document.querySelector('[data-call-id="first-call"]'));
    assert.equal(document.querySelector('.collapsible-section__content').style.display, '');
    assert.equal(document.querySelector('[data-testid="tool-panel-uag-audit-back"]'), null);
    render('web_secondtask');
    await waitFor(() => document.querySelector('[data-testid="tool-panel-uag-audit-status"]'));
    assert.equal(document.querySelector('[data-call-id="first-call"]'), null);
    globalThis.resolveSecondSession({ ok: true, json: async () => ({ rows: [receipt('second-call')] }) });
    await waitFor(() => document.querySelector('[data-call-id="second-call"]'));
  } finally {
    root.unmount();
    dom.window.close();
    delete globalThis.resolveSecondSession;
    delete globalThis.fetch;
    delete globalThis.window;
    delete globalThis.document;
    if (navigatorDescriptor) Object.defineProperty(globalThis, 'navigator', navigatorDescriptor);
    else delete globalThis.navigator;
    unlinkSync(outfile);
    rmdirSync(temp);
  }
});
