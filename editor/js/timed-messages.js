/* ---------- in-game messages on the Schedules page: timed messages (sent by the manager's schedules, one each
   interval, in turn) and the Message of the day, shown in game now without a restart ---------- */

import { html } from './html.js';
import { $, $must, openServerId, state } from './state.js';
import { apiPath, apiPost, errorMessage } from './api.js';
import { wirePageLinks } from './components.js';
import { toast } from './settings-pages.js';
/** @import { Html } from './html.js' */

/** Minutes between timed messages that can be chosen (the manager's MESSAGE_EVERY_CHOICES). */
const MESSAGE_EVERY = [5, 10, 15, 30, 60, 120, 240];

/**
 * A server's timed messages: on or off, every how many minutes, and the messages.
 * @typedef {{ on: boolean, every: number, lines: string[] }} MessageSettings
 */

/**
 * "5 min", "1 hour", "2 hours".
 * @param {number} v  minutes
 * @returns {string}
 */
const everyText = (v) => (v < 60 ? v + ' min' : v / 60 + ' hour' + (v > 60 ? 's' : ''));

/** @returns {string} the open server's Message of the day as in the editor ('' when none) */
function editorMotd() {
  return (state.G?.get('MessageOfTheDay', 'Message') ?? '').trim();
}

/**
 * The In-game messages section of the Schedules page for one server.
 * @param {MessageSettings} m
 * @param {boolean} running
 * @returns {Html}
 */
export function timedMessagesHtml(m, running) {
  /** @type {(lab: string, help: Html | string, ctl: Html) => Html} */
  const row = (lab, help, ctl) =>
    html`<div class="row"><div><div class="lab">${lab}</div><div class="help">${help}</div></div><div class="ctl nwctl">${ctl}</div><div></div></div>`;
  const every = MESSAGE_EVERY.map(
    (v) => html`<option value="${v}" ${v === m.every ? 'selected' : ''}>${everyText(v)}</option>`,
  );
  const timed = row(
    'Timed messages',
    'Sent to the game chat while the server runs, one message each time, in turn. The first comes one interval after the server starts. One message per line.',
    html`<label class="sw"><input type="checkbox" id="tmOn" aria-label="Timed messages" ${m.on ? 'checked' : ''}><span></span></label><span class="help">every</span><select class="btn" id="tmEvery" aria-label="Send a message every">${every}</select><textarea id="tmLines" class="full-width" rows="4" maxlength="8100" aria-label="Timed messages, one per line" placeholder="Join our Discord: discord.gg/…&#10;Breeding weekend: Friday to Sunday">${m.lines.join('\n')}</textarea><button type="button" class="btn small" id="tmSave">Save the messages</button>`,
  );
  const motd = editorMotd();
  const changed = state.G?.dirty() ? ' Save your changes first: the saved message is the one shown.' : '';
  const motdRow = row(
    'Message of the day',
    html`Shown to each player when they join; set under <a href="#" data-toadmin>Administration</a>. The server shows the saved one from its next start, or now with this button.${changed}`,
    html`<span class="help">${motd ? html`“${motd}”` : 'Not set.'}</span><button type="button" class="btn small" id="tmMotd" ${running && motd ? '' : 'disabled'} title="${running ? 'Send SetMessageOfTheDay with the saved message' : 'Only while the server is running'}">Show it in game now</button>`,
  );
  return html`<h2>In-game messages</h2><div class="scc">${timed}${motdRow}</div>`;
}

/** Show the saved Message of the day in game now. */
async function showMotdNow() {
  try {
    const j = await apiPost(apiPath('servers', openServerId(), 'motd'), {});
    toast(`Shown in game: ${j.motd}`);
  } catch (err) {
    toast(errorMessage(err), true);
  }
}

/**
 * Wire the In-game messages section; SAVE saves a change to the server's schedules.
 * @param {(body: Record<string, unknown>) => unknown} save
 */
export function wireTimedMessages(save) {
  const on = /** @type {HTMLInputElement | null} */ ($('#tmOn'));
  if (!on) return;
  const lines = () =>
    $must('#tmLines')
      .value.split('\n')
      .map((l) => l.trim())
      .filter(Boolean);
  on.onchange = () => save({ messages: on.checked ? { on: true, lines: lines() } : { on: false } });
  $must('#tmEvery').onchange = () => save({ messages: { every: Number($must('#tmEvery').value) } });
  $must('#tmSave').onclick = () => save({ messages: { lines: lines() } });
  $must('#tmMotd').onclick = showMotdNow;
  wirePageLinks('[data-toadmin]', 'Administration');
}
