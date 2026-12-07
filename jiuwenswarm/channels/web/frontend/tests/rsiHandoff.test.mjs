import test from 'node:test';
import assert from 'node:assert/strict';

import {
  FLASH_RSI_OPEN_NEW_CHAT_MESSAGE_TYPE,
  FLASH_RSI_PLUGIN_ID,
  GEAR_RSI_PLUGIN_ID,
  applyApplicationPluginQueryOverride,
  buildRsiPluginEntryUrl,
  filterSidebarApplicationPlugins,
  isTrustedFlashRsiMessageOrigin,
  parseFlashRsiOpenNewChatMessage,
  resolveExpectedPluginOrigin,
  resolvePreferredRsiPlugin,
} from '../node_modules/.cache/rsi-handoff/rsiHandoff.mjs';

const flashPlugin = {
  plugin_id: FLASH_RSI_PLUGIN_ID,
  plugin_version: '0.2.0',
  id: 'flash-rsi-lab-workbench',
  nav_key: 'app:flash-rsi-lab',
  title: 'FlashRSI',
  render_mode: 'iframe',
  entry_url: '/api/application-plugins/flash-rsi-lab/assets/index.html',
  position: 120,
};

const gearPlugin = {
  plugin_id: GEAR_RSI_PLUGIN_ID,
  plugin_version: '0.1.0',
  id: 'gear-rsi-lab-workbench',
  nav_key: 'app:gear-rsi-lab',
  title: 'Gear RSI',
  render_mode: 'iframe',
  entry_url: '/api/application-plugins/gear-rsi-lab/assets/index.html',
  position: 125,
};

const otherPlugin = {
  plugin_id: 'other-app',
  plugin_version: '0.1.0',
  id: 'other-app-main',
  nav_key: 'app:other-app',
  title: 'Other',
  render_mode: 'iframe',
  entry_url: '/api/application-plugins/other-app/assets/index.html',
  position: 130,
};

test('filterSidebarApplicationPlugins allows flash-rsi-lab in enterprise edition while hiding others', () => {
  const all = [flashPlugin, gearPlugin, otherPlugin];
  const ent = filterSidebarApplicationPlugins(all, true);
  assert.deepEqual(ent.map((p) => p.plugin_id), [FLASH_RSI_PLUGIN_ID]);
  const personal = filterSidebarApplicationPlugins(all, false);
  assert.deepEqual(personal.map((p) => p.plugin_id), [FLASH_RSI_PLUGIN_ID, GEAR_RSI_PLUGIN_ID, 'other-app']);
});

test('resolvePreferredRsiPlugin prefers flash-rsi-lab and coexists with gear-rsi-lab', () => {
  assert.equal(resolvePreferredRsiPlugin([gearPlugin, flashPlugin])?.plugin_id, FLASH_RSI_PLUGIN_ID);
  assert.equal(resolvePreferredRsiPlugin([gearPlugin, otherPlugin])?.plugin_id, GEAR_RSI_PLUGIN_ID);
  assert.equal(resolvePreferredRsiPlugin([otherPlugin]), null);
});

test('buildRsiPluginEntryUrl appends ?source_session=...#/new for flash-rsi-lab and ?session_id=...#/new for gear-rsi-lab', () => {
  const flashUrl = buildRsiPluginEntryUrl(flashPlugin, 'web_sess_123', 1700000000000);
  assert.equal(
    flashUrl,
    '/api/application-plugins/flash-rsi-lab/assets/index.html?source_session=web_sess_123&source=chat&ts=1700000000000#/new',
  );
  const gearUrl = buildRsiPluginEntryUrl(gearPlugin, 'web_sess_123', 1700000000000);
  assert.equal(
    gearUrl,
    '/api/application-plugins/gear-rsi-lab/assets/index.html?session_id=web_sess_123&source=chat&ts=1700000000000#/new',
  );
});

test('applyApplicationPluginQueryOverride overrides entry_url only for matching plugin_id', () => {
  const overridden = applyApplicationPluginQueryOverride(flashPlugin, {
    [FLASH_RSI_PLUGIN_ID]: '/custom?source_session=abc#/new',
  });
  assert.equal(overridden.entry_url, '/custom?source_session=abc#/new');
  assert.equal(applyApplicationPluginQueryOverride(gearPlugin, {
    [FLASH_RSI_PLUGIN_ID]: '/custom?source_session=abc#/new',
  }).entry_url, gearPlugin.entry_url);
});

test('resolveExpectedPluginOrigin resolves relative and absolute entry URLs safely', () => {
  assert.equal(
    resolveExpectedPluginOrigin(
      '/api/application-plugins/flash-rsi-lab/assets/index.html',
      'http://127.0.0.1:10173',
    ),
    'http://127.0.0.1:10173',
  );
  assert.equal(
    resolveExpectedPluginOrigin(
      'http://127.0.0.1:19000/api/application-plugins/flash-rsi-lab/assets/index.html',
      'http://localhost:5173',
    ),
    'http://127.0.0.1:19000',
  );
  assert.equal(
    resolveExpectedPluginOrigin(
      '/api/application-plugins/flash-rsi-lab/assets/index.html',
      'null',
    ),
    null,
  );
  assert.equal(resolveExpectedPluginOrigin('', 'http://127.0.0.1:10173'), null);
});

test('isTrustedFlashRsiMessageOrigin allows same-origin and local loopback origins only', () => {
  // Same-origin HTTP & HTTPS
  assert.equal(
    isTrustedFlashRsiMessageOrigin({
      eventOrigin: 'http://127.0.0.1:10173',
      hostOrigin: 'http://127.0.0.1:10173',
    }),
    true,
  );
  assert.equal(
    isTrustedFlashRsiMessageOrigin({
      eventOrigin: 'https://workswarm.example.com',
      hostOrigin: 'https://workswarm.example.com',
    }),
    true,
  );

  // Cross-port / cross-loopback when host is local loopback or Electron file:
  assert.equal(
    isTrustedFlashRsiMessageOrigin({
      eventOrigin: 'http://127.0.0.1:19000',
      hostOrigin: 'http://localhost:5173',
    }),
    true,
  );
  assert.equal(
    isTrustedFlashRsiMessageOrigin({
      eventOrigin: 'http://[::1]:10173',
      hostOrigin: 'http://127.0.0.1:10173',
    }),
    true,
  );
  assert.equal(
    isTrustedFlashRsiMessageOrigin({
      eventOrigin: 'http://127.0.0.1:19000',
      hostOrigin: 'null',
      hostProtocol: 'file:',
    }),
    true,
  );

  // Explicit expectedPluginOrigin match
  assert.equal(
    isTrustedFlashRsiMessageOrigin({
      eventOrigin: 'https://plugin.example.com',
      hostOrigin: 'https://workswarm.example.com',
      expectedPluginOrigin: 'https://plugin.example.com',
    }),
    true,
  );
});

test('isTrustedFlashRsiMessageOrigin rejects opaque, remote, spoofed, and non-http origins', () => {
  const rejectedCases = [
    { eventOrigin: 'null', hostOrigin: 'http://127.0.0.1:10173' },
    { eventOrigin: 'null', hostOrigin: 'null', hostProtocol: 'file:' },
    { eventOrigin: '', hostOrigin: 'http://127.0.0.1:10173' },
    { eventOrigin: 'file://', hostOrigin: 'null', hostProtocol: 'file:' },
    { eventOrigin: 'javascript:alert(1)', hostOrigin: 'http://127.0.0.1:10173' },
    { eventOrigin: 'data:text/html,hi', hostOrigin: 'http://127.0.0.1:10173' },
    { eventOrigin: 'https://evil.example.com', hostOrigin: 'http://127.0.0.1:10173' },
    { eventOrigin: 'https://evil.example.com', hostOrigin: 'https://workswarm.example.com' },
    { eventOrigin: 'http://127.0.0.1.evil.com', hostOrigin: 'http://127.0.0.1:10173' },
    { eventOrigin: 'http://localhost.evil.com', hostOrigin: 'http://localhost:10173' },
    { eventOrigin: 'http://evil-localhost:10173', hostOrigin: 'http://localhost:10173' },
    // Remote host must not trust arbitrary loopback unless expectedPluginOrigin matches
    { eventOrigin: 'http://127.0.0.1:19000', hostOrigin: 'https://workswarm.example.com' },
  ];

  for (const params of rejectedCases) {
    assert.equal(
      isTrustedFlashRsiMessageOrigin(params),
      false,
      `expected reject for ${JSON.stringify(params)}`,
    );
  }
});

test('parseFlashRsiOpenNewChatMessage validates type, origin, and iframe source', () => {
  const fakeIframeWindow = {};
  const otherWindow = {};

  assert.equal(FLASH_RSI_OPEN_NEW_CHAT_MESSAGE_TYPE, 'flashrsi:open-new-chat');

  // Valid message with matching source & origin
  const parsed = parseFlashRsiOpenNewChatMessage(
    {
      origin: 'http://127.0.0.1:10173',
      source: fakeIframeWindow,
      data: {
        type: 'flashrsi:open-new-chat',
        pluginId: ' bank-manager-assistant ',
        version: ' 0.1.3 ',
      },
    },
    {
      hostOrigin: 'http://127.0.0.1:10173',
      expectedSource: fakeIframeWindow,
    },
  );
  assert.deepEqual(parsed, {
    type: 'flashrsi:open-new-chat',
    pluginId: 'bank-manager-assistant',
    version: '0.1.3',
  });

  // Minimal valid payload (optional pluginId / version omitted)
  assert.deepEqual(
    parseFlashRsiOpenNewChatMessage(
      {
        origin: 'http://127.0.0.1:10173',
        source: fakeIframeWindow,
        data: { type: 'flashrsi:open-new-chat' },
      },
      {
        hostOrigin: 'http://127.0.0.1:10173',
        expectedSource: fakeIframeWindow,
      },
    ),
    { type: 'flashrsi:open-new-chat' },
  );

  // Rejects mismatched source window
  assert.equal(
    parseFlashRsiOpenNewChatMessage(
      {
        origin: 'http://127.0.0.1:10173',
        source: otherWindow,
        data: { type: 'flashrsi:open-new-chat' },
      },
      {
        hostOrigin: 'http://127.0.0.1:10173',
        expectedSource: fakeIframeWindow,
      },
    ),
    null,
  );

  // Rejects null expectedSource when source check is enforced
  assert.equal(
    parseFlashRsiOpenNewChatMessage(
      {
        origin: 'http://127.0.0.1:10173',
        source: fakeIframeWindow,
        data: { type: 'flashrsi:open-new-chat' },
      },
      {
        hostOrigin: 'http://127.0.0.1:10173',
        expectedSource: null,
      },
    ),
    null,
  );

  // Rejects untrusted origin
  assert.equal(
    parseFlashRsiOpenNewChatMessage(
      {
        origin: 'https://evil.example.com',
        source: fakeIframeWindow,
        data: { type: 'flashrsi:open-new-chat' },
      },
      {
        hostOrigin: 'http://127.0.0.1:10173',
        expectedSource: fakeIframeWindow,
      },
    ),
    null,
  );

  // Rejects unrelated or malformed payloads
  for (const badData of [null, undefined, 'flashrsi:open-new-chat', [], { type: 'other:event' }, {}]) {
    assert.equal(
      parseFlashRsiOpenNewChatMessage(
        {
          origin: 'http://127.0.0.1:10173',
          source: fakeIframeWindow,
          data: badData,
        },
        {
          hostOrigin: 'http://127.0.0.1:10173',
          expectedSource: fakeIframeWindow,
        },
      ),
      null,
    );
  }
});
