// The Loot crates and Dino spawns pages in jsdom against the fake manager: every button and field changes the
// right Game.ini line. Run with: npm test
import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

const SECTION = '/script/shootergame.shootergamemode';
let page;
before(async () => {
  page = await openEditorPage({ views: true });
});
after(() => page.close());
beforeEach((t) => page.viewsTo(t));

const lines = (key) =>
  JSON.parse(page.window.eval(`JSON.stringify(state.M.getAll(${JSON.stringify(SECTION)}, ${JSON.stringify(key)}))`));
const loot = () => lines('ConfigOverrideSupplyCrateItems');
async function change(selector, value) {
  const el = page.$(selector);
  if (el.type === 'checkbox') el.checked = value;
  else el.value = value;
  el.dispatchEvent(new page.window.Event('change'));
  await page.settle();
}

test('Loot crates: open a changed crate and edit its sets, entries, items and numbers', async () => {
  await page.open('Loot crates');
  await page.type('#ltQ', 'level 3');
  assert.match(page.text(), /1 crate · 1 changed · 1 shown/);
  await page.click('[data-ltopen="SupplyCrate_Level03_C"]');
  await page.click('[data-ltmode="append"]');
  assert.match(loot()[0], /bAppendItemSets=True/);
  await page.click('[data-ltmode="replace"]');
  await change('[data-lf="c"][data-lk="MaxItemSets"]', '3');
  assert.match(loot()[0], /MaxItemSets=3/);
  await change('[data-lf="c"][data-lk="MaxItemSets"]', '-2');
  assert.equal(page.toast(), 'Give a number of 0 or more.');
  await change('[data-lf="s0"][data-lk="SetName"]', ' Rocks ');
  assert.match(loot()[0], /SetName="Rocks"/);
  await change('[data-lf="s0.e0"][data-lk="bForceBlueprint"]', true);
  assert.match(loot()[0], /bForceBlueprint=True/);
  await change('[data-lf="s0.e0"][data-lk="ChanceToBeBlueprintOverride"]', '250');
  assert.match(loot()[0], /ChanceToBeBlueprintOverride=1(\.0+)?[,)]/);

  await page.click('[data-ltpick="s0.e0"]');
  await page.type('#ltPickQ', 'arrow');
  await page.click('[data-ltpickadd="s0.e0"][data-cls="PrimalItemAmmo_ArrowStone_C"]');
  assert.match(loot()[0], /ItemClassStrings=\("PrimalItemResource_Stone_C","PrimalItemAmmo_ArrowStone_C"\)/);
  await page.click('[data-ltpicknew="s0.e0"]');
  assert.match(page.toast(), /Type an item class name first/);
  await page.type('#ltPickQ', 'PrimalItem_FromAMod');
  await page.click('[data-ltpicknew="s0.e0"]');
  assert.match(loot()[0], /"PrimalItem_FromAMod_C"/);
  await page.click('#ltPickClose');
  await page.click('[data-ltchances="s0.e0"]');
  await change('[data-lf="s0.e0"][data-lk="w1"]', '4');
  assert.match(loot()[0], /ItemsWeights=\(1(\.0+)?,4(\.0+)?,1(\.0+)?\)/);
  await page.click('[data-ltchances="s0.e0"]');
  await page.click('[data-ltdelitem="s0.e0"][data-j="2"]');
  assert.doesNotMatch(loot()[0], /FromAMod/);

  await page.click('[data-ltaddent="0"]');
  await page.click('[data-ltdelent="s0.e1"]');
  await page.click('[data-ltaddset]');
  assert.equal((loot()[0].match(/SetName=/g) || []).length, 2);
  await page.click('[data-ltdelset="1"]');
  assert.equal(page.question(), 'Remove this set and all its entries?');
  await page.answer(true);
  assert.equal((loot()[0].match(/SetName=/g) || []).length, 1);

  await page.click('[data-ltreset]');
  assert.match(page.question(), /Undo all changes to Level 3\?/);
  await page.answer(true);
  assert.deepEqual(loot(), []);
  assert.match(page.text(), /Change this crate’s loot/);
  await page.click('[data-ltappend]');
  assert.match(loot()[0], /bAppendItemSets=True/);
  await page.click('[data-ltback]');
  assert.ok(page.$('#ltQ'));
});

test('Loot crates: add a crate by its class name', async () => {
  await page.type('#ltQ', '');
  await page.click('#ltAdd');
  await page.click('#ltNewCancel');
  await page.click('#ltAdd');
  page.$('#ltNew').value = 'SupplyCrate_FromAMod_C';
  await page.click('#ltNewOk');
  assert.match(loot().at(-1), /SupplyCrateClassString="SupplyCrate_FromAMod_C"/);
  assert.match(page.text(), /From AMod/);
  await page.click('[data-ltback]');
  await page.click('#ltAdd');
  page.$('#ltNew').value = 'SupplyCrate_Level03_C';
  await page.click('#ltNewOk');
  assert.match(page.text(), /← All crates/);
  await page.click('[data-ltback]');
});

test('Dino spawns: spawn more or less, replace everywhere, and pick creatures', async () => {
  await page.open('Dino spawns');
  const mult = () => lines('DinoSpawnWeightMultipliers');
  const repl = () => lines('NPCReplacements');
  await change('[data-dsm="0"][data-k="SpawnWeightMultiplier"]', '0');
  assert.match(page.toast(), /Give a number above 0/);
  await change('[data-dsm="0"][data-k="SpawnWeightMultiplier"]', '3');
  assert.match(mult()[0], /SpawnWeightMultiplier=3/);
  await change('[data-dsm="0"][data-k="OverrideSpawnLimitPercentage"]', true);
  await change('[data-dsm="0"][data-k="SpawnLimitPercentage"]', '150');
  assert.match(page.toast(), /percentage from 0 to 100/);
  await change('[data-dsm="0"][data-k="SpawnLimitPercentage"]', '25');
  assert.match(mult()[0], /SpawnLimitPercentage=0\.25/);

  await page.click('[data-dsadd="mult"]');
  await page.type('#dsPickQ', 'rex');
  await page.click('[data-dspick="mult"][data-cls="Rex_Character_BP_C"]');
  assert.match(mult().at(-1), /DinoNameTag=Rex/);
  await page.click('[data-dsadd="mult"]');
  await page.type('#dsPickQ', 'raptor');
  await page.click('[data-dspick="mult"][data-cls="Raptor_Character_BP_C"]');
  assert.match(page.toast(), /Raptor is already listed/);
  await page.click('[data-dsadd="mult"]');
  await page.type('#dsPickQ', 'not a tag!');
  await page.click('[data-dspicknew="mult"]');
  assert.match(page.toast(), /Type the creature’s tag/);
  await page.type('#dsPickQ', 'Wyvern');
  await page.click('[data-dspicknew="mult"]');
  assert.match(mult().at(-1), /DinoNameTag=Wyvern/);
  await page.click(`[data-dsmdel="${mult().length - 1}"]`);
  assert.equal(mult().length, 2);

  await page.click('[data-dsadd="repl"]');
  await page.type('#dsPickQ', '/Game/Mods/X/Wyvern_Character_BP_Fire');
  await page.click('[data-dspicknew="repl"]');
  assert.match(repl().at(-1), /FromClassName="Wyvern_Character_BP_Fire_C",ToClassName=""/);
  await page.click('[data-dsadd="repl"]');
  await page.type('#dsPickQ', 'dodo');
  await page.click('[data-dspick="repl"][data-cls="Dodo_Character_BP_C"]');
  assert.match(page.toast(), /Dodo is already listed/);
  await page.click('[data-dsreplto="1"]');
  await page.type('#dsPickQ', 'rex');
  await page.click('[data-dspick="to:1"][data-cls="Rex_Character_BP_C"]');
  assert.match(repl()[1], /ToClassName="Rex_Character_BP_C"/);
  await page.click('[data-dsreplnone="1"]');
  assert.match(repl()[1], /ToClassName=""/);
  await page.click('[data-dsrepldel="1"]');
  assert.equal(repl().length, 1);
  await page.click('[data-dsadd="repl"]');
  await page.click('#dsPickClose');
  await page.type('#dsQ', 'beach');
  assert.match(page.text(), /1 shown/);
});

test('Dino spawns: in a spawn area, remove and bring back creatures and change added ones', async () => {
  const added = () => lines('ConfigAddNPCSpawnEntriesContainer');
  const removed = () => lines('ConfigSubtractNPCSpawnEntriesContainer');
  await page.click('[data-dsopen="DinoSpawnEntries_Beach_C"]');
  await page.click('[data-dsrm="Dodo_Character_BP_C"]');
  assert.match(removed()[0], /Dodo_Character_BP_C/);
  await page.click('[data-dsunrm="Dodo_Character_BP_C"]');
  assert.deepEqual(removed(), []);
  await change('[data-dsshare="0"]', '150');
  assert.match(page.toast(), /share above 0 and below 100/);
  await change('[data-dsshare="0"]', '20');
  assert.match(added()[0], /EntryWeight=1(\.0+)?[,)]/);
  await change('[data-dslimit="0"]', '500');
  assert.match(page.toast(), /percentage from 0 to 100, or leave it empty/);
  await change('[data-dslimit="0"]', '30');
  assert.match(
    added()[0],
    /NPCSpawnLimits=\(\(NPCClassString="Rex_Character_BP_C",MaxPercentageOfDesiredNumToAllow=0\.3/,
  );
  await change('[data-dslimit="0"]', '');
  assert.doesNotMatch(added()[0], /NPCSpawnLimits/);
  await page.click('[data-dsadd="area"]');
  await page.type('#dsPickQ', 'dodo');
  await page.click('[data-dspick="area"][data-cls="Dodo_Character_BP_C"]');
  assert.match(added()[0], /Dodo_Character_BP_C/);
  await page.click('[data-dsadddel="1"]');
  await page.click('[data-dsadddel="0"]');
  assert.deepEqual(added(), []);
  await page.click('[data-dsback]');
  assert.match(page.text(), /Spawn areas/);
  assert.deepEqual(page.errors, []);
});
