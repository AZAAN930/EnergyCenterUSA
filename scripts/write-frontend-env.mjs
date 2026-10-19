import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';

const root = resolve(import.meta.dirname, '..');

function loadEnvironmentFile(fileName) {
  const filePath = resolve(root, fileName);
  if (!existsSync(filePath)) return;

  for (const line of readFileSync(filePath, 'utf8').split(/\r?\n/)) {
    const match = line.match(/^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$/);
    if (!match || process.env[match[1]] !== undefined) continue;
    process.env[match[1]] = match[2].replace(/^(['"])(.*)\1$/, '$2');
  }
}

loadEnvironmentFile('.env.local');
loadEnvironmentFile('.env');

const apiBaseUrl = (process.env.PULSE_API_BASE_URL || '').trim().replace(/\/$/, '');
const contents = 'window.__PULSE_ENV__ = ' + JSON.stringify({ API_BASE_URL: apiBaseUrl }) + ';\n';

for (const relativePath of ['public/runtime-env.js', 'control-hub/public/runtime-env.js']) {
  const outputPath = resolve(root, relativePath);
  mkdirSync(dirname(outputPath), { recursive: true });
  writeFileSync(outputPath, contents, 'utf8');
}

console.log('Frontend API: ' + (apiBaseUrl || 'automatic host-based default'));