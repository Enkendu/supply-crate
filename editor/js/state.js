/* ---------- the shared state, and reading and writing settings in the open files ---------- */

import { CATALOG, GAME_SECTION, GUS_SECTION } from './constants.js';
import { IniFile } from './ini-files.js';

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
export const $ = (s) => document.querySelector(s);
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

function settingLocations(c) {
  // [[fileId, section]]
  if (c.f.startsWith('G:')) return [['G', c.f.slice(2)]];
  if (c.f === 'GM')
    return [
      ['M', GAME_SECTION],
      ['G', GUS_SECTION],
    ];
  return c.f === 'M' ? [['M', GAME_SECTION]] : [['G', GUS_SECTION]];
}
export function settingFilesLabel(c) {
  // the file(s) a setting is kept in, as shown under its name
  if (c.f === 'GM') return 'Game.ini + GameUserSettings.ini';
  return c.f === 'M' ? 'Game.ini' : 'GameUserSettings.ini';
}
export function readSetting(c) {
  for (const [f, sec] of settingLocations(c)) {
    const v = state[f]?.get(sec, c.k);
    if (v !== undefined) return v;
  }
  return undefined;
}
function isSameValue(a, b) {
  a = String(a).trim();
  b = String(b).trim();
  if (a === b) return true;
  if (/^(true|false)$/i.test(a) && /^(true|false)$/i.test(b)) return a.toLowerCase() === b.toLowerCase();
  const na = Number(a),
    nb = Number(b);
  return a !== '' && b !== '' && isFinite(na) && isFinite(nb) && na === nb;
}
export function setKeepingOriginalText(f, sec, key, v) {
  if (!state[f]) return;
  const o = originalIni(f)?.get(sec, key);
  state[f].set(sec, key, o !== undefined && isSameValue(o, v) ? o : v);
}
export function writeSetting(c, v) {
  for (const [f, sec] of settingLocations(c)) setKeepingOriginalText(f, sec, c.k, v);
}
const originalIniCache = {};
function originalIni(f) {
  const o = state[f]?.orig;
  if (o === undefined) return null;
  if (originalIniCache[f]?.t !== o) originalIniCache[f] = { t: o, ini: new IniFile(o) };
  return originalIniCache[f].ini;
}
export function originalSetting(c) {
  for (const [f, sec] of settingLocations(c)) {
    const v = originalIni(f)?.get(sec, c.k);
    if (v !== undefined) return v;
  }
  return undefined;
}
export function clearSetting(c) {
  for (const [f, sec] of settingLocations(c)) state[f]?.remove(sec, c.k);
}
export const isTruthy = (v) => /^(true|1)$/i.test(String(v).trim());
export function formatArkFloat(v) {
  const n = Number(v);
  return isFinite(n) ? n.toFixed(6) : String(v);
} // ARK's own format, e.g. 1.500000
export function formatNumber(v) {
  const n = Number(v);
  if (!isFinite(n)) return String(v);
  return String(+n.toFixed(6));
}
export function isDefaultValue(c, v) {
  if (v === undefined) return true;
  if (c.d === '') return false;
  if (c.t === 'b') return isTruthy(v) === isTruthy(c.d);
  if (c.t === 'n' || c.t === 'i') return Number(v) === Number(c.d);
  return v === c.d;
}
export function labelFromKey(k) {
  return k
    .replace(/^b(?=[A-Z])/, '')
    .replace(/_/g, ' ')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
    .replace(/^./, (m) => m.toUpperCase());
}
export function guessSettingType(v) {
  if (/^(true|false)$/i.test(v)) return 'b';
  if (/^-?\d+$/.test(v)) return 'i';
  if (/^-?\d*\.\d+$/.test(v)) return 'n';
  return 's';
}
