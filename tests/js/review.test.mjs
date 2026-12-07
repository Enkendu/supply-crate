// Tests for editor/js/review.js: the line-by-line comparison shown before saving. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import vm from 'node:vm';
import { runEditorCode } from './editor-source.mjs';

const page = vm.createContext({});
runEditorCode(page, [
  'html.js',
  'const $ = () => null, state = {};',
  'review.js',
  'this.api = { lineDiff, diffHunks, shownLine };',
]);
const { lineDiff, diffHunks, shownLine } = page.api;
const plain = (x) => JSON.parse(JSON.stringify(x));
/** A comparison as short strings: " a", "-b", "+c". */
const short = (lines) => plain(lines.map((l) => l.kind + l.text));

test('the same text: every line kept', () => {
  assert.deepEqual(short(lineDiff('a\nb\n', 'a\nb\n')), [' a', ' b']);
  assert.deepEqual(plain(diffHunks(lineDiff('a\nb\n', 'a\nb\n'))), []);
});

test('a changed, an added and a removed line', () => {
  const lines = lineDiff('[S]\nA=1\nB=2\nC=3\n', '[S]\nA=5\nB=2\nD=4\n');
  assert.deepEqual(short(lines), [' [S]', '-A=1', '+A=5', ' B=2', '-C=3', '+D=4']);
  assert.deepEqual(
    plain(lines).map((l) => [l.before, l.after]),
    [
      [1, 1],
      [2, null],
      [null, 2],
      [3, 3],
      [4, null],
      [null, 4],
    ],
  );
});

test('lines added at the end of a file without a line end', () => {
  assert.deepEqual(short(lineDiff('a\nb', 'a\nb\nc\n')), [' a', ' b', '+c']);
  assert.deepEqual(short(lineDiff('a\r\nb\r\n', 'a\nb\n')), [' a', ' b'], 'Windows line ends are no change');
});

test('changes far apart are separate parts, each with three lines around it', () => {
  const before = Array.from({ length: 30 }, (_, i) => `L${i}`);
  const after = [...before];
  after[2] = 'X2';
  after[25] = 'X25';
  const hunks = diffHunks(lineDiff(before.join('\n'), after.join('\n')));
  assert.equal(hunks.length, 2);
  assert.deepEqual(short(hunks[0].lines), [' L0', ' L1', '-L2', '+X2', ' L3', ' L4', ' L5']);
  assert.deepEqual(short(hunks[1].lines), [' L22', ' L23', ' L24', '-L25', '+X25', ' L26', ' L27', ' L28']);
  after[8] = 'X8';
  assert.equal(diffHunks(lineDiff(before.join('\n'), after.join('\n'))).length, 2, 'close changes join one part');
});

test('a very large change is shown as removed, then added', () => {
  const before = Array.from({ length: 3000 }, (_, i) => `a${i}`).join('\n');
  const after = Array.from({ length: 3000 }, (_, i) => `b${i}`).join('\n');
  const lines = lineDiff(before, after);
  assert.equal(lines.length, 6000);
  assert.equal(lines[0].kind, '-');
  assert.equal(lines[3000].kind, '+');
});

test('passwords are hidden', () => {
  assert.equal(shownLine('ServerAdminPassword=secret'), 'ServerAdminPassword=•••••• (hidden)');
  assert.equal(shownLine('ADMIN_PASSWORD=secret'), 'ADMIN_PASSWORD=•••••• (hidden)');
  assert.equal(shownLine('ServerPassword='), 'ServerPassword=', 'an empty password shows as empty');
  assert.equal(shownLine('; old ServerPassword=x'), '; old ServerPassword=x', 'a comment is left as it is');
  assert.equal(shownLine('DifficultyOffset=1'), 'DifficultyOffset=1');
});

/** The length of the longest common subsequence of A and B, worked out the plain recursive way. */
function lcsLength(a, b) {
  const memo = new Map();
  const go = (i, j) => {
    if (i === a.length || j === b.length) return 0;
    const key = i * 100 + j;
    if (!memo.has(key)) memo.set(key, a[i] === b[j] ? go(i + 1, j + 1) + 1 : Math.max(go(i + 1, j), go(i, j + 1)));
    return memo.get(key);
  };
  return go(0, 0);
}
/** Lines of up to 8 lines from a few letters, made from SEED the same way each run. */
function madeUpLines(seed) {
  let s = seed;
  const next = () => (s = (Math.imul(s, 1103515245) + 12345) >>> 0) >>> 16;
  return Array.from({ length: next() % 9 }, () => 'abcd'[next() % 4]);
}

test('any two texts: the steps rebuild both, keep as many lines as possible, and number them right', () => {
  for (let seed = 1; seed <= 400; seed++) {
    const a = madeUpLines(seed * 2),
      b = madeUpLines(seed * 2 + 1);
    const lines = plain(lineDiff(a.map((l) => l + '\n').join(''), b.map((l) => l + '\n').join('')));
    const what = `${a.join('')} → ${b.join('')}`;
    assert.deepEqual(
      lines.filter((l) => l.kind !== '+').map((l) => l.text),
      a,
      what,
    );
    assert.deepEqual(
      lines.filter((l) => l.kind !== '-').map((l) => l.text),
      b,
      what,
    );
    assert.equal(lines.filter((l) => l.kind === ' ').length, lcsLength(a, b), what);
    assert.deepEqual(
      lines.filter((l) => l.before !== null).map((l) => l.before),
      a.map((_, i) => i + 1),
      what,
    );
    assert.deepEqual(
      lines.filter((l) => l.after !== null).map((l) => l.after),
      b.map((_, i) => i + 1),
      what,
    );
    // a removed line comes before the line added in its place
    for (let i = 1; i < lines.length; i++) assert.ok(!(lines[i - 1].kind === '+' && lines[i].kind === '-'), what);
  }
});

test('old Mac line ends (a lone CR) split lines too', () => {
  assert.deepEqual(short(lineDiff('a\rb\r', 'a\nb\n')), [' a', ' b']);
});

test('a long part that differs is compared line by line up to 4 million cells, then shown as removed and added', () => {
  const middle = Array.from({ length: 1998 }, (_, i) => `L${i}`);
  const at = (first, last, n = 0) => [first, ...middle, ...Array(n).fill('extra'), last].join('\n') + '\n';
  const kept = plain(lineDiff(at('a', 'z'), at('b', 'y'))).filter((l) => l.kind === ' ').length;
  assert.equal(kept, 1998);
  const tooBig = plain(lineDiff(at('a', 'z', 1), at('b', 'y')));
  assert.equal(tooBig.filter((l) => l.kind === ' ').length, 0);
  assert.deepEqual([tooBig[0].kind, tooBig[2000].kind, tooBig[2001].kind, tooBig.at(-1).kind], ['-', '-', '+', '+']);
});

test('password values are hidden also when indented or with more after "password" in the key', () => {
  assert.equal(shownLine('  ServerPassword=secret'), '  ServerPassword=•••••• (hidden)');
  assert.equal(shownLine('AdminPasswordOld=secret'), 'AdminPasswordOld=•••••• (hidden)');
  assert.equal(shownLine('ServerPassword=   '), 'ServerPassword=   ');
});
