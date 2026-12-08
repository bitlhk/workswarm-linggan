// App startup retries must not outlive their connection context or total budget.
import assert from 'node:assert/strict';
import test from 'node:test';
import { build } from 'esbuild';

await build({
  entryPoints: ['src/services/desktopStartupConfig.ts'],
  bundle: true, platform: 'node', format: 'esm',
  outfile: 'node_modules/.cache/desktop-startup-config.mjs',
});
const { readDesktopStartupConfig } = await import('../node_modules/.cache/desktop-startup-config.mjs');

async function settle() {
  for (let index = 0; index < 8; index += 1) await Promise.resolve();
}

test('declarations and backend warming share one total startup budget', async (t) => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: 0 });
  const timeouts = [];
  const failure = Object.assign(new Error('Warming'), { code: 'RUNTIME_WARMING' });
  let declarations = false;
  const pending = readDesktopStartupConfig(async (timeoutMs) => {
    timeouts.push(timeoutMs);
    await new Promise((resolve) => setTimeout(resolve, timeoutMs));
    if (timeouts.length === 1) throw new Error('Declarations not ready');
    declarations = true;
    throw failure;
  }, { hasUsableDeclarations: () => declarations });
  const rejected = assert.rejects(pending, (error) => error === failure);
  for (const duration of [10_000, 1000, 10_000, 1000, 8000]) {
    t.mock.timers.tick(duration);
    await settle();
  }
  await rejected;
  assert.deepEqual(timeouts, [10_000, 10_000, 8000]);
});

test('context changes during retry stop further requests', async () => {
  let current = true;
  let release;
  let calls = 0;
  const pending = readDesktopStartupConfig(async () => {
    calls += 1;
    throw Object.assign(new Error('Disconnected'), { code: 'WS_DISCONNECTED' });
  }, {
    isCurrent: () => current,
    waitForRetry: () => new Promise((resolve) => { release = resolve; }),
  });
  await settle();
  current = false;
  release();
  await assert.rejects(pending, { name: 'AbortError' });
  assert.equal(calls, 1);
});

test('a late successful response from an old context is discarded', async () => {
  let current = true;
  let release;
  const pending = readDesktopStartupConfig(() => new Promise((resolve) => { release = resolve; }), {
    isCurrent: () => current,
  });
  current = false;
  release({ models: ['stale'] });
  await assert.rejects(pending, { name: 'AbortError' });
});

test('ready declarations do not turn business errors into startup retries', async () => {
  const failure = Object.assign(new Error('Denied'), { code: 'FORBIDDEN' });
  let calls = 0;
  await assert.rejects(readDesktopStartupConfig(async () => {
    calls += 1;
    throw failure;
  }, { hasUsableDeclarations: () => true }), (error) => error === failure);
  assert.equal(calls, 1);
});
