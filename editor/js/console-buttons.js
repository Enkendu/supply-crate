/* ---------- the admin console's own buttons: commands the user runs often, each a one-click button next to the
   fixed Quick ones. One list for all servers, kept on the manager. A button runs its command exactly as if it were
   typed, so commands that change things still ask first, and the manager refuses shutdown commands. ---------- */

import { html, setHtml } from './html.js';
import { $, $$ } from './state.js';
import { apiGet, apiPath, apiPut, errorMessage } from './api.js';
import { askForText, askToConfirm } from './dialog.js';
import { toast } from './settings-pages.js';
/** @import { Html } from './html.js' */

/**
 * One of the user's buttons: what it says and the console command it runs.
 * @typedef {object} ConsoleButton
 * @property {string} label
 * @property {string} command
 */

const buttonsState = {
  /** @type {ConsoleButton[] | null} */ buttons: null,
  error: '',
  editing: false,
  loading: false,
};

/** @returns {Html} the editing table: each button with Rename and Remove, then Add and Done */
function editingHtml() {
  const list = buttonsState.buttons ?? [];
  const rows = list.map(
    (b, i) =>
      html`<tr><td>${b.label}</td><td><code>${b.command}</code></td><td class="a"><button type="button" class="btn small" data-mbrename="${i}">Rename</button> <button type="button" class="btn small" data-mbremove="${i}">Remove</button></td></tr>`,
  );
  const table = list.length
    ? html`<table class="bk"><thead><tr><th>Label</th><th class="w">Command</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
    : '';
  return html`${table}<div class="toolbar"><button type="button" class="btn small" id="mbAdd">＋ Add a button</button><button type="button" class="btn small" id="mbDone">Done</button><span class="help">A button runs its command as if you typed it, on the open server. Tip: type the command in the box above first.</span></div>`;
}

/** @returns {Html} the user's own buttons (and the editing table while editing) */
export function consoleButtonsHtml() {
  if (buttonsState.error)
    return html`<div class="toolbar"><span class="help">${buttonsState.error}</span><button type="button" class="btn small" id="mbRetry">Try again</button></div>`;
  if (!buttonsState.buttons) return html`<div class="toolbar"><span class="help">Loading your buttons…</span></div>`;
  const mine = buttonsState.buttons.map(
    (b, i) => html`<button type="button" class="btn small" data-mybtn="${i}" title="${b.command}">${b.label}</button>`,
  );
  const row = html`<div class="toolbar"><span class="help">Yours:</span>${mine.length ? mine : html`<span class="help">none yet</span>`}${buttonsState.editing ? '' : html`<button type="button" class="btn small" id="mbEdit">Edit your buttons</button>`}</div>`;
  return buttonsState.editing ? html`${row}${editingHtml()}` : row;
}

/**
 * Show the buttons again and wire them; RUN runs a command in the console.
 * @param {(command: string) => unknown} run
 */
function showButtons(run) {
  const box = $('#myButtons');
  if (!box) return;
  setHtml(box, consoleButtonsHtml());
  wireConsoleButtons(run);
}

/**
 * Save LIST as the buttons on the manager, then show them; a refusal (such as a shutdown command) is shown.
 * @param {ConsoleButton[]} list
 * @param {(command: string) => unknown} run
 */
async function saveButtons(list, run) {
  try {
    buttonsState.buttons = (await apiPut(apiPath('console-buttons'), { buttons: list })).buttons;
  } catch (err) {
    toast("Couldn't save the buttons: " + errorMessage(err), true);
  }
  showButtons(run);
}

/**
 * Ask for a command (starting with what is typed in the console) and a label, then add the button.
 * @param {(command: string) => unknown} run
 */
async function addButton(run) {
  const typed = /** @type {HTMLInputElement | null} */ ($('#conCmd'))?.value.trim() ?? '';
  const command = (await askForText('The console command this button runs:', typed))?.trim();
  if (!command) return;
  const label = await askForText('What the button says:', command);
  if (label === null) return;
  await saveButtons([...(buttonsState.buttons ?? []), { label: label.trim() || command, command }], run);
}

/**
 * Give button I a new label.
 * @param {number} i
 * @param {(command: string) => unknown} run
 */
async function renameButton(i, run) {
  const list = buttonsState.buttons ?? [];
  const label = (await askForText('New label for this button:', list[i].label))?.trim();
  if (!label) return;
  await saveButtons(
    list.map((b, n) => (n === i ? { ...b, label } : b)),
    run,
  );
}

/**
 * Remove button I after asking.
 * @param {number} i
 * @param {(command: string) => unknown} run
 */
async function removeButton(i, run) {
  const list = buttonsState.buttons ?? [];
  if (!(await askToConfirm(`Remove the button ${list[i].label}?`, { ok: 'Remove' }))) return;
  await saveButtons(
    list.filter((_, n) => n !== i),
    run,
  );
}

/**
 * Wire the buttons in #myButtons; RUN runs a command in the console (asking first for risky ones).
 * @param {(command: string) => unknown} run
 */
export function wireConsoleButtons(run) {
  const list = buttonsState.buttons ?? [];
  for (const b of $$('[data-mybtn]')) b.onclick = () => run(list[Number(b.dataset.mybtn)].command);
  for (const b of $$('[data-mbrename]')) b.onclick = () => renameButton(Number(b.dataset.mbrename), run);
  for (const b of $$('[data-mbremove]')) b.onclick = () => removeButton(Number(b.dataset.mbremove), run);
  /** @type {[string, () => unknown][]} */
  const actions = [
    ['#mbEdit', () => ((buttonsState.editing = true), showButtons(run))],
    ['#mbDone', () => ((buttonsState.editing = false), showButtons(run))],
    ['#mbAdd', () => addButton(run)],
    ['#mbRetry', () => ((buttonsState.error = ''), loadConsoleButtons(run))],
  ];
  for (const [sel, fn] of actions) {
    const el = $(sel);
    if (el) el.onclick = fn;
  }
  if (!buttonsState.buttons && !buttonsState.error) loadConsoleButtons(run);
}

/**
 * Fetch the buttons from the manager (once), then show them.
 * @param {(command: string) => unknown} run
 */
async function loadConsoleButtons(run) {
  if (buttonsState.loading) return;
  buttonsState.loading = true;
  try {
    buttonsState.buttons = (await apiGet(apiPath('console-buttons'))).buttons;
  } catch (err) {
    buttonsState.error = "Couldn't load your buttons: " + errorMessage(err);
  }
  buttonsState.loading = false;
  showButtons(run);
}
