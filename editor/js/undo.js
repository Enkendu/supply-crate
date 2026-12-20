/* ---------- Undo and redo of edits to the open files (Undo button, Ctrl+Z; Ctrl+Y or Ctrl+Shift+Z) ---------- */

import { state } from './state.js';

/** @import { FileId } from './state.js' */
/** @import { IniFile, EnvFile } from './ini-files.js' */

/** The lines of each open file. @typedef {Partial<Record<FileId, string[]>>} Snapshot */

const FILE_IDS = /** @type {FileId[]} */ (['G', 'M', 'env']);
/** Changes this close together (dragging a slider, typing a number) are undone as one. */
const JOIN_MS = 800;
/** How many steps back are kept. */
const MAX_STEPS = 100;

/**
 * The files the history belongs to, what they were after the last change, the steps to undo and redo, and when the
 * last change was noted.
 */
const history = {
  files: /** @type {(IniFile | EnvFile | null)[]} */ ([]),
  last: /** @type {Snapshot | null} */ (null),
  undo: /** @type {Snapshot[]} */ ([]),
  redo: /** @type {Snapshot[]} */ ([]),
  at: 0,
};

/** @returns {(IniFile | EnvFile | null)[]} */
function filesOpenNow() {
  return FILE_IDS.map((f) => state[f] ?? null);
}
/** @returns {Snapshot} */
function snapshot() {
  /** @type {Snapshot} */
  const s = {};
  for (const f of FILE_IDS) {
    const file = state[f];
    if (file) s[f] = [...file.lines];
  }
  return s;
}
/**
 * @param {Snapshot} a
 * @param {Snapshot} b
 * @returns {boolean}  whether both have the same text in every file
 */
function sameText(a, b) {
  return FILE_IDS.every((f) => a[f]?.join('\n') === b[f]?.join('\n'));
}
/**
 * Note the files as they are now (called whenever the Save button is updated, so after every edit). Other files
 * opened (another server, files picked again) start a new history.
 * @param {number} [now]  the time in ms (for tests)
 */
export function noteFileChange(now = Date.now()) {
  const files = filesOpenNow();
  if (!history.last || files.some((x, i) => x !== history.files[i])) {
    Object.assign(history, { files, last: snapshot(), undo: [], redo: [], at: 0 });
    return;
  }
  const snap = snapshot();
  if (sameText(snap, history.last)) return;
  if (now - history.at > JOIN_MS) history.undo.push(history.last);
  if (history.undo.length > MAX_STEPS) history.undo.shift();
  history.redo = [];
  history.last = snap;
  history.at = now;
}
/**
 * Put the files back as snapshot S.
 * @param {Snapshot} s
 */
function restore(s) {
  for (const f of FILE_IDS) {
    const file = state[f],
      lines = s[f];
    if (file && lines) file.lines = [...lines];
  }
  history.last = snapshot();
  history.at = 0;
}
/** @returns {boolean}  whether there is a change to undo */
export function canUndo() {
  return history.undo.length > 0;
}
/** @returns {boolean}  whether there is an undone change to redo */
export function canRedo() {
  return history.redo.length > 0;
}
/** @returns {boolean}  undo the last change (false: nothing to undo) */
export function undoChange() {
  const s = history.undo.pop();
  if (!s) return false;
  history.redo.push(snapshot());
  restore(s);
  return true;
}
/** @returns {boolean}  redo the last undone change (false: nothing to redo) */
export function redoChange() {
  const s = history.redo.pop();
  if (!s) return false;
  history.undo.push(snapshot());
  restore(s);
  return true;
}
