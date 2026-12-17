// Tests for the pure parts of editor/js/components.js. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import vm from 'node:vm';
import { runEditorCode } from './editor-source.mjs';

const page = vm.createContext({ state: { mode: 'api' } });
runEditorCode(page, [
  'html.js',
  'icons.js',
  'components.js',
  'this.api = { classNameFromText, pickerHits, pickerHtml, pickerRowHtml, addPickerHtml, html, wordsFromClassName, dropExactCopies, exactCopiesText, emptyStateHtml };',
]);
const {
  classNameFromText,
  pickerHits,
  pickerHtml,
  pickerRowHtml,
  addPickerHtml,
  html,
  wordsFromClassName,
  dropExactCopies,
  exactCopiesText,
  emptyStateHtml,
} = page.api;

test('an empty state is a framed message under its icon, with the message escaped unless it is html``', () => {
  const plain = String(emptyStateHtml('No <crates> yet.', 'box'));
  assert.match(plain, /^<div class="empty empty-state"><svg class="icon" [^>]*aria-hidden="true"/);
  assert.ok(plain.endsWith('<div>No &lt;crates&gt; yet.</div></div>'));
  assert.ok(String(emptyStateHtml(html`Click <b>Add</b>.`)).endsWith('<div>Click <b>Add</b>.</div></div>'));
  assert.notEqual(
    String(emptyStateHtml('x', 'box')).match(/<svg[^]*<\/svg>/)[0],
    String(emptyStateHtml('x', 'search')).match(/<svg[^]*<\/svg>/)[0],
  );
});

test('classNameFromText takes class names, quoted names and blueprint paths', () => {
  assert.equal(classNameFromText('PrimalItemResource_Stone_C'), 'PrimalItemResource_Stone_C');
  assert.equal(classNameFromText(' "PrimalItemResource_Stone" '), 'PrimalItemResource_Stone_C');
  assert.equal(
    classNameFromText(
      "Blueprint'/Game/PrimalEarth/CoreBlueprints/Resources/PrimalItemResource_Stone.PrimalItemResource_Stone'",
    ),
    'PrimalItemResource_Stone_C',
  );
  assert.equal(classNameFromText('/Game/Mods/X/EngramEntry_Thing_C'), 'EngramEntry_Thing_C');
});

test('classNameFromText refuses anything else', () => {
  assert.equal(classNameFromText(''), '');
  assert.equal(classNameFromText('stone wall'), '');
  assert.equal(classNameFromText('<b>_C'), '');
});

const items = [
  { name: 'Stone', cls: 'PrimalItemResource_Stone_C' },
  { name: 'Stone Wall', cls: 'PrimalItemStructure_StoneWall_C', dlc: 'Aberration' },
  { name: 'Wood', cls: 'PrimalItemResource_Wood_C' },
];

test('pickerHits matches name, class and DLC, ignoring case, up to the limit', () => {
  assert.equal(
    pickerHits(items, ' STONE ', 40)
      .map((i) => i.name)
      .join(),
    'Stone,Stone Wall',
  );
  assert.equal(
    pickerHits(items, 'aberr', 40)
      .map((i) => i.name)
      .join(),
    'Stone Wall',
  );
  assert.equal(pickerHits(items, 'stone', 1).length, 1);
  assert.equal(pickerHits(items, '   ', 40).length, 0);
  assert.equal(pickerHits(items, 'aberr', 40, (i) => i.name + ' ' + i.cls).length, 0);
});

test('pickerRowHtml escapes and has a short form without a detail line', () => {
  const row = pickerRowHtml({ name: '<i>', cls: 'X_C', dlc: 'D' }, html`<button>Add</button>`).text;
  assert.equal(
    row,
    '<div class="crprow"><div class="crmain"><b>&lt;i&gt;</b> <span class="chip">D</span><div class="key">X_C</div></div><div class="crbtns"><button>Add</button></div></div>',
  );
  assert.match(
    pickerRowHtml(items[0], '', 'Normal: 1').text,
    /<div class="crname"><b>Stone<\/b><\/div><div class="help">Normal: 1<\/div>/,
  );
});

test('pickerHtml shows rows, then "no match" or the hint', () => {
  const opts = {
    id: 'p',
    placeholder: 'Search',
    style: 's',
    buttons: '',
    row: (i) => html`[${i.name}]`,
    noMatch: 'none',
    hint: 'hint',
  };
  assert.match(
    pickerHtml({ ...opts, query: 'st', hits: items.slice(0, 1) }).text,
    /<div class="crpick">\[Stone\]<\/div>$/,
  );
  assert.match(pickerHtml({ ...opts, query: 'zz', hits: [] }).text, /none$/);
  assert.match(pickerHtml({ ...opts, query: '', hits: [] }).text, /hint$/);
  assert.match(pickerHtml({ ...opts, query: '"', hits: [] }).text, /value="&quot;"/);
});

test('addPickerHtml marks what is already listed and offers the class name box', () => {
  const box = addPickerHtml({
    prefix: 'st',
    noun: 'item',
    list: items,
    have: new Set(['primalitemresource_stone_c']),
    query: 'stone',
    placeholder: 'Search',
    addedWith: 'normal stack size',
    detail: () => 'd',
    classHelp: 'help',
    classPlaceholder: 'X_C',
  }).text;
  assert.match(box, /Already listed/);
  assert.match(box, /data-stpickadd="PrimalItemStructure_StoneWall_C"/);
  assert.match(box, /<input type="text" id="stNew"/);
  assert.match(box, /<\/details><\/div>$/);
  const empty = addPickerHtml({
    prefix: 'en',
    noun: 'engram',
    list: [],
    have: new Set(),
    query: '',
    classHelp: 'h',
    classPlaceholder: 'X',
  }).text;
  assert.match(empty, /The engram list isn’t ready yet/);
  assert.match(empty, /id="enNewCancel">Cancel/);
});

test('wordsFromClassName splits on underscores and capitals, or falls back', () => {
  assert.equal(wordsFromClassName('Snow_CaveEntries', 'X_C'), 'Snow Cave Entries');
  assert.equal(wordsFromClassName('__', 'X_C'), 'X_C');
  assert.equal(wordsFromClassName('', 'X_C'), 'X_C');
});

test('dropExactCopies keeps the first of each line (spaces around it ignored) and counts the rest', () => {
  const entries = [{ raw: 'a' }, { raw: 'b' }, { raw: ' a ' }, { raw: 'a' }, { raw: 'c' }];
  assert.deepEqual(
    { ...dropExactCopies(entries), keep: [...dropExactCopies(entries).keep] },
    { keep: ['a', 'b', 'c'], gone: 2 },
  );
  assert.equal(dropExactCopies([]).gone, 0);
  assert.equal(exactCopiesText(1), '1 exact copy');
  assert.equal(exactCopiesText(3), '3 exact copies');
});
