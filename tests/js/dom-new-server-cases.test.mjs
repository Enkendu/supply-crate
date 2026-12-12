// More of the New server page in jsdom: exactly what is sent to create a server, the first-start checks and the
// form's problems, failed requests, the mod names, worlds on mod maps, unsaved changes, and Cancel.
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { NOW } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

/** Wait for the page's typing timers (the plan is asked 300 ms, the mod names 500 ms after the last change). */
async function afterTyping(page) {
  await new Promise((r) => setTimeout(r, 550));
  await page.settle();
}
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));
const created = (page) => sent(page, 'POST /api/new-server').filter((b) => !b.dryRun);
const refuse = (error = 'Made-up refusal') => ({ status: 409, body: { error } });
const defaults = (extra = {}) => ({
  maps: [
    { id: 'TheIsland', name: 'The Island' },
    { id: 'TheCenter', name: 'The Center' },
  ],
  servers: [
    { id: 'test-island', name: 'Test Island', map: 'TheIsland', mods: '111111111,222222222' },
    { id: 'test-center', name: 'Test Center', map: '', mods: '' },
  ],
  ports: { game: 7800, raw: 7801, query: 27100, rcon: 27101 },
  adminPassword: 'generatedpass123',
  preflight: {
    ok: false,
    checks: [
      { level: 'ok', text: 'Docker is running' },
      { level: 'warn', text: 'Only 30 GB of disk free' },
      { level: 'bad', text: 'Only 4 GB of memory free' },
      { level: 'odd', text: 'A made-up check' },
    ],
  },
  root: '/servers',
  ...extra,
});
const world = (id, label, map, extra = {}) => ({
  id,
  kind: 'server',
  group: 'Your servers',
  label,
  map,
  time: NOW - 7200,
  size: 50_000_000,
  format: 'classic',
  version: 11,
  players: 0,
  tribes: 0,
  full: true,
  mods: [],
  ...extra,
});

/**
 * A fake manager for the wizard: FAKE.fail names answers that fail ('GET new-server', 'plan', 'create',
 * 'workshop'), FAKE.problems is what the plan finds, FAKE.made is what a create answers.
 */
function wizardFake() {
  const fake = {
    fail: new Set(),
    problems: [],
    made: null,
    workshop: {
      items: {
        111111111: { found: true, title: 'Test Mod One', app: 346110 },
        222222222: { found: true, title: 'Other Game Mod', app: 440 },
        333333333: { found: false },
      },
      error: null,
    },
  };
  fake.answers = {
    'GET new-server': () => (fake.fail.has('GET new-server') ? refuse() : defaults()),
    'POST new-server': (body) => {
      if (body.dryRun) {
        if (fake.fail.has('plan')) return refuse('The plan failed');
        const name = body.name || 'New Server';
        const folder = body.folder || name.toLowerCase().replace(/ /g, '-');
        return { problems: fake.problems, plan: { name, folder, container: `ark-${folder}`, world: body.world } };
      }
      if (fake.fail.has('create')) return { status: 500, body: { error: 'Disk full' } };
      return { status: 201, body: fake.made(body) };
    },
    'GET workshop': () => (fake.fail.has('workshop') ? refuse() : fake.workshop),
    'GET worlds': () => ({
      sources: [
        world('server:test-center', 'Test Center: current world', 'TheCenter'),
        world('archive:old', 'Old install', 'Caballus_P', { mods: ['444444444'], group: 'Archive' }),
      ],
    }),
  };
  return fake;
}

test('New server: Create sends the whole form; a started server opens with its log', async (t) => {
  const fake = wizardFake();
  fake.made = (body) => ({
    server: 'test-center',
    path: '/servers/big-one',
    plan: { name: body.name, folder: 'big-one', container: 'ark-big-one', world: '' },
    notes: [],
    job: { action: 'start', started: NOW, running: true, log: '' },
  });
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('New server');
    await page.type('#nwName', 'Big One');
    await page.type('#nwFolder', '  big-one  ');
    await page.type('#nwMap', '__mod');
    await page.type('#nwMapName', ' Caballus_P ');
    await page.type('#nwMapMod', ' 555555555 ');
    await page.type('#nwAdmin', 'admin-pass');
    await page.type('#nwJoin', 'join-pass');
    await page.type('#nwGame', '');
    assert.equal(page.$('#nwRaw').value, '');
    await page.type('#nwQuery', '27200');
    await page.type('#nwRcon', '27201');
    await page.type('#nwCopy', 'test-center');
    page.$('#nwStart').checked = true;
    page.$('#nwStart').dispatchEvent(new page.window.Event('change'));
    await afterTyping(page);
    assert.equal(page.$('#nwFolder').placeholder, 'big-one');
    assert.equal(page.$('#nwCtr').textContent, 'ark-big-one');
    assert.equal(page.$('#nwProblems').textContent, 'Ready. Creates /servers/big-one with container ark-big-one.');
    await page.click('#nwCreate');
    assert.deepEqual(created(page), [
      {
        dryRun: false,
        name: 'Big One',
        folder: 'big-one',
        world: '',
        map: 'Caballus_P',
        mapModId: '555555555',
        copyFrom: 'test-center',
        mods: '',
        adminPassword: 'admin-pass',
        joinPassword: 'join-pass',
        ports: { game: null, query: 27200, rcon: 27201 },
        start: true,
      },
    ]);
    assert.equal(
      page.toast(),
      'Created Big One in /servers/big-one. Starting: the first start downloads the game and mods and can take a long time.',
    );
    assert.equal(page.window.eval('state.server'), 'test-center');
    assert.equal(page.window.eval('state.cat'), 'Administration');
    assert.equal(page.$('#logPanel').hidden, false);

    // the form starts afresh next time
    await page.type('#serverSel', '__new');
    await page.settle();
    assert.equal(page.$('#nwName').value, '');
    assert.equal(page.$('#nwMap').value, 'TheIsland');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('New server: the first-start checks, the form’s problems, and a refused create', async (t) => {
  const fake = wizardFake();
  fake.problems = ['Give the server a name.', 'Port 27100 is in use.'];
  fake.fail.add('create');
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('New server');
    await afterTyping(page);
    const checks = [...page.document.querySelectorAll('.nwchk')].map((c) => `${c.className}|${c.textContent}`);
    assert.deepEqual(checks, [
      'nwchk ok|✓ Docker is running',
      'nwchk warn|! Only 30 GB of disk free',
      'nwchk bad|✕ Only 4 GB of memory free',
      'nwchk |! A made-up check',
    ]);
    assert.equal(page.$('#nwProblems').textContent, 'Port 27100 is in use.', 'no name yet: not nagged about it');
    assert.equal(page.$('#nwCreate').disabled, true);
    await page.type('#nwName', 'Three');
    await afterTyping(page);
    assert.equal(page.$('#nwProblems .note').innerHTML, 'Give the server a name.<br>Port 27100 is in use.');

    fake.problems = [];
    fake.fail.add('plan');
    await page.type('#nwName', 'Three!');
    await afterTyping(page);
    assert.equal(page.$('#nwProblems').textContent, 'The plan failed');
    assert.equal(page.$('#nwCtr').textContent, 'ark-…');
    assert.equal(page.$('#nwFolder').placeholder, 'made from the server name');
    assert.equal(page.$('#nwCreate').disabled, true);

    fake.fail.delete('plan');
    await page.type('#nwName', 'Three');
    await afterTyping(page);
    assert.equal(page.$('#nwCreate').disabled, false);
    assert.equal(page.$('#nwCreate').textContent, 'Create server');
    await page.click('#nwCreate');
    assert.equal(page.toast(), 'Not created: Disk full');
    assert.equal(page.question(), '');
    assert.equal(page.window.eval('state.cat'), 'New server');
    assert.equal(page.$('#nwName').value, 'Three');
    await afterTyping(page);
    assert.equal(page.$('#nwCreate').disabled, false);
    assert.equal(page.$('#nwCreate').textContent, 'Create server');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('New server: failed loads can be tried again; Free ports says when it fails', async (t) => {
  const fake = wizardFake();
  fake.fail.add('GET new-server');
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('New server');
    assert.equal(page.text(), 'Couldn’t prepare a new server: Made-up refusalTry again');
    fake.fail.clear();
    await page.click('#nwReload');
    assert.equal(page.$('#nwGame').value, '7800');
    fake.fail.add('GET new-server');
    await page.type('#nwGame', '7900');
    assert.equal(page.$('#nwRaw').value, '7901');
    await page.click('#nwPorts');
    assert.equal(page.toast(), 'Made-up refusal');
    assert.equal(page.$('#nwGame').value, '7900');
    // leaving and coming back keeps the form; a page opened after a failed load tries again
    await page.open('Players');
    await page.open('New server');
    assert.equal(page.$('#nwGame').value, '7900');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('New server: mod names say which mods aren’t on the Workshop or are for another game', async (t) => {
  const fake = wizardFake();
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('New server');
    await page.type('#nwMods', '111111111, 111111111;222222222 333333333 12 ?id=444 x?id=444444444');
    await afterTyping(page);
    assert.equal(
      page.$('#nwModNames').textContent,
      '1. Test Mod One · 2. Other Game Mod (not an ARK: Survival Evolved mod) · 3. 333333333: not on the Workshop · 4. 444444444',
    );
    fake.workshop = { ...fake.workshop, error: 'No Workshop key' };
    await page.type('#nwMods', '111111111');
    await afterTyping(page);
    assert.equal(page.$('#nwModNames').textContent, '1. Test Mod One (No Workshop key)');
    fake.fail.add('workshop');
    await page.type('#nwMods', '222222222');
    await afterTyping(page);
    assert.equal(page.$('#nwModNames').textContent, '');
    await page.type('#nwMods', 'not a mod');
    await afterTyping(page);
    assert.equal(page.$('#nwModNames').textContent, '');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('New server: copying settings offers that server’s mods; a world on a mod map sets the mod map', async (t) => {
  const fake = wizardFake();
  fake.made = (body) => ({
    server: 'test-center',
    path: '/servers/old',
    plan: { name: body.name, folder: 'old', container: 'ark-old', world: body.world },
    notes: ['First note.', 'Second note.'],
    job: { action: 'import', started: NOW, running: true, log: '' },
  });
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('New server');
    await page.type('#nwCopy', 'test-island');
    assert.equal(page.question(), '', 'nothing typed yet: replaced without asking');
    assert.equal(page.$('#nwMods').value, '111111111\n222222222');
    assert.match(page.text(), /Copies Test Island’s GameUserSettings\.ini/);
    await page.type('#nwMods', '999999999');
    await page.type('#nwCopy', 'test-island');
    assert.equal(page.question(), 'Replace the mod list with Test Island’s mods?');
    await page.answer(true);
    assert.equal(page.$('#nwMods').value, '111111111\n222222222');
    await page.type('#nwCopy', '');
    assert.equal(page.$('#nwMods').value, '', 'the copied list was not typed: replaced without asking');
    assert.match(page.text(), /Fresh settings: the game’s defaults\./);
    const copyChoices = [...page.$('#nwCopy').options].map((o) => o.textContent);
    assert.deepEqual(copyChoices.slice(-2), ['Copy from Test Island (TheIsland)', 'Copy from Test Center']);

    await page.click('[data-wm="import"]');
    await page.click('[data-wm="import"]');
    await afterTyping(page);
    await page.type('#nwWorld', 'archive:old');
    assert.equal(page.question(), '');
    assert.equal(page.$('#nwMap').value, '__mod');
    assert.equal(page.$('#nwMap').disabled, true);
    assert.equal(page.$('#nwMapName').value, 'Caballus_P');
    assert.equal(page.$('#nwMapName').disabled, true);
    assert.equal(page.$('#nwMods').value, '444444444');
    assert.match(page.text(), /Set by the world you’re importing\./);
    assert.equal(page.$('#nwCreate').textContent, 'Create and import world');
    await page.type('#nwName', 'Old');
    await afterTyping(page);
    await page.click('#nwCreate');
    const [body] = created(page);
    assert.equal(body.world, 'archive:old');
    assert.equal(body.map, 'Caballus_P');
    assert.equal(
      page.toast(),
      'Created Old in /servers/old. Importing the world. Follow along in the Server log.\nFirst note.\nSecond note.',
    );
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('New server: an import that starts says so; a new world clears the world picked', async (t) => {
  const fake = wizardFake();
  fake.made = (body) => ({
    server: 'test-center',
    path: '/servers/c',
    plan: { name: body.name, folder: 'c', container: 'ark-c', world: body.world },
    notes: [],
    job: null,
  });
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('New server');
    await page.click('[data-wm="import"]');
    await afterTyping(page);
    await page.type('#nwWorld', 'server:test-center');
    assert.equal(page.$('#nwMap').value, 'TheCenter');
    await page.click('[data-wm=""]');
    assert.equal(page.$('#nwMap').disabled, false);
    await page.click('[data-wm="import"]');
    assert.equal(page.$('#nwWorld').value, '', 'the world was cleared');
    await page.type('#nwWorld', 'server:test-center');
    await page.type('#nwName', 'C');
    page.$('#nwStart').checked = true;
    page.$('#nwStart').dispatchEvent(new page.window.Event('change'));
    await afterTyping(page);
    await page.click('#nwCreate');
    assert.equal(created(page)[0].world, 'server:test-center');
    assert.equal(
      page.toast(),
      'Created C in /servers/c. Importing the world, then starting (the first start downloads the game and mods and can take a long time). Follow along in the Server log.',
    );
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('New server: unsaved changes are asked about; Cancel goes back to the page it came from', async (t) => {
  const fake = wizardFake();
  fake.made = () => {
    throw new Error('not created in this test');
  };
  const page = await openEditorPage({ views: t, answers: fake.answers });
  try {
    await page.open('Players');
    await page.type('input[type=number][data-id="c:XPMultiplier"]', '3');
    await page.type('#serverSel', '__new');
    await page.settle();
    assert.equal(page.window.eval('state.cat'), 'New server');
    await page.type('#nwName', 'Four');
    await afterTyping(page);
    await page.click('#nwCreate');
    assert.match(page.question(), /^You have unsaved settings changes for Test Island\. Creating the new server/);
    await page.answer(false);
    assert.equal(created(page).length, 0);
    await page.click('#nwCancel');
    assert.equal(page.window.eval('state.cat'), 'Players');
    assert.equal(page.$('#serverSel').value, 'test-island');

    await page.open('Backups');
    await page.type('#serverSel', '__new');
    await page.settle();
    await page.click('#nwCancel');
    assert.equal(page.window.eval('state.cat'), 'Players', 'a server page is not gone back to');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
