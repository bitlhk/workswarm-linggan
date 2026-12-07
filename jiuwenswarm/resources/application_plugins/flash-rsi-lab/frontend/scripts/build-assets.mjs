import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { extname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('..', import.meta.url));
const source = join(root, 'src');
const upstream = join(root, '../upstream/co-rsi-lab');
const upstreamFrontendDist = existsSync(join(upstream, 'frontend/dist/styles.css'))
  ? join(upstream, 'frontend/dist')
  : join(root, 'vendor/co-rsi-lab');
const dist = join(root, 'dist');
rmSync(dist, { recursive: true, force: true, maxRetries: 5, retryDelay: 50 });

const TEXT_EXTENSIONS = new Set(['.js', '.mjs', '.css', '.html', '.md', '.txt', '.json', '.svg']);
const toPosix = (p) => String(p).replace(/\\/g, '/');
const asciiSort = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

function normalizeBytes(from, raw) {
  const ext = extname(from).toLowerCase();
  const base = from.replace(/\\/g, '/').split('/').pop() || '';
  if (TEXT_EXTENSIONS.has(ext) || base === 'LICENSE') {
    const text = raw.toString('utf8').replace(/\r\n/g, '\n');
    return Buffer.from(text, 'utf8');
  }
  return raw;
}

const files = [];
function copy(from, target) {
  const posixTarget = toPosix(target);
  const bytes = normalizeBytes(from, readFileSync(from));
  const destination = join(dist, posixTarget);
  mkdirSync(join(destination, '..'), { recursive: true });
  writeFileSync(destination, bytes);
  files.push({
    path: posixTarget,
    sha256: createHash('sha256').update(bytes).digest('hex'),
    source: toPosix(relative(root, from)),
  });
}
function walk(directory) {
  for (const entry of readdirSync(directory, { withFileTypes: true }).sort((a, b) => asciiSort(a.name, b.name))) {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) walk(path);
    else if (entry.name.endsWith('.js')) copy(path, `src/${toPosix(relative(source, path))}`);
  }
}
walk(source);
copy(join(source, 'index.html'), 'index.html');
copy(join(source, 'lab.css'), 'lab.css');
copy(join(root, 'NOTICE.md'), 'NOTICE.md');
for (const name of ['styles.css', 'fonts.css', 'theme.js']) copy(join(upstreamFrontendDist, name), name);
for (const name of readdirSync(join(upstreamFrontendDist, 'fonts')).sort(asciiSort)) {
  copy(join(upstreamFrontendDist, 'fonts', name), `fonts/${name}`);
}
for (const name of ['LICENSE', 'Third_Party_Open_Source_Software_Notice.txt', 'source-manifest.json']) {
  copy(join(upstream, name), `legal/${name}`);
}
files.sort((a, b) => asciiSort(a.path, b.path));
writeFileSync(join(dist, 'build.json'), JSON.stringify({ schema_version: 1, entrypoint: 'index.html', files }, null, 2) + '\n');
console.log(`built ${files.length} assets into dist/`);
