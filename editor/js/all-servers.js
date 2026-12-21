/* ---------- the All servers page: save, back up or restart every server, one after another, through each
   server's normal job; busy servers (and, for a save or restart, stopped ones) are skipped ---------- */

import { html } from './html.js';
import { $, $$, ALL_SERVERS_PAGE, state } from './state.js';
import { apiGet, apiPath, apiPost, errorMessage } from './api.js';
import { askToConfirm } from './dialog.js';
import { registerPage, render } from './pages.js';
import { toast } from './settings-pages.js';
/** @import { Html } from './html.js' */

/** @typedef {{ id: string, name: string, result: string, ok: boolean | null }} AllRow */
/** @typedef {{ action: string, warnMinutes: string, started: number, running: boolean, rows: AllRow[] }} AllRun */

/** Each action: [the request's name, button text, what the question says it does]. */
const ALL_ACTIONS = [
  ['save', 'Save all', 'Save the world of every running server, one after another?'],
  ['backup', 'Back up all', 'Back up every server (saving the running ones first), one after another?'],
  [
    'restart',
    'Restart all',
    'Restart every running server, one after another (each waits 3 minutes after the one before)?',
  ],
];
const WARN_CHOICES = [0, 1, 5, 10, 15];
const REFRESH_MS = 3000;

const allState = {
  /** @type {AllRun | null} */ run: null,
  loaded: false,
  error: '',
  warn: 5,
  /** @type {ReturnType<typeof setInterval> | null} */ timer: null,
};

/**
 * The look of a result: its CSS class.
 * @param {AllRow} r
 * @returns {string}
 */
function resultClass(r) {
  if (r.ok === false) return 'text-bad';
  return r.result === 'running' ? '' : 'help';
}

/**
 * The results of the current or last run.
 * @param {AllRun} run
 * @returns {Html}
 */
function allRunHtml(run) {
  const name = ALL_ACTIONS.find(([a]) => a === run.action)?.[1] ?? run.action;
  const rows = run.rows.map(
    (r) =>
      html`<tr><td>${r.name}</td><td class="${resultClass(r)}">${r.result === 'running' ? 'Running…' : r.result}</td></tr>`,
  );
  const head = run.running ? html`${name}: running` : html`${name}: finished`;
  return html`<h2>${head}</h2><table class="bk"><thead><tr><th class="w">Server</th><th>Result</th></tr></thead><tbody>${rows}</tbody></table>`;
}

/** @returns {Html} the action buttons and the players' warning time */
function allButtonsHtml() {
  const busy = Boolean(allState.run?.running);
  const buttons = ALL_ACTIONS.map(
    ([a, label]) =>
      html`<button type="button" class="btn${a === 'restart' ? ' danger' : ''}" data-all="${a}" ${busy ? 'disabled' : ''}>${label}</button>`,
  );
  const warn = WARN_CHOICES.map(
    (m) =>
      html`<option value="${m}" ${m === allState.warn ? 'selected' : ''}>${m ? `${m} min` : 'no'} warning</option>`,
  );
  return html`<div class="toolbar">${buttons}<select class="btn" id="allWarn" aria-label="Players' warning before a restart" ${busy ? 'disabled' : ''}>${warn}</select></div>`;
}

/** @returns {Html} */
function allServersPageHtml() {
  const intro = html`<div class="note">Runs each server’s normal job, one server after another: the same safe save, backup or restart as the buttons at the top. A server that is busy is skipped, and so is a stopped server for a save or a restart. Restarts wait 3 minutes after each server, so they don’t all load at once.</div>`;
  if (allState.error) return html`${intro}<div class="note bad">${allState.error}</div>`;
  if (!allState.loaded) return html`${intro}<div class="help">Loading…</div>`;
  return html`${intro}${allButtonsHtml()}${allState.run ? allRunHtml(allState.run) : ''}`;
}

/** Ask the manager for the current or last run, and redraw the page if it is open. */
async function loadAllServers() {
  try {
    allState.run = (await apiGet(apiPath('all-servers'))).run;
    allState.error = '';
  } catch (err) {
    allState.error = 'Couldn’t ask about the all-server actions: ' + errorMessage(err);
  }
  allState.loaded = true;
  if (state.cat === ALL_SERVERS_PAGE) render();
}

/**
 * Start an action for every server, after asking.
 * @param {string} action
 */
async function startAllServers(action) {
  const [, label, question] = ALL_ACTIONS.find(([a]) => a === action) ?? [action, action, action];
  const warning = allState.warn
    ? `Players get a ${allState.warn}-minute warning on each server.`
    : 'Players get no warning.';
  if (!(await askToConfirm(action === 'restart' ? `${question} ${warning}` : question, { ok: label }))) return;
  try {
    allState.run = (await apiPost(apiPath('all-servers', action), { warnMinutes: allState.warn })).run;
    toast(label + ': started.');
  } catch (err) {
    toast(errorMessage(err), true);
  }
  render();
}

/** Wire the page's buttons. */
function wireAllServersPage() {
  $$('[data-all]').forEach((b) => (b.onclick = () => startAllServers(b.dataset.all ?? '')));
  const warn = /** @type {HTMLSelectElement | null} */ ($('#allWarn'));
  if (warn) warn.onchange = () => (allState.warn = Number(warn.value));
}

/**
 * Refresh the page every 3 s while it is open.
 * @param {boolean} on
 */
function setAllServersRefresh(on) {
  if (on && !allState.timer) {
    allState.timer = setInterval(() => {
      if (!document.hidden && allState.run?.running) loadAllServers();
    }, REFRESH_MS);
  }
  if (!on && allState.timer) {
    clearInterval(allState.timer);
    allState.timer = null;
  }
}

/** Register the All servers page. Called once by startup.js. */
export function initAllServers() {
  registerPage({
    name: ALL_SERVERS_PAGE,
    icon: 'stack',
    group: 'manager',
    order: 1.7,
    available: () => state.mode === 'api',
    html: allServersPageHtml,
    wire: wireAllServersPage,
    load: () => {
      if (!allState.loaded) loadAllServers();
    },
    autoRefresh: (isOpen) => setAllServersRefresh(isOpen && state.mode === 'api'),
  });
}
