// The live server log panel in jsdom against the fake manager, with the log stream played by the test: lines of
// each kind, errors marked, pause and resume, clear, the size and filter buttons, and opening a terminal.
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

const SID = 'test-island';
const shown = (page) =>
  [...page.document.querySelectorAll('#logBody .ln')].map((d) => `${d.className}|${d.textContent}`);
const send = (stream, items) => stream.onmessage({ data: JSON.stringify(items) });

test('Server log: follow the log, mark errors, pause, resume, clear and close', async (t) => {
  const page = await openEditorPage({
    views: t,
    answers: {
      [`POST servers/${SID}/terminal`]: () => ({ status: 409, body: { error: 'Made-up refusal' } }),
    },
  });
  try {
    await page.click('#btnLog');
    assert.equal(page.$('#logPanel').hidden, false);
    assert.equal(page.$('#logSrv').textContent, 'Test Island');
    assert.equal(page.$('#logLive').textContent, 'connecting…');
    const stream = page.window.logStreams.at(-1);
    assert.equal(stream.url, `api/servers/${SID}/logs`);
    stream.onopen();
    assert.equal(page.$('#logLive').textContent, 'live');
    assert.equal(page.$('#logLive').className, 'live');
    send(stream, [
      { k: 'server', t: 'Server started' },
      { k: 'manager', t: 'Saved the world' },
      { k: 'info', t: 'Waiting for the server' },
      { k: 'other', t: 'Load failed: file missing' },
      { k: 'server', t: 'Connection refused' },
    ]);
    assert.deepEqual(shown(page), [
      'ln s|Server started',
      'ln m|▶ Saved the world',
      'ln i|Waiting for the server',
      'ln s e|Load failed: file missing',
      'ln s e|Connection refused',
    ]);

    await page.click('#logPause');
    assert.equal(page.$('#logPause').textContent, 'Resume');
    assert.equal(page.$('#logLive').className, 'live paused');
    send(stream, [{ k: 'server', t: 'held one' }]);
    send(stream, [{ k: 'server', t: 'held two' }]);
    assert.equal(page.$('#logLive').textContent, 'paused · 2 new');
    assert.equal(shown(page).length, 5);
    stream.onerror();
    assert.equal(page.$('#logLive').textContent, 'reconnecting…');
    assert.equal(page.$('#logLive').className, 'live off');
    stream.onopen();
    assert.equal(page.$('#logLive').textContent, 'paused');
    await page.click('#logPause');
    assert.equal(page.$('#logPause').textContent, 'Pause');
    assert.equal(page.$('#logLive').textContent, 'live');
    assert.deepEqual(shown(page).slice(-2), ['ln s|held one', 'ln s|held two']);

    await page.click('#logBig');
    assert.equal(page.$('#logBig').textContent, 'Shrink');
    assert.ok(page.$('#logPanel').classList.contains('big'));
    await page.click('#logBig');
    assert.equal(page.$('#logBig').textContent, 'Expand');
    page.$('#logShowS').checked = false;
    page.$('#logShowS').dispatchEvent(new page.window.Event('change'));
    page.$('#logShowM').checked = false;
    page.$('#logShowM').dispatchEvent(new page.window.Event('change'));
    assert.deepEqual([...page.$('#logBody').classList], ['logb', 'hide-s', 'hide-m']);
    page.$('#logShowS').checked = true;
    page.$('#logShowS').dispatchEvent(new page.window.Event('change'));
    assert.deepEqual([...page.$('#logBody').classList], ['logb', 'hide-m']);

    await page.click('#logTerm');
    assert.match(page.toast(), /Made-up refusal/);
    await page.click('#logClear');
    assert.deepEqual(shown(page), []);

    page.document.dispatchEvent(new page.window.KeyboardEvent('keydown', { key: 'Escape' }));
    assert.equal(page.$('#logPanel').hidden, true);
    assert.equal(stream.closed, true);
    page.document.dispatchEvent(new page.window.KeyboardEvent('keydown', { key: 'Escape' }));
    await page.click('#btnLog');
    assert.equal(page.window.logStreams.length, 2);
    await page.click('#logTerm');
    await page.click('#btnLog');
    assert.equal(page.$('#logPanel').hidden, true);
    assert.equal(page.window.logStreams.at(-1).closed, true);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Server log: opening another server follows its log; the terminal opens on the server PC', async (t) => {
  const page = await openEditorPage({
    views: t,
    answers: { 'POST servers/test-center/terminal': () => ({ terminal: 'a made-up terminal' }) },
  });
  try {
    await page.click('#btnLog');
    await page.type('#serverSel', 'test-center');
    assert.equal(page.window.logStreams.length, 2);
    assert.equal(page.window.logStreams[0].closed, true);
    assert.equal(page.window.logStreams[1].url, 'api/servers/test-center/logs');
    assert.equal(page.$('#logSrv').textContent, 'Test Center');
    await page.click('#logTerm');
    assert.match(page.toast(), /Opened a made-up terminal on the server PC\./);
    await page.click('#logClose');
    assert.equal(page.$('#logPanel').hidden, true);
    await page.type('#serverSel', 'test-island');
    assert.equal(page.window.logStreams.length, 2);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
