// The item pages in jsdom against the fake manager (its made-up game data): Crafting costs, Stack sizes and
// Engrams add, change and remove their Game.ini lines. Run with: npm test
import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { FIXTURE_FILES } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

const SECTION = '/script/shootergame.shootergamemode';
const STONE_WALL_COST =
  'ConfigOverrideItemCraftingCosts=(ItemClassString="PrimalItemStructure_StoneWall_C",BaseCraftingResourceRequirements=((ResourceItemTypeString="PrimalItemResource_Stone_C",BaseResourceRequirement=10.0,bCraftingRequireExactResourceType=False)))';
const STONE_STACK =
  'ConfigOverrideItemMaxQuantity=(ItemClassString="PrimalItemResource_Stone_C",Quantity=(MaxItemQuantity=200,bIgnoreMultiplier=True))';
// Game.ini with an exact copy of each line, and a line that can't be read.
const GAME =
  FIXTURE_FILES.GAME +
  `${STONE_WALL_COST}\n${STONE_STACK}\nConfigOverrideItemCraftingCosts=(broken\nConfigOverrideItemMaxQuantity=(broken\n`;

let page;
before(async () => {
  page = await openEditorPage({
    views: true,
    answers: {
      'GET servers/test-island/files': () => ({
        files: { G: FIXTURE_FILES.GUS, M: GAME, env: FIXTURE_FILES.ENV },
        names: { G: 'GameUserSettings.ini', M: 'Game.ini', env: 'server.env' },
        warnings: ['A made-up warning about the files.'],
      }),
    },
  });
});
after(() => page.close());
beforeEach((t) => page.viewsTo(t));

/** The lines of KEY in the open Game.ini. */
const lines = (key) =>
  JSON.parse(page.window.eval(`JSON.stringify(state.M.getAll(${JSON.stringify(SECTION)}, ${JSON.stringify(key)}))`));
const costs = () => lines('ConfigOverrideItemCraftingCosts');
const stacks = () => lines('ConfigOverrideItemMaxQuantity');
/** Set a field's value and send it the change event. */
async function change(selector, value) {
  const el = page.$(selector);
  if (el.type === 'checkbox') el.checked = value;
  else el.value = value;
  el.dispatchEvent(new page.window.Event('change'));
  await page.settle();
}

test('Administration shows the warnings the manager sent with the files', () => {
  assert.match(page.text(), /A made-up warning about the files\./);
});

test('Crafting costs: copies, unreadable lines, editing resources and the normal recipe', async () => {
  await page.open('Crafting costs');
  assert.match(page.text(), /1 item is listed more than once/);
  assert.match(page.text(), /Couldn’t read this entry/);
  await page.click('#crDedupe');
  assert.equal(costs().length, 2);
  assert.match(page.toast(), /^Removed .*Click Save to keep it\./);

  await page.click('[data-cropen="0"]');
  assert.match(page.text(), /Normal recipe: .*Use the normal recipe/s);
  await change('[data-cramt="0:0"]', '-1');
  assert.equal(page.toast(), 'The amount must be 0 or more.');
  await change('[data-cramt="0:0"]', '12');
  assert.match(costs()[0], /BaseResourceRequirement=12/);
  await change('[data-crex="0:0"]', true);
  assert.match(costs()[0], /bCraftingRequireExactResourceType=True/);
  await page.click('[data-crradd="0"]');
  assert.equal((costs()[0].match(/ResourceItemTypeString/g) || []).length, 2);
  await change('[data-crres="0:1"]', '__other');
  assert.match(page.question(), /Class name of the resource/);
  await page.answer(true, '/Game/Mods/X/PrimalItemResource_ModOre');
  assert.match(costs()[0], /PrimalItemResource_ModOre_C/);
  await change('[data-crres="0:1"]', '__other');
  await page.answer(true, 'not a class!');
  assert.equal(page.toast(), 'That doesn’t look like a class name.');
  await page.click('[data-crrdel="0:1"]');
  assert.doesNotMatch(costs()[0], /ModOre/);
  await page.click('[data-crnormal="0"]');
  assert.match(costs()[0], /BaseResourceRequirement=20/);
  assert.match(page.text(), /Same as yours/);
  await page.click('[data-cropen="0"]');
});

test('Crafting costs: add from the list or by class name, search, multiply and remove', async () => {
  await page.click('#crAdd');
  await page.type('#crPick', 'arrow');
  assert.match(page.text(), /Stone Arrow/);
  await page.click('[data-crpickadd="PrimalItemAmmo_ArrowStone_C"]');
  assert.match(costs().at(-1), /PrimalItemAmmo_ArrowStone_C/);
  assert.match(page.toast(), /Added Stone Arrow with its normal recipe/);
  await page.click('#crAdd');
  page.$('#crNew').value = 'nonsense here';
  await page.click('#crNewOk');
  assert.match(page.toast(), /doesn’t look like an item class name/);
  page.$('#crNew').value = 'PrimalItem_FromAMod_C';
  await page.press('#crNew', 'Enter');
  assert.match(costs().at(-1), /PrimalItem_FromAMod_C/);
  const first = page.document.querySelector('.crl .crrow');
  assert.match(first.textContent, /PrimalItem_FromAMod_C/, 'the newest entry is listed first');
  assert.match(first.textContent, /Just added/);
  assert.equal(page.document.activeElement, first.querySelector('[data-cramt]'));
  await page.click('#crAdd');
  page.$('#crNew').value = 'PrimalItemAmmo_ArrowStone_C';
  await page.click('#crNewOk');
  assert.match(page.toast(), /already has an entry/);
  await page.click('#crAdd');
  await page.press('#crPick', 'Escape');
  assert.equal(page.document.querySelector('#crPick'), null);

  await page.type('#crQ', 'arrow');
  page.$('#crMul').value = '-1';
  await page.click('#crMulGo');
  assert.equal(page.toast(), 'Give a number like 0.5 or 2.');
  page.$('#crMul').value = '3';
  await page.click('#crMulGo');
  assert.match(page.question(), /Multiply the costs of 1 item by 3\?/);
  await page.answer(true);
  assert.match(
    costs().find((l) => l.includes('ArrowStone')),
    /BaseResourceRequirement=3/,
  );
  await page.type('#crQ', '');

  const n = costs().length;
  await page.click(`[data-crdel="${n - 1}"]`);
  assert.match(page.question(), /Remove the crafting cost override for/);
  await page.answer(false);
  assert.equal(costs().length, n);
  await page.click(`[data-crdel="${n - 1}"]`);
  await page.answer(true);
  assert.equal(costs().length, n - 1);
});

test('Stack sizes: copies, change, normal, ignore the multiplier, add, set many and remove', async () => {
  await page.open('Stack sizes');
  await page.click('#stDedupe');
  assert.equal(stacks().length, 2);
  await change('[data-stmax="0"]', '0');
  assert.match(page.toast(), /whole number of 1 or more/);
  await change('[data-stmax="0"]', '500');
  assert.match(stacks()[0], /MaxItemQuantity=500/);
  await change('[data-stign="0"]', false);
  assert.match(stacks()[0], /bIgnoreMultiplier=False/);
  await page.click('[data-stnormal="0"]');
  assert.match(stacks()[0], /MaxItemQuantity=100/);

  await page.click('#stAdd');
  await page.type('#stPick', 'arrow');
  await page.click('[data-stpickadd="PrimalItemAmmo_ArrowStone_C"]');
  assert.match(stacks().at(-1), /ArrowStone_C",Quantity=\(MaxItemQuantity=100/);
  await page.click('#stAdd');
  page.$('#stNew').value = 'PrimalItemResource_Stone_C';
  await page.click('#stNewOk');
  assert.match(page.toast(), /already has an entry/);

  page.$('#stBulk').value = '0';
  await page.click('#stBulkSet');
  assert.equal(page.toast(), 'Give a number greater than 0.');
  page.$('#stBulk').value = '250';
  await page.click('#stBulkSet');
  assert.match(page.question(), /Set the stack size of 2 items to 250\?/);
  await page.answer(true);
  page.$('#stBulk').value = '2';
  await page.click('#stBulkMul');
  assert.match(page.question(), /Multiply the stack size of 2 items by 2\?/);
  await page.answer(true);
  assert.ok(stacks().filter((l) => /MaxItemQuantity=500/.test(l)).length === 2);
  await page.type('#stQ', 'nothing matches this');
  assert.equal(page.document.querySelector('#stBulk'), null);
  await page.type('#stQ', '');

  const n = stacks().length;
  await page.click(`[data-stdel="${n - 1}"]`);
  await page.answer(true);
  assert.equal(stacks().length, n - 1);
});

test('Engrams: level, points, hidden, prerequisites, free at a level, normal, add and remove', async () => {
  await page.open('Engrams');
  const ov = () => lines('OverrideNamedEngramEntries');
  const au = () => lines('EngramEntryAutoUnlocks');
  const c = 'EngramEntry_StoneWall_C';
  await change(`[data-enlevel="${c}"]`, '1.5');
  assert.match(page.toast(), /level must be a whole number/);
  await change(`[data-enlevel="${c}"]`, '20');
  assert.match(ov()[0], /EngramLevelRequirement=20/);
  await change(`[data-enpoints="${c}"]`, '9');
  assert.match(ov()[0], /EngramPointsCost=9/);
  await change(`[data-enhide="${c}"]`, true);
  assert.match(ov()[0], /EngramHidden=True/);
  await change(`[data-enprereq="${c}"]`, true);
  assert.match(ov()[0], /RemoveEngramPreReq=True/);
  await change(`[data-enautolevel="${c}"]`, '30');
  assert.match(au()[0], /LevelToAutoUnlock=30/);
  await change(`[data-enauto="${c}"]`, false);
  assert.deepEqual(au(), []);
  await change(`[data-enauto="${c}"]`, true);
  assert.match(au()[0], /LevelToAutoUnlock=16/);
  await page.click(`[data-ennormal="${c}"]`);
  assert.match(ov()[0], /EngramLevelRequirement=16,EngramPointsCost=6/);

  await page.click('#enAdd');
  page.$('#enNew').value = c;
  await page.click('#enNewOk');
  assert.match(page.toast(), /already listed/);
  await page.click('#enAdd');
  page.$('#enNew').value = 'EngramEntry_FromAMod_C';
  await page.click('#enNewOk');
  assert.match(ov().at(-1), /EngramEntry_FromAMod_C/);
  await page.type('#enQ', 'FromAMod');
  assert.match(page.text(), /EngramEntry_FromAMod_C/);
  await page.type('#enQ', '');
  await page.click(`[data-endel="${c}"]`);
  assert.match(page.question(), /Remove the changes to Stone Wall\?/);
  await page.answer(true);
  assert.equal(ov().length, 1);
  assert.deepEqual(au(), []);
  assert.deepEqual(page.errors, []);
});
