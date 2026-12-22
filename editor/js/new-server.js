/* ---------- new server wizard ---------- */

import { html, joinHtml, setHtml } from './html.js';
import { $, $$, $must, NEW_PAGE, openServerName, state } from './state.js';
import { formRowHtml, listen } from './components.js';
import { isPageIn, pageToReturnTo, registerPage, rememberPageToReturnTo, render } from './pages.js';
import { apiGet, apiPath, apiPost, errorMessage, ApiError } from './api.js';
import { askToConfirm } from './dialog.js';
import { fillServerDropdown, loadServer, refreshServerStatus, watchJob } from './server-api.js';
import { openServerLog } from './server-log.js';
import { changedFiles, toast } from './settings-pages.js';
import { findWorld, loadWorlds, worldInfoHtml, worldSelectHtml, worldsError, worldsListedFor } from './worlds.js';

/** @import { Html } from './html.js' */
/** @import { Job } from './state.js' */
/** @import { ModDetails } from './mods.js' */

/**
 * A map the wizard offers, or a server whose settings can be copied (with its map and mod IDs).
 * @typedef {{ id: string, name: string }} MapChoice
 * @typedef {{ id: string, name: string, map: string, mods: string, hasJoinPassword?: boolean }} CopyChoice
 */
/** @typedef {{ game: number, query: number, rcon: number }} FreePorts */
/**
 * The check before a first start: whether there is room, and a line per check (level ok, warn or bad).
 * @typedef {{ ok: boolean, checks: { level: string, text: string }[] }} Preflight
 */
/**
 * GET new-server: the maps, the servers to copy from, free ports, a password, the first-start check and the
 * servers folder.
 * @typedef {object} NewServerDefaults
 * @property {MapChoice[]} maps
 * @property {CopyChoice[]} servers
 * @property {FreePorts} ports
 * @property {string} adminPassword
 * @property {Preflight} preflight
 * @property {string} root
 */
/**
 * The wizard's form. The ports are numbers until they are typed in.
 * @typedef {object} NewServerForm
 * @property {string} name
 * @property {string} folder
 * @property {string} worldMode  '' for a new world, import to import one
 * @property {string} world  the world to import
 * @property {string} map
 * @property {boolean} modMap
 * @property {string} mapName
 * @property {string} mapModId
 * @property {string} copyFrom  the server to copy the settings from ('' for none)
 * @property {string} mods
 * @property {string} adminPassword
 * @property {string} joinPassword
 * @property {number | string} game
 * @property {number | string} query
 * @property {number | string} rcon
 * @property {boolean} start
 * @property {string} [cloneOf]  the server this form clones ('' or missing: none)
 */
/** @typedef {{ name: string, folder: string, container: string, world: string }} PlanSummary */
/**
 * POST new-server (not a dry run): the server made, its folder, its plan, notes, and its first job.
 * @typedef {{ server: string, path: string, plan: PlanSummary, notes?: string[], job: Job | null }} CreatedServer
 */

/**
 * The wizard's starting values (or why they couldn't be had), the form, what is wrong with it and what it would
 * make, whether the mod list was typed, whether a create runs, the check timer and number, and the mod names
 * shown (with the text they are for and their timer).
 * @type {{
 *   def: NewServerDefaults | null, err: string | null, f: NewServerForm | null, problems: string[],
 *   plan: PlanSummary | null, touched: { mods?: boolean }, busy: boolean,
 *   timer: ReturnType<typeof setTimeout> | undefined, seq: number, modNames: Html | null,
 *   modNamesFor: string | null, mnTimer: ReturnType<typeof setTimeout> | undefined,
 *   cloneNext: string
 * }}
 */
const newServerState = {
  def: null,
  err: null,
  f: null,
  problems: [],
  plan: null,
  touched: {},
  busy: false,
  timer: undefined,
  seq: 0,
  modNames: null,
  modNamesFor: null,
  mnTimer: undefined,
  cloneNext: '', // the server to clone once the defaults are loaded ('' for a blank form)
};
/**
 * The form, which the handlers only use once it is open.
 * @returns {NewServerForm}
 */
function openNewServerForm() {
  if (!newServerState.f) throw new Error('The new server form is not open.');
  return newServerState.f;
}
/**
 * The wizard's starting values, which the handlers only use once they are loaded.
 * @returns {NewServerDefaults}
 */
function loadedNewServerDefaults() {
  if (!newServerState.def) throw new Error('The new server defaults are not loaded.');
  return newServerState.def;
}
/**
 * @param {NewServerDefaults} d
 * @returns {NewServerForm}  an empty form with the suggested password and ports
 */
function blankNewServerForm(d) {
  return {
    name: '',
    folder: '',
    worldMode: '',
    world: '',
    map: 'TheIsland',
    modMap: false,
    mapName: '',
    mapModId: '',
    copyFrom: '',
    mods: '',
    adminPassword: d.adminPassword,
    joinPassword: '',
    game: d.ports.game,
    query: d.ports.query,
    rcon: d.ports.rcon,
    start: false,
  };
}
/**
 * A form that clones server SID: its settings (and so its launch options), mods and map, with a new name, new
 * ports and a new admin password (and a new join password if it has one). Its world is chosen on the form.
 * @param {NewServerDefaults} d
 * @param {string} sid
 * @returns {NewServerForm}
 */
export function cloneForm(d, sid) {
  const f = blankNewServerForm(d);
  const src = d.servers.find((s) => s.id === sid);
  if (!src) return f;
  const mods = src.mods.split(',').filter(Boolean);
  const official = d.maps.some((m) => m.id === src.map);
  return {
    ...f,
    cloneOf: sid,
    name: `${src.name} (copy)`,
    copyFrom: sid,
    mods: mods.join('\n'),
    map: official ? src.map : f.map,
    modMap: !official && !!src.map,
    mapName: official ? '' : src.map,
    mapModId: official ? '' : (mods[0] ?? ''),
    joinPassword: src.hasJoinPassword ? generatePassword(10) : '',
  };
}
/**
 * Open the New server page filled in to clone server SID (with fresh ports and passwords). Nothing is made until
 * Create is clicked, and nothing starts unless asked.
 * @param {string} sid
 */
export function cloneServer(sid) {
  newServerState.cloneNext = sid;
  newServerState.f = null;
  newServerState.def = null;
  newServerState.touched = {};
  newServerState.problems = [];
  newServerState.plan = null;
  openNewServerPage();
}
/** Ask the manager for the wizard's starting values, then show the page (with an empty form the first time). */
async function loadNewServerDefaults() {
  newServerState.err = null;
  try {
    /** @type {NewServerDefaults} */
    const def = await apiGet(apiPath('new-server'));
    newServerState.def = def;
    if (!newServerState.f)
      newServerState.f = newServerState.cloneNext ? cloneForm(def, newServerState.cloneNext) : blankNewServerForm(def);
    newServerState.cloneNext = '';
  } catch (err) {
    newServerState.err = errorMessage(err);
  }
  if (state.cat === NEW_PAGE) {
    setHtml($must('#main'), newServerPageHtml());
    wireNewServerPage();
    if (newServerState.f) checkNewServer();
  }
}
/** Open the New server page (remembering the page to come back to). */
export function openNewServerPage() {
  if (state.cat !== NEW_PAGE) {
    rememberPageToReturnTo(['server']);
    state.cat = NEW_PAGE;
  }
  fillServerDropdown();
  render();
  $must('#main').scrollTop = 0;
  if (!newServerState.def) loadNewServerDefaults();
}
/**
 * What to send to the manager for the form (DRY: only check it).
 * @param {boolean} dry
 */
function newServerRequest(dry) {
  const f = openNewServerForm();
  return {
    dryRun: !!dry,
    name: f.name,
    folder: f.folder.trim(),
    world: f.worldMode === 'import' ? f.world : '',
    map: f.modMap ? f.mapName.trim() : f.map,
    mapModId: f.modMap ? f.mapModId.trim() : '',
    copyFrom: f.copyFrom,
    mods: f.mods,
    adminPassword: f.adminPassword,
    joinPassword: f.joinPassword,
    ports: { game: Number(f.game) || null, query: Number(f.query) || null, rcon: Number(f.rcon) || null },
    start: f.start,
  };
}
/** @type {Record<string, string>} the class of each check level */
const CHECK_CLASSES = { ok: 'ok', warn: 'warn', bad: 'bad' };
/** @returns {Html | Html[]} the first-start check, a line per check */
function preflightChecksHtml() {
  const p = newServerState.def?.preflight;
  if (!p) return html``;
  const cls = CHECK_CLASSES;
  return p.checks.map(
    (c) =>
      html`<div class="nwchk ${cls[c.level] || ''}">${c.level === 'ok' ? '✓' : c.level === 'bad' ? '✕' : '!'} ${c.text}</div>`,
  );
}
/** @returns {Html} what is wrong with the form, or what it would create */
function newServerProblemsHtml() {
  const f = newServerState.f;
  if (!f) return html``;
  const pr = newServerState.problems.filter((p) => f.name || !/^Give the server a name/.test(p));
  const plan = newServerState.plan;
  if (!pr.length)
    return plan
      ? html`<div class="note ok nwnote">Ready. Creates <code>${loadedNewServerDefaults().root}/${plan.folder}</code> with container <code>${plan.container}</code>.</div>`
      : html``;
  return html`<div class="note bad">${joinHtml(pr, html`<br>`)}</div>`;
}
/** @returns {Html} */
function newServerPageHtml() {
  if (newServerState.err && !newServerState.def)
    return html`<div class="note warn">Couldn’t prepare a new server: ${newServerState.err}</div><div class="toolbar"><button type="button" class="btn" id="nwReload">Try again</button></div>`;
  if (!newServerState.def || !newServerState.f) return html`<div class="empty">Checking ports and free space…</div>`;
  const f = newServerState.f,
    d = newServerState.def;
  return html`${nwNameAndMapHtml(f, d)}${nwSettingsHtml(f, d)}${nwPasswordsAndPortsHtml(f)}${nwStartHtml(f)}`;
}
/**
 * The name, folder, world and map rows.
 * @param {NewServerForm} f
 * @param {NewServerDefaults} d
 * @returns {Html}
 */
function nwNameAndMapHtml(f, d) {
  let h = html`<div class="note nwnote">Creates a normal server folder in <code>${d.root}</code>: <code>compose.yaml</code>, <code>server.env</code>, <code>config/</code>, <code>start.sh</code>, <code>stop.sh</code> and a README. It works on its own with <code>./start.sh</code> and <code>./stop.sh</code>, with or without the manager.</div>\n  <h2>Name and map</h2>`;
  if (f.cloneOf) {
    const src = d.servers.find((s) => s.id === f.cloneOf)?.name ?? f.cloneOf;
    h = html`${h}<div class="note ok">Cloning <b>${src}</b>: its settings, launch options and mods, with a new name, new ports and new passwords. ${src} itself isn’t changed, and the new server doesn’t start unless you tick it below.</div>`;
  }
  h = html`${h}${formRowHtml(
    'Server name',
    'Shown in the in-game server list.',
    html`<input type="text" id="nwName" maxlength="80" value="${f.name}" placeholder="e.g. Ragnarok Server" autocomplete="off">`,
  )}`;
  h = html`${h}${formRowHtml(
    'Folder name',
    html`Folder in the servers folder. The container is called <code id="nwCtr">${newServerState.plan?.container || 'ark-…'}</code>.`,
    html`<input type="text" id="nwFolder" maxlength="64" value="${f.folder}" placeholder="${newServerState.plan?.folder || 'made from the server name'}" spellcheck="false" autocomplete="off">`,
  )}`;
  const wsrc = f.worldMode === 'import' ? findWorld(f.world) : null;
  h = html`${h}${nwWorldRowHtml(f)}`;
  if (wsrc) h = html`${h}<div class="note">${worldInfoHtml(wsrc)}</div>`;
  return html`${h}${nwMapRowsHtml(f, d, !!wsrc)}`;
}
/**
 * New world or import one: the two buttons and, for an import, the list of worlds.
 * @param {NewServerForm} f
 * @returns {Html}
 */
function nwWorldRowHtml(f) {
  if (f.cloneOf) return nwCloneWorldRowHtml(f, f.cloneOf);
  const imp = f.worldMode === 'import';
  let wctl = html`<button type="button" class="btn ${imp ? '' : 'primary'}" data-wm="">New world</button><button type="button" class="btn ${imp ? 'primary' : ''}" data-wm="import">Import a world</button>`;
  if (imp) wctl = html`${wctl}<div class="flex-break"></div>${nwWorldListHtml(f)}`;
  return formRowHtml(
    'World',
    imp
      ? 'Copies a world in before the first start: from one of your servers, a backup, or an old install in Archive/. The original is left untouched. Sets the map and suggests the mods it was played with; the save format’s launch option is set for you.'
      : 'A fresh world, or bring one in from another server, a backup or an old install.',
    wctl,
  );
}
/**
 * The world of a clone: empty, a copy of the cloned server's world, or another world.
 * @param {NewServerForm} f
 * @param {string} sid  the server cloned
 * @returns {Html}
 */
function nwCloneWorldRowHtml(f, sid) {
  const name = loadedNewServerDefaults().servers.find((s) => s.id === sid)?.name ?? sid;
  const copy = f.worldMode === 'import' && f.world === `server:${sid}`;
  const other = f.worldMode === 'import' && !copy;
  /** @type {(v: string, on: boolean, label: string) => Html} */
  const b = (v, on, label) =>
    html`<button type="button" class="btn ${on ? 'primary' : ''}" data-wm="${v}">${label}</button>`;
  let ctl = html`${b('', !f.worldMode, 'Empty world')}${b('clone', copy, `Copy of ${name}’s world`)}${b('import', other, 'Another world…')}`;
  if (other) ctl = html`${ctl}<div class="flex-break"></div>${nwWorldListHtml(f)}`;
  return formRowHtml(
    'World',
    copy
      ? `Copies ${name}’s world from its latest save (waiting for a save in progress). ${name}’s own files are only read.`
      : 'An empty world, a copy of the cloned server’s world, or a world from another server, a backup or an old install.',
    ctl,
  );
}
/**
 * @param {NewServerForm} f
 * @returns {Html}  the worlds to import, or why they aren't listed yet
 */
function nwWorldListHtml(f) {
  if (worldsError()) return html`<span class="help">Couldn’t look for worlds: ${worldsError()}</span>`;
  if (worldsListedFor(undefined)) return worldSelectHtml('nwWorld', f.world);
  return html`<span class="help">Looking for worlds…</span>`;
}
/**
 * The map (fixed by an imported world), and the mod map's name and Workshop ID.
 * @param {NewServerForm} f
 * @param {NewServerDefaults} d
 * @param {boolean} lock  set by the world imported
 * @returns {Html}
 */
function nwMapRowsHtml(f, d, lock) {
  const mapOption = (/** @type {MapChoice} */ m) =>
    html`<option value="${m.id}" ${!f.modMap && f.map === m.id ? 'selected' : ''}>${m.name}</option>`;
  const h = html`${formRowHtml(
    'Map',
    lock
      ? `Set by the world you’re importing.`
      : 'Mod maps: choose “Mod map” and give the map’s name and its Workshop ID.',
    html`<select class="btn" id="nwMap" aria-label="Map" ${lock ? 'disabled' : ''}>${d.maps.map(mapOption)}<option value="__mod" ${f.modMap ? 'selected' : ''}>Mod map…</option></select>`,
  )}`;
  if (!f.modMap) return h;
  return html`${h}${formRowHtml(
    'Mod map',
    html`The map name the mod’s page gives for the server (e.g. <code>Caballus_P</code>), and the mod’s Workshop ID or link. The map mod is put first in the mod list.`,
    html`<input class="max-w-200" type="text" id="nwMapName" value="${f.mapName}" placeholder="Map name" spellcheck="false" ${lock ? 'disabled' : ''}><input type="text" id="nwMapMod" value="${f.mapModId}" placeholder="Workshop ID or link" spellcheck="false">`,
  )}`;
}
/**
 * Starting settings: copy them from a server or use the game's defaults, and the mods.
 * @param {NewServerForm} f
 * @param {NewServerDefaults} d
 * @returns {Html}
 */
function nwSettingsHtml(f, d) {
  const src = d.servers.find((s) => s.id === f.copyFrom);
  const copyOption = (/** @type {CopyChoice} */ s) =>
    html`<option value="${s.id}" ${f.copyFrom === s.id ? 'selected' : ''}>Copy from ${s.name}${s.map ? ` (${s.map})` : ''}</option>`;
  const h = html`<h2>Starting settings</h2>${formRowHtml(
    'Settings',
    src
      ? `Copies ${src.name}’s GameUserSettings.ini, Game.ini, max players, launch options ` +
          `and Docker settings. Never copied: passwords, ports, the world, players or tribes.`
      : 'Fresh settings: the game’s defaults. Change anything afterwards in the editor.',
    html`<select class="btn" id="nwCopy" aria-label="Copy the settings from"><option value="">Game defaults</option>${d.servers.map(copyOption)}</select>`,
  )}`;
  return html`${h}${formRowHtml(
    'Mods',
    'Steam Workshop IDs or links, in load order (one per line or separated by commas). Leave empty for none.',
    html`<textarea id="nwMods" rows="3" spellcheck="false" placeholder="e.g. 731604991">${f.mods}</textarea><div id="nwModNames" class="help full-width">${newServerState.modNames || ''}</div>`,
  )}`;
}
/**
 * @param {NewServerForm} f
 * @returns {Html}  the passwords and ports
 */
function nwPasswordsAndPortsHtml(f) {
  let h = html`<h2>Passwords</h2>`;
  h = html`${h}${formRowHtml(
    'Admin password',
    html`For admin commands in game and RCON (the manager uses it). Generated for you; it’s saved in <code>server.env</code>.`,
    html`<input type="text" id="nwAdmin" aria-label="Admin password" value="${f.adminPassword}" spellcheck="false" autocomplete="off"><button type="button" class="btn small" id="nwAdminGen">New</button>`,
  )}`;
  h = html`${h}${formRowHtml(
    'Join password',
    'Players need this to join. Empty = anyone can join.',
    html`<input type="text" id="nwJoin" value="${f.joinPassword}" placeholder="(none)" spellcheck="false" autocomplete="off"><button type="button" class="btn small" id="nwJoinGen">Generate</button>`,
  )}`;
  h = html`${h}<h2>Ports</h2>`;
  return html`${h}${formRowHtml(
    'Ports',
    'Picked so they don’t clash with your other servers or anything running on this PC. To play from the internet, forward the game, raw and query ports (UDP) on your router. Never forward RCON.',
    html`<label class="nwp">Game<input type="number" id="nwGame" value="${f.game}" min="1024" max="65534"></label><label class="nwp">Raw (game+1)<input type="number" id="nwRaw" value="${(Number(f.game) || 0) + 1 || ''}" disabled></label><label class="nwp">Query<input type="number" id="nwQuery" value="${f.query}" min="1024" max="65534"></label><label class="nwp">RCON<input type="number" id="nwRcon" value="${f.rcon}" min="1024" max="65534"></label><button type="button" class="btn small" id="nwPorts">Pick free ports</button>`,
  )}`;
}
/**
 * @param {NewServerForm} f
 * @returns {Html}  Start it now, the first-start check, the problems and the buttons
 */
function nwStartHtml(f) {
  let h = html`<h2>Start</h2>`;
  h = html`${h}${formRowHtml(
    'Start it now',
    html`The first start downloads the game files and mods (about 20 GB or more) and can take a long time. You can also start it later with Start or <code>./start.sh</code>.`,
    html`<label class="sw"><input type="checkbox" id="nwStart" aria-label="Start it now" ${f.start ? 'checked' : ''}><span></span></label><div class="nwpre">${preflightChecksHtml()}</div>`,
  )}`;
  return html`${h}<div class="mt-16" id="nwProblems">${newServerProblemsHtml()}</div>\n  <div class="toolbar"><button type="button" class="btn primary" id="nwCreate" ${newServerState.busy ? 'disabled' : ''}>${newServerState.busy ? 'Creating…' : createButtonText()}</button><button type="button" class="btn" id="nwReset">Start over</button><span class="grow"></span><button type="button" class="btn small" id="nwCancel">Cancel</button></div>`;
}
/**
 * Set field K of the form to V (RERENDER: draw the page again), then check the form with the manager.
 * @template {keyof NewServerForm} K
 * @param {K} k
 * @param {NewServerForm[K]} v
 * @param {boolean} [rerender]
 */
function setNewServerField(k, v, rerender) {
  openNewServerForm()[k] = v;
  if (rerender) {
    const y = $must('#main').scrollTop;
    setHtml($must('#main'), newServerPageHtml());
    wireNewServerPage();
    $must('#main').scrollTop = y;
  }
  checkNewServer();
}
/** Check the form with the manager soon (once typing pauses). */
function checkNewServer() {
  clearTimeout(newServerState.timer);
  newServerState.timer = setTimeout(askForNewServerPlan, 300);
}
/** Ask the manager what the form would create and what is wrong with it, then show that. */
async function askForNewServerPlan() {
  if (!newServerState.f || state.cat !== NEW_PAGE) return;
  const seq = ++newServerState.seq;
  try {
    const j = await apiPost(apiPath('new-server'), newServerRequest(true));
    if (seq !== newServerState.seq) return;
    newServerState.problems = /** @type {string[]} */ (j.problems);
    newServerState.plan = j.plan;
  } catch (err) {
    if (seq !== newServerState.seq) return;
    newServerState.problems = [errorMessage(err)];
    newServerState.plan = null;
  }
  showNewServerPlan();
}
/** Show what the form would create, or what is wrong with it. */
function showNewServerPlan() {
  const b = $('#nwProblems');
  if (b) setHtml(b, newServerProblemsHtml());
  const c = $('#nwCtr');
  if (c) c.textContent = newServerState.plan?.container || 'ark-…';
  const fo = $('#nwFolder');
  if (fo) fo.placeholder = newServerState.plan?.folder || 'made from the server name';
  const cr = $('#nwCreate');
  if (cr) cr.disabled = newServerState.busy || !!newServerState.problems.length;
}
/** Wire the New server page. */
function wireNewServerPage() {
  listen('#nwReload', 'click', () => {
    newServerState.def = null;
    setHtml($must('#main'), newServerPageHtml());
    loadNewServerDefaults();
  });
  if (!newServerState.f) return;
  wireNewServerFields();
  $must('#nwMap').onchange = (e) => chooseNewServerMap(/** @type {HTMLSelectElement} */ (e.target).value);
  $must('#nwCopy').onchange = (e) => chooseSettingsToCopy(/** @type {HTMLSelectElement} */ (e.target).value);
  $must('#nwAdminGen').onclick = () => {
    setNewServerField('adminPassword', generatePassword(), true);
  };
  $must('#nwJoinGen').onclick = () => {
    setNewServerField('joinPassword', generatePassword(10), true);
  };
  $must('#nwPorts').onclick = pickFreePorts;
  $must('#nwStart').onchange = (e) => {
    openNewServerForm().start = /** @type {HTMLInputElement} */ (e.target).checked;
    $must('#nwCreate').textContent = createButtonText();
  };
  $$('[data-wm]').forEach((b) => (b.onclick = () => chooseWorldMode(b.dataset.wm ?? '')));
  listen('#nwWorld', 'change', (ww) => chooseWorldToImport(ww.value));
  $must('#nwReset').onclick = resetNewServerForm;
  $must('#nwCancel').onclick = () => {
    const back = pageToReturnTo();
    state.cat = back && !isPageIn(['server'], back) && back !== NEW_PAGE ? back : 'Administration';
    fillServerDropdown();
    render();
  };
  $must('#nwCreate').onclick = () => createServer(false);
  $must('#nwCreate').disabled = newServerState.busy || !!newServerState.problems.length;
}
/** The text fields: each change is checked with the manager. */
function wireNewServerFields() {
  /** @type {(id: string, k: 'name' | 'folder' | 'mapName' | 'mapModId' | 'adminPassword' | 'joinPassword' | 'query' | 'rcon') => void} */
  const inp = (id, k) => listen(id, 'input', (el) => setNewServerField(k, el.value));
  inp('#nwName', 'name');
  inp('#nwFolder', 'folder');
  inp('#nwMapName', 'mapName');
  inp('#nwMapMod', 'mapModId');
  inp('#nwAdmin', 'adminPassword');
  inp('#nwJoin', 'joinPassword');
  inp('#nwQuery', 'query');
  inp('#nwRcon', 'rcon');
  const g = $must('#nwGame');
  g.oninput = () => {
    $must('#nwRaw').value = g.value ? String(Number(g.value) + 1) : '';
    setNewServerField('game', g.value);
  };
  const mods = $must('#nwMods');
  mods.oninput = () => {
    newServerState.touched.mods = true;
    setNewServerField('mods', mods.value);
    lookUpNewServerModNames();
  };
  if (newServerState.modNamesFor !== openNewServerForm().mods) lookUpNewServerModNames();
}
/**
 * A map was chosen ('__mod': a mod map).
 * @param {string} v
 */
function chooseNewServerMap(v) {
  const f = openNewServerForm();
  if (v === '__mod') f.modMap = true;
  else {
    f.modMap = false;
    f.map = v;
  }
  setNewServerField('map', f.map, true);
}
/**
 * Whether the mod list may be replaced: the user hasn't typed one, or agrees.
 * @param {string} question
 * @returns {Promise<boolean>}
 */
async function mayReplaceMods(question) {
  return !newServerState.touched.mods || !openNewServerForm().mods.trim() || (await askToConfirm(question));
}
/**
 * The server to copy the settings from was chosen ('' for the game's defaults): offer its mods.
 * @param {string} v
 */
async function chooseSettingsToCopy(v) {
  const src = loadedNewServerDefaults().servers.find((s) => s.id === v);
  if (await mayReplaceMods('Replace the mod list with ' + (src ? src.name + '’s mods' : 'no mods') + '?')) {
    openNewServerForm().mods = (src?.mods || '').split(',').filter(Boolean).join('\n');
    newServerState.touched.mods = false;
  }
  setNewServerField('copyFrom', v, true);
}
/** Ask the manager for free ports again (and the first-start check), and put them in the form. */
async function pickFreePorts() {
  try {
    /** @type {NewServerDefaults} */
    const d = await apiGet(apiPath('new-server'));
    const def = loadedNewServerDefaults(),
      f = openNewServerForm();
    def.ports = d.ports;
    def.preflight = d.preflight;
    Object.assign(f, { game: d.ports.game, query: d.ports.query, rcon: d.ports.rcon });
    setNewServerField('game', f.game, true);
    toast('Picked free ports.');
  } catch (err) {
    toast(errorMessage(err), true);
  }
}
/**
 * New world ('') or import a world ('import'): the list of worlds is looked up the first time.
 * @param {string} v
 */
function chooseWorldMode(v) {
  const f = openNewServerForm();
  if (v === 'clone') {
    chooseClonedWorld(f);
    return;
  }
  if (v === 'import' && f.cloneOf && f.world === `server:${f.cloneOf}`) f.world = '';
  else if (v === f.worldMode) return;
  f.worldMode = v;
  if (!v) f.world = '';
  if (v === 'import' && !worldsListedFor(undefined))
    loadWorlds(undefined, () => {
      if (state.cat === NEW_PAGE) setNewServerField('world', openNewServerForm().world, true);
    });
  setNewServerField('worldMode', v, true);
}
/**
 * A clone's world is to be a copy of the cloned server's (the worlds are looked up for its details first).
 * @param {NewServerForm} f
 */
function chooseClonedWorld(f) {
  const id = `server:${f.cloneOf}`;
  f.worldMode = 'import';
  if (worldsListedFor(undefined)) chooseWorldToImport(id);
  else
    loadWorlds(undefined, () => {
      if (state.cat === NEW_PAGE) chooseWorldToImport(id);
    });
  setNewServerField('worldMode', 'import', true);
}
/**
 * A world to import was picked: take its map, and offer its mods.
 * @param {string} value
 */
async function chooseWorldToImport(value) {
  const src = findWorld(value);
  const f = openNewServerForm();
  f.world = value;
  if (src) {
    if (loadedNewServerDefaults().maps.some((m) => m.id === src.map)) {
      f.modMap = false;
      f.map = src.map;
    } else {
      f.modMap = true;
      f.mapName = src.map;
    }
    if (await mayReplaceMods('Replace the mod list with the mods this world was played with?')) {
      openNewServerForm().mods = (src.mods || []).join('\n');
      newServerState.touched.mods = false;
    }
  }
  setNewServerField('world', value, true);
}
/** Clear the form (after asking) and start again with new defaults. */
async function resetNewServerForm() {
  if (!(await askToConfirm('Clear the form and start over?'))) return;
  newServerState.f = null;
  newServerState.touched = {};
  newServerState.def = null;
  setHtml($must('#main'), newServerPageHtml());
  loadNewServerDefaults();
}
/** Look up the mod names soon (once typing pauses). */
function lookUpNewServerModNames() {
  clearTimeout(newServerState.mnTimer);
  newServerState.mnTimer = setTimeout(showNewServerModNames, 500);
}
/** Show the names of the mods typed in the Mods box (looked up on the Workshop). */
async function showNewServerModNames() {
  const text = newServerState.f?.mods || '';
  newServerState.modNamesFor = text;
  const names = await modNamesHtml(validModIds(text));
  if (newServerState.modNamesFor !== text) return;
  newServerState.modNames = names;
  const el = $('#nwModNames');
  if (el) setHtml(el, names);
}
/**
 * The mod IDs in TEXT (IDs or Workshop links), each once; anything else is left out.
 * @param {string} text
 * @returns {string[]}
 */
function validModIds(text) {
  /** @type {string[]} */
  const ids = [];
  for (const p of text.split(/[\s,;]+/).filter(Boolean)) {
    const m = p.match(/[?&]id=(\d+)/);
    const v = m ? m[1] : p;
    if (/^\d{4,12}$/.test(v) && !ids.includes(v)) ids.push(v);
  }
  return ids;
}
/**
 * "1. name · 2. name", marking mods that aren't on the Workshop or are for another game.
 * @param {string[]} ids
 * @returns {Promise<Html>}
 */
async function modNamesHtml(ids) {
  if (!ids.length) return html``;
  try {
    /** @type {{ items: Record<string, ModDetails>, error: string | null }} */
    const j = await apiGet(apiPath('workshop', { ids: ids.join(',') }));
    const names = joinHtml(
      ids.map((id, i) => modNameHtml(id, i, j.items[id])),
      ' · ',
    );
    return j.error ? html`${names} <span class="text-warn">(${j.error})</span>` : names;
  } catch {
    return html``;
  }
}
/**
 * @param {string} id
 * @param {number} i  its place in the list
 * @param {ModDetails | undefined} d  its Workshop details
 * @returns {Html}  "1. name"
 */
function modNameHtml(id, i, d) {
  return html`${i + 1}. ${d?.found ? d.title : d ? html`<span class="text-bad">${id}: not on the Workshop</span>` : id}${d?.found && d.app && d.app !== 346110 ? html` <span class="text-bad">(not an ARK: Survival Evolved mod)</span>` : ''}`;
}
/** @returns {string} what Create does, said on its button */
function createButtonText() {
  const f = openNewServerForm(),
    imp = f.worldMode === 'import' && f.world;
  return imp
    ? f.start
      ? 'Create, import and start'
      : 'Create and import world'
    : f.start
      ? 'Create and start'
      : 'Create server';
}
/**
 * A random password of N letters and digits (no look-alikes such as 0 and O).
 * @param {number} [n]
 * @returns {string}
 */
function generatePassword(n = 16) {
  const a = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789',
    r = crypto.getRandomValues(new Uint32Array(n));
  return [...r].map((x) => a[x % a.length]).join('');
}
/**
 * Create the server (STARTANYWAY: start it even though the first-start check failed).
 * @param {boolean} startAnyway
 * @returns {Promise<void>}
 */
async function createServer(startAnyway) {
  if (newServerState.busy) return;
  if (!(await mayDropChanges())) return;
  /** @type {ReturnType<typeof newServerRequest> & { startAnyway?: boolean }} */
  const body = newServerRequest(false);
  if (startAnyway) body.startAnyway = true;
  newServerState.busy = true;
  const b = $('#nwCreate');
  if (b) {
    b.disabled = true;
    b.textContent = 'Creating…';
  }
  /** @type {CreatedServer} */
  let j;
  try {
    j = await apiPost(apiPath('new-server'), body);
  } catch (err) {
    newServerState.busy = false;
    if (await createFailed(err)) return createServer(true);
    return;
  }
  newServerState.busy = false;
  await openNewServer(j);
  toast(createdMessage(j, !!body.start));
}
/** Unsaved changes to the open server are lost when the new server opens: ask first. */
async function mayDropChanges() {
  if (!changedFiles().length) return true;
  return askToConfirm(
    `You have unsaved settings changes for ${openServerName()}` +
      `. Creating the new server switches to it and drops those changes.\n\nContinue?`,
  );
}
/**
 * Creating failed: say why (a failed safety check may be overridden: then true) and show the form again.
 * @param {unknown} err
 * @returns {Promise<boolean>}
 */
async function createFailed(err) {
  if (err instanceof ApiError && err.code === 'preflight') {
    /** @type {Preflight['checks']} */
    const checks = err.data?.checks || [];
    const why = checks
      .filter((c) => c.level !== 'ok')
      .map((c) => '• ' + c.text)
      .join('\n');
    const choice = await askToConfirm(
      `Starting a new server now may not be safe:\n\n${why}\n\nCreate it and start it anyway? (To only ` +
        `create it, go back and untick “Start it now”.)`,
      { ok: 'Create and start anyway', cancel: 'Go back' },
    );
    if (choice) return true;
  } else toast('Not created: ' + errorMessage(err), true);
  if (state.cat === NEW_PAGE) {
    setHtml($must('#main'), newServerPageHtml());
    wireNewServerPage();
    checkNewServer();
  }
  return false;
}
/**
 * Clear the form and open the server just made (and follow its first job).
 * @param {CreatedServer} j
 */
async function openNewServer(j) {
  newServerState.f = null;
  newServerState.def = null;
  newServerState.touched = {};
  newServerState.plan = null;
  newServerState.problems = [];
  try {
    const s = await apiGet(apiPath('servers'));
    state.servers = s.servers;
  } catch {
    // keep the old list; the next refresh fills it in
  }
  state.cat = 'Administration';
  state.server = null;
  fillServerDropdown(j.server);
  await loadServer(j.server);
  if (j.job) {
    watchJob(j.server, j.job);
    openServerLog();
    refreshServerStatus();
  }
}
/**
 * @param {CreatedServer} j
 * @param {boolean} started  whether it was asked to start
 * @returns {string}  what was made and what happens next
 */
function createdMessage(j, started) {
  return (
    `Created ${j.plan.name} in ${j.path}.` +
    (j.plan.world
      ? ` Importing the world${started ? ', then starting (the first start downloads the game and mods and can take a long time)' : ''}` +
        `. Follow along in the Server log.`
      : j.job
        ? ' Starting: the first start downloads the game and mods and can take a long time.'
        : ' Start it with Start or ./start.sh when you’re ready.') +
    (j.notes?.length ? '\n' + j.notes.join('\n') : '')
  );
}

/** Register this module's page. Called once by startup.js. */
export function initNewServer() {
  registerPage({
    name: NEW_PAGE,
    icon: 'plus',
    group: 'manager',
    order: 1,
    available: () => state.mode === 'api',
    html: newServerPageHtml,
    wire: wireNewServerPage,
    load() {
      if (!newServerState.def && !newServerState.err) loadNewServerDefaults();
      else if (newServerState.f) checkNewServer();
    },
    open: openNewServerPage,
  });
}
