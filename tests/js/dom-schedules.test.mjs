// The Schedules page in jsdom against the fake manager: every field and button saves its setting, the update check
// and cancelling a restart, and the notes for each state a server can be in (restarting, waiting for players,
// stopped by the crash guard...). Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { NOW } from '../browser/fake-manager.mjs';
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

/** The fake manager's schedules, with the test server's entry changed by CHANGE(entry, data). */
async function schedulesWith(change) {
  const { startFakeManager } = await import('../browser/fake-manager.mjs');
  const fake = await startFakeManager();
  try {
    const data = await (await fetch(new URL('api/schedules', fake.url))).json();
    change(
      data.servers.find((s) => s.id === SID),
      data,
    );
    return data;
  } finally {
    await fake.close();
  }
}

test('Schedules: each field, day and button saves right away; update check and cancel', async (t) => {
  const data = await schedulesWith(() => {});
  const page = await openEditorPage({
    views: t,
    answers: {
      'GET schedules': () => data,
      [`PUT schedules/${SID}`]: () => data,
      [`POST schedules/${SID}/check`]: () => ({ ok: true }),
      [`POST schedules/${SID}/cancel`]: () => ({ result: 'cancelled' }),
    },
  });
  try {
    await page.open('Schedules');
    assert.match(page.text(), /Next daily restart: Tomorrow 05:00 \(in 1 h\)/);
    assert.match(page.text(), /Last check 10 minutes ago: game up to date · mods up to date/);
    await change(page, '[data-k="restart.on"]', false);
    await change(page, '[data-k="restart.time"]', '');
    await change(page, '[data-k="restart.time"]', '04:30');
    await change(page, '[data-k="updates.on"]', true);
    await change(page, '[data-k="updates.every"]', '120');
    await change(page, '[data-k="warn"]', '5');
    await change(page, '[data-k="crashGuard"]', false);
    await page.click('[data-day="2"]');
    await page.click('[data-pl="countdown"]');
    await page.click('[data-pl="wait"]');
    assert.deepEqual(sent(page, `PUT /api/schedules/${SID}`), [
      { restart: { on: false } },
      { restart: { time: '04:30' } },
      { updates: { on: true } },
      { updates: { every: 120 } },
      { warn: 5 },
      { crashGuard: false },
      { restart: { days: [0, 1, 3, 4, 5, 6] } },
      { players: 'wait' },
    ]);
    assert.equal(page.toast(), 'Saved.');
    await page.click('[data-check]');
    assert.match(page.toast(), /Checking for updates… This can take a minute\./);
    assert.match(page.text(), /crashed and restarted itself/);
    assert.match(page.$('#scEvents pre').textContent, /Fatal error: made-up crash/);
    await page.click('[data-todiscord]');
    assert.equal(page.window.eval('state.cat'), 'Discord bot');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Schedules: the last day cannot be switched off while the daily restart is on; a refused save says why', async (t) => {
  const data = await schedulesWith((x) => (x.settings.restart.days = [3]));
  const page = await openEditorPage({
    views: t,
    answers: {
      'GET schedules': () => data,
      [`PUT schedules/${SID}`]: () => ({ status: 400, body: { error: 'Made-up refusal' } }),
      [`POST schedules/${SID}/check`]: () => ({ status: 409, body: { error: 'Already checking' } }),
    },
  });
  try {
    await page.open('Schedules');
    assert.match(page.text(), /Daily restart 05:00 \(Thu\)|Thu/);
    await page.click('[data-day="3"]');
    assert.match(page.toast(), /Pick at least one day, or switch the daily restart off\./);
    await page.click('[data-day="0"]');
    assert.match(page.toast(), /Made-up refusal/);
    await page.click('[data-check]');
    assert.match(page.toast(), /Already checking/);
    await page.open('Administration');
    assert.match(page.$('#scSummary').textContent, /Daily restart 05:00 \(Thu\) · no update restarts · crash guard on/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Schedules: notes for a restart under way, players to wait for, a crash guard stop, and updates found', async (t) => {
  const data = await schedulesWith((x, d) => {
    x.job = { action: 'restart', started: NOW - 60, running: true, scheduled: 'daily restart', guard: true, log: '' };
    x.pending = { reason: 'update restart', players: 1, sinceText: '11:50' };
    x.awaitUp = { reason: 'daily restart', sinceText: '11:55' };
    x.crashStop = { at: NOW - 120, atText: '11:58', why: 'it crashed 3 times in 10 minutes', force: true };
    x.check = {
      ...x.check,
      game: true,
      gameText: 'Game update available',
      mods: [
        { id: '1', title: 'Mod One' },
        { id: '2', title: 'Mod Two' },
      ],
      error: 'Steam did not answer',
    };
    x.next = null;
    x.state = 'stopped';
    d.discord.alertChannel = '';
  });
  const page = await openEditorPage({
    views: t,
    answers: {
      'GET schedules': () => data,
      [`POST schedules/${SID}/cancel`]: () => ({ result: 'countdown' }),
    },
  });
  try {
    await page.open('Schedules');
    const text = page.text();
    assert.match(text, /Restarting now \(daily restart\)/);
    assert.match(text, /The crash guard is stopping this server\./);
    assert.match(text, /Waiting for 1 player to leave before the update restart \(since 11:50;/);
    assert.doesNotMatch(text, /The crash guard stopped this server/);
    assert.match(text, /⬆ Game update available · ⬆ mod updates: Mod One, Mod Two · Steam did not answer/);
    assert.match(text, /Daily restart: no day picked · only while the server is running/);
    assert.match(text, /\(not set up yet\)/);
    await page.click('[data-cancel]');
    assert.match(page.question(), /Cancel this restart\? The server keeps running\./);
    await page.answer(false);
    await page.click('[data-cancel]');
    await page.answer(true);
    assert.match(page.toast(), /Cancelling the countdown…/);
    await page.open('Administration');
    assert.match(page.$('#scSummary').textContent, /Waiting for players to leave before the update restart\./);
    assert.match(page.$('#scSummary').textContent, /Restarting now \(daily restart\)\./);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Schedules: a server the crash guard stopped (and saved) says so until it is started again', async (t) => {
  const data = await schedulesWith((x) => {
    x.crashStop = { at: NOW - 120, atText: '11:58', why: 'the world did not load', force: false };
    x.state = 'stopped';
    x.check = null;
    x.settings.updates.on = true;
  });
  const page = await openEditorPage({ views: t, answers: { 'GET schedules': () => data } });
  try {
    await page.open('Schedules');
    assert.match(
      page.text(),
      /The crash guard stopped this server at 11:58: the world did not load\. It was saved first\./,
    );
    assert.match(page.text(), /Not checked yet\. The first check is 15 minutes after the server starts\./);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
