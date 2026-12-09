import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mkdir } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';
import React, { act, useRef } from 'react';
import { createRoot } from 'react-dom/client';

const output = new URL('../node_modules/.cache/welcome-bubble/useResponsive.mjs', import.meta.url);
await mkdir(new URL('.', output), { recursive: true });
await build({
  entryPoints: ['src/hooks/useResponsive.ts'], bundle: true, packages: 'external',
  platform: 'node', format: 'esm', outfile: fileURLToPath(output),
});
const { useWelcomeBubblePosition } = await import(output.href);

test('bubble stays below the viewport edge as welcome content and window size change', async () => {
  const dom = new JSDOM('<div id="root"></div>');
  const saved = new Map();
  const install = (name, value) => {
    saved.set(name, Object.getOwnPropertyDescriptor(globalThis, name));
    Object.defineProperty(globalThis, name, { configurable: true, writable: true, value });
  };
  let composerTop = 300;
  let width = 1200;
  let resize;
  const observed = new Set();
  let disconnected = false;
  install('window', dom.window);
  install('document', dom.window.document);
  install('IS_REACT_ACT_ENVIRONMENT', true);
  install('requestAnimationFrame', callback => { callback(); return 1; });
  install('cancelAnimationFrame', () => {});
  install('ResizeObserver', class {
    constructor(callback) { resize = callback; }
    observe(element) { observed.add(element); }
    disconnect() { disconnected = true; }
  });
  Object.defineProperty(dom.window.HTMLElement.prototype, 'offsetWidth', { get: () => width });
  Object.defineProperty(dom.window.HTMLElement.prototype, 'offsetParent', { get() { return this.parentElement; } });
  dom.window.HTMLElement.prototype.getBoundingClientRect = function () {
    return { top: this.classList.contains('composer') ? composerTop : 0 };
  };
  function Fixture() {
    const panelRef = useRef(null);
    const bubbleRef = useRef(null);
    useWelcomeBubblePosition({ panelRef, bubbleRef, active: true });
    return React.createElement('div', { ref: panelRef },
      React.createElement('div', { className: 'chat-scroll' },
        React.createElement('div', { className: 'chat-welcome' },
          React.createElement('div', { className: 'composer' },
            React.createElement('div', { ref: bubbleRef, id: 'bubble' })),
          React.createElement('div', { className: 'chat-suggestions' }))));
  }
  const root = createRoot(document.getElementById('root'));
  try {
    await act(async () => root.render(React.createElement(Fixture)));
    const bubble = document.getElementById('bubble');
    assert.equal(bubble.style.top, '-155px');
    assert.equal(bubble.style.right, '-114px');
    composerTop = 100;
    width = 850;
    await act(async () => resize());
    assert.equal(composerTop + Number.parseFloat(bubble.style.top), 12);
    assert.equal(bubble.style.right, '-10px');
    assert.ok(observed.has(document.querySelector('.chat-suggestions')));
    composerTop = 350;
    await act(async () => resize());
    assert.equal(bubble.style.top, '-155px');
  } finally {
    await act(async () => root.unmount());
    assert.equal(disconnected, true);
    dom.window.close();
    for (const [name, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, name, descriptor);
      else delete globalThis[name];
    }
  }
});
