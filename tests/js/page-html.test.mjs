// Tests for the HTML of the Loot crates and Dino spawns pages (editor/js/loot-crates.js, dino-spawns.js), with
// made-up game data. The browser test clicks through them; these check what each part shows. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import vm from 'node:vm';
import { runEditorCode } from './editor-source.mjs';

const SECTION = '/script/shootergame.shootergamemode';
const LEVEL3 = 'SupplyCrate_Level03_C';
const CAVE = 'SupplyCrate_Cave_Tier2_C';
const AREA = 'DinoSpawnEntries_Beach_C';
/** Made-up game data: two crates (one with a missing loot file), three creatures and one spawn area. */
const GAME_DATA = {
  stacks: [
    { cls: 'PrimalItem_Pick_C', name: 'Pick' },
    { cls: 'PrimalItem_Hatchet_C', name: 'Hatchet' },
  ],
  crates: [
    {
      cls: LEVEL3,
      level: 3,
      dlc: '',
      minSets: 1,
      maxSets: 2,
      setsPower: 1,
      noRepeat: true,
      minQ: 1,
      maxQ: 1,
      sets: [
        {
          name: 'Tools',
          min: 1,
          max: 1,
          power: 1,
          weight: 1,
          noRepeat: true,
          entries: [
            {
              items: ['PrimalItem_Pick_C', 'PrimalItem_Hatchet_C'],
              weights: [1, 3],
              minQty: 1,
              maxQty: 1,
              minQ: 1,
              maxQ: 2,
              bp: false,
              bpChance: 0.1,
              weight: 1,
            },
            { items: [], weights: [], minQty: 1, maxQty: 1, minQ: 0, maxQ: 0, bp: true, bpChance: 0, weight: 2 },
          ],
        },
      ],
    },
    {
      cls: CAVE,
      level: 0,
      dlc: 'Scorched Earth',
      minSets: 1,
      maxSets: 1,
      setsPower: 1,
      noRepeat: false,
      minQ: 1,
      maxQ: 3,
      missing: 'Loot_Cave',
      sets: [{ name: '', min: 1, max: 2, power: 1, weight: 1, noRepeat: true, missing: 'Set_Cave', entries: [] }],
    },
  ],
  dinos: [
    { cls: 'Raptor_Character_BP_C', name: 'Raptor', tag: 'Raptor', dlc: '' },
    { cls: 'Rex_Character_BP_C', name: 'Rex', tag: 'Rex', dlc: '' },
    { cls: 'Rex_Character_BP_Aberrant_C', name: 'Aberrant Rex', tag: 'Rex', dlc: 'Aberration' },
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
const GAME_INI = [
  `[${SECTION}]`,
  'ConfigOverrideSupplyCrateItems=(SupplyCrateClassString="SupplyCrate_Broken',
  'DinoSpawnWeightMultipliers=(DinoNameTag=Rex,SpawnWeightMultiplier=2.0,OverrideSpawnLimitPercentage=True,SpawnLimitPercentage=0.2)',
  'DinoSpawnWeightMultipliers=(DinoNameTag=Dodo,SpawnWeightMultiplier=0.5)',
  'DinoSpawnWeightMultipliers=(DinoNameTag=Raptor',
  'NPCReplacements=(FromClassName="Dodo_Character_BP_C",ToClassName="")',
  'NPCReplacements=(FromClassName="Raptor_Character_BP_C",ToClassName="Rex_Character_BP_C")',
  'ConfigOverrideNPCSpawnEntriesContainer=(NPCSpawnEntriesContainerClassString="DinoSpawnEntries_ModArea_C")',
  '',
].join('\n');

/** Both pages with GAME_INI open in the manager, the game data above and quiet stand-ins for the rest. */
function loadPages({ gameData = GAME_DATA, mode = 'api', ini = GAME_INI } = {}) {
  const page = vm.createContext({ gameData, mode });
  runEditorCode(page, [
    'constants.js',
    'html.js',
    'ini-files.js',
    'state.js',
    'icons.js',
    'components.js',
    'loot-crates.js',
    'dino-spawns.js',
    `
      function currentGameData() { return gameData; }
      function gameDataArrived() { return !!gameData; }
      function gameDataList(key) { return gameData?.[key] || []; }
      function gameDataStatusHtml() { return html\`\`; }
      function normalCrate(cls) { return gameData?.crates.find((c) => sameCls(c.cls, cls)) || null; }
      function dinoInfo(cls) { return gameData?.dinos.find((d) => sameCls(d.cls, cls)) || null; }
      function itemName(cls) { return gameData?.stacks.find((i) => i.cls === cls)?.name || cls; }
      function updateSaveButton() {}
      function rerenderPage() {}
      function toast() {}
      state.mode = mode;
      state.M = new IniFile(${JSON.stringify(ini)});
      this.api = {
        state, lootState, dsState, lootPageHtml, dinoPageHtml, addLootOverride, addToArea, removeFromArea,
      };`,
  ]);
  return page.api;
}

test('the Loot crates list groups crates and marks changed, unreadable and unknown ones', () => {
  const p = loadPages();
  p.addLootOverride(LEVEL3, false);
  p.addLootOverride('SupplyCrate_FromAMod_C', true);
  p.lootState.open = null;
  const list = String(p.lootPageHtml());
  assert.match(list, /3 crates · 2 changed/);
  assert.match(list, /Needs level 3/);
  assert.match(list, /<h2>Scorched Earth<\/h2>/);
  assert.match(list, /<h2>Other crates<\/h2>/);
  assert.match(list, /Loot changed/);
  assert.match(list, /Extra loot added/);
  assert.match(list, /Not in the game files/);
  assert.match(list, /Couldn’t read this entry/);
  p.lootState.q = 'cave';
  p.lootState.adding = true;
  const found = String(p.lootPageHtml());
  assert.match(found, /· 1 shown/);
  assert.match(found, /Add a crate by its class name/);
});

test('a changed crate shows its editor, the picker, item chances and the normal loot', () => {
  const p = loadPages();
  p.addLootOverride(LEVEL3, false);
  let view = String(p.lootPageHtml());
  assert.match(view, /Replace the normal loot/);
  assert.match(view, /Normal loot \(for comparison\)/);
  assert.match(view, /data-ltdelitem="s0.e0"/);
  assert.match(view, /<span class="help">75%<\/span>/);
  assert.match(view, /No items yet/);
  assert.match(view, /<div>Pick <span class="help">25%<\/span>, Hatchet <span class="help">75%<\/span><\/div>/);
  assert.match(view, /<div><span class="help">No items<\/span><\/div>/);
  p.lootState.chances.add('s0.e0');
  p.lootState.pick = 's0.e0';
  p.lootState.pickQ = 'hatchet';
  view = String(p.lootPageHtml());
  assert.match(view, /data-lk="w1" data-lt="n" value="3"/);
  assert.match(view, /data-ltpickadd="s0.e0" data-cls="PrimalItem_Hatchet_C"/);
  assert.match(view, />Done</);
});

test('an unchanged crate offers Change and Add, and says when its loot files are missing', () => {
  const p = loadPages();
  p.lootState.open = CAVE;
  const view = String(p.lootPageHtml());
  assert.match(view, /Change this crate’s loot/);
  assert.match(view, /<code>Loot_Cave<\/code>\) wasn’t found/);
  assert.match(view, /Its loot file \(<code>Set_Cave<\/code>\) wasn’t found/);
  assert.match(view, /Gives 1 of these 1 set\. Item quality ×1–3\./);
  p.lootState.open = 'SupplyCrate_Unknown_C';
  assert.match(String(p.lootPageHtml()), /isn’t in the game files/);
  p.state.M = null;
  assert.match(String(p.lootPageHtml()), /Open a server/);
});

test('the Dino spawns page lists multipliers, replacements and spawn areas with their changes', () => {
  const p = loadPages();
  p.addToArea(AREA, 'Dodo_Character_BP_C');
  p.removeFromArea(AREA, 'Rex_Character_BP_C');
  p.dsState.pick = 'mult';
  p.dsState.pickQ = 'dodo';
  const main = String(p.dinoPageHtml());
  assert.match(main, /and 1 other kind \(Aberrant Rex\)/);
  assert.match(main, /more often/);
  assert.match(main, /less often/);
  assert.match(main, /% of a spawn area/);
  assert.match(main, /Couldn’t read this entry/);
  assert.match(main, /Doesn’t spawn/);
  assert.match(main, /Remove instead/);
  assert.match(main, /Creatures added/);
  assert.match(main, /Creatures removed/);
  assert.match(main, /Replaced by an override/);
  assert.match(main, /<h2>Other areas<\/h2>/);
  assert.match(main, /data-dspick="mult" data-cls="Dodo_Character_BP_C"/);
  p.dsState.q = 'raptor';
  assert.match(String(p.dinoPageHtml()), /2 spawn areas · 1 shown/);
});

test('an opened spawn area shows normal and added creatures with shares, groups and limits', () => {
  const p = loadPages();
  p.addToArea(AREA, 'Dodo_Character_BP_C');
  p.removeFromArea(AREA, 'Rex_Character_BP_C');
  p.removeFromArea(AREA, 'Dodo_Character_BP_C');
  p.dsState.open = AREA;
  p.dsState.pick = 'area';
  p.dsState.pickQ = 'rex';
  const view = String(p.dinoPageHtml());
  assert.match(view, /Removed here/);
  assert.match(view, /groups of up to 2/);
  assert.match(view, /at most 10% of the area/);
  assert.match(view, /Also listed as removed \(not a normal creature here\): Dodo/);
  assert.match(view, /<b>Dodo<\/b>/);
  assert.match(view, /data-dspick="area" data-cls="Rex_Character_BP_Aberrant_C"/);
  p.dsState.open = 'DinoSpawnEntries_ModArea_C';
  const odd = String(p.dinoPageHtml());
  assert.match(odd, /An override line replaces this area’s normal spawns/);
  assert.match(odd, /isn’t in the game files, so/);
  assert.match(odd, /None yet\./);
});

test('without game data (files opened in the browser) the pages say where crates and areas come from', () => {
  const p = loadPages({ gameData: null, mode: 'file', ini: `[${SECTION}]\n` });
  assert.match(String(p.lootPageHtml()), /No crate changes in this Game\.ini/);
  assert.match(String(p.lootPageHtml()), /Save<\/b> and a restart/);
  p.addLootOverride('SupplyCrate_FromAMod_C', true);
  const view = String(p.lootPageHtml());
  assert.match(view, /class="btn primary" data-ltmode="append"/);
  assert.match(view, /The sets below are added to the crate’s normal sets\./);
  assert.doesNotMatch(view, /Normal loot/);
  p.lootState.pick = 's0.e0';
  assert.match(String(p.lootPageHtml()), /Item class name, e\.g\. PrimalItem/);
  const dinos = String(p.dinoPageHtml());
  assert.match(dinos, /Spawn areas come from the server’s game files/);
  assert.match(dinos, /0 spawn areas/);
  p.dsState.pick = 'repl';
  assert.match(String(p.dinoPageHtml()), /Creature class name, e\.g\. Rex_Character_BP_C/);
  p.dsState.open = AREA;
  assert.match(String(p.dinoPageHtml()), /\(they haven’t been read yet\)/);
  p.state.M = null;
  assert.match(String(p.dinoPageHtml()), /Open a server/);
});

test('an area with many creatures lists eight names, group ranges and several kinds of one tag', () => {
  const names = ['Ant', 'Bee', 'Cat', 'Dog', 'Eel', 'Fox', 'Gnu', 'Hen', 'Ibis', 'Jay'];
  const dinos = names.map((n) => ({ cls: `${n}_Character_BP_C`, name: n, tag: 'Pack', dlc: 'Island' }));
  const gameData = {
    ...GAME_DATA,
    dinos,
    spawns: [
      {
        cls: AREA,
        dlc: 'Island',
        entries: [
          ...dinos.map((d) => ({ weight: 1, dinos: [d.cls] })),
          { weight: 1, dinos: [dinos[0].cls, dinos[0].cls, dinos[0].cls] },
        ],
        limits: [],
      },
    ],
  };
  const ini = `[${SECTION}]\nDinoSpawnWeightMultipliers=(DinoNameTag=Pack,SpawnWeightMultiplier=1)\n`;
  const p = loadPages({ gameData, ini });
  const main = String(p.dinoPageHtml());
  assert.match(main, /and 9 other kinds \(Bee, Cat, Dog…\)/);
  assert.match(main, /<span class="help">normal<\/span>/);
  assert.match(main, /Ant, Bee, Cat, Dog, Eel, Fox, Gnu, Hen and 2 more/);
  assert.match(main, /<h2>Island<\/h2>/);
  p.dsState.open = AREA;
  const view = String(p.dinoPageHtml());
  assert.match(view, /<span class="chip">Island<\/span>/);
  assert.match(view, /groups of 1–3/);
});
