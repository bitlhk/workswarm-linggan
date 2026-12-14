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
buildSync({ entryPoints: [path.resolve(frontend, '../../../extensions/linggan/frontend/UagAuditPanel.tsx')], outfile,
  bundle: true, packages: 'external', platform: 'node', format: 'esm', jsx: 'automatic', loader: { '.css': 'empty' } });
const { UagAuditCard, isReceipt } = await import(pathToFileURL(outfile));
const i18n = createInstance();
await i18n.init({ lng: 'zh', resources: {
  zh: { translation: JSON.parse(readFileSync(path.join(frontend, 'src/i18n/locales/zh.json'))) },
  en: { translation: JSON.parse(readFileSync(path.join(frontend, 'src/i18n/locales/en.json'))) },
} });
const base = { callId:'synthetic-call',traceId:'synthetic-trace',appId:'app-1',appName:'财富顾问工作台',agentName:'财富助手',resourceName:'MCP',
  toolName:'wealth_assistant_customer_detail',occurredAt:'2026-11-25T09:19:00Z',durationMs:123, phase:'RESPONSE' };
const render = (extra) => renderToStaticMarkup(React.createElement(I18nextProvider,{i18n},React.createElement(UagAuditCard,{row:{...base,...extra}})));
test('special edition workbench receipt passes validation without aliasing an application', () => {
  const row = {...base, appId: undefined, appName: undefined, agentId: 'WorkSwarm-Finance', outcome: 'released'};
  assert.equal(isReceipt(row), true);
  assert.equal(isReceipt({...row, appId: 'old-app'}), false);
  assert.equal(isReceipt({...row, agentId: ' WorkSwarm-Finance'}), false);
  assert.equal(isReceipt({...row, agentId: 'a/b'}), false);
});
test('released card is compact and displays the registered tool identifier', () => {
  const html=render({outcome:'released'});
  assert.match(html,/data-outcome="released"/);
  assert.match(html,/uag-audit-compact/);
  assert.match(html,/<strong>wealth_assistant_customer_detail<\/strong>/);
  assert.match(html,/已放行/);
  assert.doesNotMatch(html,/uag-audit-exception/);
  assert.match(html,/synthetic-call/);
  assert.match(html,/财富顾问工作台 \/ 财富助手/);
});
test('older receipts display the available name without a separator', () => {
  const html = render({ outcome: 'released', appName: '旧版应用', agentName: undefined });
  assert.match(html, /旧版应用/);
  assert.doesNotMatch(html, /旧版应用 \/ /);
});
test('workbench receipts render the trusted Agent without an application', () => {
  const html = render({ outcome: 'released', appId: null, appName: null,
    agentId: 'workswarm_linggan', agentName: '灵感实操工作台' });
  assert.match(html, /灵感实操工作台/);
  assert.match(html, /<code>workswarm_linggan<\/code>/);
  assert.doesNotMatch(html, /null \/|财富顾问工作台/);
});
test('upstream MCP and HTTP failures identify the source and stage', () => {
  const html=render({outcome:'failed',reasonCode:'UPSTREAM_MCP_TOOL_FAILED'});
  assert.match(html,/data-outcome="failed"/);
  assert.match(html,/上游 MCP 服务返回失败/);
  assert.match(html,/接收上游响应/);
  assert.match(html,/调用详情/);
  assert.match(html,/UPSTREAM_MCP_TOOL_FAILED/);
  const otherTool = render({outcome:'failed',toolName:'documents_search',reasonCode:'UPSTREAM_MCP_TOOL_FAILED'});
  assert.match(otherTool,/<strong>documents_search<\/strong>/);
  assert.match(otherTool,/上游 MCP 服务返回失败/);
  const http = render({outcome:'failed',phase:'REQUEST',resourceName:'HTTP API',reasonCode:'UPSTREAM_HTTP_403'});
  assert.match(http,/上游 HTTP 服务返回失败/);
  assert.match(http,/接收上游响应/);
  assert.match(http,/<code>REQUEST<\/code>/);
  assert.doesNotMatch(http,/<code>接收上游响应<\/code>/);
  const denied = render({outcome:'denied',phase:'REQUEST',reasonCode:'REQUEST_DENIED'});
  assert.match(denied,/当前授权不允许调用此工具/);
  assert.match(denied,/请求阶段/);
});
test('unknown failure stays a failure, ordinary response denial has separate explanation', () => {
  const html=render({outcome:'failed',reasonCode:'UPSTREAM_UNKNOWN'});
  assert.match(html,/调用失败/);
  assert.doesNotMatch(html,/源端授权拒绝/);
  assert.match(html,/UPSTREAM_UNKNOWN/);
  assert.match(html,/本次调用未能完成/);
  assert.match(render({outcome:'denied',reasonCode:'RESPONSE_DENIED'}),/响应未获准释放/);
});
test('legacy source denial, UAG response denial and new upstream failure stay distinct', () => {
  const legacy = render({ outcome: 'denied', reasonCode: 'UPSTREAM_AUTHORIZATION_REJECTED' });
  assert.match(legacy, /源端授权拒绝，未释放业务数据/);
  assert.doesNotMatch(legacy, /响应未获准释放/);
  const response = render({ outcome: 'denied', reasonCode: 'RESPONSE_DENIED' });
  assert.match(response, /响应未获准释放/);
  assert.doesNotMatch(response, /源端授权拒绝/);
  const mcp = render({ outcome: 'failed', phase: 'REQUEST', reasonCode: 'UPSTREAM_MCP_TOOL_FAILED' });
  assert.match(mcp, /上游 MCP 服务返回失败/);
  assert.match(mcp, /接收上游响应/);
  assert.match(mcp, /<code>REQUEST<\/code>/);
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
  assert.match(render({outcome:'failed',reasonCode:'UPSTREAM_MCP_TOOL_FAILED'}),/<details[^>]*>[\s\S]*123 毫秒/);
  await i18n.changeLanguage('en');
  try {
    assert.match(render({outcome:'failed',reasonCode:'UPSTREAM_TIMEOUT'}),/Upstream service timed out/);
    assert.match(render({outcome:'failed',reasonCode:'APPROVAL_REQUIRED'}),/Approval required/);
    assert.match(render({outcome:'failed',reasonCode:'UPSTREAM_MCP_TOOL_FAILED'}),/The upstream MCP service returned a failure/);
  } finally { await i18n.changeLanguage('zh'); }
});
process.on('exit', () => { unlinkSync(outfile); rmdirSync(temp); });

test('input edits do not depend on output counts or a search resource', () => {
  const row = { ...base, outcome: 'released', parameterChanges: { input: [
    { action: 'replace', field: 'page.limit' }, { action: 'remove', field: 'customer.email' },
    { action: 'add', field: 'region' }, { action: 'mask', field: 'owner' },
  ] } };
  assert.ok(isReceipt(row));
  const html = render(row);
  assert.match(html, /data-outcome="released".*已放行/);
  for (const text of ['输入参数', '修改', 'page.limit', '移除', 'customer.email', '新增', 'region', '脱敏']) {
    assert.ok(html.includes(text));
  }
  assert.doesNotMatch(html, /输出参数|修改输入/);
});

test('input and output changes stay separate and refusal takes priority', () => {
  const parameterChanges = {
    revision: 4, input: [{ field: 'scope', action: 'add' }],
    output: [{ field: 'contacts', action: 'filter', beforeCount: 8, afterCount: 5 }],
  };
  const html = render({ outcome: 'released', parameterChanges });
  assert.match(html, /输入参数.*scope.*输出参数.*contacts.*过滤 3 条/);
  assert.match(html, /data-outcome="securityFilter".*安全过滤/);
  assert.doesNotMatch(html, /部分过滤/);
  assert.match(html, /V4/);
  for (const outcome of ['failed', 'denied']) {
    const denied = render({ outcome, parameterChanges });
    assert.ok(denied.includes('data-outcome="' + outcome + '"'));
    assert.doesNotMatch(denied, /输入参数|输出参数|scope/);
  }
});

test('unchanged counts, filtering, blocked and empty remain distinct', () => {
  for (const [beforeCount, afterCount, state] of [
    [5, 5, 'released'], [5, 3, 'securityFilter'], [5, 0, 'blocked'], [0, 0, 'empty'],
  ]) {
    const output = [{ action: beforeCount === afterCount ? 'count' : 'filter', beforeCount, afterCount }];
    const row = { ...base, outcome: 'released', parameterChanges: { output } };
    assert.ok(isReceipt(row));
    const html = render(row);
    assert.ok(html.includes('data-outcome="' + state + '"'));
    assert.doesNotMatch(html, /输入参数/);
  }
  const invalid = { output: [{ action: 'filter', beforeCount: 1, afterCount: 2 }] };
  assert.equal(isReceipt({ ...base, outcome: 'released', parameterChanges: invalid }), false);
});

test('default status uses a single safety badge without counts', () => {
  const html = render({ outcome: 'released', parameterStatus: { input: 'modified', output: 'filtered' } });
  assert.match(html, /data-outcome="securityFilter".*安全过滤/);
  assert.doesNotMatch(html, /原有|返回|<code>scope/);
});

test('request changes alone are released and response edits take priority', () => {
  const input = [{ action: 'add', field: 'scope' }];
  const output = [{ action: 'count', beforeCount: 5, afterCount: 5 }];
  const html = render({ outcome: 'released', parameterChanges: { input, output } });
  assert.match(html, /data-outcome="released".*已放行/);
  assert.doesNotMatch(html, /修改输出|修改输入和输出/);
  const mask = [{ action: 'mask', field: 'phone' }];
  assert.match(render({ outcome: 'released', parameterChanges: { output: mask } }), /data-outcome="securityFilter".*安全过滤.*phone/);
  for (const [parameterStatus, state] of [
    [{ input: 'modified' }, 'released'],
    [{ output: 'filtered' }, 'securityFilter'],
    [{ output: 'modified' }, 'securityFilter'],
    [{ input: 'modified', output: 'modified' }, 'securityFilter'],
  ]) {
    const card = render({ outcome: 'released', parameterStatus });
    assert.ok(card.includes('data-outcome="' + state + '"'));
    assert.match(card, state === 'released' ? /已放行/ : /安全过滤/);
    assert.doesNotMatch(card, /部分过滤|修改输入|修改输出|输入参数|输出参数|过滤 .*条/);
  }
  const blocked = render({ outcome: 'released', parameterStatus: { input: 'modified', output: 'blocked' } });
  assert.match(blocked, /data-outcome="blocked".*全部过滤/);
});
