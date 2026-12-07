// The server buttons in jsdom against a fake manager whose jobs the test runs by hand: start, stop, restart, save
// and force stop, the status chip, the job's end, saving files and switching servers. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { NOW } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

const ISLAND = 'test-island';
/** A server as GET servers lists it. */
const srv = (id, name, extra = {}) => ({
  id,
  name,
  container: `ark-${id}`,
  state: 'running',
  status: 'Up 2 hours',
  job: null,
  canStart: true,
  canStop: true,
  saveCooldown: 0,
  crash: { loop: false, runs: 0, crashes: 0, failedLoad: false, lastSave: NOW - 600, since: null, restarts: 0 },
  ...extra,
});

/** A fake manager with two servers whose state and jobs the test sets (fake.island, fake.job, fake.docker). */
function serverFake() {
  const fake = { island: {}, job: null, docker: true, put: [] };
  const startJob = (action) => () => {
    fake.job = { action, started: NOW, running: true, log: '' };
    return { job: fake.job };
  };
  fake.answers = {
    'GET servers': () => ({
      servers: [srv(ISLAND, 'Test Island', { ...fake.island, job: fake.job }), srv('test-center', 'Test Center')],
      docker: fake.docker,
    }),
    [`POST servers/${ISLAND}/save`]: startJob('save'),
    [`POST servers/${ISLAND}/stop`]: startJob('stop'),
    [`POST servers/${ISLAND}/restart`]: startJob('restart'),
    [`POST servers/${ISLAND}/start`]: startJob('start'),
    [`POST servers/${ISLAND}/forcestop`]: startJob('forcestop'),
  };
  return fake;
}
/** End the fake's job with EXIT and LOG, then let the page see it. */
async function endJob(page, fake, exitCode, log) {
  fake.job = { ...fake.job, running: false, exitCode, log };
  page.window.eval('refreshServerStatus()');
  await page.settle();
}
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));

test('Save world runs a save job; the chip and the buttons follow it, and its end is announced', async (t) => {
  const fake = serverFake();
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    assert.equal(page.$('#srvState').textContent, 'Running');
    assert.equal(page.$('#btnStart').disabled, true);
    await page.click('#btnSaveWorld');
    assert.match(page.toast(), /Saving the world/);
    assert.equal(page.$('#srvState').textContent, 'Saving world…');
    assert.equal(page.$('#btnStop').disabled, true);
    await endJob(page, fake, 0, 'Saving…\nWorld saved (49.6 MB)');
    assert.equal(page.toast(), 'World save finished.\nWorld saved (49.6 MB)');
    fake.job = null;
    fake.island = { saveCooldown: 42 };
    page.window.eval('refreshServerStatus()');
    await page.settle();
    assert.equal(page.$('#btnSaveWorld').textContent, 'Save world (42s)');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Stop asks how long to warn players; a stop that fails on RCON offers a force stop', async (t) => {
  const fake = serverFake();
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.click('#btnStop');
    assert.match(page.question(), /Warn players how many minutes/);
    await page.answer(false);
    assert.deepEqual(sent(page, `POST /api/servers/${ISLAND}/stop`), []);
    await page.click('#btnStop');
    await page.answer(true, '2');
    assert.deepEqual(sent(page, `POST /api/servers/${ISLAND}/stop`), [{ warnMinutes: 2 }]);
    assert.match(page.toast(), /warns players, saves, then shuts down/);
    assert.equal(page.$('#logPanel').hidden, false);
    await endJob(page, fake, 1, 'one\ntwo\nRCON did not answer\nuse --force');
    assert.match(page.toast(), /^Stop failed\./);
    assert.match(page.question(), /Force stop Test Island\?\n\nStop couldn't talk to the server/);
    assert.match(page.question(), /Last save: .* \(10 min ago\)/);
    await page.answer(true);
    assert.equal(sent(page, `POST /api/servers/${ISLAND}/forcestop`).length, 1);
    assert.match(page.toast(), /Force stopping \(no save\)/);
  } finally {
    await page.close();
  }
});

test('a crash loop shows on the chip, with a Force stop button that explains why', async (t) => {
  const fake = serverFake();
  fake.island = { crash: { loop: true, runs: 4, crashes: 3, failedLoad: true, lastSave: null } };
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    assert.equal(page.$('#srvState').textContent, 'Running · crash loop?');
    assert.match(page.$('#srvState').title, /crashed 3 times.*FailedAndRestored/);
    assert.equal(page.$('#btnForce').hidden, false);
    await page.click('#btnForce');
    assert.match(page.question(), /The game crashed 3 times/);
    assert.match(page.question(), /No saved world found\./);
    await page.answer(false);
    assert.deepEqual(sent(page, `POST /api/servers/${ISLAND}/forcestop`), []);

    fake.island = { state: 'restarting', crash: { loop: false, runs: 5, crashes: 0, lastSave: NOW - 7200 * 3 } };
    page.window.eval('refreshServerStatus()');
    await page.settle();
    assert.equal(page.$('#srvState').textContent, 'Restarting · crash loop?');
    await page.click('#btnForce');
    assert.match(page.question(), /Docker keeps restarting the container\. The game has started 5 times/);
    assert.match(page.question(), /\(6 h ago\)/);
    await page.answer(false);

    for (const [island, text] of [
      [{ state: 'exited' }, 'Stopped'],
      [{ state: 'unknown' }, 'Status unknown'],
      [{ job: undefined }, 'Running'],
    ]) {
      fake.island = island;
      page.window.eval('refreshServerStatus()');
      await page.settle();
      assert.equal(page.$('#srvState').textContent, text);
    }
    for (const [job, text] of [
      [{ running: true, scheduled: 'daily restart', note: 'at 04:00' }, 'Scheduled restart…'],
      [{ running: true, guard: true }, 'Crash guard stopping…'],
      [{ running: true, action: 'something new' }, 'Working…'],
    ]) {
      fake.job = job;
      page.window.eval('refreshServerStatus()');
      await page.settle();
      assert.equal(page.$('#srvState').textContent, text);
    }
  } finally {
    await page.close();
  }
});

test('Restart with unsaved changes offers to save them first; a refused action shows why', async (t) => {
  const fake = serverFake();
  fake.answers[`POST servers/${ISLAND}/start`] = () => ({ status: 409, body: { error: 'Busy: a save is running.' } });
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Players');
    await page.type('input[type=number][data-id="c:XPMultiplier"]', '3');
    await page.click('#btnRestart');
    assert.match(page.question(), /You have unsaved changes\. Save them first/);
    await page.answer(true);
    assert.match(page.question(), /Warn players/);
    await page.answer(true, '0');
    const [put] = sent(page, `PUT /api/servers/${ISLAND}/files`);
    assert.match(put.files.G, /XPMultiplier=3/);
    assert.deepEqual(sent(page, `POST /api/servers/${ISLAND}/restart`), [{ warnMinutes: 0 }]);
    await endJob(page, fake, 0, 'Restarted');
    assert.equal(page.toast(), 'Restart finished.');
    page.window.eval("runServerAction('start')");
    await page.settle();
    assert.equal(page.toast(), 'Busy: a save is running.');
  } finally {
    await page.close();
  }
});

test('saving files warns before dropping -newsaveformat, and switching servers asks about unsaved changes', async (t) => {
  const fake = serverFake();
  let tries = 0;
  fake.answers[`PUT servers/${ISLAND}/files`] = (body) => {
    tries++;
    if (!body.allowSaveFormat)
      return { status: 400, body: { error: 'The world needs -newsaveformat.', code: 'newsaveformat' } };
    return { saved: ['server.env'], backup: 'config-backups/x' };
  };
  fake.docker = false;
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    assert.match(page.toast(), /Docker isn’t reachable/);
    await page.type('[data-id="e:SESSION_NAME"]', 'Renamed');
    await page.click('#save');
    await page.click('#reviewSave');
    assert.match(page.question(), /^Warning: The world needs -newsaveformat\./);
    await page.answer(false);
    assert.equal(tries, 1);
    await page.click('#save');
    await page.click('#reviewSave');
    await page.answer(true);
    assert.equal(tries, 3);
    assert.match(page.toast(), /Saved server\.env\. Previous versions: config-backups\/x\. Click Restart/);

    await page.type('[data-id="e:SESSION_NAME"]', 'Changed');
    const sel = page.$('#serverSel');
    sel.value = 'test-center';
    sel.dispatchEvent(new page.window.Event('change'));
    await page.settle();
    assert.equal(page.question(), 'Discard unsaved changes?');
    await page.answer(false);
    assert.equal(sel.value, ISLAND);
    sel.value = 'test-center';
    sel.dispatchEvent(new page.window.Event('change'));
    await page.settle();
    await page.answer(true);
    assert.equal(page.window.eval('state.server'), 'test-center');
    assert.equal(page.window.localStorage.getItem('arkServer'), 'test-center');
    sel.value = '__new';
    sel.dispatchEvent(new page.window.Event('change'));
    await page.settle();
    assert.equal(page.window.eval('state.cat'), 'New server');
  } finally {
    await page.close();
  }
});
