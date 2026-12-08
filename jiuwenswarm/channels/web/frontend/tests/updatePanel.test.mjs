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
const { UpdatePanel } = await import('../node_modules/.cache/update-panel/index.mjs');
const resources = Object.fromEntries(['zh', 'en'].map(language => [language, {
  translation: JSON.parse(readFileSync(new URL(`../src/i18n/locales/${language}.json`, import.meta.url), 'utf8')),
}]));
await i18n.use(initReactI18next).init({ resources, lng: 'zh', interpolation: { escapeValue: false } });

async function withPanel(status, language, check) {
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  const request = async method => method === 'updater.get_status' ? status : {};
  try {
    await act(async () => {
      await i18n.changeLanguage(language);
      root.render(createElement(UpdatePanel, { isConnected: true, request }));
    });
    await check(container);
  } finally {
    await act(async () => root.unmount());
    container.remove();
  }
}

for (const [language, label] of [['zh', '构建于'], ['en', 'Built on']]) {
  test(`shows the full daily version and a separate build date in ${language}`, async () => {
    await withPanel({ current_version: '0.2.8.dev20261026', current_build_date: '2026-10-26' }, language, container => {
      const version = container.querySelector('[data-testid="update-panel-info-card-value"][data-variant="current_version"]');
      const buildDate = container.querySelector('[data-testid="update-panel-build-date"]');
      assert.equal(version.textContent, '0.2.8.dev20261026');
      assert.match(buildDate.textContent, new RegExp(label));
      assert.equal(buildDate.querySelector('time').dateTime, '2026-10-26');
    });
  });
}

test('older servers and source checkouts omit the build date without extra separators', async () => {
  for (const current_build_date of [undefined, '', null, 42]) {
    await withPanel({ current_version: '0.2.8', current_build_date }, 'zh', container => {
      assert.equal(container.querySelector('[data-testid="update-panel-build-date"]'), null);
      assert.equal(container.querySelector('[data-testid="update-panel-current-build"]').textContent, '0.2.8');
    });
  }
});

test('release notifications keep the packaging date separate from the latest publication time', async () => {
  await withPanel({ current_version: '0.2.7', current_build_date: '2026-10-20' }, 'zh', async container => {
    await act(async () => window.dispatchEvent(new dom.window.CustomEvent('jiuwenswarm:updater-status', {
      detail: {
        current_version: '0.2.7', current_build_date: '2026-10-20',
        latest_version: '0.2.8', published_at: '2026-10-26T08:00:00Z', has_update: true,
      },
    })));
    assert.equal(container.querySelector('[data-testid="update-panel-build-date"] time').dateTime, '2026-10-20');
    assert.equal(container.querySelector('[data-testid="update-panel-info-card-value"][data-variant="latest_version"]').textContent, '0.2.8');
  });
});


test('desktop install stays busy until the original request fails or the app restarts', async t => {
  const downloaded = {
    state: 'downloaded', has_update: true, platform_supported: true,
    downloaded_path: '/updates/WorkSwarm-0.2.10-macos.dmg',
  };
  const installer = t.mock.fn(() => new Promise(resolve => { finishInstall = resolve; }));
  let finishInstall;
  window.pywebview = { api: { install_update: installer } };
  t.after(() => { delete window.pywebview; });
  const installButton = container => container.querySelector('[data-testid="update-panel-install-btn"]');
  const statusLabel = container => container.querySelector('[data-testid="update-panel-info-card-value"][data-variant="state"]');
  const errorBanner = container => container.querySelector('[data-testid="update-panel-error"]');
  const publishDownloaded = () => window.dispatchEvent(new window.CustomEvent('jiuwenswarm:updater-status', {
    detail: downloaded,
  }));

  await withPanel(downloaded, 'zh', async container => {
    await act(async () => {
      installButton(container).click();
      installButton(container).click();
    });
    assert.equal(installer.mock.callCount(), 1);
    assert.deepEqual(installer.mock.calls[0].arguments, [downloaded.downloaded_path]);
    await act(async () => publishDownloaded());
    assert.equal(installButton(container).disabled, true);
    assert.equal(statusLabel(container).textContent, '安装中');
    assert.equal(errorBanner(container), null);
  });

  await withPanel(downloaded, 'zh', async container => {
    assert.equal(installButton(container).disabled, true);
    assert.equal(statusLabel(container).textContent, '安装中');
    await act(async () => finishInstall(false));
    await act(async () => publishDownloaded());
    assert.equal(installButton(container).disabled, false);
    assert.equal(statusLabel(container).textContent, '已下载完成');
    assert.match(errorBanner(container).textContent, /启动更新安装失败/);

    await act(async () => installButton(container).click());
    assert.equal(installer.mock.callCount(), 2);
    await act(async () => finishInstall(true));
    await act(async () => publishDownloaded());
    assert.equal(installButton(container).disabled, true);
    assert.equal(statusLabel(container).textContent, '安装中');
    assert.equal(errorBanner(container), null);
  });
});


test('Linggan releases show independent identity and a GitCode browser link', async () => {
  await withPanel({
    current_version: '0.2.9', release_version: '0.2.9-linggan-0.0.1',
    edition: 'linggan', update_mode: 'browser', state: 'browser_required',
    release_page_url: 'https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan/releases',
  }, 'zh', container => {
    assert.equal(container.querySelector('[data-testid="update-panel-release-version"]').textContent, '0.2.9-linggan-0.0.1');
    const link = container.querySelector('[data-testid="update-panel-gitcode-link"]');
    assert.equal(link.href, 'https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan/releases');
    assert.equal(link.target, '_blank');
    assert.equal(container.querySelector('[data-testid="update-panel-download-btn"]'), null);
    assert.match(container.querySelector('[data-testid="update-panel-browser-hint"]').textContent, /GitCode/);
  });
});

test('Linggan browser updates reject an unexpected download host', async () => {
  await withPanel({
    edition: 'linggan', update_mode: 'browser', release_page_url: 'https://example.test/releases',
  }, 'en', container => {
    assert.equal(container.querySelector('[data-testid="update-panel-gitcode-link"]'), null);
  });
});


test('desktop release link opens the system browser through the existing bridge', async () => {
  let opened;
  window.pywebview = { api: { open_app_link: async url => { opened = url; return true; } } };
  try {
    await withPanel({
      edition: 'linggan', update_mode: 'browser',
      release_page_url: 'https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan/releases',
    }, 'en', async container => {
      await act(async () => container.querySelector('[data-testid="update-panel-gitcode-link"]').click());
      assert.equal(opened, 'https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan/releases');
    });
  } finally {
    delete window.pywebview;
  }
});


test('an unavailable latest release keeps the browser entry without claiming up to date', async () => {
  await withPanel({
    edition: 'linggan', update_mode: 'browser', state: 'no_release',
    release_page_url: 'https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan/releases',
  }, 'en', container => {
    assert.match(container.querySelector('[data-testid="update-panel-browser-hint"]').textContent, /cannot be retrieved automatically/);
    assert.match(container.querySelector('[data-testid="update-panel-latest-release"]').textContent, /View on GitCode/);
    assert.ok(container.querySelector('[data-testid="update-panel-gitcode-link"]'));
  });
});


test('Linggan failures keep neutral guidance and only the GitCode action', async () => {
  for (const state of ['browser_required', 'check_unavailable', 'error']) {
    await withPanel({
      edition: 'linggan', update_mode: 'browser', state,
      upstream_version: '0.2.9', edition_version: '0.0.1',
      retry_at: Date.now() / 1000 + 60,
      error: 'HTTP 429 p_repoRobot', latest_version: '0.2.9-linggan-0.0.1',
      release_page_url: 'https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan/releases',
    }, 'zh', container => {
      assert.equal(container.querySelector('[data-testid="update-panel-release-version"]').textContent, '0.2.9 · 灵感版 0.0.1');
      assert.match(container.querySelector('[data-testid="update-panel-latest-release"]').textContent, /请到 GitCode 查看/);
      assert.equal(container.querySelector('[data-testid="update-panel-error"]'), null);
      assert.doesNotMatch(container.textContent, /p_repoRobot|无权限/);
      assert.equal(container.querySelector('[data-testid="update-panel-check-btn"]'), null);
      assert.equal(container.querySelector('[data-testid="update-panel-gitcode-link"]').textContent.trim(), '登录 GitCode 查看最新包');
    });
  }
});

test('desktop browser failures keep a localized recoverable error', async () => {
  window.pywebview = { api: { open_app_link: async () => false } };
  try {
    await withPanel({ edition: 'linggan', update_mode: 'browser',
      release_page_url: 'https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan/releases',
    }, 'zh', async container => {
      await act(async () => container.querySelector('[data-testid="update-panel-gitcode-link"]').click());
      assert.match(container.querySelector('[data-testid="update-panel-error"]').textContent, /无法打开 GitCode/);
    });
  } finally { delete window.pywebview; }
});


test('a known Linggan release has no manual check or download action', async () => {
  await withPanel({ edition: 'linggan', update_mode: 'browser', state: 'update_available',
    latest_version: '0.2.9-linggan-0.0.2', has_update: true,
    release_page_url: 'https://gitcode.com/hw_finance_cicd/WorkSwarm-linggan/releases',
  }, 'en', container => {
    assert.match(container.querySelector('[data-testid="update-panel-latest-release"]').textContent, /0.2.9-linggan-0.0.2/);
    assert.equal(container.querySelector('[data-testid="update-panel-check-btn"]'), null);
    assert.equal(container.querySelector('[data-testid="update-panel-download-btn"]'), null);
    assert.ok(container.querySelector('[data-testid="update-panel-gitcode-link"]'));
  });
});
