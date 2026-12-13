// Tests for the settings catalog (editor/catalog.txt) as the built page has it. Run with: npm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const page = readFileSync(new URL('../../ark-settings-editor.html', import.meta.url), 'utf8');
const start = page.indexOf('const CATALOG = ') + 'const CATALOG = '.length;
const CATALOG = JSON.parse(page.slice(start, page.indexOf(';\n', start)));
const TYPES = new Set(['b', 'i', 'n', 's', 'p']);
const isNumber = (v) => v.trim() !== '' && isFinite(Number(v));

test('the page has the catalog, every setting with all its fields', () => {
  assert.ok(CATALOG.length > 200);
  for (const c of CATALOG)
    assert.deepEqual(Object.keys(c).sort(), ['c', 'd', 'f', 'h', 'k', 'l', 'mn', 'mx', 'st', 't'], c.k);
});

test('keys are unique and look like INI keys', () => {
  const seen = new Set();
  for (const c of CATALOG) {
    assert.match(c.k, /^[A-Za-z][A-Za-z0-9_]*$/);
    assert.ok(!seen.has(c.k.toLowerCase()), `${c.k} is listed twice`);
    seen.add(c.k.toLowerCase());
  }
});

test('each setting has a known file, type, a page and a label', () => {
  for (const c of CATALOG) {
    assert.match(c.f, /^(G|M|GM|G:.+)$/, c.k);
    assert.ok(TYPES.has(c.t), `${c.k}: type ${c.t}`);
    assert.ok(c.c.trim() && c.l.trim(), c.k);
  }
});

test('defaults fit the type, and sliders have a range that holds the default', () => {
  for (const c of CATALOG) {
    if (c.d !== '' && c.t === 'b') assert.match(c.d, /^(True|False)$/, c.k);
    if (c.d !== '' && (c.t === 'i' || c.t === 'n')) assert.ok(isNumber(c.d), `${c.k}: default ${c.d}`);
    if (c.t === 'i' && c.d !== '') assert.ok(Number.isInteger(Number(c.d)), `${c.k}: default ${c.d}`);
    if (c.mn === '' && c.mx === '') continue;
    assert.ok(c.t === 'i' || c.t === 'n', `${c.k}: a range on a ${c.t} setting`);
    assert.ok(isNumber(c.mn) && isNumber(c.mx), `${c.k}: range ${c.mn}..${c.mx}`);
    assert.ok(Number(c.mn) < Number(c.mx), `${c.k}: range ${c.mn}..${c.mx}`);
    if (c.st !== '') assert.ok(Number(c.st) > 0, `${c.k}: step ${c.st}`);
    if (c.d !== '')
      assert.ok(Number(c.mn) <= Number(c.d) && Number(c.d) <= Number(c.mx), `${c.k}: ${c.d} not in ${c.mn}..${c.mx}`);
  }
});

test('every setting has a short description', () => {
  for (const c of CATALOG) {
    assert.ok(c.h.trim(), `${c.k} has no description`);
    assert.ok(c.h.length <= 160, `${c.k}: description is ${c.h.length} characters, keep it to 160`);
  }
});
