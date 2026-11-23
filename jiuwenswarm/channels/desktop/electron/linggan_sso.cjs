const http = require('node:http');
const { randomBytes, timingSafeEqual } = require('node:crypto');

function readConfig(env) {
  if (env.JIUWENSWARM_SSO_ENABLED !== '1' && !env.JIUWENSWARM_SSO_LOGIN_URL
    && !env.JIUWENSWARM_SSO_CHECK_URL && !env.JIUWENSWARM_UAG_ORIGINS) return null;
  const login = env.JIUWENSWARM_SSO_LOGIN_URL || 'https://www.linggan.top/';
  const check = env.JIUWENSWARM_SSO_CHECK_URL || 'https://www.linggan.top/api/embed/auth-check';
  const origins = env.JIUWENSWARM_UAG_ORIGINS ?? 'https://gateway.linggan.top';
  const allowed = origins.split(',').map(item => item.trim()).filter(Boolean);
  for (const value of [login, check, ...allowed]) {
    const url = new URL(value);
    if (url.protocol !== 'https:' || url.username || url.password || url.hash || url.hostname.endsWith('.') || url.hostname.includes('*')) {
      throw new Error('SSO and UAG require explicit HTTPS URLs');
    }
  }
  for (const value of allowed) {
    const url = new URL(value.trim());
    if (url.pathname !== '/' || url.search) throw new Error('UAG origins cannot contain paths or queries');
  }
  return { login, check, origins };
}

function validCookie(cookie) {
  return cookie && cookie.name === 'app_session_id' && cookie.secure && cookie.httpOnly
    && typeof cookie.value === 'string' && /^[\x21-\x7e]{1,8192}$/.test(cookie.value)
    && !/[;,"\\]/.test(cookie.value)
    && (!cookie.expirationDate || cookie.expirationDate > Date.now() / 1000);
}

async function createLingganSso({ BrowserWindow, session, config, fetchImpl = fetch }) {
  // Memory-only partition: no raw credential is persisted to disk.
  const loginSession = session.fromPartition(`linggan-sso-${randomBytes(16).toString('hex')}`);
  loginSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  loginSession.on('will-download', event => event.preventDefault());
  let loginWindow = null;
  let pendingLogin = null;
  let enabled = false;
  let closed = false;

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
        width: 520, height: 720, title: '灵感登录 / Linggan sign in',
        webPreferences: { session: loginSession, nodeIntegration: false, contextIsolation: true, sandbox: true, devTools: false },
      });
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
          await credential();
          finished = true;
          cleanup();
          loginWindow.close();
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
    loginWindow?.close();
    await loginSession.clearStorageData();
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
    login, logout,
    environment: {
      JIUWENSWARM_SSO_BRIDGE_URL: `http://127.0.0.1:${server.address().port}/credential`,
      JIUWENSWARM_SSO_BRIDGE_TOKEN: secret,
      JIUWENSWARM_UAG_ORIGINS: config.origins,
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
