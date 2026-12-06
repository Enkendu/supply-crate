// Tests for editor/js/review.js: the line-by-line comparison shown before saving. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import vm from 'node:vm';
import { editorSource } from './editor-source.mjs';

const page = vm.createContext({});
vm.runInContext(
  [
    editorSource('html.js'),
    'const $ = () => null, state = {};',
    editorSource('review.js'),
    'this.api = { lineDiff, diffHunks, shownLine };',
  ].join('\n'),
  page,
);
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
