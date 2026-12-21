// More of the Backups page in jsdom: a stopped server with nothing saved yet, a busy server, long lists, a failed
// load, refused requests, restores of a stopped server, unsaved changes, and the import section's other paths.
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { NOW } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

const SID = 'test-island';
const item = (id, kind, scope, ago, extra = {}) => ({
  id,
  kind,
  scope,
  name: id,
  time: NOW - ago,
  size: 30_000_000,
  restorable: true,
  note: '',
  ...extra,
});
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));
const refuse = () => ({ status: 409, body: { error: 'Made-up refusal' } });
const crash = { loop: false, runs: 0, crashes: 0, failedLoad: false, lastSave: NOW - 600, since: null, restarts: 0 };
/** Test Island as GET servers lists it, with EXTRA. */
const island = (extra = {}) => ({
  id: SID,
  name: 'Test Island',
  container: `ark-${SID}`,
  state: 'running',
  status: 'Up 2 hours',
  job: null,
  canStart: true,
  canStop: true,
  saveCooldown: 0,
  crash,
  ...extra,
});
const WORLD = {
  id: 'server:test-center',
  kind: 'server',
  group: 'Your servers',
  label: 'Test Center: current world',
  map: 'TheIsland',
  time: NOW - 7200,
  size: 50_000_000,
  format: 'classic',
  version: 11,
  players: 0,
  tribes: 0,
  full: false,
  mods: [],
};

/**
 * A fake manager whose backups list is FAKE.list (current world, items, state), whose server is FAKE.island, and
 * whose answers FAKE.fail names (e.g. 'GET backups') fail.
 */
function backupsFake() {
  const fake = {
    fail: new Set(),
    island: island(),
    current: { map: 'TheIsland', file: 'TheIsland.ark', exists: true, warnings: [], time: NOW - 60, size: 5e7 },
    items: [],
    state: 'running',
    worlds: [WORLD],
  };
  const or = (key, answer) => (body, query) => (fake.fail.has(key) ? refuse() : answer(body, query));
  fake.answers = {
    'GET servers': () => ({ servers: [fake.island], docker: true }),
    [`GET servers/${SID}/backups`]: or('GET backups', () => ({
      current: fake.current,
      items: fake.items,
      state: fake.state,
      job: null,
    })),
    [`GET servers/${SID}/backups/format`]: or('GET format', () => ({
      match: false,
      format: 'classic',
      text: 'This world uses the classic save format.',
    })),
    [`POST servers/${SID}/backups/restore`]: or('POST restore', (body) =>
      body.id.startsWith('settings')
        ? { settings: { restored: ['Game.ini'], previous: 'config-backups/x' } }
        : { job: { action: 'restore', started: NOW, running: true, log: '' } },
    ),
    [`POST servers/${SID}/backups/create`]: or('POST create', () => ({
      job: { action: 'backup', started: NOW, running: true, log: '' },
    })),
    [`POST servers/${SID}/backups/delete`]: or('POST delete', (body) => ({ deleted: body.ids, freed: 3e7 })),
    [`POST servers/${SID}/import`]: or('POST import', () => ({
      job: { action: 'import', started: NOW, running: true, log: '' },
    })),
    'GET worlds': or('GET worlds', () => ({ sources: fake.worlds })),
  };
  return fake;
}
/** Make an unsaved settings change on the Players page, then come back to Backups. */
async function changeASetting(page) {
  await page.open('Players');
  await page.type('input[type=number][data-id="c:XPMultiplier"]', '3');
  await page.open('Backups');
}

test('Backups: a stopped server with nothing saved; a failed load can be tried again', async (t) => {
  const fake = backupsFake();
  fake.fail.add('GET backups');
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Backups');
    assert.equal(page.text(), 'Couldn’t load backups: Made-up refusalTry again');
    assert.equal(page.$('#nav a[data-cat="Backups"] .n').textContent, '');
    fake.fail.clear();
    fake.island = island({ state: 'exited', status: 'Exited (0)' });
    fake.state = 'exited';
    fake.current = { map: 'TheIsland', file: 'TheIsland.ark', exists: false, warnings: [] };
    await page.click('#bkReload');
    assert.match(page.text(), /No saved world yetTheIsland\.ark appears after the server’s first save\./);
    assert.equal(page.$('.cur .chip').textContent, 'Stopped');
    assert.equal(page.$('.cur .chip').className, 'chip off');
    assert.match(page.text(), /Writes a backup of the saved world\./);
    assert.equal(page.$('#bkNow').disabled, true);
    assert.equal(page.$('#bkImportJump').disabled, false);
    assert.match(page.text(), /No backups yet\./);
    assert.equal(page.document.querySelectorAll('#main h2').length, 6); // with Space used, Clean up, Disk and memory
    assert.equal(page.document.querySelector('#bkDelOld'), null);
    assert.equal(page.$('#nav a[data-cat="Backups"] .n').textContent, '0');
    await page.click('#bkRemove');
    assert.equal(page.window.eval('state.cat'), 'Remove server');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Backups: long lists show 8 rows until Show all; a busy server can’t restore or delete', async (t) => {
  const fake = backupsFake();
  fake.items = [
    ...Array.from({ length: 10 }, (_, i) => item(`backup-${i}`, 'backup', 'full', 3600 * (i + 1))),
    item('backup-old', 'backup', 'world', 86400 * 3, { restorable: false }),
    item('aside-1', 'aside', 'full', 30),
    item('aside-2', 'aside', 'world', 5000),
  ];
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Backups');
    const rows = () => page.document.querySelectorAll('table.bk')[0].querySelectorAll('tbody tr').length;
    assert.equal(rows(), 8);
    assert.equal(page.$('[data-more="backup"]').textContent, 'Show all 11');
    assert.equal(page.$('#nav a[data-cat="Backups"] .n').textContent, '11');
    const ago = [...page.document.querySelectorAll('.ago')].map((a) => a.textContent);
    assert.deepEqual(ago.slice(0, 3), ['60 min ago', '2 h ago', '3 h ago']);
    assert.ok(ago.includes('just now'));
    assert.ok(ago.includes('83 min ago'));
    await page.click('[data-more="backup"]');
    assert.equal(rows(), 11);
    assert.equal(page.$('[data-more="backup"]').textContent, 'Show fewer');
    const last = page.document.querySelectorAll('table.bk')[0].querySelectorAll('tbody tr')[10];
    assert.equal(last.className, 'no');
    assert.match(last.textContent, /3 days ago/);
    assert.equal(last.querySelector('[data-restore]'), null);
    assert.match(page.text(), /Keeps the newest one; frees 30\.0 MB\./);
    await page.click('[data-more="backup"]');
    assert.equal(rows(), 8);

    fake.island = island({ job: { action: 'save', started: NOW, running: true, log: '' } });
    await page.window.eval('refreshServerStatus()');
    await page.click('#bkReload');
    assert.match(page.text(), /The server is busy \(save\)\. Restore is available again when it finishes\./);
    assert.equal(page.$('#bkNow').disabled, true);
    assert.equal(page.$('#bkImportJump').disabled, true);
    assert.equal(page.$('#bkDelOld').disabled, true);
    assert.equal(page.$('#imOpen').disabled, true);
    assert.ok([...page.document.querySelectorAll('[data-restore], [data-bkdel]')].every((b) => b.disabled));
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Backups: refused requests are shown; a stopped server restores without a warning', async (t) => {
  const fake = backupsFake();
  fake.items = [
    item('backup-1', 'backup', 'full', 3600),
    item('settings-1', 'settings', 'settings', 1800, { note: 'Game.ini' }),
    item('aside-1', 'aside', 'full', 600),
  ];
  fake.fail = new Set(['POST create', 'POST delete', 'GET format']);
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Backups');
    await page.click('#bkNow');
    assert.equal(page.toast(), 'Made-up refusal');
    await page.click('[data-bkdel="2"]');
    assert.match(page.question(), /permanently deletes the world and player files that/);
    await page.answer(false);
    assert.equal(sent(page, `POST /api/servers/${SID}/backups/delete`).length, 0);
    await page.click('[data-bkdel="2"]');
    await page.answer(true);
    assert.equal(page.toast(), 'Made-up refusal');

    // no answer from the save-format check: the restore is asked without it
    await page.click('[data-restore="0"]');
    assert.match(page.question(), /This puts back the world, player profiles, tribes and mod data\./);
    assert.match(page.question(), /The server will warn players, save, and stop first\./);
    await page.answer(true);
    await page.answer(false);
    assert.equal(sent(page, `POST /api/servers/${SID}/backups/restore`).length, 0, 'no warning time: not restored');

    fake.fail = new Set(['POST restore']);
    fake.state = 'exited';
    fake.island = island({ state: 'exited', status: 'Exited (0)' });
    await page.click('#bkReload');
    await page.click('[data-restore="0"]');
    assert.match(page.question(), /Save format doesn’t match.*remove -newsaveformat from the launch options/s);
    await page.answer(false);
    assert.equal(page.question(), '');
    await page.click('[data-restore="0"]');
    await page.answer(true);
    assert.match(page.question(), /leave out -newsaveformat to fit this world\.\n\nYour current world/);
    await page.answer(true);
    assert.equal(page.question(), 'Start the server after restoring?');
    await page.answer(true);
    assert.deepEqual(sent(page, `POST /api/servers/${SID}/backups/restore`), [
      { id: 'backup-1', warnMinutes: 0, startAfter: true, matchFormat: true },
    ]);
    assert.equal(page.toast(), 'Made-up refusal');

    await page.click('[data-restore="1"]');
    assert.match(page.question(), /They apply the next time the server starts\./);
    await page.answer(true);
    assert.equal(page.toast(), 'Made-up refusal');

    fake.fail.clear();
    await page.click('[data-restore="0"]');
    await page.answer(true);
    await page.answer(true);
    await page.answer(false);
    assert.equal(page.toast(), 'Restoring… follow along in the Server log.');
    assert.equal(page.$('#logPanel').hidden, false);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Backups: unsaved changes are asked about before a settings restore or an import', async (t) => {
  const fake = backupsFake();
  fake.items = [item('settings-1', 'settings', 'settings', 1800, { note: 'Game.ini' })];
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await changeASetting(page);
    await page.click('[data-restore="0"]');
    assert.equal(page.question(), 'You have unsaved changes in the editor. They will be lost. Continue?');
    await page.answer(false);
    assert.equal(page.question(), '');
    await page.click('[data-restore="0"]');
    await page.answer(true);
    assert.match(page.question(), /The server keeps running; the restored settings apply the next time it starts/);
    await page.answer(false);
    assert.equal(sent(page, `POST /api/servers/${SID}/backups/restore`).length, 0);

    await page.click('#bkImportJump');
    await page.settle();
    assert.match(page.text(), /1 world for TheIsland found\./);
    assert.equal(page.$('#imGo').disabled, true);
    await page.type('#imSrc', WORLD.id);
    assert.equal(page.document.querySelector('#imMods'), null, 'a world without mods has no mods switch');
    await page.click('#imGo');
    assert.match(page.question(), /^You have unsaved changes in the editor\. The import may change server\.env/);
    await page.answer(false);
    assert.equal(page.question(), '');
    await page.click('#imGo');
    await page.answer(true);
    assert.match(page.question(), /the world only \(players and tribes stay as they are now\)/);
    assert.match(page.question(), /This world uses the classic save format; the launch options are set to match\./);
    await page.answer(false);
    await page.click('#imGo');
    await page.answer(true);
    await page.answer(true);
    assert.match(page.question(), /Warn players/);
    await page.answer(false);
    assert.equal(sent(page, `POST /api/servers/${SID}/import`).length, 0);
    await page.click('#imClose');
    assert.equal(page.document.querySelector('#imGo'), null);
    assert.equal(page.$('#imOpen').disabled, false);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Backups: the import section when looking for worlds fails, finds none, or the import is refused', async (t) => {
  const fake = backupsFake();
  fake.fail = new Set(['GET worlds']);
  fake.state = 'exited';
  fake.island = island({ state: 'exited', status: 'Exited (0)' });
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Backups');
    assert.match(page.text(), /Only worlds for TheIsland can go into this server\./);
    await page.click('#imOpen');
    await page.settle();
    assert.match(page.text(), /Couldn’t look for worlds: Made-up refusal/);
    fake.fail.clear();
    fake.worlds = [];
    await page.click('#imRetry');
    await page.settle();
    assert.match(page.text(), /No other worlds for TheIsland found\./);

    fake.worlds = [WORLD, { ...WORLD, id: 'server:other', label: 'Other: current world', full: true }];
    await page.click('#imClose');
    page.window.eval('forgetWorlds()');
    await page.click('#bkImportJump');
    await page.settle();
    assert.match(page.text(), /2 worlds for TheIsland found\./);
    assert.doesNotMatch(page.text(), /The server warns players, saves and stops first\./);
    await page.type('#imSrc', 'server:other');
    fake.fail.add('POST import');
    await page.click('#imGo');
    assert.match(page.question(), /the world, player profiles, tribes and mod data/);
    assert.doesNotMatch(page.question(), /warn players/);
    await page.answer(true);
    assert.equal(page.question(), 'Start the server after importing?');
    await page.answer(false);
    assert.deepEqual(sent(page, `POST /api/servers/${SID}/import`), [
      { source: 'server:other', warnMinutes: 0, startAfter: false, copyMods: false },
    ]);
    assert.equal(page.toast(), 'Made-up refusal');
    assert.ok(page.document.querySelector('#imGo'), 'the import form stays open');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Backups: opening another server forgets the first one’s list', async (t) => {
  const fake = backupsFake();
  fake.items = Array.from({ length: 9 }, (_, i) => item(`backup-${i}`, 'backup', 'full', 3600 * (i + 1)));
  fake.answers['GET servers'] = () => ({
    servers: [fake.island, island({ id: 'test-center', name: 'Test Center' })],
    docker: true,
  });
  fake.answers['GET servers/test-center/backups'] = () => ({
    current: fake.current,
    items: [item('c-1', 'backup', 'full', 60)],
    state: 'running',
    job: null,
  });
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Backups');
    await page.click('[data-more="backup"]');
    assert.equal(page.$('[data-more="backup"]').textContent, 'Show fewer');
    await page.type('#serverSel', 'test-center');
    await page.open('Backups');
    assert.equal(page.document.querySelectorAll('[data-restore]').length, 1);
    await page.type('#serverSel', SID);
    await page.open('Backups');
    assert.equal(page.$('[data-more="backup"]').textContent, 'Show all 9');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
