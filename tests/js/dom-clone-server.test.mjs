// Clone this server, in jsdom against the fake manager: the Backups page button opens New server filled in from
// the server (name, settings to copy, mods, map, new passwords, fresh ports), the world is empty, a copy of the
// server's world or another one, and nothing starts unless ticked. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { NOW } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

const SID = 'test-island';
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));
const defaults = () => ({
  maps: [{ id: 'TheIsland', name: 'The Island' }],
  servers: [
    { id: SID, name: 'Test Island', map: 'TheIsland', mods: '111111111,222222222', hasJoinPassword: true },
    { id: 'modded', name: 'Modded', map: 'Caballus_P', mods: '555555555,111111111', hasJoinPassword: false },
  ],
  ports: { game: 7800, raw: 7801, query: 27100, rcon: 27101 },
  adminPassword: 'generatedpass123',
  preflight: { ok: true, checks: [] },
  root: '/servers',
});
const answers = {
  'GET new-server': defaults,
  'POST new-server': (body) => ({
    problems: [],
    plan: { name: body.name, folder: 'test-island-copy', container: 'ark-test-island-copy', world: body.world },
  }),
  'GET workshop': () => ({ items: {}, error: null }),
  'GET worlds': () => ({
    sources: [
      {
        id: `server:${SID}`,
        kind: 'server',
        group: 'Your servers',
        label: 'Test Island: current world',
        map: 'TheIsland',
        time: NOW - 600,
        size: 50_000_000,
        format: 'classic',
        version: 11,
        players: 0,
        tribes: 0,
        full: true,
        mods: ['111111111', '222222222'],
      },
    ],
  }),
};
const afterTyping = async (page) => {
  await new Promise((r) => setTimeout(r, 550));
  await page.settle();
};

test('Clone this server: New server filled in from the server, an empty world or a copy of its world', async () => {
  const page = await openEditorPage({ answers });
  try {
    await page.open('Backups');
    await page.click('#bkClone');
    await afterTyping(page);
    assert.equal(page.window.eval('state.cat'), 'New server');
    assert.match(page.text(), /Cloning Test Island: its settings, launch options and mods/);
    assert.equal(page.$('#nwName').value, 'Test Island (copy)');
    assert.equal(page.$('#nwCopy').value, SID);
    assert.equal(page.$('#nwMap').value, 'TheIsland');
    assert.equal(page.$('#nwAdmin').value, 'generatedpass123');
    assert.match(page.$('#nwJoin').value, /^\S{10}$/);
    assert.equal(page.$('#nwQuery').value, '27100');
    assert.equal(page.$('#nwStart').checked, false);
    assert.match(page.$('[data-wm=""]').className, /primary/);

    await page.click('[data-wm="clone"]');
    await afterTyping(page);
    assert.match(page.$('[data-wm="clone"]').className, /primary/);
    assert.match(page.text(), /Copies Test Island’s world from its latest save/);
    await page.click('#nwCreate');
    await page.settle();
    const body = sent(page, 'POST /api/new-server').filter((b) => !b.dryRun)[0];
    assert.equal(body.name, 'Test Island (copy)');
    assert.equal(body.world, `server:${SID}`);
    assert.equal(body.copyFrom, SID);
    assert.equal(body.mods, '111111111\n222222222');
    assert.equal(body.start, false);
    assert.ok(!('cloneOf' in body));

    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Clone this server: a mod map is kept; Empty world and Another world switch back', async () => {
  const page = await openEditorPage({ answers });
  try {
    page.window.eval(`state.server = 'modded'`);
    page.window.eval(`cloneServer('modded')`);
    await afterTyping(page);
    assert.equal(page.$('#nwName').value, 'Modded (copy)');
    assert.equal(page.$('#nwMap').value, '__mod');
    assert.equal(page.$('#nwMapName').value, 'Caballus_P');
    assert.equal(page.$('#nwMapMod').value, '555555555');
    assert.equal(page.$('#nwJoin').value, '');
    await page.click('[data-wm="import"]');
    await afterTyping(page);
    assert.match(page.$('[data-wm="import"]').className, /primary/);
    await page.click('[data-wm=""]');
    assert.match(page.$('[data-wm=""]').className, /primary/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
