// The line differences the page tests save views as (tests/js/view-diff.mjs). Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { applyLineDiff, lineDiff } from './view-diff.mjs';

test('equal texts have no differences', () => {
  assert.equal(lineDiff('a\nb', 'a\nb'), '');
  assert.equal(applyLineDiff('a\nb', ''), 'a\nb');
});

test('a changed line, a line put in and a line taken out', () => {
  const diff = lineDiff('a\nb\nc\nd\ne', 'a\nB\nc\nnew\ne');
  assert.equal(diff, '@@ -2,1 +2,1 @@\n-b\n+B\n@@ -4,1 +4,1 @@\n-d\n+new');
  assert.equal(lineDiff('a\nc', 'a\nb\nc'), '@@ -2,0 +2,1 @@\n+b');
  assert.equal(lineDiff('a\nb\nc', 'a\nc'), '@@ -2,1 +2,0 @@\n-b');
});

test('putting the differences back gives the new text', () => {
  let seed = 7;
  const random = (n) => (seed = (Math.imul(seed, 1103515245) + 12345) >>> 0) % n;
  for (let round = 0; round < 300; round++) {
    const make = () => Array.from({ length: random(12) }, () => 'xyz'[random(3)]).join('\n');
    const [a, b] = [make(), make()];
    assert.equal(applyLineDiff(a, lineDiff(a, b)), b, JSON.stringify([a, b]));
  }
});

test('long texts with many differences are all taken out, then all put in', () => {
  const a = Array.from({ length: 2100 }, (_, i) => `a${i}`).join('\n');
  const b = Array.from({ length: 2100 }, (_, i) => `b${i}`).join('\n');
  const diff = lineDiff(a, b);
  assert.ok(diff.startsWith('@@ -1,2100 +1,2100 @@\n-a0\n'));
  assert.equal(applyLineDiff(a, diff), b);
});
