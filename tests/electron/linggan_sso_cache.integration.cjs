const { app, safeStorage } = require('electron');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const assert = require('node:assert/strict');
const { createSessionCache } = require('../../jiuwenswarm/channels/desktop/electron/linggan_sso.cjs');

// Run with Electron. No account credentials or network requests are used.
const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'linggan-os-cache-'));
app.setPath('userData', directory);
const timeout = setTimeout(() => app.exit(1), 15000);
app.whenReady().then(() => {
  assert.equal(safeStorage.isEncryptionAvailable(), true);
  if (process.platform === 'linux') assert.notEqual(safeStorage.getSelectedStorageBackend(), 'basic_text');
  const config = { login: 'https://sso.example/login', check: 'https://sso.example/check' };
  const cache = createSessionCache({ safeStorage, directory, config });
  const cookie = { name: 'app_session_id', value: 'synthetic-os-cache-session', secure: true, httpOnly: true };
  cache.save(cookie);
  const cacheDirectory = path.join(directory, 'linggan-sso');
  const filename = path.join(cacheDirectory, fs.readdirSync(cacheDirectory)[0]);
  assert.equal(fs.readFileSync(filename).includes(cookie.value), false);
  const reopened = createSessionCache({ safeStorage, directory, config });
  assert.deepEqual(reopened.load(), cookie);
  reopened.clear();
  assert.equal(reopened.load(), null);
  console.log('OS encrypted cache save/reopen/clear passed');
  clearTimeout(timeout);
  app.quit();
}).catch(error => {
  console.error(error.message);
  clearTimeout(timeout);
  app.exit(1);
});
