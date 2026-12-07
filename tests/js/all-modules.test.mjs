// Load every editor/js module, in the order editor/build.py joins them, so the coverage report counts every file
// (node only counts files a test loads), and check that loading only declares things. Run with: npm test
import assert from 'node:assert/strict';
import { readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';
import { loadPage, moduleOrder } from './editor-source.mjs';

test('startup.js imports every module, and the others only declare things when loaded', () => {
  const dir = fileURLToPath(new URL('../../editor/js/', import.meta.url));
  const files = readdirSync(dir).filter((f) => f.endsWith('.js'));
  assert.deepEqual(moduleOrder().sort(), files.sort());
  const { run } = loadPage();
  assert.equal(run('typeof initSchedules'), 'function');
  assert.equal(run('state.cat'), 'Administration');
});
