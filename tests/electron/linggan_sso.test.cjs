const { test } = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { readConfig, auditEnvironment, validCookie, createLingganSso } = require('../../jiuwenswarm/channels/desktop/electron/linggan_sso.cjs');

const config = { login: 'https://login.example/', check: 'https://login.example/api/embed/auth-check', origins: 'https://uag.example' };
const goodCookie = { name: 'app_session_id', value: 'synthetic-session', secure: true, httpOnly: true, expirationDate: Date.now() / 1000 + 3600 };

test('normal full desktop enables SSO by default and development mode opts in', () => {
  assert.equal(readConfig({}), null);
  assert.equal(readConfig({}, { defaultEnabled: true }).login, 'https://www.linggan.top/login');
  assert.equal(readConfig({ JIUWENSWARM_SSO_LOGIN_URL: config.login }, { defaultEnabled: true }).login, config.login);
  assert.equal(readConfig({ JIUWENSWARM_SSO_ENABLED: '1' }).origins, 'https://gateway.linggan.top');
  assert.equal(readConfig({ JIUWENSWARM_SSO_ENABLED: '1', JIUWENSWARM_UAG_ORIGINS: '' }).origins, '');
  assert.equal(readConfig({ JIUWENSWARM_SSO_ENABLED: '0' }, { defaultEnabled: true }), null);
  assert.throws(() => readConfig({ JIUWENSWARM_SSO_ENABLED: 'invalid' }));
  for (const origin of ['http://uag.example', 'https://*.example', 'https://uag.example/mcp', 'https://user@uag.example', 'https://uag.example?q=1']) {
    assert.throws(() => readConfig({ JIUWENSWARM_UAG_ORIGINS: origin }, { defaultEnabled: true }));
  }
});

test('audit scope does not enable SSO or change its destination allowlist', () => {
  const env = {
    JIUWENSWARM_UAG_AUDIT_ORIGIN: 'https://audit.example:8443',
    JIUWENSWARM_UAG_AUDIT_TENANT: 'finance-lab',
    JIUWENSWARM_UAG_ORIGINS: 'https://audit.example:8443,https://another.example',
  };
  assert.equal(readConfig(env), null);
  assert.equal(readConfig(env, { defaultEnabled: true }).origins, env.JIUWENSWARM_UAG_ORIGINS);
  assert.equal(readConfig({ ...env, JIUWENSWARM_SSO_ENABLED: '0' }, { defaultEnabled: true }), null);
  assert.equal(readConfig({ JIUWENSWARM_UAG_AUDIT_ORIGIN: '' }, { defaultEnabled: true }).origins, 'https://gateway.linggan.top');
  assert.deepEqual(auditEnvironment({}), {
    JIUWENSWARM_UAG_AUDIT_ORIGIN: 'https://gateway.linggan.top', JIUWENSWARM_UAG_AUDIT_TENANT: 'linggan',
  });
  assert.deepEqual(auditEnvironment(env), {
    JIUWENSWARM_UAG_AUDIT_ORIGIN: 'https://audit.example:8443', JIUWENSWARM_UAG_AUDIT_TENANT: 'finance-lab',
  });
  assert.equal(auditEnvironment({ JIUWENSWARM_UAG_AUDIT_ORIGIN: '' }).JIUWENSWARM_UAG_AUDIT_ORIGIN, '');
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
  let profileReads = 0;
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
        profileReads += 1;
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
    profileReads() { return profileReads; },
    get(headers = { Authorization: auth }) { return fetch(endpoint, { headers }); },
    getIdentity(headers = { Authorization: auth }) { return fetch(new URL('/identity', endpoint), { headers }); },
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

test('official issuer exposes only the account ID on the protected identity bridge', async () => {
  const f = await fixture({
    config: readConfig({ JIUWENSWARM_SSO_ENABLED: '1' }),
    profile: { ok: true, json: async () => ({ result: { data: { json: {
      id: 42, name: ' 张三 ', openId: 'external-id', email: 'private@example.test',
    } } } }) },
  });
  try {
    assert.equal((await f.getIdentity({})).status, 403);
    assert.equal((await f.getIdentity({ Authorization: f.auth, Origin: 'https://evil.example' })).status, 403);
    assert.equal((await f.getIdentity()).status, 401);
    f.setCookies([goodCookie]);
    await f.controller.login();
    const identity = await f.getIdentity();
    assert.equal(identity.headers.get('cache-control'), 'no-store');
    assert.deepEqual(await identity.json(), { user_id: '42' });
    assert.deepEqual(f.controller.getAccount(), { signedIn: true, displayName: '张三' });
    f.setCookies([{ ...goodCookie, value: 'different-session' }]);
    assert.equal((await f.getIdentity()).status, 401);
    f.setCookies([goodCookie]);
    assert.deepEqual(await (await f.getIdentity()).json(), { user_id: '42' });
    assert.equal(f.profileReads(), 1);
    await f.controller.logout();
    assert.equal((await f.getIdentity()).status, 401);
    assert.deepEqual(f.controller.getAccount(), { signedIn: false, displayName: null });
  } finally {
    await f.controller.close();
  }
});

test('logout invalidates a pending account profile lookup', async () => {
  let resolveProfile;
  const profile = new Promise(resolve => { resolveProfile = resolve; });
  const f = await fixture({
    config: readConfig({ JIUWENSWARM_SSO_ENABLED: '1' }),
    profile: { ok: true, json: () => profile },
  });
  try {
    f.setCookies([goodCookie]);
    await f.controller.login();
    await f.controller.logout();
    resolveProfile({ result: { data: { json: { id: 42, name: 'Old account' } } } });
    assert.equal((await f.getIdentity()).status, 401);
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
