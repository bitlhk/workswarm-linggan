import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';

const root = new URL('../', import.meta.url);
test('built page ships upstream skin, offline fonts, theme and license with deterministic asset hashes', () => {
  execFileSync(process.execPath, ['scripts/build-assets.mjs'], { cwd: root });
  const html = readFileSync(new URL('dist/index.html', root), 'utf8');
  assert.match(html,/fonts.css/); assert.match(html,/styles.css/); assert.match(html,/theme.js/); assert.match(html,/lab.css/);
  const first = readFileSync(new URL('dist/build.json',root),'utf8'); const manifest=JSON.parse(first);
  for (const asset of manifest.files) assert.equal(createHash('sha256').update(readFileSync(new URL(`dist/${asset.path}`,root))).digest('hex'),asset.sha256);
  assert.ok(manifest.files.some(item=>item.path==='fonts/JetBrainsMono-latin.woff2'));
  assert.ok(manifest.files.some(item=>item.path==='legal/LICENSE'));
  assert.match(readFileSync(new URL('dist/NOTICE.md',root),'utf8'),/Huawei/);
  execFileSync(process.execPath, ['scripts/build-assets.mjs'], { cwd: root });
  assert.equal(readFileSync(new URL('dist/build.json',root),'utf8'), first);
});
