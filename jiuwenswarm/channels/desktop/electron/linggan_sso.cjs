const http = require('node:http');
const { createHash, randomBytes, timingSafeEqual } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const DEFAULT_GATEWAY = 'https://gateway.linggan.top';
const DEFAULT_TENANT = 'linggan';

function readConfig(env, { defaultEnabled = false } = {}) {
  const enabled = env.JIUWENSWARM_SSO_ENABLED ?? (defaultEnabled ? '1' : '0');
  if (enabled === '0') return null;
  if (enabled !== '1') throw new Error('JIUWENSWARM_SSO_ENABLED must be 0 or 1');

  const login = env.JIUWENSWARM_SSO_LOGIN_URL || 'https://www.linggan.top/login';
  const check = env.JIUWENSWARM_SSO_CHECK_URL || 'https://www.linggan.top/api/embed/auth-check';
  const origins = env.JIUWENSWARM_UAG_ORIGINS ?? DEFAULT_GATEWAY;
  const allowed = origins.split(',').map(item => item.trim()).filter(Boolean);
  for (const value of [login, check, ...allowed]) {
    const url = new URL(value);
    if (url.protocol !== 'https:' || url.username || url.password || url.hash || url.hostname.endsWith('.') || url.hostname.includes('*')) {
      throw new Error('SSO and UAG require explicit HTTPS URLs');
    }
  }
  for (const value of allowed) {
    const url = new URL(value);
    if (url.pathname !== '/' || url.search || url.port === '0') {
      throw new Error('UAG origins require a valid port and cannot contain paths or queries');
    }
  }
  return { login, check, origins };
}

function auditEnvironment(env) {
  return {
    JIUWENSWARM_UAG_AUDIT_ORIGIN: (env.JIUWENSWARM_UAG_AUDIT_ORIGIN ?? DEFAULT_GATEWAY).trim(),
    JIUWENSWARM_UAG_AUDIT_TENANT: (env.JIUWENSWARM_UAG_AUDIT_TENANT ?? DEFAULT_TENANT).trim(),
  };
}

function validCookie(cookie) {
  return cookie && cookie.name === 'app_session_id' && cookie.secure && cookie.httpOnly
    && typeof cookie.value === 'string' && /^[\x21-\x7e]{1,8192}$/.test(cookie.value)
    && !/[;,"\\]/.test(cookie.value)
    && (!cookie.expirationDate || cookie.expirationDate > Date.now() / 1000);
}

function createSessionCache({ safeStorage, directory, config, platform = process.platform }) {
  const scope = createHash('sha256').update(JSON.stringify([config.login, config.check])).digest('hex');
  const filename = path.join(directory, 'linggan-sso', `${scope}.bin`);
  const available = () => safeStorage.isEncryptionAvailable()
    && (platform !== 'linux' || safeStorage.getSelectedStorageBackend() !== 'basic_text');
  const clear = () => fs.rmSync(filename, { force: true });
  return {
    clear,
    load() {
      if (!available()) { clear(); return null; }
      if (!fs.existsSync(filename)) return null;
      try {
        const data = JSON.parse(safeStorage.decryptString(fs.readFileSync(filename)));
        if (data.scope !== scope || !Number.isFinite(data.expiresAt) || data.expiresAt <= Date.now() / 1000
          || !validCookie(data.cookie)) {
          clear();
          return null;
        }
        return data.cookie;
      } catch {
        clear();
        return null;
      }
    },
    save(cookie) {
      if (!available() || !validCookie(cookie)) return;
      const expiresAt = Math.min(cookie.expirationDate || Infinity, Date.now() / 1000 + 7 * 86400);
      const encrypted = safeStorage.encryptString(JSON.stringify({ scope, expiresAt, cookie }));
      fs.mkdirSync(path.dirname(filename), { recursive: true });
      const temporary = `${filename}.${randomBytes(8).toString('hex')}.tmp`;
      try {
        fs.writeFileSync(temporary, encrypted, { mode: 0o600, flag: 'wx' });
        fs.renameSync(temporary, filename);
      } finally {
        fs.rmSync(temporary, { force: true });
      }
    },
  };
}

async function createLingganSso({ BrowserWindow, session, config, icon, sessionCache = null, fetchImpl = fetch, onAccountChange = () => {} }) {
  // Raw credentials stay in memory; only the OS-encrypted cache survives exit.
  const loginSession = session.fromPartition(`linggan-sso-${randomBytes(16).toString('hex')}`);
  loginSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  loginSession.on('will-download', event => event.preventDefault());
  let loginWindow = null;
  let pendingLogin = null;
  let enabled = false;
  let closed = false;
  let account = { signedIn: false, displayName: null, id: null };
  let accountRevision = 0;
  let accountIdentity = null;
  let pendingAccountProfile = null;
  let pendingRelogin = null;

  function cacheAction(action, value) {
    try { return sessionCache?.[action](value); }
    catch { console.warn('[linggan-sso] Encrypted session cache unavailable'); return null; }
  }

  function completeLogin(cookie) {
    const revision = ++accountRevision;
    accountIdentity = null;
    updateAccount(true);
    pendingAccountProfile = loadAccountProfile(cookie, revision);
  }

  async function restoreSession() {
    const revision = accountRevision;
    const cookie = cacheAction('load');
    if (!cookie || closed) return false;
    try {
      await loginSession.cookies.set({
        url: config.check, name: 'app_session_id', value: cookie.value,
        secure: true, httpOnly: true, path: cookie.path || '/',
        ...(cookie.domain && !cookie.hostOnly ? { domain: cookie.domain } : {}),
        ...(cookie.expirationDate ? { expirationDate: cookie.expirationDate } : {}),
      });
      if (closed || revision !== accountRevision) throw new Error('SSO session changed');
      enabled = true;
      const value = await credential();
      if (closed || revision !== accountRevision) throw new Error('SSO session changed');
      completeLogin(value);
      return true;
    } catch {
      if (revision === accountRevision) enabled = false;
      return false;
    }
  }

  function updateAccount(signedIn, displayName = null, id = null) {
    account = { signedIn, displayName, id };
    onAccountChange(account);
  }

  async function loadAccountProfile(cookie, revision) {
    const origin = 'https://www.linggan.top';
    if (new URL(config.login).origin !== origin || new URL(config.check).origin !== origin) return;
    try {
      const response = await fetchImpl(`${origin}/api/trpc/auth.me`, {
        headers: { Cookie: `app_session_id=${cookie}` },
        redirect: 'error', signal: AbortSignal.timeout(5000),
      });
      if (!response.ok) return;
      const payload = await response.json();
      if (revision !== accountRevision) return;
      const { id, name } = payload?.result?.data?.json ?? {};
      if (Number.isSafeInteger(id) && id > 0) {
        accountIdentity = { id: String(id), cookie };
      }
      const displayName = typeof name === 'string' ? name.trim().slice(0, 120) || null : null;
      updateAccount(true, displayName, accountIdentity?.id ?? null);
    } catch {
      // Profile lookup is optional and does not gate a validated login.
    }
  }

  async function currentAccountId() {
    const revision = accountRevision;
    await pendingAccountProfile;
    const identity = accountIdentity;
    if (!identity || !enabled || closed || revision !== accountRevision) throw new Error('Sign in required');
    const cookies = await loginSession.cookies.get({ url: config.check, name: 'app_session_id' });
    if (!enabled || closed || accountIdentity !== identity || cookies.length !== 1
      || !validCookie(cookies[0]) || cookies[0].value !== identity.cookie) {
      throw new Error('SSO session changed');
    }
    return identity.id;
  }

  async function currentAccountProfile() {
    const id = await currentAccountId();
    if (account.id !== id) throw new Error('SSO session changed');
    return { user_id: id, user_name: account.displayName };
  }

  async function credential() {
    if (!enabled || closed) throw new Error('Sign in required');
    const revision = accountRevision;
    const cookies = (await loginSession.cookies.get({ url: config.check, name: 'app_session_id' })).filter(validCookie);
    if (cookies.length !== 1) throw new Error('Sign in required');
    const cookie = cookies[0];
    // Fixed issuer endpoint, no redirects and no Electron ambient cookie jar.
    const response = await fetchImpl(config.check, {
      headers: { Cookie: `app_session_id=${cookie.value}` },
      redirect: 'error', signal: AbortSignal.timeout(8000),
    });
    if (response.status !== 204) {
      if ((response.status === 401 || response.status === 403) && revision === accountRevision) cacheAction('clear');
      if ((response.status === 401 || response.status === 403) && revision === accountRevision
        && accountIdentity?.cookie === cookie.value) {
        accountIdentity = null;
        updateAccount(account.signedIn, account.displayName);
      }
      throw new Error('SSO session is not valid');
    }
    const current = await loginSession.cookies.get({ url: config.check, name: 'app_session_id' });
    if (!enabled || closed || current.length !== 1 || !validCookie(current[0]) || current[0].value !== cookie.value) {
      throw new Error('SSO session changed');
    }
    return cookie.value;
  }

  function login() {
    if (closed) return Promise.reject(new Error('Desktop SSO is closed'));
    if (pendingLogin) {
      loginWindow?.focus();
      return pendingLogin;
    }
    const revision = accountRevision;
    const showLogin = () => new Promise((resolve, reject) => {
      if (closed || revision !== accountRevision) { reject(new Error('SSO login cancelled')); return; }
      loginWindow = new BrowserWindow({
        width: 520, height: 720, title: '登录灵感 · WorkSwarm', icon,
        webPreferences: { session: loginSession, nodeIntegration: false, contextIsolation: true, sandbox: true, devTools: false },
      });
      loginWindow.on('page-title-updated', event => event.preventDefault());
      loginWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
      loginWindow.webContents.on('will-navigate', (event, value) => {
        try { if (new URL(value).protocol !== 'https:') event.preventDefault(); }
        catch { event.preventDefault(); }
      });
      let checking = false;
      let finished = false;
      const check = async () => {
        if (checking || finished) return;
        checking = true;
        enabled = true;
        try {
          const cookie = await credential();
          const cookies = await loginSession.cookies.get({ url: config.check, name: 'app_session_id' });
          if (finished || !loginWindow || closed || revision !== accountRevision
            || cookies.length !== 1 || cookies[0].value !== cookie) return;
          cacheAction('save', cookies[0]);
          finished = true;
          cleanup();
          loginWindow.close();
          completeLogin(cookie);
          resolve();
        } catch {
          enabled = false;
        } finally {
          checking = false;
        }
      };
      const timer = setInterval(() => void check(), 1500);
      const cleanup = () => clearInterval(timer);
      loginWindow.on('closed', () => {
        loginWindow = null;
        cleanup();
        if (!finished) {
          finished = true;
          enabled = false;
          reject(new Error('SSO login cancelled'));
        }
      });
      loginWindow.loadURL(config.login).catch(() => {
        if (loginWindow) loginWindow.close();
      });
    });
    pendingLogin = (sessionCache ? restoreSession().then(restored => restored ? undefined : showLogin()) : showLogin())
      .finally(() => { pendingLogin = null; });
    return pendingLogin;
  }

  async function logout() {
    enabled = false;
    accountRevision += 1;
    accountIdentity = null;
    pendingAccountProfile = null;
    updateAccount(false);
    loginWindow?.close();
    try {
      sessionCache?.clear();
    } catch {
      throw new Error('无法清除登录缓存 / Could not clear saved sign-in');
    } finally {
      await loginSession.clearStorageData();
    }
  }

  function relogin() {
    if (pendingLogin) return login();
    if (!pendingRelogin) {
      pendingRelogin = logout().then(login).finally(() => { pendingRelogin = null; });
    }
    return pendingRelogin;
  }

  const secret = randomBytes(32).toString('hex');
  const expected = Buffer.from(`Bearer ${secret}`);
  const server = http.createServer(async (req, res) => {
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('Content-Type', 'application/json');
    const provided = Buffer.from(req.headers.authorization || '');
    if (req.method !== 'GET' || !['/credential', '/identity'].includes(req.url) || req.headers.origin
      || provided.length !== expected.length || !timingSafeEqual(provided, expected)) {
      res.writeHead(403).end('{}');
      return;
    }
    try {
      const body = req.url === '/identity'
        ? await currentAccountProfile()
        : { credential: await credential() };
      res.end(JSON.stringify(body));
    } catch {
      res.writeHead(401).end('{"error":"Sign in required"}');
    }
  });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  return {
    login, logout, relogin,
    getAccount: () => account,
    environment: {
      JIUWENSWARM_SSO_BRIDGE_URL: `http://127.0.0.1:${server.address().port}/credential`,
      JIUWENSWARM_SSO_BRIDGE_TOKEN: secret,
      JIUWENSWARM_UAG_ORIGINS: config.origins,
    },
    async close() {
      closed = true;
      enabled = false;
      accountRevision += 1;
      accountIdentity = null;
      pendingAccountProfile = null;
      updateAccount(false);
      loginWindow?.close();
      await loginSession.clearStorageData();
      server.closeAllConnections();
      await new Promise(resolve => server.close(resolve));
    },
  };
}

module.exports = { readConfig, auditEnvironment, validCookie, createSessionCache, createLingganSso };
