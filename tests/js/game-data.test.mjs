// Tests for the game-data store (editor/js/game-data.js) and the worlds list (editor/js/worlds.js). Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import vm from 'node:vm';
import { runEditorCode } from './editor-source.mjs';

/** game-data.js with a fake manager that answers reply for the game data, and a counter of redraws. */
function loadGameDataModule(reply, server = 's1') {
  const page = vm.createContext({
    state: { mode: 'api', server },
    openServerId: () => page.state.server,
    apiPath: (...parts) => parts.join('/'),
    apiGet: async () => reply,
    html: (s) => s.join(''),
    redraws: 0,
    setTimeout,
    clearTimeout,
  });
  runEditorCode(page, [
    'function rerenderGameDataPage() { redraws++; }',
    'game-data.js',
    'this.api = { loadGameData, needsGameData, currentGameData, gameDataArrived, gameDataList, gameDataItemName, normalRecipe, normalStackSize, normalEngram, normalCrate, dinoInfo };',
  ]);
  return page;
}

test('game data is loaded once per server and answers lookups', async () => {
  const page = loadGameDataModule({
    items: [{ cls: 'Item_C', name: 'Item' }],
    stacks: [{ cls: 'Item_C', stack: 100 }],
    engrams: [{ cls: 'EngramEntry_C' }],
    crates: [{ cls: 'Crate_C' }],
    dinos: [{ cls: 'Raptor_Character_BP_C', name: 'Raptor' }],
    names: { Item_C: 'Item' },
  });
  const g = page.api;
  assert.ok(g.needsGameData());
  assert.equal(g.currentGameData(), null);
  g.loadGameData();
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(page.redraws, 1);
  assert.ok(!g.needsGameData() && g.gameDataArrived());
  assert.equal(g.gameDataList('items').length, 1);
  assert.equal(g.gameDataList('nothing').length, 0);
  assert.equal(g.gameDataItemName('Item_C'), 'Item');
  assert.equal(g.normalRecipe('Item_C').name, 'Item');
  assert.equal(g.normalStackSize('Item_C').stack, 100);
  assert.ok(g.normalEngram('EngramEntry_C'));
  assert.ok(g.normalCrate('Crate_C'));
  assert.equal(g.normalCrate('Other_C'), null);
  assert.equal(g.dinoInfo('raptor_character_bp_c').name, 'Raptor');
  page.state.server = 's2'; // another server: nothing is known for it yet
  assert.ok(g.needsGameData());
  assert.equal(g.gameDataItemName('Item_C'), null);
  assert.equal(g.gameDataList('items').length, 0);
});

test('while the files are being read, the lists are empty', async () => {
  const page = loadGameDataModule({ scanning: true, done: 1, total: 9 });
  page.api.loadGameData();
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(page.api.currentGameData(), null);
  assert.ok(!page.api.gameDataArrived());
  assert.equal(page.api.gameDataList('items').length, 0);
  page.state.server = null; // stops the follow-up request the scan schedules
});

/** worlds.js with a fake manager that answers each request with the next of replies. */
function loadWorldsModule(replies) {
  const page = vm.createContext({
    asked: [],
    replies,
    errorMessage: (err) => err.message,
    apiPath: (...parts) => JSON.stringify(parts),
    apiGet: async (path) => {
      page.asked.push(path);
      const r = page.replies.shift();
      if (r instanceof Error) throw r;
      return r;
    },
  });
  runEditorCode(page, [
    'worlds.js',
    'this.api = { loadWorlds, worldsListedFor, worldsError, worldsList, forgetWorlds, findWorld };',
  ]);
  return page;
}

test('the worlds list remembers which server it leaves out', async () => {
  const page = loadWorldsModule([{ sources: [{ id: 'w1', map: 'TheIsland' }] }, new Error('offline')]);
  const w = page.api;
  assert.ok(!w.worldsListedFor('s1'));
  let called = 0;
  await w.loadWorlds('s1', () => called++);
  assert.equal(called, 1);
  assert.ok(w.worldsListedFor('s1'));
  assert.ok(!w.worldsListedFor(undefined));
  assert.equal(w.findWorld('w1').map, 'TheIsland');
  assert.equal(w.worldsList().length, 1);
  w.forgetWorlds();
  assert.ok(!w.worldsListedFor('s1'));
  assert.equal(w.worldsList().length, 0);
  await w.loadWorlds(undefined);
  assert.equal(w.worldsError(), 'offline');
  assert.equal(page.asked.length, 2);
});
