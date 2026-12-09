import assert from 'node:assert/strict';
import { mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { test } from 'node:test';
import { build } from 'esbuild';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

const frontend = fileURLToPath(new URL('../', import.meta.url));
const outfile = path.join(frontend, 'node_modules/.cache/application-plugin-host/index.mjs');
mkdirSync(path.dirname(outfile), { recursive: true });
await build({
  entryPoints: [path.join(frontend, 'src/applicationPlugins/hostContributions.tsx')],
  outfile, bundle: true, packages: 'external', platform: 'node', format: 'esm', jsx: 'automatic',
  plugins: [{ name: 'bundled-module-fixture', setup(builder) {
    builder.onLoad({ filter: /bundledModules\.ts$/ }, () => ({
      loader: 'tsx', contents: `export const bundledModules = { fixture: {
        applicationPluginId: 'fixture',
        applicationPluginSidebarFooter: () => <span data-testid="fixture-account">Account</span>,
        applicationPluginConversationPanel: ({ sessionId }) => <span data-testid="fixture-panel">{sessionId}</span>,
      }, other: { applicationPluginId: 'other' } };`,
    }));
  } }],
});
const { ApplicationPluginHostProvider, ApplicationPluginSidebarFooter, ApplicationPluginConversationPanels } =
  await import(pathToFileURL(outfile));
const contribution = { plugin_id: 'fixture', plugin_version: '1.0.0', id: 'fixture',
  nav_key: 'app:fixture', title: 'Fixture', render_mode: 'none', position: 100 };
const children = React.createElement(React.Fragment, null,
  React.createElement(ApplicationPluginSidebarFooter),
  React.createElement(ApplicationPluginConversationPanels, { sessionId: 'web_firsttask' }));
const render = plugins => renderToStaticMarkup(React.createElement(ApplicationPluginHostProvider, { plugins }, children));

test('a bundled module cannot mount before the backend declares it', () => {
  assert.equal(render([]), '');
  assert.equal(renderToStaticMarkup(children), '');
});
test('enabled hidden contributions mount without needing a navigation page', () => {
  const html = render([contribution]);
  assert.match(html, /fixture-account/);
  assert.match(html, /fixture-panel/);
  assert.match(html, /web_firsttask/);
});
test('disabled or removed backend declarations remove their host contributions', () => {
  assert.equal(render([{ ...contribution, enabled: false }]), '');
  assert.equal(render([{ ...contribution, plugin_id: 'unregistered' }]), '');
  assert.equal(render([]), '');
});
test('multiple records for one application do not duplicate its views', () => {
  const html = render([contribution, { ...contribution, id: 'second' }]);
  assert.equal(html.match(/fixture-account/g)?.length, 1);
  assert.equal(html.match(/fixture-panel/g)?.length, 1);
});
