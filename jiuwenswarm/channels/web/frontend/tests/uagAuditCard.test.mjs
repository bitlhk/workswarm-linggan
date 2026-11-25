import assert from 'node:assert/strict';
import { readFileSync, mkdtempSync, unlinkSync, rmdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { test } from 'node:test';
import { buildSync } from 'esbuild';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createInstance } from 'i18next';
import { I18nextProvider } from 'react-i18next';

const frontend = fileURLToPath(new URL('../', import.meta.url));
const temp = mkdtempSync(path.join(frontend, '.uag-audit-test-'));
const outfile = path.join(temp, 'card.mjs');
buildSync({ entryPoints: [path.join(frontend, 'src/components/ToolPanel/UagAuditPanel.tsx')], outfile,
  bundle: true, packages: 'external', platform: 'node', format: 'esm', jsx: 'automatic', loader: { '.css': 'empty' } });
const { UagAuditCard } = await import(pathToFileURL(outfile));
const i18n = createInstance();
await i18n.init({ lng: 'zh', resources: {
  zh: { translation: JSON.parse(readFileSync(path.join(frontend, 'src/i18n/locales/zh.json'))) },
  en: { translation: JSON.parse(readFileSync(path.join(frontend, 'src/i18n/locales/en.json'))) },
} });
const base = { callId:'synthetic-call',traceId:'synthetic-trace',appId:'app-1',appName:'财富助手',resourceName:'MCP',
  toolName:'wealth_assistant_customer_detail',occurredAt:'2026-11-25T09:19:00Z',durationMs:123, phase:'RESPONSE' };
const render = (extra) => renderToStaticMarkup(React.createElement(I18nextProvider,{i18n},React.createElement(UagAuditCard,{row:{...base,...extra}})));
test('released card is compact and has readable tool and details', () => {
  const html=render({outcome:'released'});
  assert.match(html,/data-outcome="released"/);
  assert.match(html,/uag-audit-compact/);
  assert.match(html,/客户详情查询/);
  assert.match(html,/已放行/);
  assert.doesNotMatch(html,/uag-audit-exception/);
  assert.match(html,/synthetic-call/);
});
test('source denial is explicitly distinguished and retains the technical reason in details', () => {
  const html=render({outcome:'denied',reasonCode:'UPSTREAM_AUTHORIZATION_REJECTED'});
  assert.match(html,/data-outcome="denied"/);
  assert.match(html,/源端授权拒绝，未释放业务数据/);
  assert.match(html,/调用详情/);
  assert.match(html,/UPSTREAM_AUTHORIZATION_REJECTED/);
});
test('unknown failure stays a failure, ordinary response denial has separate explanation', () => {
  const html=render({outcome:'failed',reasonCode:'UPSTREAM_UNKNOWN'});
  assert.match(html,/调用失败/);
  assert.doesNotMatch(html,/源端授权拒绝/);
  assert.match(html,/UPSTREAM_UNKNOWN/);
  assert.match(html,/本次调用未能完成/);
  assert.match(render({outcome:'denied',reasonCode:'RESPONSE_DENIED'}),/响应未获准释放/);
});
test('exception details retain duration and known reasons use distinct localized labels', async () => {
  await i18n.changeLanguage('zh');
  const timeout=render({outcome:'failed',reasonCode:'UPSTREAM_TIMEOUT'});
  assert.match(timeout,/上游服务超时/);
  assert.match(timeout,/UPSTREAM_TIMEOUT/);
  assert.match(timeout,/<details[^>]*>[\s\S]*123 毫秒/);
  const approval=render({outcome:'failed',reasonCode:'APPROVAL_REQUIRED'});
  assert.match(approval,/需要审批/);
  assert.match(approval,/APPROVAL_REQUIRED/);
  assert.match(approval,/<details[^>]*>[\s\S]*123 毫秒/);
  assert.match(render({outcome:'denied',reasonCode:'UPSTREAM_AUTHORIZATION_REJECTED'}),/<details[^>]*>[\s\S]*123 毫秒/);
  await i18n.changeLanguage('en');
  try {
    assert.match(render({outcome:'failed',reasonCode:'UPSTREAM_TIMEOUT'}),/Upstream service timed out/);
    assert.match(render({outcome:'failed',reasonCode:'APPROVAL_REQUIRED'}),/Approval required/);
  } finally { await i18n.changeLanguage('zh'); }
});
process.on('exit', () => { unlinkSync(outfile); rmdirSync(temp); });
