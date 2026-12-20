// The header's status chip and server buttons in jsdom, for each state a server and its job can be in: the chip's
// text, colour and tooltip, and which buttons are on, off or shown. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { NOW } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

const ISLAND = 'test-island';
const crash = { loop: false, runs: 0, crashes: 0, failedLoad: false, lastSave: NOW - 600, since: null, restarts: 0 };
/** Test Island as GET servers lists it, with EXTRA. */
const island = (extra = {}) => ({
  id: ISLAND,
  name: 'Test Island',
  container: `ark-${ISLAND}`,
  state: 'running',
  status: 'Up 2 hours',
  job: null,
  canStart: true,
  canStop: true,
  saveCooldown: 0,
  crash,
  ...extra,
});
const job = (action, extra = {}) => ({ action, started: NOW, running: true, log: '', ...extra });

/**
 * What the header shows: the chip (text, class, tooltip) and each button as on, off or hidden.
 * @returns {{ chip: string, cls: string, title: string, buttons: string }}
 */
function header(page) {
  const chip = page.$('#srvState');
  const button = (id) => {
    const b = page.$(id);
    if (b.hidden) return '-';
    return b.disabled ? 'off' : 'on';
  };
  const names = ['#btnStart', '#btnStop', '#btnRestart', '#btnForce', '#btnSaveWorld'];
  return {
    chip: chip.textContent,
    cls: chip.className,
    title: chip.title,
    buttons: `${names.map((n) => `${n.slice(4)} ${button(n)}`).join(', ')} [${page.$('#btnSaveWorld').textContent}]`,
  };
}

// [what, Test Island's fields, expected header]
const CASES = [
  [
    'running',
    {},
    {
      chip: 'Running',
      cls: 'chip run',
      title: 'Up 2 hours',
      buttons: 'Start off, Stop on, Restart on, Force -, SaveWorld on [Save world]',
    },
  ],
  [
    'stopped',
    { state: 'exited', status: 'Exited (0)' },
    {
      chip: 'Stopped',
      cls: 'chip off',
      title: 'Exited (0)',
      buttons: 'Start on, Stop off, Restart off, Force -, SaveWorld off [Save world]',
    },
  ],
  [
    'stopped, no status',
    { state: 'exited', status: '' },
    {
      chip: 'Stopped',
      cls: 'chip off',
      title: 'exited',
      buttons: 'Start on, Stop off, Restart off, Force -, SaveWorld off [Save world]',
    },
  ],
  [
    'unknown',
    { state: 'unknown', status: '' },
    {
      chip: 'Status unknown',
      cls: 'chip off',
      title: 'unknown',
      buttons: 'Start on, Stop on, Restart on, Force -, SaveWorld on [Save world]',
    },
  ],
  [
    'restarting',
    { state: 'restarting', status: 'Restarting (1) 5 seconds ago' },
    {
      chip: 'Restarting · crash loop?',
      cls: 'chip bad',
      title: 'Docker keeps restarting the container. Restarting (1) 5 seconds ago',
      buttons: 'Start on, Stop off, Restart off, Force on, SaveWorld off [Save world]',
    },
  ],
  [
    'restarting, no status',
    { state: 'restarting', status: '' },
    {
      chip: 'Restarting · crash loop?',
      cls: 'chip bad',
      title: 'Docker keeps restarting the container. ',
      buttons: 'Start on, Stop off, Restart off, Force on, SaveWorld off [Save world]',
    },
  ],
  [
    'running in a crash loop',
    { crash: { ...crash, loop: true, crashes: 3 } },
    {
      chip: 'Running · crash loop?',
      cls: 'chip bad',
      buttons: 'Start off, Stop on, Restart on, Force on, SaveWorld on [Save world]',
    },
  ],
  [
    'crash loop, can’t stop',
    { crash: { ...crash, loop: true }, canStop: false },
    {
      chip: 'Running · crash loop?',
      cls: 'chip bad',
      buttons: 'Start off, Stop off, Restart off, Force -, SaveWorld on [Save world]',
    },
  ],
  [
    'can’t start',
    { state: 'exited', status: 'Exited (0)', canStart: false },
    {
      chip: 'Stopped',
      cls: 'chip off',
      title: 'Exited (0)',
      buttons: 'Start off, Stop off, Restart off, Force -, SaveWorld off [Save world]',
    },
  ],
  [
    'running, can’t start again',
    { canStart: false },
    {
      chip: 'Running',
      cls: 'chip run',
      title: 'Up 2 hours',
      buttons: 'Start off, Stop on, Restart off, Force -, SaveWorld on [Save world]',
    },
  ],
  [
    'save cool-down',
    { saveCooldown: 42 },
    {
      chip: 'Running',
      cls: 'chip run',
      title: 'Up 2 hours',
      buttons: 'Start off, Stop on, Restart on, Force -, SaveWorld off [Save world (42s)]',
    },
  ],
  [
    'scheduled restart',
    { job: job('restart', { scheduled: true, note: 'Daily restart' }), saveCooldown: 42 },
    {
      chip: 'Scheduled restart…',
      cls: 'chip busy',
      title: 'Daily restart',
      buttons: 'Start off, Stop off, Restart off, Force -, SaveWorld off [Save world]',
    },
  ],
  [
    'scheduled restart, no note',
    { job: job('restart', { scheduled: true }) },
    { chip: 'Scheduled restart…', cls: 'chip busy', title: '' },
  ],
  [
    'crash guard',
    { job: job('stop', { guard: true, note: 'Crashed 3 times' }), crash: { ...crash, loop: true } },
    {
      chip: 'Crash guard stopping…',
      cls: 'chip bad',
      title: 'Crashed 3 times',
      buttons: 'Start off, Stop off, Restart off, Force off, SaveWorld off [Save world]',
    },
  ],
  ['crash guard, no note', { job: job('stop', { guard: true }) }, { chip: 'Crash guard stopping…', title: '' }],
  ...[
    ['start', 'Starting…'],
    ['stop', 'Stopping (saving)…'],
    ['restart', 'Restarting…'],
    ['save', 'Saving world…'],
    ['forcestop', 'Force stopping…'],
    ['restore', 'Restoring…'],
    ['backup', 'Backing up…'],
    ['import', 'Importing world…'],
    ['remove', 'Removing…'],
    ['made-up', 'Working…'],
  ].map(([action, chip]) => [`a ${action} job`, { job: job(action) }, { chip, cls: 'chip busy', title: 'Up 2 hours' }]),
];

test('the status chip and the server buttons follow the server’s state and its job', async () => {
  const fake = { island: island() };
  const page = await openEditorPage({
    answers: { 'GET servers': () => ({ servers: [fake.island], docker: true }) },
  });
  try {
    for (const [what, fields, expected] of CASES) {
      // start each case from a plain running server, so a tooltip a busy chip keeps is the running one
      fake.island = island();
      await page.window.eval('refreshServerStatus()');
      fake.island = island(fields);
      await page.window.eval('refreshServerStatus()');
      const shown = header(page);
      for (const key of Object.keys(expected)) assert.equal(shown[key], expected[key], `${what}: ${key}`);
    }
    fake.island = island({ crash: { ...crash, loop: true, crashes: 3 } });
    await page.window.eval('refreshServerStatus()');
    assert.ok(page.$('#srvState').title.length > 0, 'a crash loop explains itself in the tooltip');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('with no server open the chip shows a dash; a failed status request changes nothing', async () => {
  const fake = { fail: false };
  const page = await openEditorPage({
    answers: {
      'GET servers': () =>
        fake.fail ? { status: 502, body: { error: 'No answer' } } : { servers: [island()], docker: true },
    },
  });
  try {
    fake.fail = true;
    await page.window.eval('refreshServerStatus()');
    assert.equal(page.$('#srvState').textContent, 'Running');
    fake.fail = false;
    page.window.eval('state.server = null');
    await page.window.eval('refreshServerStatus()');
    assert.equal(page.$('#srvState').textContent, '—');
    assert.equal(page.$('#srvState').className, 'chip');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
test('the tab title names the server and its status; a reload opens the page that was open', async () => {
  const page = await openEditorPage({
    answers: { 'GET servers': () => ({ servers: [island()], docker: true }) },
    storage: { arkPage: 'Raw files' },
  });
  try {
    assert.equal(page.window.eval('state.cat'), 'Raw files');
    assert.equal(page.document.title, 'Test Island · Running – ARK Server Settings');
    await page.open('Players');
    assert.equal(page.window.localStorage.getItem('arkPage'), 'Players');
  } finally {
    await page.close();
  }
});
