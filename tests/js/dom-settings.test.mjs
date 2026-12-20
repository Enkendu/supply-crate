// The settings pages in jsdom, with files opened in the browser (no manager): every kind of control writes its
// file, and Save shows the changes, then downloads the files. Run with: npm test
import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { FIXTURE_FILES } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

const GAME_SECTION = '/script/shootergame.shootergamemode';
let page;
before(async () => {
  page = await openEditorPage({ api: false, views: true });
  assert.match(page.text(), /Open server folder/);
  await page.openFiles([
    ['GameUserSettings.ini', FIXTURE_FILES.GUS],
    ['Game.ini', FIXTURE_FILES.GAME],
    ['server.env', FIXTURE_FILES.ENV],
    ['notes.txt', 'ignored'],
  ]);
});
after(() => page.close());
beforeEach((t) => page.viewsTo(t));

/** The open page's state (the editor's store). */
const state = () => page.window.eval('state');
/** The value of KEY in the open file F (G, M or env), in SECTION for the INI files. */
function fileValue(f, key, section = f === 'G' ? 'ServerSettings' : GAME_SECTION) {
  return page.window.eval(`state.${f}.get(${f === 'env' ? '' : JSON.stringify(section) + ', '}${JSON.stringify(key)})`);
}

test('the picked files open on Administration in download mode', () => {
  assert.match(
    page.$('#where').textContent,
    /GameUserSettings\.ini, Game\.ini, server\.env, notes\.txt \(download mode\)/,
  );
  assert.equal(state().cat, 'Administration');
  assert.match(page.text(), /Launch settings \(server\.env\)/);
});

test('number, slider, switch and password controls write the file and mark the row', async () => {
  await page.open('Players');
  const xp = page.$('input[type=number][data-id="c:XPMultiplier"]');
  await page.type('input[type=number][data-id="c:XPMultiplier"]', '2.5');
  assert.equal(fileValue('G', 'XPMultiplier'), '2.500000');
  assert.equal(page.$('input[type=range][data-id="c:XPMultiplier"]').value, '2.5');
  assert.ok(xp.closest('.row').classList.contains('changed'));
  await page.type('input[type=range][data-id="c:XPMultiplier"]', '3');
  assert.equal(page.$('input[type=number][data-id="c:XPMultiplier"]').value, '3');
  assert.match(page.$('#save').textContent, /Save \(1 file\)/);

  await page.open('Wild & Tamed Dinos');
  const sw = page.$('[data-id="c:AllowFlyerCarryPvE"]');
  sw.checked = false;
  sw.dispatchEvent(new page.window.Event('change'));
  await page.settle();
  assert.equal(fileValue('G', 'AllowFlyerCarryPvE'), 'False');
  assert.equal(sw.closest('.ctl').querySelector('.help').textContent, 'Off');

  await page.open('Administration');
  await page.click('[data-peek="c:ServerAdminPassword"]');
  assert.equal(page.$('[data-id="c:ServerAdminPassword"]').type, 'text');
  assert.equal(page.$('[data-peek="c:ServerAdminPassword"]').textContent, 'Hide');
  await page.click('[data-reset="ServerAdminPassword"]');
  assert.equal(fileValue('G', 'ServerAdminPassword'), undefined);
  await page.type('[data-id="e:SESSION_NAME"]', 'Renamed');
  assert.equal(fileValue('env', 'SESSION_NAME'), 'Renamed');
});

test('the imprint interval can follow the baby mature speed (1 ÷ mature speed)', async () => {
  await page.open('Taming & Breeding');
  const link = page.$('#imprintLink');
  link.checked = true;
  link.dispatchEvent(new page.window.Event('change'));
  await page.settle();
  assert.ok(page.$('input[type=number][data-id="c:BabyCuddleIntervalMultiplier"]').disabled);
  await page.type('input[type=number][data-id="c:BabyMatureSpeedMultiplier"]', '4');
  assert.equal(fileValue('M', 'BabyCuddleIntervalMultiplier'), '0.250000');
  assert.equal(page.$('input[type=number][data-id="c:BabyCuddleIntervalMultiplier"]').value, '0.25');
  page.$('#imprintLink').checked = false;
  page.$('#imprintLink').dispatchEvent(new page.window.Event('change'));
  await page.settle();
  await page.type('input[type=number][data-id="c:BabyMatureSpeedMultiplier"]', '2');
  assert.equal(fileValue('M', 'BabyCuddleIntervalMultiplier'), '0.250000', 'off: the interval stays as it was');
  assert.equal(page.$('input[type=number][data-id="c:BabyCuddleIntervalMultiplier"]').disabled, false);
});

test('the search box finds settings on every page, and the filter shows only changed ones', async () => {
  await page.type('#q', 'tame limit');
  assert.match(page.text(), /Wild & Tamed Dinos.*Server tame limit/s);
  page.$('#onlyChanged').checked = true;
  page.$('#onlyChanged').dispatchEvent(new page.window.Event('change'));
  await page.settle();
  assert.equal(state().onlyChanged, true);
  await page.type('#q', 'nothing is called this');
  assert.match(page.text(), /No settings match/);
  await page.type('#q', '');
  page.$('#onlyChanged').checked = false;
  page.$('#onlyChanged').dispatchEvent(new page.window.Event('change'));
  await page.settle();
});

test('launch options: BattlEye, the event, the switches and the other options write server.env', async () => {
  await page.open('Administration');
  const be = page.$('[data-be]');
  be.checked = true;
  be.dispatchEvent(new page.window.Event('change'));
  await page.settle();
  assert.equal(fileValue('env', 'DISABLE_BATTLEYE'), 'true');
  const ev = page.$('[data-event]');
  ev.value = ev.options[1].value;
  ev.dispatchEvent(new page.window.Event('change'));
  await page.settle();
  assert.match(fileValue('env', 'ARK_EXTRA_OPTS'), new RegExp(`-ActiveEvent=${ev.options[1].value}`));
  const flag = page.$('[data-flag="-crossplay"]');
  flag.checked = true;
  flag.dispatchEvent(new page.window.Event('change'));
  await page.settle();
  assert.match(fileValue('env', 'ARK_EXTRA_OPTS'), /-crossplay/);
  page.$('[data-flag="-crossplay"]').checked = false;
  page.$('[data-flag="-crossplay"]').dispatchEvent(new page.window.Event('change'));
  await page.settle();
  assert.doesNotMatch(fileValue('env', 'ARK_EXTRA_OPTS'), /-crossplay/);
  await page.type('[data-otherlaunch]', '-servergamelog -ForceAllowCaveFlyers -ActiveEvent=Nope -newsaveformat');
  const opts = fileValue('env', 'ARK_EXTRA_OPTS');
  assert.match(opts, /^-ForceAllowCaveFlyers -servergamelog -ActiveEvent=\w+ -newsaveformat$/);
  assert.doesNotMatch(opts, /Nope/);
});

test('the mod list in server.env: change, move up, remove and add', async () => {
  await page.open('Administration');
  await page.type('[data-mod="1"]', '333333333');
  assert.equal(fileValue('env', 'GAME_MOD_IDS'), '111111111,333333333');
  await page.click('[data-modup="1"]');
  assert.equal(fileValue('env', 'GAME_MOD_IDS'), '333333333,111111111');
  await page.click('[data-modup="0"]');
  await page.click('[data-moddel="0"]');
  assert.equal(fileValue('env', 'GAME_MOD_IDS'), '111111111');
  await page.click('[data-modadd]');
  assert.equal(page.question(), 'Steam Workshop mod ID');
  await page.answer(true, ' 444444444 ');
  assert.equal(fileValue('env', 'GAME_MOD_IDS'), '111111111,444444444');
  await page.click('[data-modadd]');
  await page.answer(true, 'not a number');
  assert.equal(fileValue('env', 'GAME_MOD_IDS'), '111111111,444444444');
});

test('stats, lists and raw text change Game.ini', async () => {
  await page.open('Stats multipliers');
  await page.type('[data-stat="PerLevelStatsMultiplier_Player"][data-i="1"]', '2');
  assert.equal(fileValue('M', 'PerLevelStatsMultiplier_Player[1]'), '2.000000');
  await page.type('[data-stat="PerLevelStatsMultiplier_Player"][data-i="1"]', '');
  assert.equal(fileValue('M', 'PerLevelStatsMultiplier_Player[1]'), undefined);

  await page.open('Lists & overrides');
  const add = page.$('#famAdd');
  const fam = add.options[0].value;
  add.value = fam;
  await page.click('#famAddBtn');
  await page.type(`[data-fam="${fam}"]`, '(A=1)\n\n  (B=2)  ');
  assert.deepEqual(
    JSON.parse(
      page.window.eval(`JSON.stringify(state.M.getAll(${JSON.stringify(GAME_SECTION)}, ${JSON.stringify(fam)}))`),
    ),
    ['(A=1)', '(B=2)'],
  );
  await page.click(`[data-famdel="${fam}"]`);
  assert.match(page.question(), /Delete all 2 entries/);
  await page.answer(false);
  assert.ok(page.document.querySelector(`[data-fam="${fam}"]`));
  await page.click(`[data-famdel="${fam}"]`);
  await page.answer(true);
  assert.equal(page.document.querySelector(`[data-fam="${fam}"]`), null);

  await page.open('Raw files');
  const raw = page.$('[data-raw="M"]');
  raw.value = raw.value + 'AddedByHand=1\n';
  await page.click('[data-rawapply="M"]');
  assert.equal(fileValue('M', 'AddedByHand'), '1');
  assert.equal(page.toast(), 'Text applied.');
});

test('Other settings: change and remove a line, and add custom settings', async () => {
  await page.open('Other settings in your files');
  assert.match(page.text(), /GameUserSettings\.ini — \[ServerSettings\].*Custom Setting Not In Catalog/s);
  const i = [...page.document.querySelectorAll('[data-odel]')].find((b) =>
    b.closest('.row').textContent.includes('CustomSettingNotInCatalog'),
  ).dataset.odel;
  await page.type(`[data-id="o:${i}"]`, '43');
  assert.equal(fileValue('G', 'CustomSettingNotInCatalog'), '43');
  await page.click(`[data-odel="${i}"]`);
  assert.equal(fileValue('G', 'CustomSettingNotInCatalog'), undefined);

  const where = page.$('#cfWhere');
  where.value = 'G|';
  where.dispatchEvent(new page.window.Event('change'));
  assert.equal(page.$('#cfSec').hidden, false);
  await page.click('#cfAdd');
  assert.equal(page.toast(), 'Enter a section name.');
  page.$('#cfSec').value = 'StructuresPlus';
  page.$('#cfKey').value = 'bad key!';
  await page.click('#cfAdd');
  assert.match(page.toast(), /letters, numbers and _ only/);
  page.$('#cfKey').value = 'EnableLimit';
  page.$('#cfVal').value = 'True';
  await page.click('#cfAdd');
  assert.equal(fileValue('G', 'EnableLimit', 'StructuresPlus'), 'True');
  page.$('#cfWhere').value = 'G|ServerSettings';
  page.$('#cfKey').value = 'XPMultiplier';
  page.$('#cfVal').value = '4';
  await page.click('#cfAdd');
  assert.match(page.question(), /XPMultiplier already exists there/);
  await page.answer(true);
  assert.match(page.toast(), /“XP multiplier” is a built-in setting, so it shows under Players/);
});

test('Save shows the changes first, then downloads the changed files', async () => {
  await page.click('#save');
  assert.ok(page.$('#review').open);
  assert.match(page.$('#reviewBody').textContent, /XPMultiplier=4/);
  await page.click('#reviewBack');
  assert.ok(!page.$('#review').open);
  assert.match(page.$('#save').textContent, /Save \(3 files\)/);
  await page.click('#save');
  await page.click('#reviewSave');
  assert.match(page.toast(), /^Downloaded\./);
  assert.equal(page.$('#save').textContent, 'Save');
  assert.deepEqual(page.errors, []);
});

/** Press Ctrl+KEY on the page (not in a text box). */
async function ctrlKey(key, shiftKey = false) {
  page.document.dispatchEvent(
    new page.window.KeyboardEvent('keydown', { key, ctrlKey: true, shiftKey, bubbles: true }),
  );
  await page.settle();
}

test('Undo, Ctrl+Z and Ctrl+Y take a change back and redo it', async () => {
  // the page's clock stands still: move it on so this change isn't joined to the ones before (as one quick change)
  page.window.eval('(() => { const t = Date.now() + 5000; Date.now = () => t; })()');
  await page.open('Players');
  const before = fileValue('G', 'XPMultiplier');
  await page.type('input[type=number][data-id="c:XPMultiplier"]', '7');
  assert.equal(fileValue('G', 'XPMultiplier'), '7.000000');
  assert.equal(page.$('#undo').disabled, false);
  await page.click('#undo');
  assert.equal(fileValue('G', 'XPMultiplier'), before);
  assert.match(page.toast(), /Undone\. Ctrl\+Y redoes it\./);
  await ctrlKey('y');
  assert.equal(fileValue('G', 'XPMultiplier'), '7.000000');
  assert.equal(page.$('input[type=number][data-id="c:XPMultiplier"]').value, '7');
  await ctrlKey('z');
  assert.equal(fileValue('G', 'XPMultiplier'), before);
  await ctrlKey('z', true);
  assert.equal(fileValue('G', 'XPMultiplier'), '7.000000', 'Ctrl+Shift+Z redoes too');
  await ctrlKey('y');
  assert.equal(page.toast(), 'Nothing to redo.');
});

test('Go to… (Ctrl+K) finds pages and settings and goes there', async () => {
  await ctrlKey('k');
  assert.ok(page.$('#jump').open);
  await page.type('#jumpQ', 'stack');
  const rows = [...page.document.querySelectorAll('.jump-row')].map((b) => b.textContent);
  assert.ok(rows.includes('Stack sizesPage'), rows.join(', '));
  assert.ok(rows.includes('Item stack sizeEngrams & Crafting'), rows.join(', '));
  const n = rows.indexOf('Item stack sizeEngrams & Crafting');
  for (let i = 0; i < n; i++) await page.press('#jumpQ', 'ArrowDown');
  assert.match(page.$('.jump-row.on').textContent, /Item stack size/);
  await page.press('#jumpQ', 'Enter');
  assert.equal(page.$('#jump').open, false);
  assert.equal(state().cat, 'Engrams & Crafting');
  assert.equal(page.document.activeElement, page.$('input[type=number][data-id="c:ItemStackSizeMultiplier"]'));
  assert.ok(page.document.activeElement.closest('.row').classList.contains('flash'));

  await page.click('#jumpOpen');
  await page.type('#jumpQ', 'no such thing anywhere');
  assert.match(page.$('#jumpList').textContent, /Nothing matches/);
  await page.type('#jumpQ', 'raw files');
  await page.click('[data-jump="0"]');
  assert.equal(state().cat, 'Raw files');
});
