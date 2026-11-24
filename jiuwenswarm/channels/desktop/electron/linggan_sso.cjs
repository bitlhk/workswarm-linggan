const http = require('node:http');
const { randomBytes, timingSafeEqual } = require('node:crypto');

const DEFAULT_GATEWAY = 'https://gateway.linggan.top';
const DEFAULT_TENANT = 'linggan';

function readConfig(env, { defaultManagedGateway = false } = {}) {
  const managed = defaultManagedGateway
    || env.JIUWENSWARM_UAG_AUDIT_ORIGIN !== undefined
    || env.JIUWENSWARM_UAG_AUDIT_TENANT !== undefined;
  const gatewayOrigin = managed ? (env.JIUWENSWARM_UAG_AUDIT_ORIGIN ?? DEFAULT_GATEWAY).trim() : '';
  const tenant = managed ? (env.JIUWENSWARM_UAG_AUDIT_TENANT ?? DEFAULT_TENANT).trim() : '';
  if (env.JIUWENSWARM_SSO_ENABLED !== '1' && !env.JIUWENSWARM_SSO_LOGIN_URL
    && !env.JIUWENSWARM_SSO_CHECK_URL && !env.JIUWENSWARM_UAG_ORIGINS && !managed) return null;
  const login = env.JIUWENSWARM_SSO_LOGIN_URL || 'https://www.linggan.top/';
  const check = env.JIUWENSWARM_SSO_CHECK_URL || 'https://www.linggan.top/api/embed/auth-check';
  const origins = managed ? '' : (env.JIUWENSWARM_UAG_ORIGINS ?? DEFAULT_GATEWAY);
  const allowed = managed ? [gatewayOrigin] : origins.split(',').map(item => item.trim()).filter(Boolean);
  if (managed && (tenant.length > 32 || !/^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$/.test(tenant))) {
    throw new Error('UAG tenant ID must be a lowercase organization code of at most 32 characters');
  }
  for (const value of [login, check, ...allowed]) {
    const url = new URL(value);
    if (url.protocol !== 'https:' || url.username || url.password || url.hash || url.hostname.endsWith('.') || url.hostname.includes('*')) {
      throw new Error('SSO and UAG require explicit HTTPS URLs');
    }
  }
  for (const value of allowed) {
    const url = new URL(value.trim());
    if (url.pathname !== '/' || url.search || url.port === '0') {
      throw new Error('UAG origins require a valid port and cannot contain paths or queries');
    }
  }
  const gateway = managed ? { origin: new URL(gatewayOrigin).origin, tenant } : null;
  return { login, check, origins, gateway };
}

function validCookie(cookie) {
  return cookie && cookie.name === 'app_session_id' && cookie.secure && cookie.httpOnly
    && typeof cookie.value === 'string' && /^[\x21-\x7e]{1,8192}$/.test(cookie.value)
    && !/[;,"\\]/.test(cookie.value)
    && (!cookie.expirationDate || cookie.expirationDate > Date.now() / 1000);
}

async function createLingganSso({ BrowserWindow, session, config, icon, fetchImpl = fetch, onAccountChange = () => {} }) {
  // Memory-only partition: no raw credential is persisted to disk.
  const loginSession = session.fromPartition(`linggan-sso-${randomBytes(16).toString('hex')}`);
  loginSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  loginSession.on('will-download', event => event.preventDefault());
  let loginWindow = null;
  let pendingLogin = null;
  let enabled = false;
  let closed = false;
  let account = { signedIn: false, displayName: null };
  let accountRevision = 0;
  let pendingRelogin = null;

  function updateAccount(signedIn, displayName = null) {
    account = { signedIn, displayName };
    onAccountChange(account);
  }

  async function loadAccountName(cookie, revision) {
    const origin = 'https://www.linggan.top';
    if (new URL(config.login).origin !== origin || new URL(config.check).origin !== origin) return;
    try {
      const response = await fetchImpl(`${origin}/api/trpc/auth.me`, {
        headers: { Cookie: `app_session_id=${cookie}` },
        redirect: 'error', signal: AbortSignal.timeout(5000),
      });
      if (!response.ok) return;
      const payload = await response.json();
      const name = payload?.result?.data?.json?.name;
      if (revision === accountRevision && typeof name === 'string' && name.trim()) {
        updateAccount(true, name.trim().slice(0, 120));
      }
    } catch {
      // Profile lookup is optional and does not gate a validated login.
    }
  }

  async function credential() {
    if (!enabled || closed) throw new Error('Sign in required');
    const cookies = (await loginSession.cookies.get({ url: config.check, name: 'app_session_id' })).filter(validCookie);
    if (cookies.length !== 1) throw new Error('Sign in required');
    const cookie = cookies[0];
    // Fixed issuer endpoint, no redirects and no Electron ambient cookie jar.
    const response = await fetchImpl(config.check, {
      headers: { Cookie: `app_session_id=${cookie.value}` },
      redirect: 'error', signal: AbortSignal.timeout(8000),
    });
    if (response.status !== 204) throw new Error('SSO session is not valid');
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
    pendingLogin = new Promise((resolve, reject) => {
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
          finished = true;
          cleanup();
          loginWindow.close();
          const revision = ++accountRevision;
          updateAccount(true);
          void loadAccountName(cookie, revision);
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
          enabled = false;
          reject(new Error('SSO login cancelled'));
        }
      });
      loginWindow.loadURL(config.login).catch(() => {
        if (loginWindow) loginWindow.close();
      });
    }).finally(() => { pendingLogin = null; });
    return pendingLogin;
  }

  async function logout() {
    enabled = false;
    accountRevision += 1;
    updateAccount(false);
    loginWindow?.close();
    await loginSession.clearStorageData();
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
    if (req.method !== 'GET' || req.url !== '/credential' || req.headers.origin
      || provided.length !== expected.length || !timingSafeEqual(provided, expected)) {
      res.writeHead(403).end('{}');
      return;
    }
    try {
      const value = await credential();
      res.end(JSON.stringify({ credential: value }));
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
      ...(config.gateway && {
        JIUWENSWARM_UAG_AUDIT_ORIGIN: config.gateway.origin,
        JIUWENSWARM_UAG_AUDIT_TENANT: config.gateway.tenant,
      }),
    },
    async close() {
      closed = true;
      await logout();
      server.closeAllConnections();
      await new Promise(resolve => server.close(resolve));
    },
  };
}

module.exports = { readConfig, validCookie, createLingganSso };
