/* ---------- Mods page (Steam Workshop details) ---------- */

import { html, setHtml } from './html.js';
import { $, $$, $must, MODS_PAGE, openServerName, state, openServerId, openFile } from './state.js';
import { listen, onEnter, emptyStateHtml } from './components.js';
import { registerPage, renderNav } from './pages.js';
import { apiGet, apiPath, apiPut, errorMessage, ApiError } from './api.js';
import { askToConfirm } from './dialog.js';
import { changedFiles, toast, updateSaveButton } from './settings-pages.js';

/** @import { Html } from './html.js' */

/**
 * One mod as the Mods page shows it: what the Workshop says about it and whether the server has it.
 * status: ok, update, not-installed, missing, wrong-game or unknown.
 * @typedef {object} ModRow
 * @property {string} id
 * @property {string} url
 * @property {string | null} [title]
 * @property {string | null} [preview]
 * @property {number | null} [size]  bytes
 * @property {number | null} [updated]  Unix seconds
 * @property {string} status
 * @property {string} statusText
 */
/**
 * GET servers/<id>/mods: the mods in the list, the downloaded ones not in it, and a Steam error.
 * @typedef {{ mods: ModRow[], extra: ModRow[], error?: string | null }} ServerMods
 */
/**
 * A mod's Workshop details (only found when Steam doesn't know it).
 * @typedef {{ found: boolean, title?: string | null, app?: number | null }} ModDetails
 */
/**
 * One Workshop search result.
 * @typedef {object} SearchItem
 * @property {string} id
 * @property {string} title
 * @property {string} url
 * @property {string | null} preview
 * @property {number | null} size
 * @property {number | null} updated
 * @property {number} subscriptions
 * @property {number | null} score
 * @property {number} votes
 * @property {(string | null)[]} tags
 * @property {string} description
 */
/**
 * Whether a Steam Web API key is saved, and its last 4 characters.
 * @typedef {{ hasKey: boolean, keyEnd?: string }} SteamKey
 */
/** @type {Record<string, string>} the chip class of each mod status */
const MOD_STATUS_CLASSES = {
  ok: 'run',
  update: 'busy',
  'not-installed': 'new',
  missing: 'bad',
  'wrong-game': 'bad',
  unknown: 'off',
};
/** @type {Record<string, string>} the chip text of each mod status */
const MOD_STATUS_WORDS = {
  ok: 'Up to date',
  update: 'Update available',
  'not-installed': 'Not downloaded yet',
  missing: 'Not on Workshop',
  'wrong-game': 'Wrong game',
  unknown: 'Unknown',
};

/**
 * The mods loaded (or why not, and whether a load runs), the list and server they are for, the Add box, whether
 * an add is being checked, and the number of the last load (older answers are dropped).
 * @type {{
 *   data: ServerMods | null, err: string | null, loading: boolean, forIds: string | null, sid: string | null,
 *   add: string, adding: boolean, seq: number
 * }}
 */
const modsState = {
  data: null,
  err: null,
  loading: false,
  forIds: null,
  sid: null,
  add: '',
  adding: false,
  seq: 0,
};
/**
 * The open server's mod IDs (GAME_MOD_IDS in server.env), in load order.
 * @returns {string[]}
 */
export function getModIds() {
  return (state.env?.get('GAME_MOD_IDS') || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
}
/**
 * Set the open server's mod IDs (empty ones are dropped).
 * @param {string[]} a
 */
export function setModIds(a) {
  openFile('env').set('GAME_MOD_IDS', a.filter(Boolean).join(','));
  updateSaveButton();
}
/**
 * @param {number | null | undefined} b  bytes
 * @returns {string}  e.g. 12 MB
 */
function formatModSize(b) {
  return b == null
    ? ''
    : b >= 1073741824
      ? (b / 1073741824).toFixed(1) + ' GB'
      : b >= 1048576
        ? Math.round(b / 1048576) + ' MB'
        : Math.max(1, Math.round(b / 1024)) + ' KB';
}
/**
 * @param {number | null | undefined} t  Unix seconds
 * @returns {string}  the date, or ''
 */
function formatModDate(t) {
  return t ? new Date(t * 1000).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }) : '';
}
/** Load the open server's mods in the background, unless they are loaded or on their way. */
export function loadModsIfNeeded() {
  if (modsState.sid !== state.server && !modsState.loading) setTimeout(() => loadMods(), 0);
}
/**
 * Ask the manager about the open server's mods (REFRESH: ask the Workshop again).
 * @param {boolean} [refresh]
 */
async function loadMods(refresh) {
  if (!state.server || !state.env) return;
  const ids = getModIds(),
    seq = ++modsState.seq;
  modsState.loading = true;
  modsState.err = null;
  if (state.cat === MODS_PAGE && !modsState.data) rerenderModsPage();
  try {
    const j = await apiGet(
      apiPath('servers', openServerId(), 'mods', { ids: ids.join(','), refresh: refresh ? 1 : null }),
    );
    if (seq !== modsState.seq) return;
    modsState.data = /** @type {ServerMods} */ (j);
    modsState.forIds = ids.join(',');
    modsState.sid = state.server;
  } catch (err) {
    if (seq !== modsState.seq) return;
    modsState.err = errorMessage(err);
  }
  modsState.loading = false;
  showLoadedMods();
}
/** Show the mods just loaded on the Mods page, or in Administration's summary. */
function showLoadedMods() {
  if (state.cat === MODS_PAGE) rerenderModsPage();
  if (state.cat === 'Administration' && !state.q) {
    const b = $('#modSummary');
    if (b) setHtml(b, modsSummaryHtml());
  }
}
function rerenderModsPage() {
  const y = $must('#main').scrollTop;
  setHtml($must('#main'), modsPageHtml());
  wireModsPage();
  $must('#main').scrollTop = y;
  renderNav();
}
/**
 * @param {ModRow} m
 * @returns {Html}  the chip saying the mod's status
 */
function modStatusChip(m) {
  const cls = MOD_STATUS_CLASSES[m.status] || 'off';
  const word = MOD_STATUS_WORDS[m.status] || m.status;
  return html`<span class="chip ${cls}" title="${m.statusText}">${word}</span>`;
}
/**
 * One mod's row: picture, name, status, facts, and its buttons (move and remove, or Add to list).
 * @param {ModRow} m
 * @param {number} i  its place in the list
 * @param {number} n  how many mods the list has
 * @param {boolean} inList
 * @returns {Html}
 */
function modRowHtml(m, i, n, inList) {
  const pic = m.preview
    ? html`<img class="mdpic" src="${m.preview}" alt="" loading="lazy" referrerpolicy="no-referrer">`
    : html`<div class="mdpic mdnopic">?</div>`;
  const facts = [`ID ${m.id}`];
  if (m.size) facts.push(formatModSize(m.size));
  if (m.updated) facts.push('updated ' + formatModDate(m.updated));
  const why = ['ok', 'unknown'].includes(m.status) ? '' : html`<div class="help mdwhy">${m.statusText}</div>`;
  const buttons = inList
    ? html`<button type="button" class="btn small" data-mdup="${i}" ${i === 0 ? 'disabled' : ''} title="Load earlier" aria-label="Load earlier">↑</button><button type="button" class="btn small" data-mddown="${i}" ${i === n - 1 ? 'disabled' : ''} title="Load later" aria-label="Load later">↓</button><button type="button" class="btn small" data-mddel="${i}" title="Remove from the list" aria-label="Remove from the list">✕</button>`
    : html`<button type="button" class="btn small" data-mdaddx="${m.id}">Add to list</button>`;
  return html`<div class="mdrow">${inList ? html`<div class="mdpos">${i + 1}</div>` : ''}${pic}\n    <div class="mdinfo"><div class="mdtitle"><a href="${m.url}" target="_blank" rel="noopener">${m.title || 'Mod ' + m.id}</a> ${modStatusChip(m)}</div>\n      <div class="help">${facts.join(' · ')}</div>${why}</div>\n    <div class="mdbtns">${buttons}</div></div>`;
}
/** @returns {Html} */
function modsPageHtml() {
  if (!state.env)
    return emptyStateHtml('This server has no server.env, so its mod list can’t be edited here.', 'puzzle');
  const ids = getModIds();
  let h = html`${modsToolbarHtml()}${modSearchHtml()}`;
  if (modsState.err) h = html`${h}<div class="note warn">${modsState.err}</div>`;
  if (modsState.data?.error) h = html`${h}<div class="note warn">${modsState.data.error}</div>`;
  if (!modsState.data || modsState.sid !== state.server) {
    return html`${h}${modsState.loading ? html`<div class="empty">Asking the Steam Workshop…</div>` : ''}`;
  }
  const list = modsInList(modsState.data, ids);
  h = html`${h}${modsNotesHtml(list, ids)}${modListsHtml(modsState.data, list, ids)}`;
  if (modsState.loading) h = html`${h}<div class="help mt-8">Updating…</div>`;
  return h;
}
/** @returns {Html} */
function modsToolbarHtml() {
  const name = openServerName();
  return html`<h2 class="mt-4">Mods for ${name}</h2>\n  <div class="note">The server loads these Steam Workshop mods in this order (first in the list loads first). Changes take effect after <b>Save</b> and a restart; the server downloads new mods and updates when it starts.\n  Removing a mod from a world that uses it deletes everything from that mod (items, dinos, structures).</div>\n  <div class="toolbar"><input class="grow min-w-200" type="text" id="mdAdd" value="${modsState.add}" placeholder="Paste a Workshop link or mod ID (several are fine)" spellcheck="false" autocomplete="off">\n    <button type="button" class="btn primary" id="mdAddBtn" ${modsState.adding ? 'disabled' : ''}>${modsState.adding ? 'Checking…' : 'Add'}</button>\n    <button type="button" class="btn" id="msOpen">${modSearchState.open ? 'Close search' : 'Search the Workshop…'}</button>\n    <button type="button" class="btn small" id="mdRefresh" ${modsState.loading ? 'disabled' : ''}>Check the Workshop again</button></div>`;
}
/**
 * The mods in the list, with what the Workshop says about each (or a placeholder while it is asked).
 * @param {ServerMods} data
 * @param {string[]} ids
 * @returns {ModRow[]}
 */
function modsInList(data, ids) {
  const byId = modsById(data);
  return ids.map(
    (id) =>
      byId[id] || {
        id,
        url: `https://steamcommunity.com/sharedfiles/filedetails/?id=${id}`,
        status: 'unknown',
        statusText: 'Loading…',
      },
  );
}
/**
 * The mods loaded, by ID.
 * @param {ServerMods} data
 * @returns {Record<string, ModRow>}
 */
function modsById(data) {
  return Object.fromEntries([...data.mods, ...data.extra].map((m) => [m.id, m]));
}
/**
 * Notes above the list: updates, mods that can't be downloaded, an unsaved list.
 * @param {ModRow[]} list
 * @param {string[]} ids
 * @returns {Html}
 */
function modsNotesHtml(list, ids) {
  const ups = list.filter((m) => m.status === 'update').length,
    probs = list.filter((m) => ['missing', 'wrong-game'].includes(m.status)).length;
  const stale = modsState.sid !== state.server || modsState.forIds !== ids.join(',');
  let h = html``;
  if (ups) h = html`${h}${modUpdatesNoteHtml(ups)}`;
  if (probs)
    h = html`${h}<div class="note warn">${probs} mod${probs > 1 ? 's' : ''} can’t be downloaded (see below). The server may fail to start or skip ${probs > 1 ? 'them' : 'it'}.</div>`;
  if (changedFiles().includes('env') && stale)
    h = html`${h}<div class="note">You changed the mod list. Click <b>Save</b> at the top to keep it.</div>`;
  return h;
}
/**
 * @param {number} ups  how many mods have an update
 * @returns {Html}
 */
function modUpdatesNoteHtml(ups) {
  const srv = state.servers.find((s) => s.id === state.server);
  const when =
    srv?.state === 'running'
      ? 'Restart the server (Restart button at the top) to install it.'
      : 'It installs the next time the server starts.';
  return html`<div class="note">${ups} mod${ups > 1 ? 's have' : ' has'} an update on the Workshop. ${when}</div>`;
}
/**
 * The list itself, then the mods that are downloaded but not in it.
 * @param {ServerMods} data
 * @param {ModRow[]} list
 * @param {string[]} ids
 * @returns {Html}
 */
function modListsHtml(data, list, ids) {
  let h = html`<h2>In the list (${list.length})</h2>${
    list.length
      ? html`<div class="mdlist">${list.map((m, i) => modRowHtml(m, i, list.length, true))}</div>`
      : emptyStateHtml('No mods: the server runs the plain game.', 'puzzle')
  }`;
  const extra = data.extra.filter((m) => !ids.includes(m.id));
  if (extra.length)
    h = html`${h}<h2>Installed but not in the list (${extra.length}) <span class="help">Downloaded earlier; not loaded. They only use disk space.</span></h2><div class="mdlist">${extra.map((m) => modRowHtml(m, 0, 0, false))}</div>`;
  return h;
}
function wireModsPage() {
  const a = $('#mdAdd');
  if (a) {
    a.oninput = () => {
      modsState.add = a.value;
    };
    a.onkeydown = (e) => {
      if (e.key === 'Enter') addMod();
    };
  }
  const ab = $('#mdAddBtn');
  if (ab) ab.onclick = addMod;
  const r = $('#mdRefresh');
  if (r) r.onclick = () => loadMods(true);
  wireModSearch();
  const move = (/** @type {number} */ i, /** @type {number} */ j) => {
    const l = getModIds();
    if (j < 0 || j >= l.length) return;
    [l[i], l[j]] = [l[j], l[i]];
    setModIds(l);
    modsState.forIds = l.join(',');
    rerenderModsPage();
  };
  $$('[data-mdup]').forEach((b) => (b.onclick = () => move(Number(b.dataset.mdup), Number(b.dataset.mdup) - 1)));
  $$('[data-mddown]').forEach((b) => (b.onclick = () => move(Number(b.dataset.mddown), Number(b.dataset.mddown) + 1)));
  $$('[data-mddel]').forEach(
    (b) =>
      (b.onclick = async () => {
        const l = getModIds(),
          i = Number(b.dataset.mddel),
          m = modsState.data?.mods.find((x) => x.id === l[i]);
        if (
          !(await askToConfirm(
            `Remove “${m?.title || l[i]}” from the list?\n\nIf the world uses it, everything from this mod ` +
              `(items, dinos, structures) disappears the next time the server starts. You can still undo this ` +
              `before you click Save.`,
          ))
        )
          return;
        l.splice(i, 1);
        setModIds(l);
        loadMods();
      }),
  );
  $$('[data-mdaddx]').forEach(
    (b) =>
      (b.onclick = () => {
        const l = getModIds();
        const id = b.dataset.mdaddx ?? '';
        if (!l.includes(id)) {
          l.push(id);
          setModIds(l);
        }
        loadMods();
      }),
  );
}
async function addMod() {
  const text = (modsState.add || '').trim();
  if (!text || modsState.adding) return;
  const ids = modIdsFromText(text);
  if (!ids) return;
  modsState.adding = true;
  rerenderModsPage();
  const { items, err } = await workshopDetails(ids);
  modsState.adding = false;
  const { have, added, skipped } = await modsToAdd(ids, items);
  if (added.length) {
    setModIds(have);
    modsState.add = '';
  }
  toast(
    (added.length ? `Added ${added.join(', ')}. Click Save to keep it.` : 'Nothing added.') +
      (skipped.length ? ' ' + skipped.join('; ') + '.' : '') +
      (err && !added.length ? ' ' + err : ''),
    !added.length,
  );
  loadMods();
}
/**
 * The mod IDs in pasted text (links or IDs, several at once), or null after saying what isn't one.
 * @param {string} text
 * @returns {string[] | null}
 */
function modIdsFromText(text) {
  /** @type {string[]} */
  const ids = [];
  for (const part of text.split(/[\s,;]+/).filter(Boolean)) {
    const m = part.match(/[?&]id=(\d+)/);
    const v = m ? m[1] : part;
    if (!/^\d{4,12}$/.test(v)) {
      toast(`“${part}” isn’t a Workshop link or mod ID.`, true);
      return null;
    }
    if (!ids.includes(v)) ids.push(v);
  }
  return ids;
}
/**
 * What the Workshop says about IDS: {items: {id: details}, err}.
 * @param {string[]} ids
 * @returns {Promise<{ items: Record<string, ModDetails>, err: string | null }>}
 */
async function workshopDetails(ids) {
  try {
    const j = await apiGet(apiPath('workshop', { ids: ids.join(',') }));
    return { items: j.items, err: j.error };
  } catch (e) {
    return { items: {}, err: errorMessage(e) };
  }
}
/**
 * Go through IDS: add the new ones to the list (asking about mods of another game), say why others aren't.
 * @param {string[]} ids
 * @param {Record<string, ModDetails>} items  their Workshop details
 * @returns {Promise<{ have: string[], added: string[], skipped: string[] }>}  the new list, the names added and
 *   why the others weren't
 */
async function modsToAdd(ids, items) {
  /** @type {string[]} */
  const have = getModIds(),
    /** @type {string[]} */
    added = [],
    /** @type {string[]} */
    skipped = [];
  for (const id of ids) {
    const d = items[id];
    const why = await whyNotAdded(id, d, have);
    if (why !== null) {
      skipped.push(why);
      continue;
    }
    have.push(id);
    added.push(d?.title || id);
  }
  return { have, added, skipped };
}
/**
 * Why mod ID (Workshop details D) is not added, or null to add it.
 * @param {string} id
 * @param {ModDetails | undefined} d
 * @param {string[]} have  the list
 * @returns {Promise<string | null>}
 */
async function whyNotAdded(id, d, have) {
  if (have.includes(id)) return `${d?.title || id} is already in the list`;
  if (d && !d.found) return `${id} isn’t on the Workshop`;
  if (d && (await isRefusedOtherGame(d))) return d.title ?? '';
  return null;
}
/**
 * Whether the mod is for another game and the user doesn't add it anyway.
 * @param {ModDetails} d
 * @returns {Promise<boolean>}
 */
async function isRefusedOtherGame(d) {
  return (
    !!d.app &&
    d.app !== 346110 &&
    !(await askToConfirm(`“${d.title}” isn’t an ARK: Survival Evolved mod. Add it anyway?`))
  );
}
/**
 * The open server's mods in load order, with their names when they are known, for Administration.
 * @returns {Html}
 */
export function modsSummaryHtml() {
  const ids = getModIds();
  if (!ids.length) return html`<span class="help">No mods.</span>`;
  const byId = modsState.sid === state.server && modsState.data ? modsById(modsState.data) : {};
  const ups = ids.filter((i) => byId[i]?.status === 'update').length,
    probs = ids.filter((i) => ['missing', 'wrong-game'].includes(byId[i]?.status)).length;
  return html`<div>${ids.map((i) => byId[i]?.title || i).join(' · ')}</div>${ups ? html`<div class="help text-warn">${ups} update${ups > 1 ? 's' : ''} available</div>` : ''}${probs ? html`<div class="help text-bad">${probs} can’t be downloaded</div>` : ''}`;
}
/* ---------- Workshop search (Mods page) ---------- */
/**
 * Whether the search is open, the key (null until asked), the key box, whether a key is being saved or changed,
 * the search and its order, the results with the next page's cursor and the total, whether a search runs, its
 * error, whether anything was searched yet, and the number of the last search (older answers are dropped).
 * @type {{
 *   open: boolean, key: SteamKey | null, keyInput: string, keySaving: boolean, changeKey: boolean, q: string,
 *   sort: string, items: SearchItem[], next: string | null, total: number, loading: boolean, err: string | null,
 *   searched: boolean, seq: number
 * }}
 */
const modSearchState = {
  open: false,
  key: null,
  keyInput: '',
  keySaving: false,
  changeKey: false,
  q: '',
  sort: 'relevance',
  items: [],
  next: null,
  total: 0,
  loading: false,
  err: null,
  searched: false,
  seq: 0,
};
/**
 * @param {number} n
 * @returns {string}  e.g. 1.2M or 35k
 */
function formatShortCount(n) {
  return n >= 1e6
    ? (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M'
    : n >= 1e3
      ? Math.round(n / 1e3) + 'k'
      : String(n || 0);
}
/** Open or close the Workshop search (asking whether a key is saved the first time). */
async function openModSearch() {
  modSearchState.open = !modSearchState.open;
  rerenderModsPage();
  if (modSearchState.open) {
    if (!modSearchState.key) await loadSteamKeyStatus();
    const i = $('#msQ');
    if (i) i.focus();
  }
}
/** Ask the manager whether a Steam Web API key is saved. */
async function loadSteamKeyStatus() {
  try {
    modSearchState.key = await apiGet(apiPath('steamkey'));
  } catch {
    modSearchState.key = { hasKey: false };
  }
  rerenderModsPage();
}
/** @returns {Html} the Workshop search, when it is open */
function modSearchHtml() {
  if (!modSearchState.open) return html``;
  const h = html`<div class="mssec"><h2 class="mt-0">Search the Steam Workshop <span class="help">ARK: Survival Evolved mods</span></h2>`;
  if (!modSearchState.key) return html`${h}<div class="help">Loading…</div></div>`;
  if (!modSearchState.key.hasKey || modSearchState.changeKey) return html`${h}${steamKeyFormHtml()}`;
  return html`${h}${modSearchFormHtml()}${modSearchResultsHtml()}<div class="help mt-8">Using your Steam Web API key ending in <code>${modSearchState.key.keyEnd}</code>. <a href="#" id="msKeyChange">Change key</a> · <a href="#" id="msKeyRemove">Remove key</a></div></div>`;
}
/**
 * How to get a Steam Web API key, and the box to paste it in.
 * @returns {Html}
 */
function steamKeyFormHtml() {
  return html`<div class="note">Searching needs your own <b>Steam Web API key</b>. It’s free and takes about two minutes, once. It is kept on this PC only (readable only by you), and the manager only uses it to search the Workshop.</div>\n    <ol class="msteps">\n      <li>Open <a href="https://steamcommunity.com/dev/apikey" target="_blank" rel="noopener">steamcommunity.com/dev/apikey</a> and sign in with your Steam account. Steam may ask you to confirm in the Steam mobile app.</li>\n      <li>Under <b>Domain Name</b> type anything, for example <code>localhost</code>. It’s only a label. Tick the box to agree to the terms and click <b>Register</b>.</li>\n      <li>Copy the <b>Key</b> it shows (32 letters and numbers) and paste it below.</li>\n    </ol>\n    <div class="help mt-n4 mb-10">If Steam says your account can’t get a key: Steam only gives keys to accounts that have spent at least $5 in the Steam store. You can still add mods by pasting their Workshop links above.</div>\n    <div class="toolbar"><input class="grow min-w-220" type="password" id="msKey" value="${modSearchState.keyInput}" placeholder="Paste your Steam Web API key" autocomplete="off" spellcheck="false">\n      <button type="button" class="btn primary" id="msKeySave" ${modSearchState.keySaving ? 'disabled' : ''}>${modSearchState.keySaving ? 'Checking…' : 'Save key'}</button>${modSearchState.changeKey ? html`<button type="button" class="btn" id="msKeyCancel">Cancel</button>` : ''}</div></div>`;
}
/** @type {Record<string, string>} the search orders and their names */
const MOD_SEARCH_SORTS = {
  relevance: 'Best match',
  popular: 'Most subscribed',
  trending: 'Trending this week',
  updated: 'Recently updated',
  newest: 'Newest',
};
/** @returns {Html} the search box, its order and Search */
function modSearchFormHtml() {
  return html`<div class="toolbar"><input type="search" id="msQ" value="${modSearchState.q}" placeholder="Search mods, e.g. structures plus, dino storage" autocomplete="off">\n    <select class="btn" id="msSort">${Object.entries(
    MOD_SEARCH_SORTS,
  ).map(
    ([k, v]) => html`<option value="${k}" ${modSearchState.sort === k ? 'selected' : ''}>${v}</option>`,
  )}</select>\n    <button type="button" class="btn primary" id="msGo" ${modSearchState.loading ? 'disabled' : ''}>${modSearchState.loading && !modSearchState.items.length ? 'Searching…' : 'Search'}</button></div>`;
}
/**
 * The error, "no mods found", or the mods found with a Show more button.
 * @returns {Html}
 */
function modSearchResultsHtml() {
  let h = html``;
  if (modSearchState.err) h = html`${h}<div class="note warn">${modSearchState.err}</div>`;
  if (modSearchState.searched && !modSearchState.loading && !modSearchState.items.length && !modSearchState.err)
    h = html`${h}${emptyStateHtml('No mods found. Try other words.', 'search')}`;
  if (!modSearchState.items.length) return h;
  const have = new Set(getModIds());
  h = html`${h}<div class="help mb-6">${modSearchState.total.toLocaleString()} found. Showing ${modSearchState.items.length}.</div><div class="mdlist">${modSearchState.items.map((m) => modSearchRowHtml(m, have))}</div>`;
  if (modSearchState.next)
    h = html`${h}<div class="toolbar mt-8"><button type="button" class="btn" id="msMore" ${modSearchState.loading ? 'disabled' : ''}>${modSearchState.loading ? 'Loading…' : 'Show more'}</button></div>`;
  return h;
}
/**
 * One search result: picture, name, tags, facts, description, and Add (or In the list).
 * @param {SearchItem} m
 * @param {Set<string>} have  the IDs in the list
 * @returns {Html}
 */
function modSearchRowHtml(m, have) {
  const pic = m.preview
    ? html`<img class="mdpic" src="${m.preview}" alt="" loading="lazy" referrerpolicy="no-referrer">`
    : html`<div class="mdpic mdnopic">?</div>`;
  const facts = [`${formatShortCount(m.subscriptions)} subscribers`];
  if (m.score != null && m.votes) facts.push(`${m.score}% positive`);
  if (m.size) facts.push(formatModSize(m.size));
  if (m.updated) facts.push('updated ' + formatModDate(m.updated));
  const add = have.has(m.id)
    ? html`<span class="chip run">In the list</span>`
    : html`<button type="button" class="btn small primary" data-msadd="${m.id}">Add</button>`;
  return html`<div class="mdrow">${pic}<div class="mdinfo"><div class="mdtitle"><a href="${m.url}" target="_blank" rel="noopener">${m.title}</a>${
    m.tags?.length ? m.tags.map((t) => html`<span class="chip">${t}</span>`) : ''
  }</div>\n        <div class="help">${facts.join(' · ')} · ID ${m.id}</div>${m.description ? html`<div class="help msdesc">${m.description}</div>` : ''}</div>\n        <div class="mdbtns">${add}</div></div>`;
}
/**
 * Search the Workshop (MORE: the next page of the same search).
 * @param {boolean} more
 */
async function searchWorkshop(more) {
  if (modSearchState.loading) return;
  const seq = ++modSearchState.seq;
  modSearchState.loading = true;
  modSearchState.err = null;
  if (!more) {
    modSearchState.items = [];
    modSearchState.next = null;
    modSearchState.total = 0;
  }
  rerenderModsPage();
  try {
    /** @type {{ items: SearchItem[], next: string | null, total: number, sort: string }} */
    const j = await apiGet(
      apiPath('workshop', 'search', {
        q: modSearchState.q,
        sort: modSearchState.sort,
        cursor: more ? modSearchState.next : '*',
      }),
    );
    if (seq !== modSearchState.seq) return;
    const seen = new Set(modSearchState.items.map((m) => m.id));
    modSearchState.items = modSearchState.items.concat(j.items.filter((m) => !seen.has(m.id)));
    modSearchState.next = j.next;
    modSearchState.total = j.total;
    modSearchState.sort = j.sort;
  } catch (e) {
    if (seq !== modSearchState.seq) return;
    modSearchState.err = errorMessage(e);
    if (e instanceof ApiError && (e.code === 'badkey' || e.code === 'nokey')) {
      modSearchState.changeKey = true;
      modSearchState.key = { ...modSearchState.key, hasKey: false };
    }
  }
  modSearchState.loading = false;
  modSearchState.searched = true;
  rerenderModsPage();
}
function wireModSearch() {
  listen('#msOpen', 'click', () => openModSearch());
  listen('#msKey', 'input', (k) => {
    modSearchState.keyInput = k.value;
  });
  onEnter('#msKey', saveSteamKey);
  listen('#msKeySave', 'click', () => saveSteamKey());
  listen('#msKeyCancel', 'click', () => {
    modSearchState.changeKey = false;
    modSearchState.keyInput = '';
    rerenderModsPage();
  });
  listen('#msQ', 'input', (q) => {
    modSearchState.q = q.value;
  });
  onEnter('#msQ', () => searchWorkshop(false));
  listen('#msSort', 'change', (so) => {
    modSearchState.sort = so.value;
    searchWorkshop(false);
  });
  listen('#msGo', 'click', () => searchWorkshop(false));
  listen('#msMore', 'click', () => searchWorkshop(true));
  listen('#msKeyChange', 'click', (_el, e) => {
    e.preventDefault();
    modSearchState.changeKey = true;
    modSearchState.keyInput = '';
    rerenderModsPage();
  });
  listen('#msKeyRemove', 'click', (_el, e) => {
    e.preventDefault();
    removeSteamKey();
  });
  $$('[data-msadd]').forEach(
    (b) =>
      (b.onclick = () => {
        const l = getModIds(),
          id = b.dataset.msadd ?? '',
          m = modSearchState.items.find((x) => x.id === id);
        if (!l.includes(id)) {
          l.push(id);
          setModIds(l);
        }
        toast(`Added ${m?.title || id} at the end of the list. Click Save to keep it.`);
        loadMods();
      }),
  );
}
/** Remove the saved Steam Web API key (after asking). */
async function removeSteamKey() {
  if (
    !(await askToConfirm(
      'Remove your Steam Web API key from this PC? Searching stops working until you add a key again.',
    ))
  )
    return;
  try {
    modSearchState.key = await apiPut(apiPath('steamkey'), { clear: true });
    modSearchState.items = [];
    modSearchState.searched = false;
    rerenderModsPage();
    toast('Key removed.');
  } catch (err) {
    toast(errorMessage(err), true);
  }
}
/** Save the key typed, which the manager checks with Steam first. */
async function saveSteamKey() {
  const key = (modSearchState.keyInput || '').trim();
  if (!key || modSearchState.keySaving) return;
  modSearchState.keySaving = true;
  rerenderModsPage();
  try {
    modSearchState.key = await apiPut(apiPath('steamkey'), { key });
    modSearchState.keyInput = '';
    modSearchState.changeKey = false;
    modSearchState.err = null;
    toast('Key saved. Steam accepted it.');
  } catch (err) {
    toast(errorMessage(err), true);
  }
  modSearchState.keySaving = false;
  rerenderModsPage();
  const i = $('#msQ');
  if (i) i.focus();
}

/** Register this module's page. Called once by startup.js. */
export function initMods() {
  registerPage({
    name: MODS_PAGE,
    icon: 'puzzle',
    group: 'server',
    order: 2,
    available: () => state.mode === 'api' && !!state.server,
    html: modsPageHtml,
    wire: wireModsPage,
    load() {
      if (
        modsState.sid !== state.server ||
        (!modsState.data && !modsState.loading) ||
        modsState.forIds !== getModIds().join(',')
      )
        loadMods();
    },
    badge() {
      const u =
        modsState.sid === state.server && modsState.data
          ? modsState.data.mods.filter((m) => m.status === 'update').length
          : 0;
      return html`<span class="n">${u ? html`<span class="d">${u} update${u > 1 ? 's' : ''}</span>` : state.env ? getModIds().length : ''}</span>`;
    },
  });
}
