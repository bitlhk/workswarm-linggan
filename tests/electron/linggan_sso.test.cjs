const { test } = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { readConfig, auditEnvironment, validCookie, createSessionCache, createLingganSso } = require('../../jiuwenswarm/channels/desktop/electron/linggan_sso.cjs');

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

async function fixture({ config: activeConfig = config, profile, sessionCache = null, validate } = {}) {
  let cookies = [];
  let issuerStatus = 204;
  let latestWindow;
  let windows = 0;
  let cookieReads = 0;
  let profileReads = 0;
  const issuerCalls = [];
  const loginSession = new EventEmitter();
  loginSession.cookies = { set: async cookie => { cookies = [cookie]; }, get: async options => {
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
      windows += 1;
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
    config: activeConfig, sessionCache,
    fetchImpl: async (url, options) => {
      assert.equal(options.redirect, 'error');
      if (url === 'https://www.linggan.top/api/trpc/auth.me' && profile) {
        assert.equal(options.headers.Cookie, 'app_session_id=synthetic-session');
        profileReads += 1;
        return profile;
      }
      assert.equal(url, activeConfig.check);
      issuerCalls.push(options.headers.Cookie);
      return validate ? validate() : { status: issuerStatus };
    },
  });
  const endpoint = controller.environment.JIUWENSWARM_SSO_BRIDGE_URL;
  const auth = `Bearer ${controller.environment.JIUWENSWARM_SSO_BRIDGE_TOKEN}`;
  return {
    controller, issuerCalls, windows: () => windows,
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
    assert.deepEqual(f.controller.getAccount(), { signedIn: true, displayName: null, id: null });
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

test('official issuer exposes the account ID and displayed name on the protected identity bridge', async () => {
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
    assert.deepEqual(await identity.json(), { user_id: '42', user_name: '张三' });
    assert.deepEqual(f.controller.getAccount(), { signedIn: true, displayName: '张三', id: '42' });
    f.setCookies([{ ...goodCookie, value: 'different-session' }]);
    assert.equal((await f.getIdentity()).status, 401);
    f.setCookies([goodCookie]);
    assert.deepEqual(await (await f.getIdentity()).json(), { user_id: '42', user_name: '张三' });
    assert.equal(f.profileReads(), 1);
    await f.controller.logout();
    assert.equal((await f.getIdentity()).status, 401);
    assert.deepEqual(f.controller.getAccount(), { signedIn: false, displayName: null, id: null });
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
    assert.deepEqual(f.controller.getAccount(), { signedIn: false, displayName: null, id: null });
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


function memoryCache(cookie = null) {
  return {
    cookie,
    load() { return this.cookie; },
    save(value) { this.cookie = value; },
    clear() { this.cookie = null; },
  };
}

test('validated sessions survive close and are reused without creating a login window', async () => {
  const cache = memoryCache();
  const first = await fixture({ sessionCache: cache });
  try {
    first.setCookies([goodCookie]);
    await first.controller.login();
    assert.equal(cache.cookie.value, goodCookie.value);
  } finally { await first.controller.close(); }
  assert.ok(cache.cookie);
  const second = await fixture({ sessionCache: cache });
  try {
    await second.controller.login();
    assert.equal(second.windows(), 0);
    assert.equal(second.issuerCalls.length, 1);
    assert.equal((await second.get()).status, 200);
    await second.controller.logout();
    assert.equal(cache.cookie, null);
    assert.equal((await second.get()).status, 401);
  } finally { await second.controller.close(); }
});

test('revoked cached sessions require interactive login and are removed', async () => {
  const cache = memoryCache(goodCookie);
  const f = await fixture({ sessionCache: cache });
  try {
    f.revoke();
    const pending = f.controller.login();
    while (!f.windows()) await new Promise(resolve => setImmediate(resolve));
    assert.equal(cache.cookie, null);
    assert.equal((await f.get()).status, 401);
    f.cancel();
    await assert.rejects(pending, /cancelled/);
  } finally { await f.controller.close(); }
});

test('logout while restoring prevents a late validation from reviving the account', async () => {
  let finish;
  let started;
  const ready = new Promise(resolve => { started = resolve; });
  const cache = memoryCache(goodCookie);
  const f = await fixture({ sessionCache: cache, validate: () => {
    started();
    return new Promise(resolve => { finish = resolve; });
  } });
  try {
    const pending = f.controller.login();
    await ready;
    await f.controller.logout();
    finish({ status: 204 });
    await assert.rejects(pending, /cancelled/);
    assert.equal(cache.cookie, null);
    assert.equal(f.controller.getAccount().signedIn, false);
    assert.equal(f.windows(), 0);
  } finally { await f.controller.close(); }
});

test('cache failures do not prevent interactive sign in', async () => {
  const f = await fixture({ sessionCache: {
    load() { throw new Error('unavailable'); }, save() { throw new Error('unavailable'); }, clear() {},
  } });
  try {
    f.setCookies([goodCookie]);
    await f.controller.login();
    assert.equal(f.windows(), 1);
    assert.equal((await f.get()).status, 200);
  } finally { await f.controller.close(); }
});

test('encrypted cache is scoped, expires, rejects corruption and never falls back to plaintext', t => {
  const fs = require('node:fs');
  const os = require('node:os');
  const path = require('node:path');
  const crypto = require('node:crypto');
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'linggan-cache-test-'));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const key = crypto.randomBytes(32);
  const safeStorage = {
    isEncryptionAvailable: () => true,
    getSelectedStorageBackend: () => 'gnome_libsecret',
    encryptString(text) {
      const iv = crypto.randomBytes(12);
      const cipher = crypto.createCipheriv('aes-256-gcm', key, iv);
      const body = Buffer.concat([cipher.update(text, 'utf8'), cipher.final()]);
      return Buffer.concat([iv, cipher.getAuthTag(), body]);
    },
    decryptString(buffer) {
      const cipher = crypto.createDecipheriv('aes-256-gcm', key, buffer.subarray(0, 12));
      cipher.setAuthTag(buffer.subarray(12, 28));
      return Buffer.concat([cipher.update(buffer.subarray(28)), cipher.final()]).toString('utf8');
    },
  };
  const cache = createSessionCache({ safeStorage, directory, config });
  cache.save(goodCookie);
  const filename = path.join(directory, 'linggan-sso', fs.readdirSync(path.join(directory, 'linggan-sso'))[0]);
  assert.equal(fs.readFileSync(filename).includes(goodCookie.value), false);
  assert.deepEqual(cache.load(), goodCookie);
  const other = createSessionCache({ safeStorage, directory, config: { ...config, check: config.check + '?other' } });
  assert.equal(other.load(), null);
  const originalNow = Date.now;
  try {
    Date.now = () => (goodCookie.expirationDate + 1) * 1000;
    assert.equal(cache.load(), null);
    assert.equal(fs.existsSync(filename), false);
  } finally { Date.now = originalNow; }
  cache.save(goodCookie);
  fs.writeFileSync(filename, 'corrupt');
  assert.equal(cache.load(), null);
  const insecure = createSessionCache({ safeStorage: { ...safeStorage, getSelectedStorageBackend: () => 'basic_text' }, directory, config, platform: 'linux' });
  insecure.save(goodCookie);
  assert.equal(fs.existsSync(filename), false);
  const unavailable = createSessionCache({ safeStorage: { ...safeStorage, isEncryptionAvailable: () => false }, directory, config });
  unavailable.save(goodCookie);
  assert.equal(fs.existsSync(filename), false);
  cache.save(goodCookie);
  cache.clear();
  assert.equal(fs.existsSync(filename), false);
});


test('a failed cache deletion reports sign-out failure while disabling the current session', async () => {
  const cache = memoryCache(goodCookie);
  const f = await fixture({ sessionCache: cache });
  try {
    await f.controller.login();
    cache.clear = () => { throw new Error('filesystem denied'); };
    await assert.rejects(f.controller.logout(), /Could not clear saved sign-in/);
    assert.equal(f.controller.getAccount().signedIn, false);
    assert.equal((await f.get()).status, 401);
  } finally { await f.controller.close(); }
});


test('official account ID is available without a display name and clears on issuer rejection', async () => {
  const f = await fixture({
    config: readConfig({ JIUWENSWARM_SSO_ENABLED: '1' }),
    profile: { ok: true, json: async () => ({ result: { data: { json: { id: 42, name: null } } } }) },
  });
  try {
    f.setCookies([goodCookie]);
    await f.controller.login();
    assert.deepEqual(await (await f.getIdentity()).json(), { user_id: '42', user_name: null });
    assert.deepEqual(f.controller.getAccount(), { signedIn: true, displayName: null, id: '42' });
    assert.equal(f.profileReads(), 1);
    f.revoke();
    assert.equal((await f.get()).status, 401);
    assert.equal(f.controller.getAccount().id, null);
  } finally { await f.controller.close(); }
});
