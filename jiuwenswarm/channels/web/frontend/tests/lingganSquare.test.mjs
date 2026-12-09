import assert from 'node:assert/strict';
import test from 'node:test';
import { build } from 'esbuild';
import { act, createElement } from 'react';
import { createRoot } from 'react-dom/client';
import { JSDOM } from 'jsdom';
const dom = new JSDOM('<div id="root"></div>');
globalThis.window = dom.window;
globalThis.document = dom.window.document;
dom.window.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
dom.window.HTMLDialogElement.prototype.close = function () { this.open = false; };
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
globalThis.squareTranslate = (key, params) => key === 'connectorMarket.linggan.author' ? `作者：${params.author}` : key;
await build({
  entryPoints: ['src/components/ConnectorMarket/LingganSquare.tsx'],
  outfile: 'node_modules/.cache/linggan-square-test.mjs',
  bundle: true, platform: 'node', format: 'esm', packages: 'external', jsx: 'automatic', loader: {'.css': 'empty'},
  plugins: [{ name: 'square-boundaries', setup(builder) {
    const mocks = {
      '../../services/pluginPackagesApi': 'export const pluginPackagesApi = globalThis.squareApi;',
      '../../stores/pluginPackageStore': `import {create} from 'zustand';
        export const usePluginPackageStore = create(() => globalThis.squareState);
        globalThis.squareStore = usePluginPackageStore;`,
      'react-i18next': 'export const useTranslation = () => ({t: globalThis.squareTranslate});',
    };
    builder.onResolve({filter: /.*/}, (args) => mocks[args.path] ? {path: args.path, namespace:'mock'} : undefined);
    builder.onLoad({filter: /.*/, namespace:'mock'}, (args) => ({contents:mocks[args.path], loader:'js', resolveDir:process.cwd()}));
  }}],
});
const pkg = {name:'@studio/workswarm-wealth',version:'1.2.3',description:'Wealth assistant'};
let calls = [];
let loadFails = false;
let installFails = false;
let holdImport;
let listed = [pkg];
globalThis.squareApi = {
  listLinggan: async () => { if (loadFails) throw new Error('offline'); return listed; },
  importLocal: async (params) => { calls.push(params); if (holdImport) await holdImport; return {id:'wealth'}; },
};
globalThis.squareState = {
  installed:{}, installingIds:{}, installPendingMap:{}, replacement:null, error:null,
  install: async (id, options) => {
    calls.push(options ? {install:id, options} : {install:id});
    if (installFails) globalThis.squareStore.setState({error:'Installation failed'});
    else {
      if (options) listed = [{ ...pkg, local: {
        id, installed:true, version:options.linggan_version, connection_state:'connected', update_available:false,
      } }];
      globalThis.squareStore.setState({installed:{[id]:true}});
    }
  },
  loadList: async () => {},
};
const {LingganSquare} = await import('../node_modules/.cache/linggan-square-test.mjs');
let root;
let openedDetails = [];
async function renderSquare(query = '', course = 'all') {
  await act(async () => root.render(createElement(LingganSquare,{query,course,onOpenPluginDetail:(id)=>openedDetails.push(id)})));
}
async function mount(query = '', course = 'all') {
  calls=[];
  openedDetails=[];
  globalThis.squareStore.setState({installed:{},error:null});
  root=createRoot(document.getElementById('root'));
  await renderSquare(query, course);
}
const button = () => document.querySelector('[data-testid="connector-market-linggan-install"]');
test('displays metadata and installs the exact displayed version', async () => {
  await mount();
  assert.match(document.body.textContent, /Wealth assistant/);
  assert.equal(document.querySelector('.entity-header__title').textContent, 'workswarm-wealth');
  assert.deepEqual([...document.querySelectorAll('.entity-header__tags > [data-testid="entity-header-tag"]')]
    .map(tag => tag.textContent), ['connectorMarket.linggan.latestVersion']);
  assert.equal(document.querySelector('[data-testid="connector-market-linggan-author"]'), null);
  await act(async () => button().click());
  assert.deepEqual(calls,[{path:'npm:linggan:@studio/workswarm-wealth@1.2.3'},{install:'wealth'}]);
  assert.match(button().textContent,/installed/);
  await act(async () => root.unmount());
});
test('failed install stays retryable without reimporting', async () => {
  installFails=true;
  await mount();
  await act(async () => button().click());
  assert.match(document.querySelector('[role="alert"]').textContent,/Installation failed/);
  assert.doesNotMatch(button().textContent,/installed/);
  installFails=false;
  await act(async () => button().click());
  assert.equal(calls.filter((item)=>item.path).length,1);
  assert.match(button().textContent,/installed/);
  await act(async () => root.unmount());
});
test('registry failure is distinct from empty results and refresh retries', async () => {
  loadFails=true;
  await mount();
  assert.match(document.querySelector('[role="alert"]').textContent,/loadFailed/);
  assert.equal(document.querySelector('[data-testid="connector-market-linggan-empty"]'),null);
  loadFails=false;
  await act(async () => document.querySelector('[data-testid="connector-market-linggan-refresh"]').click());
  assert.ok(button());
  await act(async () => root.unmount());
});
test('search filters without downloading', async () => {
  await mount('absent');
  assert.ok(document.querySelector('[data-testid="connector-market-linggan-empty"]'));
  assert.deepEqual(calls,[]);
  await act(async () => root.unmount());
});
test('repeated clicks cannot start duplicate downloads', async () => {
  let release;
  holdImport=new Promise((resolve)=>{release=resolve;});
  await mount();
  await act(async () => {button().click();button().click();});
  assert.equal(calls.length,1);
  assert.equal(button().disabled,true);
  await act(async () => {release();await holdImport;});
  holdImport=undefined;
  await act(async () => root.unmount());
});

test('persisted local install supplies the exact update after reopening', async () => {
  listed = [{ ...pkg, local: {
    id:'wealth', installed:true, version:'1.1.0', connection_state:'connected', update_available:true,
  } }];
  await mount();
  assert.equal(button().textContent, 'connectorMarket.linggan.update');
  const filter = document.querySelector('[data-testid="connector-market-linggan-filter"]');
  await act(async () => {
    filter.value = 'updatable';
    filter.dispatchEvent(new window.Event('change', {bubbles:true}));
  });
  await act(async () => button().click());
  assert.deepEqual(calls, [{install:'wealth', options:{
    linggan_package:pkg.name, linggan_current_version:'1.1.0', linggan_version:'1.2.3',
  }}]);
  assert.deepEqual(openedDetails, []);
  assert.equal(button(), null);
  await act(async () => root.unmount());
  await mount();
  assert.equal(button().textContent, '✓ connectorMarket.linggan.installed');
  assert.equal(button().disabled, true);
  await act(async () => document.querySelector('[data-testid="connector-market-linggan-package"]').click());
  assert.deepEqual(openedDetails, ['wealth']);
  await act(async () => root.unmount());
  listed = [pkg];
});

test('uninstalled card opens metadata without importing or installing', async () => {
  await mount();
  await act(async () => document.querySelector('[data-testid="connector-market-linggan-package"]').click());
  assert.match(document.querySelector('[data-testid="connector-market-linggan-preview"]').textContent, /Wealth assistant/);
  assert.deepEqual(calls, []);
  await act(async () => document.querySelector('[data-testid="connector-market-linggan-preview-close"]').click());
  assert.equal(document.querySelector('[data-testid="connector-market-linggan-preview"]'), null);
  await act(async () => root.unmount());
});

test('display name is searchable and displayed while installation keeps the full package reference', async () => {
  listed = [{...pkg, displayName:' 财富助手 '}];
  try {
    await mount('财富');
    assert.equal(document.querySelector('.entity-header__title').textContent, '财富助手');
    await act(async () => button().click());
    assert.deepEqual(calls, [{path:'npm:linggan:@studio/workswarm-wealth@1.2.3'}, {install:'wealth'}]);
  } finally {
    await act(async () => root.unmount());
    listed = [pkg];
  }
});

test('blank display names fall back to the unscoped package name', async () => {
  listed = [{...pkg, displayName:'  '}];
  try {
    await mount();
    assert.equal(document.querySelector('.entity-header__title').textContent, 'workswarm-wealth');
  } finally {
    await act(async () => root.unmount());
    listed = [pkg];
  }
});

test('course filters include dual labels and keep unlabelled or unknown packages in Other', async () => {
  listed = [
    {...pkg, name:'@studio/base', catalogLabels:['course-baseline']},
    {...pkg, name:'@studio/dev', catalogLabels:['course-development']},
    {...pkg, name:'@studio/both', catalogLabels:['course-baseline','course-development']},
    {...pkg, name:'@studio/unlabelled'},
    {...pkg, name:'@studio/unknown', catalogLabels:['future-label']},
  ];
  const names = () => [...document.querySelectorAll('[data-testid="connector-market-linggan-card"]')]
    .map(card => card.dataset.variant);
  try {
    await mount();
    assert.equal(names().length, 5);
    await act(async () => root.render(createElement(LingganSquare, {
      query: '', onOpenPluginDetail: (id) => openedDetails.push(id),
    })));
    assert.deepEqual(names(), ['@studio/base', '@studio/both']);
    await renderSquare('', 'course-baseline');
    assert.deepEqual(names(), ['@studio/base', '@studio/both']);
    await renderSquare('', 'course-development');
    assert.deepEqual(names(), ['@studio/dev', '@studio/both']);
    await renderSquare('', 'other');
    assert.deepEqual(names(), ['@studio/unlabelled', '@studio/unknown']);
    await renderSquare('', 'all');
    assert.equal(names().length, 5);
    assert.deepEqual(calls, []);
  } finally {
    await act(async () => root.unmount());
    listed = [pkg];
  }
});

test('author is a separate line and no scope tag is displayed', async () => {
  listed = [{...pkg, authorName:' Course Studio ', authorAccountId:' 28 '}];
  try {
    await mount();
    assert.equal(document.querySelector('[data-testid="connector-market-linggan-author"]').textContent, '作者：Course Studio-28');
    const author = document.querySelector('[data-testid="connector-market-linggan-author"]');
    assert.ok(author.closest('.entity-header__meta'));
    assert.equal(author.previousElementSibling.dataset.testid, 'entity-header-tags');
    assert.ok(document.querySelector('.entity-header').compareDocumentPosition(document.querySelector('.page-card__body'))
      & window.Node.DOCUMENT_POSITION_FOLLOWING);
    assert.doesNotMatch(document.querySelector('.entity-header__tags').textContent, /@studio/);
  } finally {
    await act(async () => root.unmount());
    listed = [pkg];
  }
});

test('partial author information does not leave a dangling separator', async () => {
  for (const [authorName, authorAccountId, expected] of [[null,'28','28'], ['Course Studio',null,'Course Studio']]) {
    listed = [{...pkg, authorName, authorAccountId}];
    try {
      await mount();
      assert.equal(document.querySelector('[data-testid="connector-market-linggan-author"]').textContent, `作者：${expected}`);
    } finally {
      await act(async () => root.unmount());
      listed = [pkg];
    }
  }
});
