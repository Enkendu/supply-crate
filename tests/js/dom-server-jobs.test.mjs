// The server's jobs in jsdom: which server opens first, what the page reloads and says when a job it started
// ends, the Force stop question's reasons, and offering to save before a start. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { NOW } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

const ISLAND = 'test-island';
const CENTER = 'test-center';
const crash = { loop: false, runs: 0, crashes: 0, failedLoad: false, lastSave: NOW - 600, since: null, restarts: 0 };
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
  crash,
  ...extra,
});
const asked = (page, request) => page.fake.requests.filter((r) => r === request).length;
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));

/** A fake manager whose servers are FAKE.servers() and whose Test Island job is FAKE.job (set by its POSTs). */
function jobsFake() {
  const fake = { job: null, island: {}, servers: null };
  const startJob = (action) => () => {
    fake.job = { action, started: NOW, running: true, log: '' };
    return { job: fake.job };
  };
  fake.servers = () => [srv(ISLAND, 'Test Island', { ...fake.island, job: fake.job }), srv(CENTER, 'Test Center')];
  fake.answers = {
    'GET servers': () => ({ servers: fake.servers(), docker: true }),
    [`POST servers/${ISLAND}/start`]: startJob('start'),
    [`POST servers/${ISLAND}/restart`]: startJob('restart'),
    [`POST servers/${ISLAND}/save`]: startJob('save'),
    [`POST servers/${ISLAND}/backups/create`]: startJob('backup'),
    [`POST servers/${ISLAND}/backups/restore`]: startJob('restore'),
    [`POST servers/${ISLAND}/import`]: startJob('import'),
  };
  return fake;
}
/** End the fake's job with EXIT, LOG and EXTRA, then let the page see it. */
async function endJob(page, fake, exitCode, log, extra = {}) {
  fake.job = { ...fake.job, running: false, exitCode, log, ...extra };
  await page.window.eval('refreshServerStatus()');
  await page.settle();
}

test('the page opens the server opened last time, else the first; with no servers, New server', async () => {
  for (const [stored, servers, server, cat] of [
    [CENTER, [srv(ISLAND, 'Test Island'), srv(CENTER, 'Test Center')], CENTER, 'Administration'],
    ['gone', [srv(ISLAND, 'Test Island'), srv(CENTER, 'Test Center')], ISLAND, 'Administration'],
    [CENTER, [], null, 'New server'],
  ]) {
    const page = await openEditorPage({
      storage: { arkServer: stored },
      answers: { 'GET servers': () => ({ servers, docker: true }) },
    });
    try {
      assert.equal(page.window.eval('state.server'), server, `stored ${stored}`);
      assert.equal(page.window.eval('state.cat'), cat, `stored ${stored}`);
      assert.equal(page.$('#serverSel').value, server ?? '__new');
      assert.deepEqual(
        [...page.$('#serverSel').options].map((o) => o.value),
        [...servers.map((s) => s.id), '__new'],
      );
      assert.deepEqual(page.errors, []);
    } finally {
      await page.close();
    }
  }
});

test('a finished job reloads what it changed: backups, and the server after a restore or import', async (t) => {
  const fake = jobsFake();
  fake.answers[`GET servers/${ISLAND}/backups`] = () => ({
    current: { map: 'TheIsland', file: 'TheIsland.ark', exists: true, warnings: [], time: NOW - 60, size: 5e7 },
    items: [
      {
        id: 'b-1',
        kind: 'backup',
        scope: 'world',
        name: 'b-1',
        time: NOW - 600,
        size: 3e7,
        restorable: true,
        note: '',
      },
    ],
    state: 'running',
    job: null,
  });
  fake.answers[`GET servers/${ISLAND}/backups/format`] = () => ({ match: true, format: 'classic', text: '' });
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Backups');
    await page.click('#bkNow');
    const backupsBefore = asked(page, `GET /api/servers/${ISLAND}/backups`);
    await endJob(page, fake, 0, 'Saving…\nBackup written: b-2.tar.gz\n');
    assert.equal(page.toast(), 'Backup finished.\nBackup written: b-2.tar.gz');
    assert.equal(asked(page, `GET /api/servers/${ISLAND}/backups`), backupsBefore + 1);

    // a restore that changed the launch options reloads the server's files
    fake.job = null;
    await page.window.eval('refreshServerStatus()');
    await page.click('#bkReload');
    await page.click('[data-restore="0"]');
    await page.answer(true);
    await page.answer(true, '0');
    await page.answer(false);
    const filesBefore = asked(page, `GET /api/servers/${ISLAND}/files`);
    await endJob(page, fake, 0, 'Restored.\nDone.', { note: 'The launch options matched the world.' });
    assert.equal(page.toast(), 'Restore finished.');
    assert.equal(asked(page, `GET /api/servers/${ISLAND}/files`), filesBefore + 1);

    // a restore without that note doesn't
    fake.job = null;
    await page.window.eval('refreshServerStatus()');
    await page.click('#bkReload');
    await page.click('[data-restore="0"]');
    await page.answer(true);
    await page.answer(true, '0');
    await page.answer(false);
    const filesNow = asked(page, `GET /api/servers/${ISLAND}/files`);
    await endJob(page, fake, 0, 'Restored.');
    assert.equal(asked(page, `GET /api/servers/${ISLAND}/files`), filesNow);

    // a job that wasn't started here ends quietly
    fake.job = { action: 'backup', started: NOW + 5, running: true, log: '' };
    await page.window.eval('refreshServerStatus()');
    page.window.eval("toast('before')");
    await endJob(page, fake, 1, 'Not ours.');
    assert.equal(page.toast(), 'before');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('a finished import reloads the server; a failed job shows the end of its log', async (t) => {
  const fake = jobsFake();
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Players');
    page.window.eval(`watchJob('${ISLAND}', { started: ${NOW} })`);
    fake.job = { action: 'import', started: NOW, running: true, log: '' };
    const filesBefore = asked(page, `GET /api/servers/${ISLAND}/files`);
    await endJob(page, fake, 0, 'Imported.');
    assert.equal(page.toast(), 'World import finished.');
    assert.equal(asked(page, `GET /api/servers/${ISLAND}/files`), filesBefore + 1);
    assert.equal(page.window.eval('state.cat'), 'Players');

    await page.click('#btnSaveWorld');
    await endJob(page, fake, 3, 'one\ntwo\nthree\nfour\nfive\n');
    assert.equal(page.toast(), 'World save failed.\ntwo\nthree\nfour\nfive');
    assert.equal(page.$('#toast').className, 'toast err');
    assert.equal(page.question(), '', 'a save that fails on RCON offers no force stop');
    assert.equal(page.$('#logPanel').hidden, true, 'a save doesn’t open the server log');

    fake.job = null;
    await page.window.eval('refreshServerStatus()');
    await page.click('#btnRestart');
    await page.answer(true, '1');
    assert.deepEqual(sent(page, `POST /api/servers/${ISLAND}/restart`), [{ warnMinutes: 1 }]);
    await endJob(page, fake, 1, 'Stopping\nRCON did not answer');
    assert.match(page.question(), /^Force stop Test Island\?\n\nRestart couldn't talk to the server:\nStopping/);
    await page.answer(false);

    fake.job = null;
    await page.window.eval('refreshServerStatus()');
    await page.click('#btnRestart');
    await page.answer(true, '1');
    await endJob(page, fake, 1, 'Stopping\nThe disk is full');
    assert.equal(page.question(), '', 'not an RCON problem: no force stop offered');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Force stop explains a crash loop and how old the last save is', async (t) => {
  const fake = jobsFake();
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    for (const [island, reasons, last] of [
      [
        { crash: { ...crash, loop: true, crashes: 1, lastSave: NOW - 60 * 119 } },
        'The game crashed 1 time in the last 20 minutes.',
        '(119 min ago)',
      ],
      [
        { crash: { ...crash, loop: true, runs: 3, lastSave: NOW - 60 * 120 } },
        'The game has started 3 times in the last 20 minutes.',
        '(2 h ago)',
      ],
      [
        { crash: { ...crash, loop: true, runs: 3, since: NOW - 60, failedLoad: true } },
        'ARK couldn’t load the world in the last 20 minutes (it wrote a FailedAndRestored.bak).',
        '(10 min ago)',
      ],
      [{ crash: { ...crash, loop: true, runs: 2 } }, '', '(10 min ago)'],
    ]) {
      fake.island = island;
      await page.window.eval('refreshServerStatus()');
      await page.click('#btnForce');
      const q = page.question();
      if (reasons) assert.ok(q.startsWith(`Force stop Test Island?\n\n${reasons}\n\nNo in-game warning`), q);
      else assert.ok(q.startsWith('Force stop Test Island?\n\nNo in-game warning'), q);
      assert.ok(q.includes(last), q);
      await page.answer(false);
    }
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Start offers to save unsaved changes first; Save world doesn’t', async (t) => {
  const fake = jobsFake();
  fake.island = { state: 'exited', status: 'Exited (0)' };
  fake.answers[`PUT servers/${ISLAND}/files`] = () => ({ saved: ['GameUserSettings.ini'], backup: 'config-backups/x' });
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Players');
    await page.type('input[type=number][data-id="c:XPMultiplier"]', '3');
    await page.click('#btnStart');
    assert.equal(page.question(), 'You have unsaved changes. Save them first so the server uses them?');
    await page.answer(false);
    assert.equal(sent(page, `PUT /api/servers/${ISLAND}/files`).length, 0);
    assert.equal(page.toast(), 'Starting. First boot after an update can take 5–15 minutes.');
    assert.equal(page.$('#logPanel').hidden, false);

    fake.job = null;
    fake.island = { state: 'exited', status: 'Exited (0)' };
    await page.window.eval('refreshServerStatus()');
    await page.click('#btnStart');
    await page.answer(true);
    assert.equal(sent(page, `PUT /api/servers/${ISLAND}/files`).length, 1);
    assert.equal(
      page.toast(),
      'Starting. First boot after an update can take 5–15 minutes.',
      'the save’s own message is replaced by the start’s',
    );

    fake.job = null;
    fake.island = {};
    await page.window.eval('refreshServerStatus()');
    await page.type('input[type=number][data-id="c:XPMultiplier"]', '4');
    await page.click('#btnSaveWorld');
    assert.equal(page.question(), '');
    assert.equal(page.toast(), 'Saving the world… players can keep playing.');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
