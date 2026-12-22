// Tests for what the Schedules page and the Discord alert switches show (editor/js/schedules.js), with made-up
// schedules as the manager sends them. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { loadPage } from './editor-source.mjs';

const NOW = 1_800_000_000;
/** One server's schedules: daily restart on Mon and Thu, update restarts on, crash guard off. */
function server(extra = {}) {
  return {
    id: 'srv1',
    state: 'running',
    settings: {
      restart: { on: true, time: '04:00', days: [0, 3] },
      updates: { on: true, every: 120 },
      warn: 5,
      players: 'countdown',
      crashGuard: false,
      messages: { on: false, every: 30, lines: [] },
      presetPlans: [],
    },
    presetSwitches: [],
    next: NOW + 3 * 3600 + 20 * 60,
    nextText: 'Mon 04:00',
    updateOnStart: true,
    ...extra,
  };
}
function schedules(srv, extra = {}) {
  return {
    now: NOW,
    nowText: '00:40',
    tz: 'UTC',
    servers: [srv],
    alerts: {
      channelId: '',
      crashes: true,
      restarts: false,
      updates: true,
      starts: false,
      stops: true,
      manualRestarts: false,
    },
    discord: { hasToken: true, commandChannel: '', alertChannel: '' },
    events: [],
    ...extra,
  };
}
/** The page code with server srv1 open and DATA as the loaded schedules. */
function open(data) {
  const { run } = loadPage();
  run(`state.server = 'srv1'; state.servers = [{ id: 'srv1', name: 'Test server' }];`);
  run(`schedulesState.data = ${JSON.stringify(data)}; schedulesState.err = null;`);
  return run;
}

test('the page shows the next restart, the settings and the recent activity', () => {
  const run = open(
    schedules(server(), {
      events: [
        { sid: 'srv1', when: 'Sun 23:00', name: 'Test server', text: 'Test server crashed.', log: ['line 1'] },
        { sid: 'srv1', when: 'Sun 22:00', name: 'Other', text: 'An update was found.' },
        { sid: 'srv2', when: 'Sun 21:00', name: '', text: 'Not this server.' },
      ],
    }),
  );
  const page = String(run('schedulesPageHtml()'));
  assert.match(page, /Schedules for Test server/);
  assert.match(page, /Next daily restart: <b>Mon 04:00<\/b> \(in 3 h 20 min\)/);
  assert.match(page, /data-day="0" title="Restarts on Mon"/);
  assert.match(page, /title="No restart on Tue"/);
  assert.match(page, /<option value="120" selected>2 hours<\/option>/);
  assert.match(page, /<option value="30" >30 min<\/option>/);
  assert.match(page, /<option value="0" >No countdown<\/option>/);
  assert.match(page, /Off: you still get an alert/);
  assert.match(page, /Not checked yet\. The first check is 15 minutes/);
  assert.match(page, /\(not set up yet\)/);
  assert.match(page, /<b>Test server<\/b> crashed\./);
  assert.match(page, /<b>Other<\/b>: An update was found\./);
  assert.match(page, /Last lines of the server log/);
  assert.doesNotMatch(page, /Not this server/);
  assert.equal(String(run('schedulesNavBadge()')), '<span class="n">04:00</span>');
  assert.match(String(run('scheduleSummaryHtml()')), /Daily restart 04:00 \(Mon, Thu\) · restarts for updates · /);
});

test('restarting, waiting for players, the crash guard and its stop show as notes and badges', () => {
  const busy = server({
    job: { running: true, scheduled: 'daily restart', guard: true },
    pending: { players: 1, reason: 'update restart', sinceText: '01:00' },
    awaitUp: { reason: 'update', sinceText: '00:30' },
  });
  let run = open(schedules(busy));
  const notes = String(run('scheduleStatusHtml(currentServerSchedule())'));
  assert.match(notes, /<b>Restarting now<\/b> \(daily restart\)/);
  assert.match(notes, /The crash guard is stopping this server/);
  assert.match(notes, /Waiting for 1 player to leave<\/b> before the update restart/);
  assert.match(notes, /Waiting for it to accept players again/);
  assert.equal(String(run('schedulesNavBadge()')), '<span class="d">restarting</span>');
  assert.match(String(run('scheduleSummaryHtml()')), /Waiting for players to leave.*Restarting now/s);

  const stopped = server({
    state: 'exited',
    next: null,
    crashStop: { at: NOW - 600, atText: '00:30', why: 'it crashed twice', force: true },
    settings: { ...server().settings, restart: { on: true, time: '04:00', days: [] }, crashGuard: true },
  });
  run = open(schedules(stopped));
  const page = String(run('schedulesPageHtml()'));
  assert.match(page, /The crash guard stopped this server<\/b> at 00:30: it crashed twice\. It was not saved\./);
  assert.match(page, /Daily restart: no day picked · only while the server is running/);
  assert.equal(String(run('schedulesNavBadge()')), '<span class="n bad">stopped</span>');
  run(`schedulesState.data.servers[0].crashStop = null; schedulesState.data.servers[0].pending = { players: 2 };`);
  assert.equal(String(run('schedulesNavBadge()')), '<span class="d">waiting</span>');
});

test('the update check says what it found', () => {
  const check = (c, extra = {}) =>
    String(open(schedules(server({ check: c, ...extra })))('scheduleCheckHtml(currentServerSchedule())'));
  assert.match(check(null, { checking: true }), /Checking for updates…/);
  assert.match(
    check({ atText: '01:00', game: true, gameText: 'build 2 is out', mods: [{ title: 'A' }, { title: 'B' }] }),
    /⬆ build 2 is out.*⬆ mod updates: A, B/s,
  );
  assert.match(check({ atText: '01:00', game: false, mods: [] }), /game up to date · mods up to date/);
  assert.match(
    check({ atText: '01:00', game: null, gameText: 'unknown', error: 'Steam timed out' }),
    /game: unknown · <span class="mdwhy">Steam timed out/,
  );
  assert.match(
    check(null, { settings: { ...server().settings, updates: { on: false, every: 60 } } }),
    /Not checked yet\.<\/span>/,
  );
});

test('times until the next restart read naturally', () => {
  const { run } = loadPage();
  assert.equal(run('formatTimeUntil(-5)'), 'now');
  assert.equal(run('formatTimeUntil(600)'), 'in 10 min');
  assert.equal(run('formatTimeUntil(3600)'), 'in 1 h');
  assert.equal(run('formatTimeUntil(11 * 3600 + 120)'), 'in 11 h');
});

test('the page says when the schedules are loading, failed or the server is unknown', () => {
  const { run } = loadPage();
  run(`state.server = 'srv1'; state.servers = [];`);
  assert.match(String(run('schedulesPageHtml()')), /Schedules for srv1<\/h2><div class="empty">Loading…/);
  assert.match(String(run('scheduleSummaryHtml()')), /Loading…/);
  assert.equal(String(run('schedulesNavBadge()')), '');
  run(`schedulesState.err = 'timed out';`);
  assert.match(String(run('schedulesPageHtml()')), /Couldn’t load the schedules: timed out/);
  assert.match(String(run('scheduleAlertsHtml()')), /Couldn’t load the alert settings: timed out/);
  run(`schedulesState.err = null; schedulesState.data = ${JSON.stringify(schedules(server({ id: 'other' })))};`);
  assert.match(String(run('schedulesPageHtml()')), /Loading…/);
  assert.equal(String(run('scheduleSummaryHtml()')), '');
  assert.match(String(run('schedulesAdminRowHtml()')), /Edit schedules…/);
});

test('the Discord alert switches follow the settings, and say what is missing', () => {
  let run = open(schedules(server(), { discord: { hasToken: false } }));
  assert.match(String(run('scheduleAlertsHtml()')), /Save the bot token above first/);
  run = open(
    schedules(server(), {
      events: [{ sid: '', t: NOW - 60, when: '00:39', text: 'Discord refused the message.' }],
    }),
  );
  const alerts = String(run('scheduleAlertsHtml()'));
  assert.match(alerts, /data-al="crashes" aria-label="Crashes and the crash guard" checked/);
  assert.match(alerts, /data-al="restarts" aria-label="Scheduled restarts" >/);
  const kinds = [...alerts.matchAll(/data-al="(\w+)"/g)].map((m) => m[1]);
  assert.deepEqual(
    kinds,
    ['crashes', 'restarts', 'updates', 'starts', 'stops', 'manualRestarts', 'lowDisk', 'presets', 'players'],
    'every alert kind has its own switch',
  );
  assert.match(alerts, /id="scTest" disabled/);
  assert.match(alerts, /No channel yet/);
  assert.match(alerts, /00:39: Discord refused the message\./);
  assert.match(alerts, /A channel ID \(right-click/);
  run = open(schedules(server(), { discord: { hasToken: true, commandChannel: '1', alertChannel: '1' } }));
  const ready = String(run('scheduleAlertsHtml()'));
  assert.match(ready, /Same as the commands channel/);
  assert.doesNotMatch(ready, /No channel yet/);
  assert.doesNotMatch(String(run('schedulesPageHtml()')), /not set up yet/);
  run(`schedulesState.data = null;`);
  assert.match(String(run('scheduleAlertsHtml()')), /Loading…/);
});

test('a server whose image does not update on start says update restarts are skipped', () => {
  const run = open(
    schedules(
      server({
        updateOnStart: false,
        settings: {
          ...server().settings,
          players: 'wait',
          restart: { on: false, time: '04:00', days: [0, 1, 2, 3, 4, 5, 6] },
        },
      }),
    ),
  );
  const page = String(run('schedulesPageHtml()'));
  assert.match(page, /<code>UPDATE_ON_START<\/code> off/);
  assert.match(page, /Waits until nobody is on/);
  assert.match(page, /No daily restart/);
  assert.match(String(run('scheduleSummaryHtml()')), /^No daily restart/);
  assert.equal(String(run('schedulesNavBadge()')), '');
});
