import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { after, test } from 'node:test';
import { JSDOM } from 'jsdom';

const dom = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/' });
for (const [key, value] of Object.entries({
  window: dom.window, document: dom.window.document, navigator: dom.window.navigator,
  IS_REACT_ACT_ENVIRONMENT: true,
})) {
  Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
}
after(() => dom.window.close());
const { act, createElement } = await import('react');
const { createRoot } = await import('react-dom/client');
const { default: i18n } = await import('i18next');
const { initReactI18next } = await import('react-i18next');
const { LingganAccount } = await import('../node_modules/.cache/linggan-account/index.mjs');
const resources = Object.fromEntries(['zh', 'en'].map(language => [language, {
  translation: JSON.parse(readFileSync(new URL(`../src/i18n/locales/${language}.json`, import.meta.url), 'utf8')),
}]));
await i18n.use(initReactI18next).init({ resources, lng: 'zh', interpolation: { escapeValue: false } });

async function withAccount(account, language, check, initial = Promise.resolve(account)) {
  let publish;
  window.jiuwenDesktop = {
    getLingganAccount: () => initial,
    onLingganAccountChange: listener => { publish = listener; return () => { publish = null; }; },
  };
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  try {
    await act(async () => {
      await i18n.changeLanguage(language);
      root.render(createElement(LingganAccount));
    });
    await check(container, next => act(async () => publish(next)));
  } finally {
    await act(async () => root.unmount());
    container.remove();
    delete window.jiuwenDesktop;
  }
}

for (const language of ['zh', 'en']) {
  test(`account ID appears below the name with a full accessible label in ${language}`, async () => {
    await withAccount({ signedIn: true, displayName: 'Example', id: '123456789012345' }, language, container => {
      const trigger = container.querySelector('[data-testid="session-sidebar-linggan-account"]');
      const id = container.querySelector('[data-testid="session-sidebar-linggan-account-id"]');
      assert.equal(id.textContent, 'ID: 123456789012345');
      assert.equal(id.previousElementSibling.textContent, 'Example');
      assert.equal(trigger.title, 'Example · ID: 123456789012345');
      assert.equal(trigger.getAttribute('aria-label'), trigger.title);
    });
  });
}

test('missing IDs and signed-out accounts do not show a stale account ID', async () => {
  for (const account of [
    { signedIn: true, displayName: 'Legacy' },
    { signedIn: true, displayName: 'Missing', id: null },
    { signedIn: false, displayName: null, id: '42' },
  ]) {
    await withAccount(account, 'zh', container => {
      assert.equal(container.querySelector('[data-testid="session-sidebar-linggan-account-id"]'), null);
    });
  }
});

test('account changes replace the ID and signing out removes it', async () => {
  await withAccount({ signedIn: true, displayName: 'First', id: '42' }, 'en', async (container, publish) => {
    await publish({ signedIn: true, displayName: 'Second', id: '84' });
    assert.equal(container.querySelector('[data-testid="session-sidebar-linggan-account-id"]').textContent, 'ID: 84');
    await publish({ signedIn: false, displayName: null, id: null });
    assert.equal(container.querySelector('[data-testid="session-sidebar-linggan-account-id"]'), null);
    assert.doesNotMatch(container.textContent, /First|Second|42|84/);
  });
});

test('a delayed initial snapshot cannot overwrite a newer account event', async () => {
  let finish;
  const initial = new Promise(resolve => { finish = resolve; });
  await withAccount(null, 'en', async (container, publish) => {
    await publish({ signedIn: true, displayName: 'Current', id: '84' });
    await act(async () => finish({ signedIn: true, displayName: 'Old', id: '42' }));
    assert.equal(container.querySelector('[data-testid="session-sidebar-linggan-account-id"]').textContent, 'ID: 84');
    assert.doesNotMatch(container.textContent, /Old|42/);
  }, initial);
});
