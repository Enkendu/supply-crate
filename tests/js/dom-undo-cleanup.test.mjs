// The Backups page's Space used table and the undo-point clean-up setting, in jsdom against the fake manager.
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

const SID = 'test-island';
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));
const change = async (page, selector, value) => {
  const el = page.$(selector);
  if (el.type === 'checkbox') el.checked = value;
  else el.value = value;
  el.dispatchEvent(new page.window.Event('change'));
  await page.settle();
};
/** The fake manager's schedules answer with the test server's clean-up set to CLEANUP. */
const schedulesWith = (cleanup) => async () => {
  const { startFakeManager } = await import('../browser/fake-manager.mjs');
  const fake = await startFakeManager();
  try {
    const data = await (await fetch(new URL('api/schedules', fake.url))).json();
    data.servers.find((s) => s.id === SID).settings.cleanup = cleanup;
    return data;
  } finally {
    await fake.close();
  }
};

test('Backups: space used per kind, and the clean-up switch and count save right away', async () => {
  const on = await schedulesWith({ on: true, keep: 5 })();
  const page = await openEditorPage({ answers: { [`PUT schedules/${SID}`]: () => on } });
  try {
    await page.open('Backups');
    const space = page.$('#main').textContent;
    assert.match(space, /Backups140\.0 MB/);
    assert.match(space, /Settings backups120 KB/);
    assert.match(space, /All2/);
    assert.match(page.$('#bkCleanup').textContent, /Off: nothing is deleted automatically\./);
    await change(page, '#ucOn', true);
    assert.match(page.$('#bkCleanup').textContent, /On: older undo points are deleted automatically\./);
    assert.equal(page.$('#ucKeep').value, '5');
    await change(page, '#ucKeep', '2');
    assert.deepEqual(sent(page, `PUT /api/schedules/${SID}`), [{ cleanup: { on: true } }, { cleanup: { keep: 2 } }]);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Backups: the clean-up setting says when it could not be loaded or saved', async () => {
  const page = await openEditorPage({
    answers: { [`PUT schedules/${SID}`]: () => ({ status: 400, body: { error: 'Made-up refusal' } }) },
  });
  try {
    await page.open('Backups');
    await change(page, '#ucKeep', '20');
    assert.equal(page.toast(), 'Made-up refusal');
    assert.equal(page.$('#ucKeep').value, '3');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
  const failing = await openEditorPage({
    answers: { 'GET schedules': () => ({ status: 500, body: { error: 'Made-up failure' } }) },
  });
  try {
    await failing.open('Backups');
    assert.match(failing.$('#bkCleanup').textContent, /Couldn't load the clean-up setting: Made-up failure/);
    assert.deepEqual(failing.errors, []);
  } finally {
    await failing.close();
  }
});
