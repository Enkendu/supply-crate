// More of the Remove server page in jsdom: a running server (warning minutes, crash-loop note), a busy server,
// unsaved changes, a refused request, a removal followed while other servers are open, and removing the last
// server. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { NOW } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

const ISLAND = 'test-island';
const CENTER = 'test-center';
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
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

/**
 * A fake manager whose server list is FAKE.servers (a function, so a test can change it) and whose remove job is
 * FAKE.job; FAKE.refuse makes the remove request fail, FAKE.jobFails makes GET jobs fail once.
 */
function removeFake() {
  const fake = {
    job: null,
    refuse: false,
    jobFails: 0,
    servers: () => [srv(ISLAND, 'Test Island'), stoppedCenter()],
  };
  fake.answers = {
    'GET servers': () => ({ servers: fake.servers(), docker: true }),
    [`POST servers/${ISLAND}/remove`]: () => {
      if (fake.refuse) return { status: 409, body: { error: 'Busy: a backup is running.' } };
      fake.job = { action: 'remove', started: NOW, running: true, exitCode: null, log: 'Warning players…\n' };
      return { job: fake.job };
    },
    [`GET jobs/${ISLAND}`]: () => {
      if (fake.jobFails > 0) {
        fake.jobFails--;
        return { status: 502, body: { error: 'No answer' } };
      }
      return { job: fake.job };
    },
  };
  return fake;
}
const stoppedCenter = () => srv(CENTER, 'Test Center', { state: 'exited', status: 'Exited' });
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));

test('Remove server: a running server warns first; a stopped one has no warning; a crash loop says Force stop', async (t) => {
  const fake = removeFake();
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Remove server');
    assert.match(page.text(), /it warns players, saves and stops, then its stopped Docker container is removed/);
    assert.match(page.text(), /Archive\/test-island-removed-<date>\//);
    assert.equal(page.$('#rmWarn').disabled, false);
    assert.doesNotMatch(page.text(), /isn’t used|crash loop/);
    assert.equal(page.$('#rmName').placeholder, 'Test Island');

    fake.servers = () => [srv(ISLAND, 'Test Island', { crash: { ...crash, loop: true } }), stoppedCenter()];
    await page.type('#serverSel', CENTER);
    await page.type('#serverSel', ISLAND);
    await page.open('Remove server');
    assert.match(page.text(), /stuck in a crash loop\. A normal stop may fail; use Force stop first/);

    fake.servers = () => [srv(ISLAND, 'Test Island', { state: 'restarting' }), stoppedCenter()];
    await page.type('#serverSel', CENTER);
    await page.type('#serverSel', ISLAND);
    await page.open('Remove server');
    assert.match(page.text(), /stuck in a crash loop/);
    assert.equal(page.$('#rmWarn').disabled, false);

    await page.type('#serverSel', CENTER);
    await page.open('Remove server');
    assert.match(page.text(), /Remove Test Center/);
    assert.match(page.text(), /\(It’s stopped, so this isn’t used\.\)/);
    assert.equal(page.$('#rmWarn').disabled, true);
    assert.doesNotMatch(page.text(), /warns players|crash loop/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Remove server: a busy server can’t be removed; unsaved changes are asked about; a refusal is shown', async (t) => {
  const fake = removeFake();
  fake.servers = () => [
    srv(ISLAND, 'Test Island', { job: { action: 'backup', started: NOW, running: true, log: '' } }),
    srv(CENTER, 'Test Center'),
  ];
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Remove server');
    assert.match(page.text(), /Busy \(backup\); wait for it to finish\./);
    await page.type('#rmName', 'Test Island');
    assert.equal(page.$('#rmGo').disabled, true);

    fake.servers = () => [srv(ISLAND, 'Test Island'), srv(CENTER, 'Test Center')];
    await page.type('#serverSel', CENTER);
    await page.type('#serverSel', ISLAND);
    await page.open('Players');
    await page.type('input[type=number][data-id="c:XPMultiplier"]', '3');
    await page.open('Remove server');
    assert.doesNotMatch(page.text(), /Busy/);
    await page.type('#rmName', ` ${ISLAND} `);
    assert.equal(page.$('#rmGo').disabled, false);
    await page.type('#rmWarn', 'soon');
    await page.click('#rmGo');
    assert.equal(page.question(), 'You have unsaved settings changes for this server. They will be lost. Continue?');
    await page.answer(false);
    assert.equal(page.question(), '');
    assert.equal(sent(page, `POST /api/servers/${ISLAND}/remove`).length, 0);

    fake.refuse = true;
    await page.click('#rmGo');
    await page.answer(true);
    assert.match(
      page.question(),
      /Remove Test Island from the manager\?\n\nNothing is deleted: the folder is moved to Archive\//,
    );
    await page.answer(true);
    assert.deepEqual(sent(page, `POST /api/servers/${ISLAND}/remove`), [{ confirm: ISLAND, warnMinutes: 0 }]);
    assert.match(page.toast(), /Busy: a backup is running\./);
    assert.doesNotMatch(page.text(), /Removing…/);
    assert.equal(page.$('#rmGo').disabled, false);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Remove server: the log is followed through a missed answer, also while another server is open', async (t) => {
  const fake = removeFake();
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Remove server');
    await page.type('#rmName', 'Test Island');
    await page.type('#rmWarn', '-4');
    await page.click('#rmGo');
    await page.answer(true);
    assert.deepEqual(sent(page, `POST /api/servers/${ISLAND}/remove`), [{ confirm: 'Test Island', warnMinutes: 0 }]);
    assert.equal(page.$('.rmlog').textContent, '…');
    assert.match(page.text(), /Removing…/);
    assert.equal(page.$('#nav a[data-cat="Remove server"]').textContent, 'Remove server…');

    fake.jobFails = 1;
    await wait(1100);
    await page.settle();
    assert.equal(page.$('.rmlog').textContent, '…');
    await wait(1600);
    await page.settle();
    assert.equal(page.$('.rmlog').textContent, 'Warning players…');

    await page.type('#serverSel', CENTER);
    assert.equal(page.window.eval('state.server'), CENTER);
    fake.job = { ...fake.job, log: 'Warning players…\nSaving…\n' };
    await wait(1600);
    await page.settle();
    assert.doesNotMatch(page.text(), /Saving…/);
    assert.ok(page.menu().includes('Remove server'));

    await page.type('#serverSel', ISLAND);
    await page.open('Remove server');
    assert.match(page.text(), /Removing…/);
    assert.match(page.$('.rmlog').textContent, /Saving…/);
    fake.job = { ...fake.job, running: false, exitCode: 0, log: 'Warning players…\nSaving…\nDone.\n' };
    fake.servers = () => [srv(CENTER, 'Test Center')];
    await wait(1600);
    await page.settle();
    assert.equal(page.toast(), 'Removed Test Island. The folder was moved to Archive/. Nothing was deleted.');
    assert.equal(page.window.eval('state.server'), CENTER);
    assert.equal(page.$('#serverSel').value, CENTER);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Remove server: removing the last server opens New server', async (t) => {
  const fake = removeFake();
  fake.servers = () => [srv(ISLAND, 'Test Island')];
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Remove server');
    await page.type('#rmName', 'Test Island');
    await page.click('#rmGo');
    await page.answer(true);
    fake.job = {
      ...fake.job,
      running: false,
      exitCode: 0,
      log: 'Moved the server folder to Archive/test-island-removed-2. Nothing was deleted.\n',
    };
    fake.servers = () => [];
    await wait(1100);
    await page.settle();
    assert.equal(
      page.toast(),
      'Removed Test Island. The folder was moved to Archive/test-island-removed-2. Nothing was deleted.',
    );
    assert.equal(page.window.eval('state.cat'), 'New server');
    assert.equal(page.window.eval('state.server'), null);
    assert.ok(!page.menu().includes('Remove server'));
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Remove server: a removal that fails while another server is open; reopening shows the form again', async (t) => {
  const fake = removeFake();
  fake.servers = () => [
    srv(ISLAND, 'Test Island', { job: { action: 'remove', started: NOW, running: true, log: '' } }),
    stoppedCenter(),
  ];
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    assert.equal(page.$('#nav a[data-cat="Remove server"]').className.trim(), 'rmnav');
    await page.open('Remove server');
    assert.doesNotMatch(page.text(), /Busy/, 'its own remove job doesn’t count as busy');
    fake.servers = () => [srv(ISLAND, 'Test Island'), stoppedCenter()];
    await page.window.eval('refreshServerStatus()');
    await page.open('Remove server');
    await page.type('#rmName', 'Test Island');
    await page.click('#rmGo');
    await page.answer(true);
    await page.type('#serverSel', CENTER);
    await page.open('Players');
    fake.job = { ...fake.job, running: false, exitCode: 2, log: 'First line\nSecond line\nThird line\n' };
    await wait(1100);
    await page.settle();
    assert.equal(page.toast(), 'Remove stopped: Second line\nThird line');
    assert.equal(page.$('#toast').className, 'toast err');
    assert.equal(page.window.eval('state.cat'), 'Players', 'the page shown is left alone');
    assert.equal(page.window.eval('state.server'), CENTER);

    await page.type('#serverSel', ISLAND);
    await page.open('Remove server');
    assert.match(page.text(), /Not removed/, 'the failed removal is still shown for its own server');
    await page.type('#serverSel', CENTER);
    await page.open('Remove server');
    assert.match(page.text(), /Remove Test Center/);
    await page.type('#serverSel', ISLAND);
    await page.open('Remove server');
    assert.doesNotMatch(page.text(), /Not removed/, 'forgotten once another server’s Remove page was shown');
    assert.equal(page.$('#rmGo').disabled, true);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
