// Tests for ARK's nested values (parseUeValue and the ue* helpers in editor/js/loot-crates.js). Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import vm from 'node:vm';
import { editorSource } from './editor-source.mjs';

const page = vm.createContext({});
vm.runInContext(
  ['constants.js', 'html.js', 'ini-files.js', 'state.js', 'loot-crates.js'].map(editorSource).join('\n') +
    '\nthis.api = { parseUeValue, formatUe, ueRaw, ueStr, ueBoolNode, ueNumNode, ueText, ueNum, ueBool, ueSet, ueList, ueValues, sameCls };',
  page,
);
const ue = page.api;
/** A plain copy (objects made in the vm context have other prototypes than this file's). */
const plain = (v) => JSON.parse(JSON.stringify(v));

const CRATE =
  '(SupplyCrateClassString="SupplyCrate_Level03_C",MinItemSets=1,MaxItemSets=2.5,bAppendItemSets=True,' +
  'ItemSets=((MinNumItems=1,ItemEntries=((ItemClassStrings=("PrimalItemResource_Stone_C"),Weight=1.0))),()),' +
  'SomethingNew=(A[0]=1,B="x y"))';

test('a value is read into lists, quoted text and raw text', () => {
  assert.deepEqual(plain(ue.parseUeValue('(A=1,B="x",C=((D=2),(D=3)))')), {
    t: 'list',
    items: [
      { k: 'A', v: { t: 'raw', s: '1' } },
      { k: 'B', v: { t: 'str', s: 'x' } },
      {
        k: 'C',
        v: {
          t: 'list',
          items: [
            { k: null, v: { t: 'list', items: [{ k: 'D', v: { t: 'raw', s: '2' } }] } },
            { k: null, v: { t: 'list', items: [{ k: 'D', v: { t: 'raw', s: '3' } }] } },
          ],
        },
      },
    ],
  });
});

test('writing a value back gives the same text, unknown fields and empty lists included', () => {
  assert.equal(ue.formatUe(ue.parseUeValue(CRATE)), CRATE);
  assert.equal(ue.formatUe(ue.parseUeValue(' ( A = 1 , B = "x" ) ')), '(A=1,B="x")');
});

test('text that is not a value is refused', () => {
  assert.throws(() => ue.parseUeValue('(A=1'), /expected , or \)/);
  assert.throws(() => ue.parseUeValue('(A="x)'), /unclosed quote/);
  assert.throws(() => ue.parseUeValue('(A=1))'), /extra text/);
});

test('fields are read by name in any case, with defaults', () => {
  const n = ue.parseUeValue(CRATE);
  assert.equal(ue.ueText(n, 'supplycrateclassstring'), 'SupplyCrate_Level03_C');
  assert.equal(ue.ueText(n, 'ItemSets'), undefined, 'a list has no text');
  assert.equal(ue.ueNum(n, 'MaxItemSets', 0), 2.5);
  assert.equal(ue.ueNum(n, 'Missing', 7), 7);
  assert.equal(ue.ueNum(n, 'SupplyCrateClassString', 7), 7, 'not a number');
  assert.equal(ue.ueBool(n, 'bAppendItemSets', false), true);
  assert.equal(ue.ueBool(n, 'bMissing', false), false);
  assert.equal(ue.ueValues(ue.ueList(n, 'ItemSets')).length, 2);
});

test('ueSet changes a field in its place or adds it; ueList makes a missing list', () => {
  const n = ue.parseUeValue('(A=1,B=2)');
  ue.ueSet(n, 'a', ue.ueNumNode(1.5));
  ue.ueSet(n, 'C', ue.ueBoolNode(false));
  ue.ueSet(n, 'D', ue.ueStr('say "hi"'));
  ue.ueList(n, 'E').items.push({ k: null, v: ue.ueRaw('x') });
  ue.ueList(n, 'B').items.push({ k: null, v: ue.ueRaw('y') });
  assert.equal(ue.formatUe(n), `(A=1.5,B=(y),C=False,D="say 'hi'",E=(x))`);
});

test('class names are compared in any case; a missing one matches nothing', () => {
  assert.equal(ue.sameCls('Rex_Character_BP_C', 'rex_character_bp_c'), true);
  assert.equal(ue.sameCls('Rex_C', 'Raptor_C'), false);
  assert.equal(ue.sameCls(null, null), false);
  assert.equal(ue.sameCls('', ''), false);
});
