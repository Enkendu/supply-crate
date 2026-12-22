/* ---------- the join list (players who join without the server password), the admin list and the ban list, on
   Players & console. The manager keeps the first two in the server's own files (ARK reads them when it starts) and
   backs up the old file before each save; the ban list is the game's own file, changed with UnbanPlayer while the
   server runs. Names come from the players the manager has seen on the server (player history) and those online
   now. ---------- */

import { html, setHtml } from './html.js';
import { $, $$, openServerId, state } from './state.js';
import { apiGet, apiPath, apiPost, apiPut, errorMessage } from './api.js';
import { askToConfirm } from './dialog.js';
import { toast } from './settings-pages.js';
/** @import { Html } from './html.js' */

/**
 * One list as the manager sends it.
 * @typedef {{ ids: string[], path: string, exists: boolean }} PlayerList
 */
/** @typedef {{ whitelist: PlayerList, admins: PlayerList, bans: PlayerList, names?: Record<string, string> }} PlayerLists */
/** @typedef {{ name: string, id: string }} KnownPlayer */

/** The two lists: kind, heading, what being on it means. */
const LIST_KINDS = /** @type {const} */ ([
  ['whitelist', 'Join without the password', 'These players can join even when the server has a join password.'],
  ['admins', 'Admins', 'These players can use admin commands in game (after enablecheats with the admin password).'],
]);
/** Steam (17 digits) or Epic (32 hex characters) IDs, as the manager accepts them. */
const PLAYER_ID = /^[0-9A-Za-z]{5,40}$/;

const listsState = {
  /** @type {string | null} */ server: null,
  /** @type {PlayerLists | null} */ lists: null,
  error: '',
  /** @type {Map<string, string>} player ID -> name, from the player history and the players online */ names: new Map(),
};

/**
 * One list: its players (name where known) with Remove, and a way to add one.
 * @param {'whitelist' | 'admins'} kind
 * @param {string} title
 * @param {string} help
 * @param {KnownPlayer[]} online
 * @returns {Html}
 */
function listHtml(kind, title, help, online) {
  const ids = listsState.lists?.[kind].ids ?? [];
  const rows = ids.map(
    (id) =>
      html`<tr><td>${listsState.names.get(id) ?? html`<span class="help">name not known</span>`}</td><td><code>${id}</code></td><td class="a"><button type="button" class="btn small" data-plremove="${kind}:${id}">Remove</button></td></tr>`,
  );
  const table = ids.length
    ? html`<table class="bk"><tbody>${rows}</tbody></table>`
    : html`<div class="help">Nobody yet.</div>`;
  const choices = online
    .filter((p) => !ids.includes(p.id))
    .map((p) => html`<option value="${p.id}">${p.name}</option>`);
  return html`<h3>${title}</h3><div class="help mb-6">${help}</div>${table}<div class="toolbar"><input class="tin" id="pl-${kind}-id" placeholder="Steam or Epic player ID" aria-label="Player ID to add to ${title}" autocomplete="off" spellcheck="false"><button type="button" class="btn small" data-pladd="${kind}">Add</button>${choices.length ? html`<select class="btn" data-plonline="${kind}" aria-label="Add a player who is online to ${title}"><option value="">Add a player online…</option>${choices}</select>` : ''}</div>`;
}

/** @returns {boolean} whether the open server is running (an unban goes to the game over RCON) */
const serverRunning = () => state.servers.find((x) => x.id === state.server)?.state === 'running';

/** @returns {Html} the players banned on the server, each with Unban */
function bansHtml() {
  const bans = listsState.lists?.bans ?? { ids: [], path: '', exists: false };
  const running = serverRunning();
  const rows = bans.ids.map(
    (id) =>
      html`<tr><td>${listsState.names.get(id) ?? html`<span class="help">name not known</span>`}</td><td><code>${id}</code></td><td class="a"><button type="button" class="btn small" data-plunban="${id}" ${running ? '' : 'disabled'} title="${running ? 'Unban this player' : 'Start the server to unban: the game changes its ban list itself'}">Unban</button></td></tr>`,
  );
  const table = bans.ids.length
    ? html`<table class="bk"><tbody>${rows}</tbody></table>`
    : html`<div class="help">Nobody is banned.</div>`;
  const note = running ? '' : html`<div class="help mt-6">Unban works while the server is running.</div>`;
  return html`<h3>Banned players</h3><div class="help mb-6">Everyone banned on this server, in game or here. The game keeps the list in <code>${bans.path}</code>; an unban goes to the game and is written to <code>manager-admin.log</code>.</div>${table}${note}`;
}

/**
 * Unban player ID after asking, then read the lists again.
 * @param {string} id
 * @param {() => KnownPlayer[]} online
 */
async function unbanPlayer(id, online) {
  const who = listsState.names.get(id) ?? id;
  if (!(await askToConfirm(`Unban ${who}?\n\nID: ${id}\n\nThey can join this server again.`, { ok: 'Unban' }))) return;
  try {
    await apiPost(apiPath('servers', openServerId(), 'unban'), { id, name: listsState.names.get(id) ?? '' });
    toast(`Unbanned ${who}.`);
  } catch (err) {
    toast("Couldn't unban: " + errorMessage(err), true);
  }
  await reloadPlayerLists(online);
}

/**
 * The section's content.
 * @param {KnownPlayer[]} online
 * @returns {Html}
 */
function listsBodyHtml(online) {
  if (listsState.error) return html`<div class="note warn">${listsState.error}</div>`;
  if (!listsState.lists) return html`<div class="help">Loading…</div>`;
  const { whitelist, admins } = listsState.lists;
  return html`${LIST_KINDS.map(([k, t, h]) => listHtml(k, t, h, online))}<div class="help mt-8">Changes apply from the server’s next start. The old file is backed up to <code>config-backups/</code> first (restore it on the Backups page). In the server folder: <code>${whitelist.path}</code> and <code>${admins.path}</code>.</div>${bansHtml()}`;
}

/** @returns {Html} the section, filled in once the lists are loaded */
export function playerListsHtml() {
  return html`<h2>Join list, admins and bans</h2><div id="plLists">${listsBodyHtml([])}</div>`;
}

/**
 * Show the lists again and wire them.
 * @param {() => KnownPlayer[]} online  the players online now
 */
function showLists(online) {
  const box = $('#plLists');
  if (!box) return;
  for (const p of online()) listsState.names.set(p.id, p.name);
  setHtml(box, listsBodyHtml(online()));
  wireLists(online);
}

/**
 * Save list KIND as IDS.
 * @param {'whitelist' | 'admins'} kind
 * @param {string[]} ids
 * @param {() => KnownPlayer[]} online
 */
async function saveList(kind, ids, online) {
  try {
    const j = await apiPut(apiPath('servers', openServerId(), 'player-lists', kind), { ids });
    listsState.lists = j;
    toast(`Saved. It applies from the server’s next start. Old file: ${j.backup}.`);
  } catch (err) {
    toast("Couldn't save the list: " + errorMessage(err), true);
  }
  showLists(online);
}

/**
 * Add player ID to list KIND (an admin after asking).
 * @param {'whitelist' | 'admins'} kind
 * @param {string} id
 * @param {() => KnownPlayer[]} online
 */
async function addToList(kind, id, online) {
  id = id.trim();
  if (!PLAYER_ID.test(id)) {
    toast("That doesn't look like a player ID (Steam or Epic).", true);
    return;
  }
  const ids = listsState.lists?.[kind].ids ?? [];
  if (ids.includes(id)) return;
  const who = listsState.names.get(id) ?? id;
  if (kind === 'admins' && !(await askToConfirm(`Make ${who} an admin? They can use admin commands in game.`))) return;
  await saveList(kind, [...ids, id], online);
}

/**
 * Remove player ID from list KIND after asking.
 * @param {'whitelist' | 'admins'} kind
 * @param {string} id
 * @param {() => KnownPlayer[]} online
 */
async function removeFromList(kind, id, online) {
  const who = listsState.names.get(id) ?? id;
  const title = LIST_KINDS.find(([k]) => k === kind)?.[1] ?? kind;
  if (!(await askToConfirm(`Take ${who} off “${title}”?`, { ok: 'Remove' }))) return;
  await saveList(
    kind,
    (listsState.lists?.[kind].ids ?? []).filter((x) => x !== id),
    online,
  );
}

/**
 * Wire the buttons of the lists.
 * @param {() => KnownPlayer[]} online
 */
function wireLists(online) {
  for (const b of $$('[data-pladd]')) {
    const kind = /** @type {'whitelist' | 'admins'} */ (b.dataset.pladd);
    const input = /** @type {HTMLInputElement} */ ($(`#pl-${kind}-id`));
    b.onclick = () => addToList(kind, input.value, online);
    input.onkeydown = (e) => {
      if (e.key === 'Enter') addToList(kind, input.value, online);
    };
  }
  for (const s of $$('[data-plonline]')) {
    const kind = /** @type {'whitelist' | 'admins'} */ (s.dataset.plonline);
    s.onchange = () => {
      if (s.value) addToList(kind, s.value, online);
    };
  }
  for (const b of $$('[data-plunban]')) b.onclick = () => unbanPlayer(b.dataset.plunban ?? '', online);
  for (const b of $$('[data-plremove]')) {
    const [kind, id] = (b.dataset.plremove ?? '').split(':');
    b.onclick = () => removeFromList(/** @type {'whitelist' | 'admins'} */ (kind), id, online);
  }
}

/**
 * Load the open server's lists (when not loaded yet for it), then show them.
 * @param {() => KnownPlayer[]} online  the players online now
 */
export async function wirePlayerLists(online) {
  if (listsState.server === openServerId() && (listsState.lists || listsState.error)) {
    showLists(online);
    return;
  }
  listsState.server = openServerId();
  await reloadPlayerLists(online);
}

/**
 * Read the open server's lists again (after a ban or an unban), then show them.
 * @param {() => KnownPlayer[]} online  the players online now
 */
export async function reloadPlayerLists(online) {
  listsState.lists = null;
  listsState.error = '';
  try {
    listsState.lists = await apiGet(apiPath('servers', openServerId(), 'player-lists'));
    listsState.names = new Map(Object.entries(listsState.lists?.names ?? {}));
  } catch (err) {
    listsState.error = "Couldn't read the lists: " + errorMessage(err);
  }
  showLists(online);
}
