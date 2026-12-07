import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { JSDOM } from 'jsdom';

const dom = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://127.0.0.1:10173/' });
for (const [key, value] of Object.entries({
  window: dom.window,
  document: dom.window.document,
  HTMLElement: dom.window.HTMLElement,
  SVGElement: dom.window.SVGElement,
  Node: dom.window.Node,
  IS_REACT_ACT_ENVIRONMENT: true,
})) {
  Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
}

const { act, createElement } = await import('react');
const { createRoot } = await import('react-dom/client');
const {
  RSI_BUTTON_DISABLED_TOOLTIP,
  RsiConversationButton,
} = await import('../node_modules/.cache/rsi-handoff/RsiConversationButton.mjs');

async function mountButton(props) {
  const container = document.createElement('div');
  document.body.append(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(createElement(RsiConversationButton, props));
  });
  return {
    container,
    get button() {
      return container.querySelector('[data-testid="chat-panel-header-rsi-optimize"]');
    },
    async unmount() {
      await act(async () => root.unmount());
      container.remove();
    },
  };
}

test('RsiConversationButton enables click and shows default tooltip when not processing', async () => {
  let clicks = 0;
  const view = await mountButton({
    pluginId: 'flash-rsi-lab',
    pluginTitle: 'FinRSI',
    disabled: false,
    onClick: () => { clicks += 1; },
  });
  try {
    assert.ok(view.button);
    assert.equal(view.button.disabled, false);
    assert.equal(view.button.getAttribute('title'), '使用 FinRSI 优化当前对话的技能插件');
    await act(async () => { view.button.click(); });
    assert.equal(clicks, 1);
  } finally {
    await view.unmount();
  }
});

test('RsiConversationButton disables click and shows wait tooltip while assistant is generating', async () => {
  let clicks = 0;
  const view = await mountButton({
    pluginId: 'flash-rsi-lab',
    pluginTitle: 'FinRSI',
    disabled: true,
    onClick: () => { clicks += 1; },
  });
  try {
    assert.ok(view.button);
    assert.equal(RSI_BUTTON_DISABLED_TOOLTIP, '请等待当前回复完成后再发起优化');
    assert.equal(view.button.disabled, true);
    assert.equal(view.button.getAttribute('title'), '请等待当前回复完成后再发起优化');
    await act(async () => { view.button.click(); });
    assert.equal(clicks, 0);
  } finally {
    await view.unmount();
  }
});

test('ChatPanel forwards disabled={isProcessing} to RsiConversationButton and App handles flashrsi:open-new-chat', () => {
  const chatPanelPath = path.resolve(import.meta.dirname, '../src/components/ChatPanel/index.tsx');
  const chatPanelSrc = fs.readFileSync(chatPanelPath, 'utf8');
  assert.match(
    chatPanelSrc,
    /<RsiConversationButton[\s\S]*?disabled=\{isProcessing\}[\s\S]*?\/>/,
    'ChatPanel must pass disabled={isProcessing} to RsiConversationButton',
  );

  const appPath = path.resolve(import.meta.dirname, '../src/App.tsx');
  const appSrc = fs.readFileSync(appPath, 'utf8');
  assert.match(
    appSrc,
    /parseFlashRsiOpenNewChatMessage/,
    'App.tsx must validate postMessage via parseFlashRsiOpenNewChatMessage',
  );
  assert.match(
    appSrc,
    /window\.addEventListener\(['"]message['"]/,
    'App.tsx must listen to window message events for FlashRSI new chat handoff',
  );
});
