/* ---------- the changes before saving: a line-by-line comparison of each changed file, shown in a dialog
   when Save is clicked; nothing is written until the user says Save there ---------- */

import { html, setHtml } from './html.js';
import { $, $must, state, openFile } from './state.js';
/** @import { Html } from './html.js' */
/** @import { FileId } from './state.js' */

/**
 * One line of a comparison: kept (' '), removed ('-') or added ('+'), with its line numbers before and after.
 * @typedef {object} DiffLine
 * @property {' ' | '-' | '+'} kind
 * @property {string} text
 * @property {number | null} before  its line number in the old text (null for an added line)
 * @property {number | null} after  its line number in the new text (null for a removed line)
 */
/**
 * A run of changed lines with a few kept lines around them.
 * @typedef {object} DiffHunk
 * @property {DiffLine[]} lines
 */

/** Above this many cells (old lines × new lines in the part that differs) the comparison isn't line by line. */
const MAX_CELLS = 4_000_000;
/** Kept lines shown around each change. */
const CONTEXT = 3;

/**
 * The text split into lines (a line end at the end makes no extra line; Windows line ends count as one).
 * @param {string} text
 * @returns {string[]}
 */
function linesOf(text) {
  const lines = text.replace(/\r\n?/g, '\n').split('\n');
  if (lines.at(-1) === '') lines.pop();
  return lines;
}
/**
 * The edit between two lists of lines, shortest first: the longest common subsequence of the part between the
 * common start and end. A very large part that differs is shown as all removed, then all added.
 * @param {string[]} a  the lines before
 * @param {string[]} b  the lines after
 * @returns {(' ' | '-' | '+')[]} one step per line of the result
 */
function editSteps(a, b) {
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start++;
  let endA = a.length,
    endB = b.length;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA--;
    endB--;
  }
  const n = endA - start,
    m = endB - start;
  const middle =
    n * m > MAX_CELLS
      ? [...Array(n).fill('-'), ...Array(m).fill('+')]
      : middleSteps(a.slice(start, endA), b.slice(start, endB));
  return [...Array(start).fill(' '), ...middle, ...Array(a.length - endA).fill(' ')];
}
/**
 * The longest common subsequence table: table[i * (b.length + 1) + j] is the length of the longest common
 * subsequence of a[i..] and b[j..].
 * @param {string[]} a
 * @param {string[]} b
 * @returns {Uint32Array}
 */
function lcsTable(a, b) {
  const n = a.length,
    m = b.length,
    w = m + 1;
  const table = new Uint32Array((n + 1) * w);
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--)
      table[i * w + j] =
        a[i] === b[j] ? table[(i + 1) * w + j + 1] + 1 : Math.max(table[(i + 1) * w + j], table[i * w + j + 1]);
  return table;
}
/**
 * The edit from lines A to lines B along their longest common subsequence.
 * @param {string[]} a
 * @param {string[]} b
 * @returns {(' ' | '-' | '+')[]}
 */
function middleSteps(a, b) {
  const n = a.length,
    m = b.length,
    w = m + 1,
    table = lcsTable(a, b);
  /** @type {(' ' | '-' | '+')[]} */
  const steps = [];
  let i = 0,
    j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && a[i] === b[j]) {
      steps.push(' ');
      i++;
      j++;
    } else if (i < n && (j === m || table[(i + 1) * w + j] >= table[i * w + j + 1])) {
      steps.push('-'); // a removed line before the added one that replaces it
      i++;
    } else {
      steps.push('+');
      j++;
    }
  }
  return steps;
}
/**
 * Compare two texts line by line.
 * @param {string} before
 * @param {string} after
 * @returns {DiffLine[]} every line of both, in order
 */
export function lineDiff(before, after) {
  const a = linesOf(before),
    b = linesOf(after);
  /** @type {DiffLine[]} */
  const out = [];
  let i = 0,
    j = 0;
  for (const kind of editSteps(a, b)) {
    if (kind === ' ') out.push({ kind, text: a[i++], before: i, after: ++j });
    else if (kind === '-') out.push({ kind, text: a[i++], before: i, after: null });
    else out.push({ kind, text: b[j++], before: null, after: j });
  }
  return out;
}
/**
 * The changed parts of a comparison, each with up to CONTEXT kept lines around it (parts that close merge).
 * @param {DiffLine[]} lines
 * @param {number} [context]
 * @returns {DiffHunk[]}
 */
export function diffHunks(lines, context = CONTEXT) {
  /** @type {DiffHunk[]} */
  const hunks = [];
  let last = -1; // the last line index already in a hunk
  lines.forEach((l, i) => {
    if (l.kind === ' ') return;
    const from = Math.max(i - context, last + 1);
    const to = Math.min(lines.length - 1, i + context);
    const hunk = hunks.at(-1);
    if (hunk && from <= last + 1) hunk.lines.push(...lines.slice(last + 1, to + 1));
    else hunks.push({ lines: lines.slice(from, to + 1) });
    last = Math.max(last, to);
  });
  return hunks;
}

/**
 * A line as shown: a password's value is hidden (the dialog may be on a shared screen).
 * @param {string} line
 * @returns {string}
 */
export function shownLine(line) {
  const m = /^(\s*[^=;#[\s][^=]*password[^=]*=)(.*)$/i.exec(line);
  return m && m[2].trim() ? `${m[1]}•••••• (hidden)` : line;
}
/**
 * One file's changes: its name, the count of removed and added lines, and each changed part.
 * @param {string} name
 * @param {string} before
 * @param {string} after
 * @returns {Html}
 */
function fileChangesHtml(name, before, after) {
  const lines = lineDiff(before, after);
  const added = lines.filter((l) => l.kind === '+').length,
    removed = lines.filter((l) => l.kind === '-').length;
  const hunks = diffHunks(lines);
  const sign = { ' ': '', '-': '−', '+': '+' };
  const rows = hunks.map(
    (h, n) =>
      html`${n ? html`<tr class="gap"><td colspan="3">…</td></tr>` : ''}${h.lines.map(
        (l) =>
          html`<tr class="${{ ' ': 'same', '-': 'del', '+': 'add' }[l.kind]}"><td class="ln">${l.kind === '+' ? l.after : l.before}</td><td class="sg">${sign[l.kind]}</td><td class="tx">${shownLine(l.text)}</td></tr>`,
      )}`,
  );
  return html`<h3>${name} <span class="help">${removed} line${removed === 1 ? '' : 's'} removed, ${added} added</span></h3>\n  ${hunks.length ? html`<table class="diff"><tbody>${rows}</tbody></table>` : html`<div class="help">Only line ends or spacing change.</div>`}`;
}

/**
 * A file to show in the Changes to save dialog: its name and its text before and after.
 * @typedef {object} ReviewFile
 * @property {string} name
 * @property {string} before
 * @property {string} after
 */
/**
 * Show the changes to some files, line by line, and wait for Save or Back.
 * @param {ReviewFile[]} items
 * @returns {Promise<boolean>} true to save
 */
export function reviewTexts(items) {
  return new Promise((resolve) => {
    const dialog = /** @type {HTMLDialogElement} */ (/** @type {unknown} */ ($('#review')));
    setHtml($must('#reviewBody'), html`${items.map((f) => fileChangesHtml(f.name, f.before, f.after))}`);
    $must('#reviewSave').onclick = () => dialog.close('save');
    $must('#reviewBack').onclick = () => dialog.close('back');
    dialog.onclose = () => resolve(dialog.returnValue === 'save');
    dialog.returnValue = '';
    dialog.showModal();
    $must('#reviewSave').focus();
  });
}
/**
 * Show what saving the open server's FILES will change, and wait for Save or Back.
 * @param {FileId[]} files
 * @returns {Promise<boolean>} true to save
 */
export function reviewChanges(files) {
  return reviewTexts(
    files.map((f) => ({ name: state.names[f] || f, before: openFile(f).orig, after: openFile(f).text() })),
  );
}
