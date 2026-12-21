// The All servers page: save, back up or restart every server, and each server's result, in jsdom against the
// fake manager.
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';
import { ALL_RUN } from '../browser/fake-manager.mjs';

const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));

test('All servers: Save all asks first, then shows each server’s result until the run is over', async (t) => {
  let finished = false;
  const page = await openEditorPage({
    views: t,
    answers: { 'GET all-servers': () => ({ run: finished ? ALL_RUN('save', false) : null }) },
  });
  try {
    await page.open('All servers');
    assert.equal(page.document.querySelector('#main h2'), null);
    await page.click('[data-all="restart"]');
    assert.match(page.question(), /Restart every running server, one after another/);
    await page.answer(false);
    assert.deepEqual(page.fake.bodies, []);
    page.$('#allWarn').value = '0';
    page.$('#allWarn').dispatchEvent(new page.window.Event('change'));
    await page.click('[data-all="save"]');
    assert.match(page.question(), /Save the world of every running server/);
    await page.answer(true);
    assert.deepEqual(sent(page, 'POST /api/all-servers/save'), [{ warnMinutes: 0 }]);
    assert.equal(page.toast(), 'Save all: started.');
    assert.match(page.$('#main').textContent, /Save all: running/);
    assert.match(page.$('#main').textContent, /Test IslandRunning…/);
    assert.equal(page.$('[data-all="backup"]').disabled, true);
    finished = true;
    await page.runRepeatingTimers();
    assert.match(page.$('#main').textContent, /Save all: finished/);
    assert.match(page.$('#main').textContent, /Test Centerskipped: not running/);
    assert.equal(page.document.querySelector('#main td.text-bad'), null);
    assert.equal(page.$('[data-all="backup"]').disabled, false);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('All servers: a refused start and a failed load are shown', async () => {
  const page = await openEditorPage({
    answers: { 'POST all-servers/backup': () => ({ status: 409, body: { error: 'Made-up refusal' } }) },
  });
  try {
    await page.open('All servers');
    await page.click('[data-all="backup"]');
    await page.answer(true);
    assert.equal(page.toast(), 'Made-up refusal');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
  const failing = await openEditorPage({
    answers: { 'GET all-servers': () => ({ status: 500, body: { error: 'Made-up failure' } }) },
  });
  try {
    await failing.open('All servers');
    assert.match(failing.$('#main').textContent, /Couldn’t ask about the all-server actions: Made-up failure/);
    assert.deepEqual(failing.errors, []);
  } finally {
    await failing.close();
  }
});
