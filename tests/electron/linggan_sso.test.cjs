const { test } = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { readConfig, validCookie, createLingganSso } = require('../../jiuwenswarm/channels/desktop/electron/linggan_sso.cjs');

const config = { login: 'https://login.example/', check: 'https://login.example/api/embed/auth-check', origins: 'https://uag.example' };
const goodCookie = { name: 'app_session_id', value: 'synthetic-session', secure: true, httpOnly: true, expirationDate: Date.now() / 1000 + 3600 };

test('non-managed startup preserves explicit SSO configuration', () => {
  assert.equal(readConfig({}), null);
  const result = readConfig({ JIUWENSWARM_SSO_ENABLED: '1' });
  assert.equal(result.login, 'https://www.linggan.top/');
  assert.equal(result.origins, 'https://gateway.linggan.top');
  assert.equal(readConfig({ JIUWENSWARM_SSO_ENABLED: '1', JIUWENSWARM_UAG_ORIGINS: '' }).origins, '');
  for (const origin of ['http://uag.example', 'https://*.example', 'https://uag.example/mcp', 'https://user@uag.example', 'https://uag.example?q=1']) {
    assert.throws(() => readConfig({ JIUWENSWARM_UAG_ORIGINS: origin }));
  }
});

test('managed desktop defaults to the Linggan gateway and organization', () => {
  const result = readConfig({}, { defaultManagedGateway: true });
  assert.deepEqual(result.gateway, { origin: 'https://gateway.linggan.top', tenant: 'linggan' });
  assert.equal(result.login, 'https://www.linggan.top/');
  assert.equal(result.origins, '');
});

test('managed audit config allows independent gateway and organization overrides', () => {
  const result = readConfig({
    JIUWENSWARM_UAG_AUDIT_ORIGIN: 'https://uag.example:8443',
    JIUWENSWARM_UAG_AUDIT_TENANT: 'finance-lab',
    JIUWENSWARM_UAG_ORIGINS: 'https://127.0.0.1:8443',
  });
  assert.deepEqual(result.gateway, { origin: 'https://uag.example:8443', tenant: 'finance-lab' });
  assert.equal(result.origins, '');
  assert.deepEqual(readConfig({ JIUWENSWARM_UAG_AUDIT_TENANT: 'finance-lab' }).gateway,
    { origin: 'https://gateway.linggan.top', tenant: 'finance-lab' });
  assert.deepEqual(readConfig({ JIUWENSWARM_UAG_AUDIT_ORIGIN: 'https://uag.example' }).gateway,
    { origin: 'https://uag.example', tenant: 'linggan' });
  for (const tenant of ['', 'Finance', 'group/team', 'de68909f-a11a-472d-9a88-d7ea5293d216']) {
    assert.throws(() => readConfig({ JIUWENSWARM_UAG_AUDIT_TENANT: tenant }));
  }
  assert.throws(() => readConfig({ JIUWENSWARM_UAG_AUDIT_ORIGIN: 'https://uag.example/mcp' }));
});

test('accept only live secure HttpOnly cookie values', () => {
  assert.ok(validCookie(goodCookie));
  for (const cookie of [
    { ...goodCookie, value: 'bad\r\nheader' },
    { ...goodCookie, value: 'bad;cookie' },
    { ...goodCookie, httpOnly: false },
    { ...goodCookie, secure: false },
    { ...goodCookie, expirationDate: 1 },
    { ...goodCookie, name: 'other' },
  ]) assert.ok(!validCookie(cookie));
});

async function fixture({ config: activeConfig = config, profile } = {}) {
  let cookies = [];
  let issuerStatus = 204;
  let latestWindow;
  let cookieReads = 0;
  const issuerCalls = [];
  const loginSession = new EventEmitter();
  loginSession.cookies = { get: async options => {
    assert.deepEqual(options, { url: activeConfig.check, name: 'app_session_id' });
    cookieReads += 1;
    return cookies;
  } };
  loginSession.setPermissionRequestHandler = () => {};
  loginSession.clearStorageData = async () => { cookies = []; };
  class FakeWindow extends EventEmitter {
    constructor(options) {
      super();
      assert.equal(options.webPreferences.nodeIntegration, false);
      assert.equal(options.webPreferences.sandbox, true);
      assert.equal(options.webPreferences.devTools, false);
      latestWindow = this;
      this.webContents = new EventEmitter();
      this.webContents.setWindowOpenHandler = handler => assert.deepEqual(handler(), { action: 'deny' });
    }
    async loadURL(url) { assert.equal(url, activeConfig.login); }
    close() { this.emit('closed'); }
    focus() {}
  }
  const controller = await createLingganSso({
    BrowserWindow: FakeWindow,
    session: { fromPartition: name => { assert.ok(!name.startsWith('persist:')); return loginSession; } },
    config: activeConfig,
    fetchImpl: async (url, options) => {
      assert.equal(options.redirect, 'error');
      if (url === 'https://www.linggan.top/api/trpc/auth.me' && profile) {
        assert.equal(options.headers.Cookie, 'app_session_id=synthetic-session');
        return profile;
      }
      assert.equal(url, activeConfig.check);
      issuerCalls.push(options.headers.Cookie);
      return { status: issuerStatus };
    },
  });
  const endpoint = controller.environment.JIUWENSWARM_SSO_BRIDGE_URL;
  const auth = `Bearer ${controller.environment.JIUWENSWARM_SSO_BRIDGE_TOKEN}`;
  return {
    controller, issuerCalls,
    setCookies(value) { cookies = value; },
    revoke() { issuerStatus = 401; },
    cancel() { latestWindow.close(); },
    reads() { return cookieReads; },
    get(headers = { Authorization: auth }) { return fetch(endpoint, { headers }); },
    auth,
  };
}

test('real loopback bridge authenticates callers, validates issuer every time, and revokes on logout', async () => {
  const f = await fixture();
  try {
    assert.equal((await f.get({})).status, 403);
    assert.equal((await f.get({ Authorization: f.auth, Origin: 'https://evil.example' })).status, 403);
    assert.equal(f.reads(), 0);
    assert.equal((await f.get()).status, 401);
    f.setCookies([goodCookie]);
    await f.controller.login();
    assert.deepEqual(f.controller.getAccount(), { signedIn: true, displayName: null });
    const response = await f.get();
    assert.equal(response.headers.get('cache-control'), 'no-store');
    assert.deepEqual(await response.json(), { credential: goodCookie.value });
    assert.ok(f.issuerCalls.length >= 2);
    assert.ok(f.issuerCalls.every(cookie => cookie === 'app_session_id=synthetic-session'));
    f.revoke();
    assert.equal((await f.get()).status, 401);
    await f.controller.logout();
    assert.equal((await f.get()).status, 401);
  } finally {
    await f.controller.close();
  }
});

test('official issuer exposes only the display name and clears it on sign out', async () => {
  const f = await fixture({
    config: readConfig({ JIUWENSWARM_SSO_ENABLED: '1' }),
    profile: { ok: true, json: async () => ({ result: { data: { json: { name: ' 张三 ', email: 'private@example.test' } } } }) },
  });
  try {
    f.setCookies([goodCookie]);
    await f.controller.login();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(f.controller.getAccount(), { signedIn: true, displayName: '张三' });
    await f.controller.logout();
    assert.deepEqual(f.controller.getAccount(), { signedIn: false, displayName: null });
  } finally {
    await f.controller.close();
  }
});

test('cancelled login rejects instead of starting an unauthenticated session', async () => {
  const f = await fixture();
  try {
    const login = f.controller.login();
    assert.equal(f.controller.login(), login);
    f.cancel();
    await assert.rejects(login, /cancelled/);
    assert.equal((await f.get()).status, 401);
  } finally {
    await f.controller.close();
  }
});
