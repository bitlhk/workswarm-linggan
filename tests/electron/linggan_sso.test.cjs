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

async function fixture({ config: activeConfig = config, profile, sessionCache = null, validate, loadLogin } = {}) {
  let cookies = [];
  let issuerStatus = 204;
  let latestWindow;
  let windows = 0;
  let cookieReads = 0;
  let profileReads = 0;
  const issuerCalls = [];
  const loginSession = new EventEmitter();
  loginSession.cookies = new EventEmitter();
  loginSession.cookies.set = async cookie => { cookies = [cookie]; };
  loginSession.cookies.get = async options => {
    assert.deepEqual(options, { url: activeConfig.check, name: 'app_session_id' });
    cookieReads += 1;
    return cookies;
  };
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
      this.webContents.getURL = () => this.url;
      this.webContents.setWindowOpenHandler = handler => assert.deepEqual(handler(), { action: 'deny' });
    }
    async loadURL(url) {
      this.url = url;
      if (url === activeConfig.login) await loadLogin?.();
      else assert.ok(url.startsWith('data:text/html;'));
    }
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
      return validate ? validate(options.signal) : { status: issuerStatus };
    },
  });
  const endpoint = controller.environment.JIUWENSWARM_SSO_BRIDGE_URL;
  const auth = `Bearer ${controller.environment.JIUWENSWARM_SSO_BRIDGE_TOKEN}`;
  return {
    controller, issuerCalls, windows: () => windows,
    setCookies(value) {
      cookies = value;
      for (const cookie of value) loginSession.cookies.emit('changed', {}, cookie, 'explicit', false);
    },
    listeners: () => loginSession.cookies.listenerCount('changed'),
    page() {
      if (latestWindow.url === activeConfig.login) return activeConfig.login;
      return Buffer.from(latestWindow.url.split(',')[1], 'base64').toString();
    },
    click(action) {
      let blocked = false;
      latestWindow.webContents.emit('will-navigate', { preventDefault() { blocked = true; } }, `https://workswarm.invalid/${action}`);
      assert.equal(blocked, true);
    },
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

const settle = () => new Promise(resolve => setImmediate(resolve));

test('cookie arrival starts one check immediately and recovers from a network interruption', async t => {
  const warnings = [];
  t.mock.method(console, 'log', message => warnings.push(message));
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let offline = true;
  const f = await fixture({ validate() {
    if (offline) throw new Error(`connection failed: ${goodCookie.value}`, { cause: { code: 'ENOTFOUND' } });
    return { status: 204 };
  } });
  try {
    const pending = f.controller.login();
    await settle();
    f.click('cancel');
    t.mock.timers.tick(60000);
    assert.equal(f.page(), config.login);
    assert.equal(f.issuerCalls.length, 0);
    f.setCookies([goodCookie]);
    f.setCookies([goodCookie]);
    await settle();
    assert.match(f.page(), /正在验证登录信息/);
    assert.equal(f.issuerCalls.length, 1);
    assert.equal(f.controller.getAccount().signedIn, false);
    assert.equal(warnings.length, 1);
    assert.match(warnings[0], /ENOTFOUND/);
    assert.ok(!warnings.join('').includes(goodCookie.value));
    offline = false;
    t.mock.timers.tick(1500);
    await pending;
    assert.equal(f.issuerCalls.length, 2);
    assert.equal(f.listeners(), 0);
    assert.equal(f.controller.getAccount().signedIn, true);
  } finally { await f.controller.close(); }
});

test('deadline aborts an in-flight request and a late 204 cannot sign in before retry', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const cache = memoryCache(goodCookie);
  let previous, previousSignal;
  const f = await fixture({ sessionCache: cache, validate(signal) {
    if (previous) return { status: 204 };
    previousSignal = signal;
    return new Promise(resolve => { previous = resolve; });
  } });
  try {
    const pending = f.controller.login();
    await settle();
    t.mock.timers.tick(14999);
    assert.match(f.page(), /正在验证登录信息/);
    t.mock.timers.tick(1);
    assert.ok(previousSignal.aborted);
    previous({ status: 204 });
    await settle();
    assert.match(f.page(), /检查网络或代理设置/);
    assert.equal(f.controller.getAccount().signedIn, false);
    assert.equal(cache.cookie, goodCookie);
    t.mock.timers.tick(30000);
    assert.equal(f.issuerCalls.length, 1);
    f.click('retry');
    await pending;
    assert.equal(f.issuerCalls.length, 2);
    assert.equal(cache.cookie, goodCookie);
    assert.equal(f.controller.getAccount().signedIn, true);
  } finally { await f.controller.close(); }
});

test('unexpected HTTP 200 never authenticates and explicit re-login discards the old cookie', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const cache = memoryCache(goodCookie);
  let status = 200;
  const f = await fixture({ sessionCache: cache, validate: () => ({ status }) });
  try {
    const pending = f.controller.login();
    await settle();
    t.mock.timers.tick(15000);
    await settle();
    assert.match(f.page(), /认证服务返回异常/);
    assert.equal(f.controller.getAccount().signedIn, false);
    assert.equal(cache.cookie, goodCookie);
    f.click('login');
    await settle();
    assert.equal(f.page(), config.login);
    assert.equal(cache.cookie, null);
    status = 204;
    f.setCookies([{ ...goodCookie, value: 'new-session' }]);
    await pending;
    assert.equal(cache.cookie.value, 'new-session');
  } finally { await f.controller.close(); }
});

test('interactive 403 and duplicate cookies cannot be retried as network failures', async () => {
  const f = await fixture({ validate: () => ({ status: 403 }) });
  try {
    const pending = f.controller.login();
    f.setCookies([goodCookie, goodCookie]);
    await settle();
    assert.match(f.page(), /登录信息已失效/);
    assert.equal(f.issuerCalls.length, 0);
    f.click('login');
    await settle();
    f.setCookies([goodCookie]);
    await settle();
    assert.match(f.page(), /登录信息已失效/);
    assert.doesNotMatch(f.page(), /重新验证/);
    assert.equal(f.issuerCalls.length, 1);
    assert.equal((await f.get()).status, 401);
    f.click('cancel');
    await assert.rejects(pending, { code: 'SSO_LOGIN_CANCELLED' });
    assert.equal(f.listeners(), 0);
  } finally { await f.controller.close(); }
});

test('failed page loads offer reload and cancelling account sign-in keeps the application open', async () => {
  let offline = true;
  const f = await fixture({ loadLogin() { if (offline) throw new Error('offline'); } });
  try {
    const pending = f.controller.relogin();
    await settle();
    assert.match(f.page(), /无法打开登录页/);
    assert.match(f.page(), /取消/);
    offline = false;
    f.click('login');
    await settle();
    assert.equal(f.page(), config.login);
    f.cancel();
    await pending;
    assert.equal(f.controller.getAccount().signedIn, false);
    assert.equal(f.listeners(), 0);
  } finally { await f.controller.close(); }
});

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
