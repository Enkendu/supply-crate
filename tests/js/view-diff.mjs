// Line differences between two saved page views, written like a unified diff without context lines. The page
// tests save a view as its differences from an earlier one when that is shorter (see recordView in dom-page.mjs),
// so the .snapshot files hold each page once and a change to a page shows up once, not in every view of it.

/** Above this many lines × lines the middle part of two views counts as all taken out, then all put in. */
const MAX_CELLS = 4_000_000;

/**
 * The edit script from A to B (arrays of lines): [kind, line] pairs, kind ' ' (kept), '-' (taken out) or '+'
 * (put in). The common start and end are kept as they are; the rest is a longest common subsequence.
 * @param {string[]} a
 * @param {string[]} b
 * @returns {Array<[string, string]>}
 */
export function editScript(a, b) {
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start++;
  let endA = a.length;
  let endB = b.length;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA--;
    endB--;
  }
  const kept = (lines) => lines.map((line) => [' ', line]);
  return [
    ...kept(a.slice(0, start)),
    ...middleScript(a.slice(start, endA), b.slice(start, endB)),
    ...kept(a.slice(endA)),
  ];
}

/** The edit script of the differing middle parts (a longest common subsequence, or all out and all in). */
function middleScript(a, b) {
  const out = (lines) => lines.map((line) => ['-', line]);
  const put = (lines) => lines.map((line) => ['+', line]);
  if (!a.length || !b.length || a.length * b.length > MAX_CELLS) return [...out(a), ...put(b)];
  // common[i * w + j]: length of the longest common subsequence of a[i..] and b[j..]
  const w = b.length + 1;
  const common = new Uint32Array((a.length + 1) * w);
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      common[i * w + j] =
        a[i] === b[j] ? common[(i + 1) * w + j + 1] + 1 : Math.max(common[(i + 1) * w + j], common[i * w + j + 1]);
    }
  }
  const script = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      script.push([' ', a[i++]]);
      j++;
    } else if (common[(i + 1) * w + j] >= common[i * w + j + 1]) script.push(['-', a[i++]]);
    else script.push(['+', b[j++]]);
  }
  return [...script, ...out(a.slice(i)), ...put(b.slice(j))];
}

/**
 * The differences from text OLD to text NEW: one "@@ -line,count +line,count @@" heading per changed part (where it
 * starts in each text, counting from 1, and how many lines it takes out and puts in), then those lines, "-" and
 * "+". '' when the texts are equal.
 * @param {string} oldText
 * @param {string} newText
 * @returns {string}
 */
export function lineDiff(oldText, newText) {
  const hunks = [];
  let lineA = 1;
  let lineB = 1;
  let hunk = null;
  for (const [kind, line] of editScript(oldText.split('\n'), newText.split('\n'))) {
    if (kind === ' ') {
      hunk = null;
      lineA++;
      lineB++;
      continue;
    }
    if (!hunk) {
      hunk = { a: lineA, b: lineB, taken: 0, put: 0, lines: [] };
      hunks.push(hunk);
    }
    hunk.lines.push(kind + line);
    if (kind === '-') {
      hunk.taken++;
      lineA++;
    } else {
      hunk.put++;
      lineB++;
    }
  }
  return hunks.map((h) => [`@@ -${h.a},${h.taken} +${h.b},${h.put} @@`, ...h.lines].join('\n')).join('\n');
}

/**
 * Text OLD with the differences DIFF (from lineDiff) put in: the inverse of lineDiff, for checking it.
 * @param {string} oldText
 * @param {string} diff
 * @returns {string}
 */
export function applyLineDiff(oldText, diff) {
  const lines = oldText.split('\n');
  const out = [];
  let next = 0; // the next line of OLD not yet copied
  for (const part of diff ? diff.split(/\n(?=@@ )/) : []) {
    const [head, ...changes] = part.split('\n');
    const [, start, taken] = /^@@ -(\d+),(\d+) /.exec(head).map(Number);
    const from = start - 1;
    out.push(...lines.slice(next, from));
    out.push(...changes.filter((c) => c[0] === '+').map((c) => c.slice(1)));
    next = from + taken;
  }
  return [...out, ...lines.slice(next)].join('\n');
}
