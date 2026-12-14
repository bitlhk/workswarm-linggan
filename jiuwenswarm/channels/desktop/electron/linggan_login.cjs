const CHECK_DEADLINE_MS = 15_000;
const ACTION_ORIGIN = 'https://workswarm.invalid';

// Never log request URLs, headers, exception messages or the issuer response body.
function failureDetail(error) {
  if (error.code === 'SSO_RESPONSE' && Number.isInteger(error.status)) return `HTTP ${error.status}`;
  if (error.name === 'TimeoutError') return 'timeout';
  const code = error.cause?.code;
  return ['ENOTFOUND', 'ECONNRESET', 'ECONNREFUSED', 'ETIMEDOUT', 'UND_ERR_CONNECT_TIMEOUT',
    'CERT_HAS_EXPIRED', 'UNABLE_TO_VERIFY_LEAF_SIGNATURE', 'SELF_SIGNED_CERT_IN_CHAIN'].includes(code)
    ? code : 'network';
}

function statusPage(error, initial) {
  const checking = !error;
  const title = checking ? '正在验证登录信息…' : error === 'page' ? '无法打开登录页' : '登录验证失败';
  const descriptions = {
    page: '无法连接灵感登录页，请检查网络或代理设置。',
    network: '无法连接灵感认证服务，请检查网络或代理设置。',
    response: '灵感认证服务返回异常，请稍后重试。',
    session: '登录信息已失效，请重新登录。',
    storage: '无法清除登录缓存，请重试。',
  };
  const retry = error === 'network' || error === 'response';
  const html = `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<style>
*{box-sizing:border-box}body{margin:0;background:#0f172a;color:#f1f5f9;font:14px/1.6 system-ui,sans-serif;
min-height:100vh;display:grid;place-items:center;text-align:center}main{padding:24px}
header{font-size:20px;font-weight:650}h1{margin:20px 0 6px;font-size:18px}p{margin:0;color:#b6c4d9}
.icon{margin:36px auto 0;width:40px;height:40px;border:2px solid #fbbf24;border-radius:50%;
color:#fbbf24;font:bold 24px/36px system-ui}
.spin{border:3px solid #334155;border-top-color:#60a5fa;animation:spin 1s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}nav{margin-top:28px;display:flex;gap:12px;justify-content:center;flex-wrap:wrap}
a{padding:9px 18px;text-decoration:none;color:inherit;background:#28364d;border-radius:8px}
a:first-child{background:#2563eb;color:white}a:last-child{background:transparent;color:#cbd5e1}
a:hover,a:focus-visible{outline:2px solid #93c5fd;outline-offset:2px}
</style></head><body><main><header>WorkSwarm 灵感版</header>
<div aria-hidden="true" class="icon ${checking ? 'spin' : ''}">${checking ? '' : '!'}</div>
<h1 role="status">${title}</h1><p>${descriptions[error] || '正在连接灵感认证服务，请稍候。'}</p>
${checking ? '' : `<nav>
${retry ? `<a href="${ACTION_ORIGIN}/retry">重新验证</a>` : ''}
<a href="${ACTION_ORIGIN}/login">${error === 'page' ? '重新加载' : '重新登录'}</a>
<a href="${ACTION_ORIGIN}/cancel">${initial ? '退出应用' : '取消'}</a></nav>`}
</main></body></html>`;
  return `data:text/html;charset=utf-8;base64,${Buffer.from(html).toString('base64')}`;
}

// Only this window presents the remote login and local status pages. No preload or renderer IPC.
function promptLogin({ BrowserWindow, loginSession, config, icon, initial, saved, verify, clearSession }) {
  let window = null;
  let phase = 'restore';
  let errorPage = null;
  let attempt = null;
  let retryTimer, deadlineTimer, progressTimer;
  const { promise, resolve, reject } = Promise.withResolvers();

  function stopChecking() {
    clearTimeout(retryTimer);
    clearTimeout(deadlineTimer);
    clearTimeout(progressTimer);
    attempt?.abort();
  }

  function finish(error, cookie) {
    if (phase === 'done') return;
    phase = 'done';
    stopChecking();
    loginSession.cookies.off('changed', onCookie);
    window?.close();
    if (error) reject(error);
    else resolve({ cookie, restored: Boolean(saved) });
  }

  function cancel() {
    finish(Object.assign(new Error('SSO login cancelled'), { code: 'SSO_LOGIN_CANCELLED' }));
  }

  function getWindow() {
    if (window) return window;
    window = new BrowserWindow({
      width: 520, height: 720, title: '登录灵感 · WorkSwarm', icon, backgroundColor: '#0f172a',
      webPreferences: { session: loginSession, nodeIntegration: false, contextIsolation: true, sandbox: true, devTools: false },
    });
    window.on('closed', () => { window = null; cancel(); });
    window.on('page-title-updated', event => event.preventDefault());
    const contents = window.webContents;
    contents.setWindowOpenHandler(() => ({ action: 'deny' }));
    contents.on('did-fail-load', (_event, code, _description, _url, mainFrame) => {
      // A page transition cancels the previous navigation with ERR_ABORTED (-3).
      if (mainFrame && phase === 'login' && code !== -3) fail('page');
    });
    contents.on('will-navigate', (event, url) => {
      if (phase === 'login' && url.startsWith('https:') && !url.startsWith(ACTION_ORIGIN)) return;
      event.preventDefault();
      if (phase !== 'error' || contents.getURL() !== errorPage) return;
      if (url === `${ACTION_ORIGIN}/retry`) check();
      if (url === `${ACTION_ORIGIN}/login`) void openLogin(true);
      if (url === `${ACTION_ORIGIN}/cancel`) cancel();
    });
    return window;
  }

  function showStatus(error) {
    const url = statusPage(error, initial);
    errorPage = error ? url : null;
    getWindow().loadURL(url).catch(() => {
      if (phase === 'error' && errorPage === url) finish(new Error('Could not display sign-in status'));
    });
  }

  function fail(reason) {
    stopChecking();
    phase = 'error';
    console.error(`[linggan-sso] Sign-in failed: ${reason}`);
    showStatus(reason);
  }

  function check() {
    phase = 'checking';
    attempt = new AbortController();
    const { signal } = attempt;
    // A fast cached check should not flash a window.
    if (window) showStatus();
    else progressTimer = setTimeout(() => showStatus(), 350);
    let reason = 'network';
    let lastDetail;
    deadlineTimer = setTimeout(() => fail(reason), CHECK_DEADLINE_MS);
    async function run() {
      try {
        const cookie = await verify(signal);
        if (!signal.aborted) finish(null, cookie);
      } catch (error) {
        if (signal.aborted) return;
        if (error.code === 'SSO_REVOKED' || error.code === 'SSO_MISSING') {
          console.log(`[linggan-sso] Re-login required: ${error.code}`);
          if (saved) return openLogin(true);
          return fail('session');
        }
        reason = error.code === 'SSO_RESPONSE' ? 'response' : 'network';
        const detail = failureDetail(error);
        if (detail !== lastDetail) console.log(`[linggan-sso] Verification retry: ${detail}`);
        lastDetail = detail;
        retryTimer = setTimeout(run, 1500);
      }
    }
    void run();
  }

  async function inspectCookie() {
    try {
      const cookies = await loginSession.cookies.get({ url: config.check, name: 'app_session_id' });
      if (phase === 'login' && cookies.length) check();
    } catch {
      if (phase === 'login') fail('session');
    }
  }

  function onCookie(_event, cookie, _cause, removed) {
    if (!removed && phase === 'login' && cookie.name === 'app_session_id') void inspectCookie();
  }

  async function openLogin(reset) {
    stopChecking();
    phase = 'opening';
    if (reset) {
      saved = null;
      try { await clearSession(); }
      catch { if (phase !== 'done') fail('storage'); return; }
      if (phase === 'done') return;
    }
    phase = 'login';
    const win = getWindow();
    void inspectCookie();
    try {
      await win.loadURL(config.login);
    } catch (error) {
      // Navigating to the local status page can abort an in-flight redirect.
      if (phase === 'login' && error.code !== 'ERR_ABORTED') fail('page');
    }
  }

  async function start() {
    loginSession.cookies.on('changed', onCookie);
    if (!saved) return openLogin(false);
    try {
      await loginSession.cookies.set({
        url: config.check, name: 'app_session_id', value: saved.value,
        secure: true, httpOnly: true, path: saved.path || '/',
        ...(saved.domain && !saved.hostOnly ? { domain: saved.domain } : {}),
        ...(saved.expirationDate ? { expirationDate: saved.expirationDate } : {}),
      });
    } catch {
      if (phase !== 'done') await openLogin(true);
      return;
    }
    if (phase !== 'done') check();
  }

  start().catch(finish);
  return { promise, cancel, focus() { window?.focus(); } };
}

module.exports = { promptLogin };
