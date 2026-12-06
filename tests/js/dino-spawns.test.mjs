// Tests for the spawn share maths of the Dino spawns page (editor/js/dino-spawns.js). Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import vm from 'node:vm';
import { editorSource } from './editor-source.mjs';

const AREA = 'DinoSpawnEntries_Test_C';
const SECTION = '/script/shootergame.shootergamemode';
/** A spawn area from the game files: raptors and a rex pair (weights 3 and 1). */
const GAME_DATA = {
  dinos: [
    { cls: 'Raptor_Character_BP_C', name: 'Raptor', tag: 'Raptor', dlc: '' },
    { cls: 'Rex_Character_BP_C', name: 'Rex', tag: 'Rex', dlc: '' },
    { cls: 'Dodo_Character_BP_C', name: 'Dodo', tag: 'Dodo', dlc: '' },
  ],
  spawns: [
    {
      cls: AREA,
      dlc: '',
      entries: [
        { weight: 3, dinos: ['Raptor_Character_BP_C'] },
        { weight: 1, dinos: ['Rex_Character_BP_C', 'Rex_Character_BP_C'] },
      ],
      limits: [{ dino: 'Rex_Character_BP_C', max: 0.1 }],
    },
  ],
};

/** dino-spawns.js with Game.ini text game open and the game data above. */
function loadDinoSpawns(game = `[${SECTION}]\n`) {
  const page = vm.createContext({ gameData: GAME_DATA });
  vm.runInContext(
    ['constants.js', 'html.js', 'ini-files.js', 'state.js', 'loot-crates.js', 'dino-spawns.js']
      .map(editorSource)
      .join('\n') +
      `
      function currentGameData() { return gameData; }
      function dinoInfo(cls) { return gameData.dinos.find((d) => sameCls(d.cls, cls)) || null; }
      function updateSaveButton() {}
      function rerenderPage() {}
      state.M = new IniFile(${JSON.stringify(game)});
      this.api = { state, areaState, weightForShare, addToArea, removeFromArea, undoRemove, dinoName };`,
    page,
  );
  return page.api;
}
const share = (a, cls) => a.per.find((p) => p.cls === cls);
const near = (actual, expected, within = 1e-9) =>
  assert.ok(Math.abs(actual - expected) < within, `${actual} is not ${expected}`);

test('the normal shares come from the entry weights; group sizes and limits are kept', () => {
  const a = loadDinoSpawns().areaState(AREA);
  near(share(a, 'Raptor_Character_BP_C').before, 75);
  near(share(a, 'Rex_Character_BP_C').before, 25);
  near(share(a, 'Rex_Character_BP_C').now, 25);
  assert.deepEqual([...share(a, 'Rex_Character_BP_C').sizes], [2]);
  assert.equal(a.limitOf('rex_character_bp_c'), 0.1);
  assert.equal(a.total, 4);
});

test('removing a creature takes its entries out; the others share the rest; undo brings it back', () => {
  const ds = loadDinoSpawns();
  ds.removeFromArea(AREA, 'Rex_Character_BP_C');
  let a = ds.areaState(AREA);
  assert.equal(a.isRemoved('REX_Character_BP_C'), true);
  near(share(a, 'Raptor_Character_BP_C').now, 100);
  near(share(a, 'Rex_Character_BP_C').now, 0);
  assert.match(
    ds.state.M.get(SECTION, 'ConfigSubtractNPCSpawnEntriesContainer'),
    /NPCClassString="Rex_Character_BP_C"/,
  );
  ds.undoRemove(AREA, 'Rex_Character_BP_C');
  a = ds.areaState(AREA);
  near(share(a, 'Rex_Character_BP_C').now, 25);
  assert.equal(ds.state.M.get(SECTION, 'ConfigSubtractNPCSpawnEntriesContainer'), undefined, 'the empty line goes');
});

test('an added creature starts at about 5% of the area', () => {
  const ds = loadDinoSpawns();
  ds.addToArea(AREA, 'Dodo_Character_BP_C');
  const a = ds.areaState(AREA);
  assert.equal(a.added.length, 1);
  assert.deepEqual([...a.added[0].dinos], ['Dodo_Character_BP_C']);
  near(a.added[0].weight / a.total, 0.05, 1e-4); // the weight is rounded to 4 decimals
  near(share(a, 'Raptor_Character_BP_C').now, 75 * 0.95, 1e-2);
});

test('the weight for a share makes the added entry that share of the area', () => {
  const ds = loadDinoSpawns();
  ds.addToArea(AREA, 'Dodo_Character_BP_C');
  for (const want of [1, 20, 50, 90]) {
    const w = ds.weightForShare(AREA, 0, want);
    const others = ds.areaState(AREA).total - ds.areaState(AREA).added[0].weight;
    near((w / (others + w)) * 100, want);
  }
});

test('a creature without game data gets a name from its class', () => {
  const ds = loadDinoSpawns();
  assert.equal(ds.dinoName('Raptor_Character_BP_C'), 'Raptor');
  assert.equal(ds.dinoName('Spino_Character_BP_Aberrant_C'), 'Spino (Aberrant)');
  assert.equal(ds.dinoName('SomethingElse_C'), 'SomethingElse_C');
  assert.equal(ds.dinoName(''), 'Nothing');
});
