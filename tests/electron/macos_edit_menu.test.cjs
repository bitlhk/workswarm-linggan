const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../../jiuwenswarm/channels/desktop/electron/main.cjs'), 'utf8');

test('startup retains native Mac editing even with SSO disabled', () => {
  assert.match(source, /Menu\.setApplicationMenu\(process\.platform === 'darwin'\s*\? Menu\.buildFromTemplate\(\[\{ role: 'appMenu' \}, \{ role: 'editMenu' \}\]\)/);
});

test('SSO menu retains editing roles alongside account actions', () => {
  const start = source.indexOf("Menu.setApplicationMenu(Menu.buildFromTemplate([");
  const end = source.indexOf('mainWindow.setMenuBarVisibility', start);
  assert.ok(start > 0 && end > start);
  assert.match(source.slice(start, end), /role: 'editMenu'/);
  assert.match(source.slice(start, end), /Sign out/);
});
