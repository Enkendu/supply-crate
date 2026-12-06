// Tests for the pure parts of editor/js/components.js. Run with: npm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

const read = (name) => readFileSync(new URL(`../../editor/js/${name}`, import.meta.url), 'utf8');
const page = vm.createContext({ state: { mode: 'api' } });
vm.runInContext(
  `${read('html.js')}\n${read('components.js')}\nthis.api = { classNameFromText, pickerHits, pickerHtml, pickerRowHtml, addPickerHtml, html };`,
  page,
);
const { classNameFromText, pickerHits, pickerHtml, pickerRowHtml, addPickerHtml, html } = page.api;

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
