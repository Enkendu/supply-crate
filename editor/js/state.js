/* ---------- the shared state, and reading and writing settings in the open files ---------- */

import { CATALOG, GAME_SECTION, GUS_SECTION } from './constants.js';
import { IniFile } from './ini-files.js';
/** @import { Setting } from './constants.js' */
/** @import { EnvFile } from './ini-files.js' */

/** @typedef {'G' | 'M' | 'env'} FileId  GameUserSettings.ini, Game.ini or server.env */
/** @typedef {'G' | 'M'} IniFileId  GameUserSettings.ini or Game.ini */
/**
 * A server as the manager lists it (GET api/servers).
 * @typedef {object} ServerSummary
 * @property {string} id  its folder name
 * @property {string} name  its session name (the folder name if it has none)
 * @property {string} container  its Docker container
 * @property {string} state  the container's state: running, exited, not created, unknown…
 * @property {string} status  Docker's status text, e.g. "Up 2 hours"
 * @property {Job | null} job  its current or last job (start, stop, backup…)
 * @property {boolean} canStart  whether it has start.sh
 * @property {boolean} canStop  whether it has stop.sh
 * @property {number} saveCooldown  seconds until "Save world" may run again
 * @property {CrashSigns} crash  signs of a crash loop
 */
/**
 * A server's current or last job, as the manager reports it.
 * @typedef {object} Job
 * @property {string} action  start, stop, restart, save, backup, restore…
 * @property {number} started  when it started (Unix seconds)
 * @property {boolean} running  whether it is still running
 * @property {number | null} exitCode  its exit code once it has finished
 * @property {string} log  the end of its output
 * @property {string} note  a line about it, e.g. who asked for it
 * @property {string | null} scheduled  why a schedule started it (null when none did)
 * @property {boolean} guard  whether the crash guard started it
 */
/**
 * Signs of a crash loop, as the manager reports them.
 * @typedef {object} CrashSigns
 * @property {boolean} loop  whether the server looks stuck in a crash loop
 * @property {number} runs  starts counted
 * @property {number} crashes  of those, the ones that ended in a crash
 * @property {boolean} failedLoad  whether the world failed to load
 * @property {number | null} lastSave  when the world was last saved (Unix seconds)
 * @property {number | null} since  counting from (Unix seconds)
 * @property {number} restarts  Docker's restart count
 */

/**
 * The page's shared data: what is open and what is shown. Page modules keep their own data to themselves; only
 * what several modules need is here.
 *
 * Who changes what:
 *   mode, servers, server   server-api.js (connecting to the manager, opening a server), new-server.js and
 *                           remove-server.js (a server added or removed)
 *   G, M, env, names, warnings   the open INI files and server.env (IniFile/EnvFile), their file names and the
 *                           manager's warnings about them: set when files are opened (server-api.js,
 *                           local-files.js), edited by the settings pages
 *   cat                     the open page's name: pages.js and the pages that open other pages
 *   q, onlyChanged, extraFams   the settings pages' search box, filter and extra list families
 */
/**
 * @typedef {{
 *   mode: 'api' | null, servers: ServerSummary[], server: string | null,
 *   G: IniFile | null, M: IniFile | null, env: EnvFile | null, names: Partial<Record<FileId, string>>,
 *   warnings: string[], cat: string, q: string, onlyChanged: boolean, extraFams: Set<string>
 * }} State
 */
/** @type {State} */
export const state = {
  mode: null, // 'api' when opened through the manager; null with files from this PC (or none)
  servers: [], // the manager's servers: [{id, name, state, ...}]
  server: null, // the open server's id
  G: null, // GameUserSettings.ini
  M: null, // Game.ini
  env: null, // server.env (null when there is none)
  names: {}, // file names: {G, M, env}
  warnings: [], // the manager's warnings about the open server's files
  cat: 'Administration',
  q: '',
  onlyChanged: false,
  extraFams: new Set(),
};
/**
 * The page's elements are typed as form fields (HTMLInputElement) so handlers can read `.value`, `.checked` and
 * `.dataset` without casts; other elements only use what every HTMLElement has.
 * @typedef {HTMLInputElement} PageElement
 */
/**
 * The first element matching a CSS selector inside `root` (the whole page by default), or null.
 * @param {string} selector
 * @param {ParentNode} [root]
 * @returns {PageElement | null}
 */
// eslint-disable-next-line no-restricted-syntax -- this is the helper the rule points to
export const $ = (selector, root = document) => root.querySelector(selector);
/**
 * Every element matching a CSS selector, inside `root` (the whole page by default).
 * @param {string} selector
 * @param {ParentNode} [root]
 * @returns {PageElement[]}
 */
export const $$ = (selector, root = document) => [
  // eslint-disable-next-line no-restricted-syntax -- this is the helper the rule points to
  .../** @type {NodeListOf<PageElement>} */ (root.querySelectorAll(selector)),
];
/**
 * The element matching a CSS selector that the page has at this point (one it always has, or has just drawn).
 * Throws when it is missing: that is a mistake in the page, not something the user can cause.
 * @param {string} selector
 * @param {ParentNode} [root]
 * @returns {PageElement}
 */
export function $must(selector, root = document) {
  const el = $(selector, root);
  if (!el) throw new Error(`The page has no ${selector}.`);
  return el;
}
export const CATEGORY_ORDER = [...new Set(CATALOG.map((c) => c.c))];
export const KNOWN_KEYS = new Set(CATALOG.map((c) => c.k.toLowerCase()));
export const PLAYERS_PAGE = 'Players & console';
export const BACKUPS_PAGE = 'Backups';
export const LAUNCH_PAGE = 'Launch line';
export const REMOVE_PAGE = 'Remove server';
export const MODS_PAGE = 'Mods';
export const SCHEDULES_PAGE = 'Schedules';
export const NEW_PAGE = 'New server';
export const DISCORD_PAGE = 'Discord bot';
export const CRAFTING_PAGE = 'Crafting costs';
export const STACK_SIZES_PAGE = 'Stack sizes';
export const ENGRAMS_PAGE = 'Engrams';
export const LOOT_PAGE = 'Loot crates';
export const DINO_PAGE = 'Dino spawns';
export const PRESETS_PAGE = 'Presets';
export const CLUSTERS_PAGE = 'Clusters';
export const ALL_SERVERS_PAGE = 'All servers';

/**
 * Where setting c is kept: [[file, section]], Game.ini first for settings kept in both.
 * @param {Setting} c
 * @returns {[IniFileId, string][]}
 */
function settingLocations(c) {
  if (c.f.startsWith('G:')) return [['G', c.f.slice(2)]];
  if (c.f === 'GM')
    return [
      ['M', GAME_SECTION],
      ['G', GUS_SECTION],
    ];
  return c.f === 'M' ? [['M', GAME_SECTION]] : [['G', GUS_SECTION]];
}
/**
 * The file(s) setting c is kept in, as shown under its name.
 * @param {Setting} c
 * @returns {string}
 */
export function settingFilesLabel(c) {
  if (c.f === 'GM') return 'Game.ini + GameUserSettings.ini';
  return c.f === 'M' ? 'Game.ini' : 'GameUserSettings.ini';
}
/**
 * Setting c's value in the open files (the first file that has it), or undefined.
 * @param {Setting} c
 * @returns {string | undefined}
 */
export function readSetting(c) {
  for (const [f, sec] of settingLocations(c)) {
    const v = state[f]?.get(sec, c.k);
    if (v !== undefined) return v;
  }
  return undefined;
}
/**
 * Whether two values mean the same to ARK (True = true, 1.0 = 1).
 * @param {unknown} a
 * @param {unknown} b
 * @returns {boolean}
 */
function isSameValue(a, b) {
  const x = String(a).trim(),
    y = String(b).trim();
  if (x === y) return true;
  if (/^(true|false)$/i.test(x) && /^(true|false)$/i.test(y)) return x.toLowerCase() === y.toLowerCase();
  const nx = Number(x),
    ny = Number(y);
  return x !== '' && y !== '' && isFinite(nx) && isFinite(ny) && nx === ny;
}
/**
 * Set key in file f (section sec) to v, keeping the text the file had when opened if it means the
 * same (so a value changed and changed back doesn't show as an edit).
 * @param {IniFileId} f
 * @param {string} sec
 * @param {string} key
 * @param {string | number | boolean} v
 */
export function setKeepingOriginalText(f, sec, key, v) {
  if (!state[f]) return;
  const o = originalIni(f)?.get(sec, key);
  state[f].set(sec, key, o !== undefined && isSameValue(o, v) ? o : v);
}
/**
 * Set setting c to v in every file it is kept in.
 * @param {Setting} c
 * @param {string | number | boolean} v
 */
export function writeSetting(c, v) {
  for (const [f, sec] of settingLocations(c)) setKeepingOriginalText(f, sec, c.k, v);
}
/** @type {Partial<Record<IniFileId, { t: string, ini: IniFile }>>} */
const originalIniCache = {};
/**
 * File f as it was when opened (or last saved), or null when it isn't open.
 * @param {IniFileId} f
 * @returns {IniFile | null}
 */
function originalIni(f) {
  const o = state[f]?.orig;
  if (o === undefined) return null;
  let cached = originalIniCache[f];
  if (cached?.t !== o) cached = originalIniCache[f] = { t: o, ini: new IniFile(o) };
  return cached.ini;
}
/**
 * Setting c's value when the files were opened (or last saved), or undefined.
 * @param {Setting} c
 * @returns {string | undefined}
 */
export function originalSetting(c) {
  for (const [f, sec] of settingLocations(c)) {
    const v = originalIni(f)?.get(sec, c.k);
    if (v !== undefined) return v;
  }
  return undefined;
}
/**
 * Remove setting c from every file it is kept in, so the game's default applies.
 * @param {Setting} c
 */
export function clearSetting(c) {
  for (const [f, sec] of settingLocations(c)) state[f]?.remove(sec, c.k);
}
/**
 * Whether an INI value means true (True or 1).
 * @param {unknown} v
 * @returns {boolean}
 */
export const isTruthy = (v) => /^(true|1)$/i.test(String(v).trim());
/**
 * A number the way ARK writes it, e.g. 1.500000 (anything else as it is).
 * @param {unknown} v
 * @returns {string}
 */
export function formatArkFloat(v) {
  const n = Number(v);
  return isFinite(n) ? n.toFixed(6) : String(v);
}
/**
 * A number short, with at most 6 decimals (anything else as it is).
 * @param {unknown} v
 * @returns {string}
 */
export function formatNumber(v) {
  const n = Number(v);
  if (!isFinite(n)) return String(v);
  return String(+n.toFixed(6));
}
/**
 * The open file f: GameUserSettings.ini, Game.ini or server.env. Throws when it isn't open (pages that edit a file
 * only show while it is).
 * @template {FileId} F
 * @param {F} f
 * @returns {NonNullable<State[F]>}
 */
export function openFile(f) {
  const file = state[f];
  if (!file) throw new Error(`The file ${f} isn't open.`);
  return /** @type {NonNullable<State[F]>} */ (file);
}
/**
 * The open server's id. Throws when none is open: the pages that talk to a server only show while one is.
 * @returns {string}
 */
export function openServerId() {
  if (!state.server) throw new Error('No server is open.');
  return state.server;
}
/**
 * The open server's name (its id while the list hasn't got it).
 * @returns {string}
 */
export function openServerName() {
  return state.servers.find((s) => s.id === state.server)?.name || state.server || '';
}
/**
 * A time (Unix seconds) as a local date and time, e.g. 6 Dec 2026, 14:05.
 * @param {number} t
 * @returns {string}
 */
export function formatDateTime(t) {
  return new Date(t * 1000).toLocaleString([], {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}
/**
 * Whether v is setting c's default (undefined, not set, counts as the default).
 * @param {Setting} c
 * @param {string | undefined} v
 * @returns {boolean}
 */
export function isDefaultValue(c, v) {
  if (v === undefined) return true;
  if (c.d === '') return false;
  if (c.t === 'b') return isTruthy(v) === isTruthy(c.d);
  if (c.t === 'n' || c.t === 'i') return Number(v) === Number(c.d);
  return v === c.d;
}
/**
 * A readable label from an INI key: bAllowFlyers is 'Allow Flyers'.
 * @param {string} k
 * @returns {string}
 */
export function labelFromKey(k) {
  return k
    .replace(/^b(?=[A-Z])/, '')
    .replace(/_/g, ' ')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
    .replace(/^./, (m) => m.toUpperCase());
}
/**
 * The type of a setting not in the catalog, from its value: 'b', 'i', 'n' or 's' (see Setting).
 * @param {string} v
 * @returns {string}
 */
export function guessSettingType(v) {
  if (/^(true|false)$/i.test(v)) return 'b';
  if (/^-?\d+$/.test(v)) return 'i';
  if (/^-?\d*\.\d+$/.test(v)) return 'n';
  return 's';
}
