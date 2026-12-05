/* ---------- state ---------- */
const state = {
  mode: null,
  base: {},
  servers: [],
  server: null,
  extraFams: new Set(),
  G: null,
  M: null,
  env: null,
  root: null,
  cfgDir: null,
  names: {},
  cat: 'Administration',
  q: '',
  onlyChanged: false,
  fsAccess: false,
};
const $ = (s) => document.querySelector(s);
const escapeHtml = (s) =>
  String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const CATEGORY_ORDER = [...new Set(CATALOG.map((c) => c.c))];
const KNOWN_KEYS = new Set(CATALOG.map((c) => c.k.toLowerCase()));
const PLAYERS_PAGE = 'Players & console';
const BACKUPS_PAGE = 'Backups';
const LAUNCH_PAGE = 'Launch line';
const REMOVE_PAGE = 'Remove server';
const MODS_PAGE = 'Mods';
const SCHEDULES_PAGE = 'Schedules';
const SERVER_PAGES = [PLAYERS_PAGE, MODS_PAGE, SCHEDULES_PAGE, BACKUPS_PAGE, LAUNCH_PAGE, REMOVE_PAGE];
const NEW_PAGE = 'New server';
const DISCORD_PAGE = 'Discord bot';
const MANAGER_PAGES = [NEW_PAGE, DISCORD_PAGE]; // manager-wide pages, not one server's
const CRAFTING_PAGE = 'Crafting costs';
const STACK_SIZES_PAGE = 'Stack sizes';
const ENGRAMS_PAGE = 'Engrams';
const LOOT_PAGE = 'Loot crates';
const DINO_PAGE = 'Dino spawns';
const ADVANCED_PAGES = [
  CRAFTING_PAGE,
  STACK_SIZES_PAGE,
  ENGRAMS_PAGE,
  LOOT_PAGE,
  DINO_PAGE,
  'Stats multipliers',
  'Lists & overrides',
  'Other settings in your files',
  'Raw files',
];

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
function settingFilesLabel(c) {
  // the file(s) a setting is kept in, as shown under its name
  if (c.f === 'GM') return 'Game.ini + GameUserSettings.ini';
  return c.f === 'M' ? 'Game.ini' : 'GameUserSettings.ini';
}
function readSetting(c) {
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
function setKeepingOriginalText(f, sec, key, v) {
  if (!state[f]) return;
  const o = originalIni(f)?.get(sec, key);
  state[f].set(sec, key, o !== undefined && isSameValue(o, v) ? o : v);
}
function writeSetting(c, v) {
  for (const [f, sec] of settingLocations(c)) setKeepingOriginalText(f, sec, c.k, v);
}
const originalIniCache = {};
function originalIni(f) {
  const o = state[f]?.orig;
  if (o === undefined) return null;
  if (originalIniCache[f]?.t !== o) originalIniCache[f] = { t: o, ini: new IniFile(o) };
  return originalIniCache[f].ini;
}
function originalSetting(c) {
  for (const [f, sec] of settingLocations(c)) {
    const v = originalIni(f)?.get(sec, c.k);
    if (v !== undefined) return v;
  }
  return undefined;
}
function clearSetting(c) {
  for (const [f, sec] of settingLocations(c)) state[f]?.remove(sec, c.k);
}
const isTruthy = (v) => /^(true|1)$/i.test(String(v).trim());
function formatArkFloat(v) {
  const n = Number(v);
  return isFinite(n) ? n.toFixed(6) : String(v);
} // ARK's own format, e.g. 1.500000
function formatNumber(v) {
  const n = Number(v);
  if (!isFinite(n)) return String(v);
  return String(+n.toFixed(6));
}
function isDefaultValue(c, v) {
  if (v === undefined) return true;
  if (c.d === '') return false;
  if (c.t === 'b') return isTruthy(v) === isTruthy(c.d);
  if (c.t === 'n' || c.t === 'i') return Number(v) === Number(c.d);
  return v === c.d;
}
function labelFromKey(k) {
  return k
    .replace(/^b(?=[A-Z])/, '')
    .replace(/_/g, ' ')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
    .replace(/^./, (m) => m.toUpperCase());
}
function guessSettingType(v) {
  if (/^(true|false)$/i.test(v)) return 'b';
  if (/^-?\d+$/.test(v)) return 'i';
  if (/^-?\d*\.\d+$/.test(v)) return 'n';
  return 's';
}
