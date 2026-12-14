// Run with Electron. The fake login page and all HTTP traffic stay on this machine.
const { app, BrowserWindow, session } = require('electron');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { setTimeout: sleep } = require('node:timers/promises');
const { createLingganSso } = require('../../jiuwenswarm/channels/desktop/electron/linggan_sso.cjs');

const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'linggan-login-'));
app.setPath('userData', directory);
app.setPath('sessionData', directory);
app.on('window-all-closed', () => {});
app.on('quit', () => {
  try { fs.rmSync(directory, { recursive: true, force: true }); }
  catch { /* Chromium can hold profile files until process exit on Windows. */ }
});
const config = { login: 'https://sso.example/login', check: 'https://sso.example/check', origins: '' };
const cookie = { url: config.check, name: 'app_session_id', value: 'synthetic', secure: true, httpOnly: true, path: '/' };

async function waitFor(predicate, label, timeout = 5000) {
  const end = Date.now() + timeout;
  while (!await predicate()) {
    if (Date.now() > end) throw new Error(`Timed out waiting for ${label}`);
    await sleep(40);
  }
}

async function run() {
  let mode = 'silent';
  const requests = [];
  const server = http.createServer((req, res) => {
    assert.equal(req.headers.cookie, undefined);
    requests.push(mode);
    if (mode === 'drop') {
      mode = 204;
      req.socket.destroy();
      return;
    }
    if (mode !== 'silent') res.writeHead(mode).end();
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  let window, partition, saved;
  const createController = () => createLingganSso({
    config,
    BrowserWindow: function TestWindow(options) {
      window = new BrowserWindow({ ...options, show: false });
      return window;
    },
    session: { fromPartition(name) {
      partition = session.fromPartition(name);
      partition.protocol.handle('https', () => new Response('<h1>Mock login</h1>', {
        headers: { 'Content-Type': 'text/html' },
      }));
      return partition;
    } },
    sessionCache: {
      load: () => saved, save: value => { saved = value; }, clear: () => { saved = null; },
    },
    fetchImpl: (url, options) => {
      assert.equal(url, config.check);
      return fetch(`http://127.0.0.1:${server.address().port}/`, { signal: options.signal });
    },
  });
  const onLogin = () => window?.webContents.getURL() === config.login && !window.webContents.isLoading();
  const localPage = async title => {
    const contents = window?.webContents;
    if (!contents || contents.isLoading() || !contents.getURL().startsWith('data:')) return false;
    return (await contents.executeJavaScript('document.querySelector("h1")?.textContent')) === title;
  };
  const click = action => window.webContents.executeJavaScript(
    `document.querySelector('a[href$="/${action}"]').click()`,
  );
  const screenshot = async name => {
    if (process.env.LINGGAN_TEST_SCREENSHOTS) {
      const image = await window.webContents.capturePage();
      fs.writeFileSync(path.join(process.env.LINGGAN_TEST_SCREENSHOTS, name + '.png'), image.toPNG());
    }
  };
  let controller = await createController();
  try {
    const pending = controller.login();
    await waitFor(onLogin, 'mock login');
    const start = Date.now();
    await partition.cookies.set(cookie);
    await waitFor(() => localPage('正在验证登录信息…'), 'local verification');
    await screenshot('checking');
    await waitFor(() => localPage('登录验证失败'), '15s deadline', 18000);
    const elapsed = Date.now() - start;
    assert.ok(elapsed >= 14900 && elapsed < 18000);
    assert.ok(requests.length >= 2);
    assert.equal(controller.getAccount().signedIn, false);
    assert.equal(saved, undefined);
    await screenshot('failure');
    console.log(`PASS no response: ${requests.length} attempts in ${elapsed}ms, blocked until retry`);
    mode = 204;
    await click('retry');
    await pending;
    assert.equal(saved.value, cookie.value);
    assert.equal(controller.getAccount().signedIn, true);
    await waitFor(() => window.isDestroyed(), 'verification window closed');
    console.log('PASS retry after network recovery reused the cookie');

    await controller.close();
    window = null;
    controller = await createController();
    mode = 503;
    const restored = controller.login();
    await waitFor(() => localPage('正在验证登录信息…'), 'cached verification');
    await waitFor(() => localPage('登录验证失败'), '503 deadline', 18000);
    assert.equal(controller.getAccount().signedIn, false);
    assert.equal(saved.value, cookie.value);
    await click('login');
    await waitFor(onLogin, 'fresh login');
    assert.equal(saved, null);
    assert.deepEqual(await partition.cookies.get({ url: config.check }), []);
    console.log('PASS cached HTTP 503: re-login cleared saved and in-memory credentials');
    window.close();
    await assert.rejects(restored, { code: 'SSO_LOGIN_CANCELLED' });
    console.log('PASS close cancelled startup');

    mode = 'drop';
    const reconnect = controller.login();
    await waitFor(onLogin, 'login before connection reset');
    await partition.cookies.set(cookie);
    await waitFor(() => localPage('正在验证登录信息…'), 'retry after connection reset');
    await reconnect;
    assert.deepEqual(requests.slice(-2), ['drop', 204]);
    assert.equal(controller.getAccount().signedIn, true);
    await waitFor(() => window.isDestroyed(), 'automatic retry window closed');
    console.log('PASS automatic retry after dropped connection');

    await controller.logout();
    mode = 403;
    const denied = controller.login();
    await waitFor(onLogin, 'login before rejection');
    await partition.cookies.set(cookie);
    await waitFor(() => localPage('登录验证失败'), 'rejected cookie');
    assert.equal(controller.getAccount().signedIn, false);
    const cancelled = assert.rejects(denied, { code: 'SSO_LOGIN_CANCELLED' });
    await click('cancel');
    await cancelled;
    console.log('PASS rejected credentials blocked sign-in and Exit cancelled startup');
  } finally {
    await controller.close();
    server.closeAllConnections();
    server.close();
  }
}

setTimeout(() => app.exit(1), 50000);
app.whenReady().then(run).then(() => app.exit(0), error => {
  console.error(error);
  app.exit(1);
});
