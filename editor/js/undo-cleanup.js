/* ---------- the Backups page's undo-point clean-up setting (off unless switched on:
   the manager's schedules then keep only the newest N undo points and delete the older ones) ---------- */

import { html, setHtml } from './html.js';
import { $, openServerId } from './state.js';
import { apiGet, apiPath, apiPut, errorMessage } from './api.js';
import { toast } from './settings-pages.js';
/** @import { Html } from './html.js' */

/** @typedef {{ on: boolean, keep: number }} CleanupSettings */

const KEEP_CHOICES = [1, 2, 3, 5, 10, 20];

const cleanupState = {
  /** @type {string | null} */ server: null,
  /** @type {CleanupSettings | null} */ settings: null,
  error: '',
};

/** @returns {Html} the clean-up switch and how many undo points it keeps */
function cleanupControlsHtml() {
  if (cleanupState.error) return html`<span class="help">${cleanupState.error}</span>`;
  const c = cleanupState.settings;
  if (!c) return html`<span class="help">Loading…</span>`;
  const keep = KEEP_CHOICES.map((v) => html`<option value="${v}" ${v === c.keep ? 'selected' : ''}>${v}</option>`);
  return html`<label class="sw"><input type="checkbox" id="ucOn" aria-label="Delete older undo points automatically" ${c.on ? 'checked' : ''}><span></span></label><span class="help">keep the newest</span><select class="btn" id="ucKeep" aria-label="Undo points to keep">${keep}</select><span class="help">${c.on ? 'On: older undo points are deleted automatically.' : 'Off: nothing is deleted automatically.'}</span>`;
}

/** @returns {Html} the clean-up row (filled in once the setting is loaded) */
export function undoCleanupHtml() {
  return html`<div class="toolbar" id="bkCleanup">${cleanupControlsHtml()}</div><div class="help">Every undo point deleted this way is written to <code>manager-admin.log</code> and <code>saves-set-aside/HISTORY.txt</code>. The newest undo point, backups, ARK’s copies and the world itself are never deleted.</div>`;
}

/** Show the clean-up controls again and wire them. */
function showCleanup() {
  const box = $('#bkCleanup');
  if (!box) return;
  setHtml(box, cleanupControlsHtml());
  wireUndoCleanup();
}

/**
 * Save a change to the clean-up setting.
 * @param {Partial<CleanupSettings>} change
 */
async function saveCleanup(change) {
  const sid = openServerId();
  try {
    const j = await apiPut(apiPath('schedules', sid), { cleanup: change });
    cleanupState.settings = j.servers.find((/** @type {{ id: string }} */ s) => s.id === sid)?.settings.cleanup;
    toast('Saved.');
  } catch (err) {
    toast(errorMessage(err), true);
  }
  showCleanup();
}

/** Load the open server's clean-up setting (from its schedules). */
async function loadCleanup() {
  const sid = openServerId();
  cleanupState.server = sid;
  cleanupState.settings = null;
  cleanupState.error = '';
  try {
    const j = await apiGet(apiPath('schedules'));
    cleanupState.settings = j.servers.find((/** @type {{ id: string }} */ s) => s.id === sid)?.settings.cleanup;
  } catch (err) {
    cleanupState.error = "Couldn't load the clean-up setting: " + errorMessage(err);
  }
  showCleanup();
}

/** Wire the clean-up controls (loading the setting when the server changed). */
export function wireUndoCleanup() {
  if (!$('#bkCleanup')) return;
  if (cleanupState.server !== openServerId()) {
    loadCleanup();
    return;
  }
  const on = /** @type {HTMLInputElement | null} */ ($('#ucOn'));
  if (on) on.onchange = () => saveCleanup({ on: on.checked });
  const keep = /** @type {HTMLSelectElement | null} */ ($('#ucKeep'));
  if (keep) keep.onchange = () => saveCleanup({ keep: Number(keep.value) });
}
