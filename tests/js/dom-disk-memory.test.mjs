// Disk and memory: the Backups page's section, the header's low disk space warning and the Discord bot page's
// low disk space alert, in jsdom against the fake manager.
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';
import { FAKE_SERVERS } from '../browser/fake-manager.mjs';

const GIB = 1024 ** 3;
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));

test('Backups: free disk, free memory and each running server, with warnings when low', async () => {
  const page = await openEditorPage();
  try {
    await page.open('Backups');
    const text = page.$('#dmBody').textContent;
    assert.match(text, /Servers’ drive412\.0 GB free of 1000\.0 GB/);
    assert.match(text, /Memory30\.0 GB available of 64\.0 GB/);
    assert.match(text, /Test Island9\.5 GB in use/);
    assert.doesNotMatch(text, /Less than/);
    assert.equal(page.$('#diskWarn').hidden, true);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
  const low = await openEditorPage({
    answers: {
      'GET resources': () => ({
        disk: { free: 8 * GIB, total: 500 * GIB },
        diskGb: 20,
        memory: { free: 4 * GIB, total: 32 * GIB },
        servers: [],
        docker: false,
      }),
    },
  });
  try {
    await low.open('Backups');
    const text = low.$('#dmBody').textContent;
    assert.match(text, /Less than 20 GB free on the servers’ drive/);
    assert.match(text, /Less than 12 GB of memory available/);
    assert.match(text, /Docker didn’t answer/);
    assert.ok(low.$('#dmBody .text-bad'));
    assert.deepEqual(low.errors, []);
  } finally {
    await low.close();
  }
});

test('Backups: the disk and memory section says when it could not be read, and Refresh asks again', async () => {
  let fail = true;
  const page = await openEditorPage({
    answers: {
      'GET resources': () =>
        fail
          ? { status: 500, body: { error: 'Made-up failure' } }
          : { disk: null, diskGb: 20, memory: null, servers: [], docker: true },
    },
  });
  try {
    await page.open('Backups');
    assert.match(page.$('#dmBody').textContent, /Couldn’t read the disk and memory figures: Made-up failure/);
    fail = false;
    await page.click('#dmReload');
    const text = page.$('#dmBody').textContent;
    assert.match(text, /Couldn’t read the drive/);
    assert.match(text, /Couldn’t read the memory/);
    assert.match(text, /No server is running\./);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Header: the low disk space warning shows when the drive is under the level', async () => {
  const lowDisk = { free: 8.25 * GIB, total: 500 * GIB, level: 20 * GIB };
  const page = await openEditorPage({
    answers: { 'GET servers': () => ({ servers: FAKE_SERVERS, docker: true, lowDisk }) },
  });
  try {
    const chip = page.$('#diskWarn');
    assert.equal(chip.hidden, false);
    assert.equal(chip.textContent, 'Low disk: 8.3 GB free');
    assert.match(chip.title, /Less than 20\.0 GB free/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Discord bot: the low disk space alert has its own switch and level', async () => {
  const page = await openEditorPage();
  try {
    await page.open('Discord bot');
    const sw = page.$('[data-al="lowDisk"]');
    assert.equal(sw.checked, false);
    assert.equal(page.$('#scDiskGb').value, '20');
    sw.checked = true;
    sw.dispatchEvent(new page.window.Event('change'));
    await page.settle();
    page.$('#scDiskGb').value = '50';
    page.$('#scDiskGb').dispatchEvent(new page.window.Event('change'));
    await page.settle();
    assert.deepEqual(sent(page, 'PUT /api/schedules/alerts'), [{ lowDisk: true }, { diskGb: '50' }]);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
