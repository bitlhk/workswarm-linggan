import assert from 'node:assert/strict';
import test from 'node:test';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';

const dom = new JSDOM('<div id="root"></div>', { url: 'http://localhost' });
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
dom.window.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
dom.window.HTMLDialogElement.prototype.close = function () { this.open = false; };
const { default: React, act } = await import('react');
const { createRoot } = await import('react-dom/client');
const calls = [];
globalThis.rsiJudgeRequest = async (method, params) => {
  calls.push({ method, params });
  if (method === 'rsi.dataset.validate') return { valid: true, sample_count: 1, errors: [] };
  if (method === 'rsi.task.list') return { tasks: [] };
  return { task_id: 'probe', status: 'CREATED' };
};
const dialogCreateParams = [];
globalThis.rsiDialogCreateParams = dialogCreateParams;
globalThis.pendingMcp = ['prices'];
const mocks = {
  '../../../services/pluginPackagesApi': `
    const installed = {
      id: 'hub-asset', runtimePackageName: 'finance', installed: true, displayName: { en: 'Finance' },
      skills: [], tools: [], rails: [], mcps: [{ id: 'prices' }],
    };
    export const pluginPackagesApi = {
      list: async () => [installed, { ...installed, installed: false, id: 'other' }],
      show: async id => ({ ...installed, id, pendingConnectors: globalThis.pendingMcp,
        connectionState: globalThis.pendingMcp.length ? 'disconnected' : 'connected' }),
    };
  `,
  '../../../components/ConnectorMarket/usePendingConnectorFlow': `
    export const PendingConnectorModals = () => null;
    export const usePendingConnectorFlow = done => ({
      active: false, start: names => { globalThis.pendingMcp = []; done(); },
    });
  `,
  '../rsiApi': `
    export const rsiDatasetValidate = async () => ({ valid: true, sample_count: 1, errors: [] });
    export const rsiTaskCreate = async params => {
      globalThis.rsiDialogCreateParams.push(params);
      return { task_id: 'probe', status: 'CREATED' };
    };
    export const rsiTaskList = async () => [];
    export const rsiTrainingStart = async () => ({ status: 'RUNNING' });
  `,
  '../../services/webClient': 'export const webRequest = (method, params) => globalThis.rsiJudgeRequest(method, params);',
  'react-i18next': "export const useTranslation = () => ({ t: key => key, i18n: { language: 'en' } });",
  '../../../stores/sessionStore': "export const useSessionStore = selector => selector({ availableModels: [{ model_name: 'test-model' }] });",
  '../../../components/ModelProviderIcon': 'export const ModelProviderIcon = () => null;',
  '../../../features/workspace/localFilePicker': "export const selectLocalFiles = async () => ({ ok: true, files: [{ path: '/fixtures/cases.json' }] });",
  '../../../features/workspace/projectDirectoryPicker': 'export const selectProjectDirectory = async () => ({ ok: false });',
};
await build({
  entryPoints: ['src/features/rsi/components/CreateExperimentDialog.tsx', 'src/features/rsi/rsiApi.ts'],
  outdir: 'node_modules/.cache/rsi-judge-selection', outbase: 'src/features/rsi', outExtension: { '.js': '.mjs' },
  bundle: true, platform: 'node', format: 'esm', packages: 'external', jsx: 'automatic',
  define: { 'import.meta.env.DEV': 'false' },
  plugins: [{ name: 'test-boundaries', setup(builder) {
    builder.onResolve({ filter: /components\/ui$/ }, () => ({ path: 'ui', namespace: 'ui' }));
    builder.onLoad({ filter: /.*/, namespace: 'ui' }, () => ({
      resolveDir: process.cwd(),
      contents: "export * from './src/components/ui/Select/Select'; export * from './src/components/ui/Input/Input';",
    }));
    builder.onResolve({ filter: /.*/ }, args => args.path in mocks ? { path: args.path, namespace: 'mock' } : undefined);
    builder.onLoad({ filter: /.*/, namespace: 'mock' }, args => ({ contents: mocks[args.path] }));
    builder.onResolve({ filter: /\.svg\?react$/ }, () => ({ path: 'icon', namespace: 'icon' }));
    builder.onLoad({ filter: /.*/, namespace: 'icon' }, () => ({ contents: 'export default () => null;' }));
  } }],
});
const { CreateExperimentDialog } = await import('../node_modules/.cache/rsi-judge-selection/components/CreateExperimentDialog.mjs');
const { rsiTaskCreate } = await import('../node_modules/.cache/rsi-judge-selection/rsiApi.mjs');

test('Agent selection reaches task.create with the current Harness default', async () => {
  const root = createRoot(document.getElementById('root'));
  try {
    await act(async () => root.render(React.createElement(CreateExperimentDialog, {
      open: true, onClose() {}, onCreated() {},
    })));
    const selection = document.querySelector('[aria-label="rsi.createDialog.evaluationMethodLabel"]');
    assert.equal(selection.textContent.trim(), 'rsi.createDialog.evaluationMethodAgent');
    await act(async () => selection.click());
    const options = document.getElementById(selection.getAttribute('aria-controls')).querySelectorAll('[role="option"]');
    assert.equal(options[1].disabled, true);
    await act(async () => options[0].click());
    await act(async () => {
      const name = document.querySelector('[placeholder="rsi.createDialog.namePlaceholder"]');
      Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype, 'value').set.call(name, 'Judge probe');
      name.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    });
    for (const trigger of document.querySelectorAll('[aria-label="rsi.createDialog.modelPlaceholder"]')) {
      await act(async () => trigger.click());
      await act(async () => document.getElementById(trigger.getAttribute('aria-controls')).querySelector('[role="option"]').click());
    }
    await act(async () => document.querySelector('.rsi-create-dialog__path-btn').click());
    await act(async () => document.querySelector('.rsi-create-dialog__submit').click());
    assert.ok(document.querySelector('[aria-label="rsi.createDialog.pluginLabel"]'));
    const request = dialogCreateParams.at(-1);
    assert.ok(request, 'form validation must complete before submitting');
    assert.equal(request.package_id, undefined);
    assert.equal(request.evaluation_method, 'llm_as_judge');
    assert.equal(request.input_file, '/fixtures/cases.json');
    assert.deepEqual(request.model_refs, { optimizer: 'test-model', tester: 'test-model' });
  } finally {
    await act(async () => root.unmount());
  }
});

test('only installed plugins are offered and a pending MCP blocks submission until connected', async () => {
  const root = createRoot(document.getElementById('root'));
  try {
    await act(async () => root.render(React.createElement(CreateExperimentDialog, {
      open: true, onClose() {}, onCreated() {},
    })));
    const click = async selector => act(async () => document.querySelector(selector).click());
    const hostNotice = () => document.querySelector('[data-testid="rsi-host-tools-notice"]').textContent;
    assert.equal(hostNotice(), 'rsi.createDialog.hostToolsNotice');
    await click('[data-testid="rsi-plugin-select"]');
    assert.equal(document.querySelector('[data-variant="other"]'), null);
    await click('[data-variant="hub-asset"]');
    assert.equal(hostNotice(), 'rsi.createDialog.hostToolsNotice');
    const submit = document.querySelector('[data-testid="rsi-create-submit"]');
    assert.equal(submit.disabled, true);
    await click('[data-testid="rsi-plugin-connect"]');
    assert.equal(submit.disabled, true);
    await click('[data-testid="rsi-plugin-mcp-consent"]');
    assert.equal(submit.disabled, false);
    assert.match(document.querySelector('[data-testid="rsi-plugin-mcps"]').textContent, /prices/);
    await act(async () => {
      const name = document.querySelector('[placeholder="rsi.createDialog.namePlaceholder"]');
      Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype, 'value').set.call(name, 'Plugin probe');
      name.dispatchEvent(new dom.window.Event('input', { bubbles: true }));
    });
    for (const trigger of document.querySelectorAll('[aria-label="rsi.createDialog.modelPlaceholder"]')) {
      await act(async () => trigger.click());
      await act(async () => document.getElementById(trigger.getAttribute('aria-controls')).querySelector('[role="option"]').click());
    }
    await click('.rsi-create-dialog__path-btn');
    await click('[data-testid="rsi-create-submit"]');
    const request = dialogCreateParams.at(-1);
    assert.equal(request.package_id, 'finance');
    await rsiTaskCreate(request);
    assert.equal(calls.at(-1).params.package_id, 'finance');
  } finally {
    await act(async () => root.unmount());
  }
});

test('script and legacy callers keep their grading route; artifact requests get no harness field', async () => {
  const base = { name: 'probe', scenario: 'HARNESS', input_file: '/fixtures/cases.json', model_refs: {} };
  for (const method of ['script_based', undefined]) {
    await rsiTaskCreate({ ...base, evaluation_method: method });
    assert.equal(calls.at(-1).params.evaluation_method, method);
  }
  await rsiTaskCreate({ ...base, package_id: 'ignored', scenario: 'ARTIFACT', artifact_type: 'PAPER', evaluation_method: 'llm_as_judge' });
  assert.equal(Object.hasOwn(calls.at(-1).params, 'package_id'), false);
  assert.equal(Object.hasOwn(calls.at(-1).params, 'evaluation_method'), false);
});

test.after(() => {
  dom.window.close();
  delete globalThis.rsiJudgeRequest;
  delete globalThis.rsiDialogCreateParams;
  delete globalThis.pendingMcp;
  delete globalThis.IS_REACT_ACT_ENVIRONMENT;
  delete globalThis.window;
  delete globalThis.document;
});
