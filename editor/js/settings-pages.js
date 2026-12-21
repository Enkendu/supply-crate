/* ---------- rendering ---------- */

import {
  ACTIVE_EVENTS,
  CATALOG,
  CLIENT_SECTIONS,
  ENV_FIELDS,
  ENV_OVERRIDES,
  GAME_SECTION,
  GUS_SECTION,
  LAUNCH_FLAGS,
  LIST_FAMILIES,
  STAT_NAMES,
  STAT_ROWS,
} from './constants.js';
import { html, setHtml } from './html.js';
import { EnvFile, IniFile } from './ini-files.js';
import {
  $,
  $$,
  $must,
  CATEGORY_ORDER,
  KNOWN_KEYS,
  MODS_PAGE,
  clearSetting,
  formatArkFloat,
  formatNumber,
  guessSettingType,
  isDefaultValue,
  isTruthy,
  labelFromKey,
  originalSetting,
  readSetting,
  setKeepingOriginalText,
  settingFilesLabel,
  state,
  writeSetting,
  openFile,
  openServerName,
} from './state.js';
import { goToPage, listen, wirePageLinks, emptyStateHtml } from './components.js';
import { PAGES, registerPage, render, renderNav } from './pages.js';
import { askForText, askToConfirm } from './dialog.js';
import { launchLineAdminNotes, launchLineLiveNote } from './launch-line.js';
import { getModIds, loadModsIfNeeded, modsSummaryHtml, setModIds } from './mods.js';
import { openSchedulesPage, schedulesAdminRowHtml } from './schedules.js';
import { canRedo, canUndo, noteFileChange, redoChange, undoChange } from './undo.js';
import {
  CUDDLE_KEY,
  MATURE_KEY,
  imprintLinkHtml,
  isImprintLinked,
  syncImprintInterval,
  wireImprintLink,
} from './imprint-link.js';

/** @import { FileId, IniFileId, PageElement } from './state.js' */
/** @import { Html } from './html.js' */
/** @import { Setting } from './constants.js' */

/**
 * A setting's control: its id (c:KEY, e:KEY or o:N), type, catalog setting (null when none), accessible name,
 * whether the file leaves it unset, and the value shown (the default when unset).
 * @typedef {{ id: string, t: string, c: Setting | null, label: string, unset: boolean, shown: string }} Control
 */
/**
 * A line of GameUserSettings.ini or Game.ini that no settings page shows: its file, section, key and value.
 * @typedef {{ f: IniFileId, sec: string, k: string, v: string }} OtherEntry
 */
/**
 * The launch options in server.env: the known switches set, the active event, and the rest.
 * @typedef {{ flags: Set<string>, event: string, other: string[] }} LaunchOptions
 */

/**
 * The catalog setting with INI key KEY.
 * @param {string | undefined} key
 * @returns {Setting}
 */
function catalogSetting(key) {
  const c = CATALOG.find((x) => x.k === key);
  if (!c) throw new Error(`No setting ${key} in the catalog.`);
  return c;
}
/**
 * Whether setting C matches the search box (always, when it is empty).
 * @param {Setting} c
 */
function matchesSearch(c) {
  if (!state.q) return true;
  const q = state.q.toLowerCase();
  return c.l.toLowerCase().includes(q) || c.k.toLowerCase().includes(q) || c.h?.toLowerCase().includes(q);
}

/**
 * The control for a value V: a switch, a number (with a slider when the setting has a range) or a text box.
 * T is the type (b, n, i, p or s), C the catalog setting when there is one (for its default and range).
 * @param {string} id
 * @param {string | undefined} v
 * @param {{ t: string, c?: Setting | null, label: string }} opts
 * @returns {Html}
 */
function controlHtml(id, v, { t, c = null, label }) {
  const unset = v === undefined;
  /** @type {Control} */
  const ctl = { id, t, c, label, unset, shown: unset ? (c?.d ?? '') : v };
  if (t === 'b') return switchControlHtml(ctl);
  if (t === 'n' || t === 'i') return numberControlHtml(ctl);
  return textControlHtml(ctl);
}
/**
 * @param {Control} ctl
 * @returns {Html}  a switch with its On/Off text
 */
function switchControlHtml({ id, label, unset, shown }) {
  const on = isTruthy(shown);
  return html`<label class="sw"><input type="checkbox" data-id="${id}" data-t="b" aria-label="${label}" ${on ? 'checked' : ''}><span></span></label><span class="help ${unset ? 'unset' : ''}">${on ? 'On' : 'Off'}</span>`;
}
/**
 * @param {Control} ctl
 * @returns {Html}  a number box, with a slider when the setting has a range
 */
function numberControlHtml(ctl) {
  const { id, t, c, label, unset, shown } = ctl;
  const num = shown === '' ? '' : formatNumber(shown);
  const slider = c && c.mn !== '' && c.mx !== '' ? sliderHtml(ctl, c, num) : '';
  return html`${slider}<input type="number" class="${unset ? 'unset' : ''}" data-id="${id}" data-t="${t}" aria-label="${label}" step="${t === 'i' ? 1 : 0.1}" value="${num}">`;
}
/**
 * @param {Control} ctl
 * @param {Setting} c  the catalog setting, with its range
 * @param {string} num  the value shown in the number box
 * @returns {Html}
 */
function sliderHtml({ id, t, label }, c, num) {
  const step = t === 'i' ? c.st || 1 : Number(c.mx) > 100 && Number(c.st) > 0.1 ? c.st : 0.1;
  const at = num === '' ? c.mn : Math.min(Math.max(Number(num), Number(c.mn)), Number(c.mx));
  return html`<input type="range" data-id="${id}" data-t="${t}" aria-label="${label} (slider)" min="${c.mn}" max="${c.mx}" step="${step}" value="${at}">`;
}
/**
 * @param {Control} ctl
 * @returns {Html}  a text box (a password box with Show for type p)
 */
function textControlHtml({ id, t, label, unset, shown }) {
  const secret = t === 'p';
  return html`<input type="${secret ? 'password' : 'text'}" class="${unset ? 'unset' : ''}" data-id="${id}" data-t="${t}" aria-label="${label}" value="${shown}" ${secret ? html`autocomplete="off"` : ''}>${secret ? html`<button type="button" class="btn small" data-peek="${id}">Show</button>` : ''}`;
}

/**
 * A catalog setting's row: label, key, default, help, control and Use default.
 * @param {Setting} c
 * @returns {Html}
 */
function settingRowHtml(c) {
  const v = readSetting(c),
    changed = !isDefaultValue(c, v);
  const envOn = ENV_OVERRIDES[c.k.toLowerCase()] && state.env;
  const edited = v !== originalSetting(c);
  const linked = c.k === CUDDLE_KEY && isImprintLinked();
  const reset =
    v !== undefined && !linked
      ? html`<button type="button" class="btn small" data-reset="${c.k}" title="Remove from file and use the game default">Use default</button>`
      : '';
  return html`<div class="row ${changed ? 'changed' : ''} ${edited ? 'edited' : ''}">\n    <div><div class="lab">${c.l}${settingTagsHtml(v, edited, envOn)}</div><div class="key">${c.k} · ${settingFilesLabel(c)}${c.d !== '' ? ` · default ${c.d}` : ''}</div>${settingHelpHtml(c, envOn)}${c.k === CUDDLE_KEY ? imprintLinkHtml() : ''}</div>\n    <div class="ctl">${controlHtml('c:' + c.k, v, { t: c.t, c, label: c.l })}</div>\n    <div class="acts">${reset}</div>\n  </div>`;
}
/**
 * unsaved, default, server.env wins.
 * @param {string | undefined} v
 * @param {boolean} edited
 * @param {unknown} envOn  whether server.env sets it
 * @returns {Html}
 */
function settingTagsHtml(v, edited, envOn) {
  return html`${edited ? html`<span class="tag uns">unsaved</span>` : ''}${v === undefined ? html`<span class="tag def">default</span>` : ''}${envOn ? html`<span class="tag env">server.env wins</span>` : ''}`;
}
/**
 * The setting's help, or where its value really comes from when server.env sets it.
 * @param {Setting} c
 * @param {unknown} envOn
 * @returns {Html}
 */
function settingHelpHtml(c, envOn) {
  const help = c.h && !envOn ? html`<div class="help">${c.h}</div>` : '';
  const envHelp = envOn
    ? html`<div class="help">Set at the top of this page (server.env) — that value is what the server uses.</div>`
    : '';
  return html`${help}${envHelp}`;
}

/**
 * The launch options in server.env (ARK_EXTRA_OPTS), one per entry.
 * @returns {string[]}
 */
export function launchOptionTokens() {
  return (state.env?.get('ARK_EXTRA_OPTS') || '').trim().split(/\s+/).filter(Boolean);
}
/** @returns {LaunchOptions} */
function parseLaunchOptions() {
  const toks = launchOptionTokens(),
    /** @type {Set<string>} */
    flags = new Set(),
    /** @type {string[]} */
    other = [];
  let event = '';
  for (const tk of toks) {
    const f = LAUNCH_FLAGS.find(([fl]) => fl.toLowerCase() === tk.toLowerCase());
    const ev = tk.match(/^-ActiveEvent=(.*)$/i);
    if (f) flags.add(f[0]);
    else if (ev) event = ev[1];
    else other.push(tk);
  }
  return { flags, event, other };
}
/** @param {LaunchOptions} p */
function writeLaunchOptions(p) {
  const toks = [...LAUNCH_FLAGS.map(([f]) => f).filter((f) => p.flags.has(f))];
  if (p.event) toks.push('-ActiveEvent=' + p.event);
  toks.push(...p.other);
  openFile('env').set('ARK_EXTRA_OPTS', toks.join(' '));
}
/** @returns {Html} BattlEye, the active event, the launch switches and the other launch options */
function launchOptionsHtml() {
  const p = parseLaunchOptions(),
    be = isTruthy(openFile('env').get('DISABLE_BATTLEYE') || 'false');
  /** @type {(attr: Html, on: boolean, label: string) => Html} */
  const sw = (attr, on, label) =>
    html`<label class="sw"><input type="checkbox" ${attr} aria-label="${label}" ${on ? 'checked' : ''}><span></span></label><span class="help">${on ? 'On' : 'Off'}</span>`;
  let h = html`<h2>Launch options (server.env)</h2><div class="note">Switches passed to the server when it starts. They apply after a Restart.${state.mode === 'api' ? html` See the whole command line under <a href="#" data-golaunch>Launch line</a>.` : ''}</div>`;
  h = html`${h}<div id="llLive">${launchLineLiveNote()}</div>`;
  h = html`${h}<div class="row"><div><div class="lab">Disable BattlEye anti-cheat</div><div class="key">DISABLE_BATTLEYE</div></div><div class="ctl">${sw(html`data-be`, be, 'Disable BattlEye anti-cheat')}</div><div></div></div>`;
  const evs = [...ACTIVE_EVENTS];
  if (p.event && !evs.some(([v]) => v.toLowerCase() === p.event.toLowerCase())) evs.push([p.event, p.event]);
  const eventOption = (/** @type {[string, string]} */ [v, l]) =>
    html`<option value="${v}" ${v.toLowerCase() === p.event.toLowerCase() ? 'selected' : ''}>${l}</option>`;
  h = html`${h}<div class="row"><div><div class="lab">Active event</div><div class="key">-ActiveEvent</div><div class="help">Seasonal decorations, dinos and loot</div></div><div class="ctl"><select class="btn" data-event aria-label="Active event">${evs.map(eventOption)}</select></div><div></div></div>`;
  for (const [f, l, hl] of LAUNCH_FLAGS) {
    h = html`${h}<div class="row"><div><div class="lab">${l}</div><div class="key">${f}</div>${hl ? html`<div class="help">${hl}</div>` : ''}</div><div class="ctl">${sw(html`data-flag="${f}"`, p.flags.has(f), l)}</div><div></div></div>`;
  }
  h = html`${h}<div class="row"><div><div class="lab">Other launch options</div><div class="key">ARK_EXTRA_OPTS</div><div class="help">Anything else, separated by spaces, e.g. <code>-clusterid=mycluster</code></div></div><div class="ctl"><input type="text" data-otherlaunch aria-label="Other launch options" value="${p.other.join(' ')}" spellcheck="false"></div><div></div></div>`;
  return h;
}
/** @returns {Html} the server.env settings and launch options, for Administration */
function serverEnvHtml() {
  const env = state.env;
  if (!env) return html``;
  let h = html`<h2>Launch settings (server.env)</h2><div class="note">These are passed on the command line and override the same settings in the INI files.</div>`;
  for (const [k, l, t] of ENV_FIELDS) {
    const v = env.get(k) ?? '';
    if (t === 'mods' && state.mode === 'api') {
      h = html`${h}<div class="row"><div><div class="lab">${l}</div><div class="key">${k}</div><div class="help">Names, pictures and updates from the Steam Workshop are on the Mods page.</div></div><div class="ctl stack"><div id="modSummary">${modsSummaryHtml()}</div><button type="button" class="btn small" data-mdgo>Manage mods…</button></div><div></div></div>`;
      loadModsIfNeeded();
    } else if (t === 'mods') {
      const ids = v
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      const modRow = (/** @type {string} */ id, /** @type {number} */ i) =>
        html`<div class="m"><input type="text" value="${id}" data-mod="${i}" aria-label="Mod ID ${i + 1}"><button type="button" class="btn small" data-modup="${i}" title="Move up" aria-label="Move up">↑</button><button type="button" class="btn small" data-moddel="${i}" title="Remove" aria-label="Remove">✕</button></div>`;
      h = html`${h}<div class="row"><div><div class="lab">${l}</div><div class="key">${k}</div><div class="help">First in the list loads first. Find IDs in the Steam Workshop URL.</div></div><div class="ctl"><div class="modlist">${ids.map(modRow)}<div><button type="button" class="btn small" data-modadd>+ Add mod</button></div></div></div><div></div></div>`;
    } else
      h = html`${h}<div class="row"><div><div class="lab">${l}</div><div class="key">${k}</div></div><div class="ctl">${controlHtml('e:' + k, v, { t, label: l })}</div><div></div></div>`;
  }
  h = html`${h}${launchOptionsHtml()}`;
  return html`${h}<h2>Game settings</h2>`;
}

/**
 * The open settings page (state.cat), or the search results when the search box has text.
 * @returns {Html}
 */
export function settingsPageHtml() {
  const list = CATALOG.filter(
    (c) =>
      (state.q ? true : c.c === state.cat) &&
      matchesSearch(c) &&
      (!state.onlyChanged || !isDefaultValue(c, readSetting(c))),
  );
  let h = settingsToolbarHtml();
  if (!state.q) h = html`${h}${pageIntroHtml()}`;
  h = html`${h}${state.q ? searchResultsHtml(list) : list.map(settingRowHtml)}`;
  if (!list.length) h = html`${h}${emptyStateHtml('No settings match.', 'search')}`;
  return h;
}
/**
 * What a settings page shows above its settings: Administration's server.env, links on Engrams & Crafting.
 * @returns {Html}
 */
function pageIntroHtml() {
  if (state.cat === 'Engrams & Crafting')
    return html`<div class="note">Item recipes are changed on the <a href="#" data-crgo>Crafting costs</a> page, single items’ stack sizes on the <a href="#" data-stgo>Stack sizes</a> page, and single engrams’ levels and costs on the <a href="#" data-engo>Engrams</a> page.</div>`;
  if (state.cat !== 'Administration') return html``;
  let h = html``;
  if (state.warnings?.length) h = html`${h}${state.warnings.map((w) => html`<div class="note warn">${w}</div>`)}`;
  if (state.mode === 'api') h = html`${h}${launchLineAdminNotes()}${schedulesAdminRowHtml()}`;
  return html`${h}${serverEnvHtml()}`;
}
/**
 * Search results: the matching settings under their page's name.
 * @param {Setting[]} list
 * @returns {Html}
 */
function searchResultsHtml(list) {
  let h = html``;
  for (const cat of CATEGORY_ORDER) {
    const l = list.filter((c) => c.c === cat);
    if (l.length) h = html`${h}<h2>${cat}</h2>${l.map(settingRowHtml)}`;
  }
  return h;
}
/** @returns {Html} the search box and Only changed */
function settingsToolbarHtml() {
  return html`<div class="toolbar"><input type="search" id="q" placeholder="Search all settings (name or INI key)…" value="${state.q}"><label><input type="checkbox" id="onlyChanged" ${state.onlyChanged ? 'checked' : ''}> Only changed from default</label></div><div class="help mt-n4 mb-12">Rows marked <i>changed</i> differ from the game default. A blue edge marks unsaved edits. Settings take effect ${state.mode === 'api' ? html`after you click <b>Restart</b>` : html`after <code>./stop.sh</code> then <code>./start.sh</code>`}.</div>`;
}

/** @returns {Html} */
function statsPageHtml() {
  let h = html`<div class="note">Multipliers for each stat (Game.ini). 1 = default. Leave blank to use the game default.</div><div class="statwrap"><table class="stats"><tr><th></th>${STAT_NAMES.map((n) => html`<th>${n}</th>`)}</tr>`;
  for (const [key, label] of STAT_ROWS) {
    h = html`${h}<tr><td class="nowrap">${label}<div class="key">${key}</div></td>`;
    for (let i = 0; i < 12; i++) {
      const v = state.M?.get(GAME_SECTION, `${key}[${i}]`);
      h = html`${h}<td><input type="number" step="0.1" class="${v !== undefined ? 'set' : ''}" data-stat="${key}" data-i="${i}" aria-label="${label}: ${STAT_NAMES[i]}" value="${v !== undefined ? formatNumber(v) : ''}" placeholder="1"></td>`;
    }
    h = html`${h}</tr>`;
  }
  return html`${h}</table></div>`;
}

/** @returns {Html} */
function listsPageHtml() {
  let h = html`<div class="note">Settings that repeat once per entry (Game.ini). One entry per line, exactly as ARK expects. Blank lines are dropped. Crafting costs, stack sizes, engrams, loot and spawns are easier to change on the <a href="#" data-crgo>Crafting costs</a>, <a href="#" data-stgo>Stack sizes</a>, <a href="#" data-engo>Engrams</a>, <a href="#" data-ltgo>Loot crates</a> and <a href="#" data-dsgo>Dino spawns</a> pages.</div>`;
  const present = new Set((state.M?.entries(GAME_SECTION) || []).map(([k]) => k.replace(/\[\d+\]$/, '')));
  const shown = Object.keys(LIST_FAMILIES).filter((k) => present.has(k) || state.extraFams.has(k));
  for (const k of shown) {
    const vals = openFile('M')
      .getAll(GAME_SECTION, k)
      .filter((v) => v !== '');
    h = html`${h}<div class="fam"><div class="h"><div><b>${LIST_FAMILIES[k]}</b> <span class="key">${k} · ${vals.length} entr${vals.length === 1 ? 'y' : 'ies'}</span></div><button type="button" class="btn small" data-famdel="${k}" title="${vals.length ? 'Delete every entry in this list' : 'Remove this empty box'}">${vals.length ? 'Delete list' : 'Remove'}</button></div><textarea rows="${Math.min(14, Math.max(3, vals.length + 1))}" data-fam="${k}" aria-label="${LIST_FAMILIES[k]}" spellcheck="false" wrap="off">${vals.join('\n')}</textarea></div>`;
  }
  const missing = Object.keys(LIST_FAMILIES).filter((k) => !present.has(k) && !state.extraFams.has(k));
  h = html`${h}<div class="fam"><div class="h"><b>Add a list</b></div><div class="ctl"><select id="famAdd" class="btn" aria-label="List to add">${missing.map((k) => html`<option value="${k}">${LIST_FAMILIES[k]} (${k})</option>`)}</select><button type="button" class="btn" id="famAddBtn">Add</button></div></div>`;
  return h;
}

/** @returns {OtherEntry[]} the lines no settings page shows */
function otherFileEntries() {
  /** @type {OtherEntry[]} */
  const out = [];
  for (const f of /** @type {IniFileId[]} */ (['G', 'M'])) {
    const file = state[f];
    if (!file) continue;
    for (const sec of file.sections())
      if (!CLIENT_SECTIONS.includes(sec.toLowerCase())) out.push(...otherSectionEntries(f, sec));
  }
  return out;
}
/**
 * The lines of section SEC of file F that no settings page shows (each key once).
 * @param {IniFileId} f
 * @param {string} sec
 * @returns {OtherEntry[]}
 */
function otherSectionEntries(f, sec) {
  /** @type {OtherEntry[]} */
  const out = [],
    seen = new Set();
  for (const [k, v] of openFile(f).entries(sec)) {
    if (isShownElsewhere(k, sec) || seen.has(k.toLowerCase())) continue;
    seen.add(k.toLowerCase());
    out.push({ f, sec, k, v });
  }
  return out;
}
const OTHER_PAGE_LISTS = new Set(Object.keys(LIST_FAMILIES).map((k) => k.toLowerCase()));
const OTHER_PAGE_STATS = new Set(STAT_ROWS.map((r) => r[0].toLowerCase()));
const CATALOG_SECTIONS = [
  GUS_SECTION.toLowerCase(),
  GAME_SECTION,
  'sessionsettings',
  'messageoftheday',
  '/script/engine.gamesession',
];
/**
 * Whether key K in section SEC is on the Lists or Stats page, or a catalog setting in its usual section.
 * @param {string} k
 * @param {string} sec
 * @returns {boolean}
 */
function isShownElsewhere(k, sec) {
  const base = k.replace(/\[\d+\]$/, '').toLowerCase();
  if (OTHER_PAGE_LISTS.has(base) || OTHER_PAGE_STATS.has(base)) return true;
  return KNOWN_KEYS.has(k.toLowerCase()) && CATALOG_SECTIONS.includes(sec.toLowerCase());
}
/** @returns {Html} */
function otherSettingsPageHtml() {
  const list = otherFileEntries();
  let h = html`<div class="note">Settings found in your files that this editor doesn't have a friendly name for yet (mod settings, map sections, rare keys). They're kept exactly as they are unless you change them here. Player-only sections (graphics, audio, key binds) are hidden; ARK ignores them on a server.</div>`;
  let lastSec = '';
  list.forEach((e, i) => {
    const head = `${e.f === 'G' ? 'GameUserSettings.ini' : 'Game.ini'} — [${e.sec}]`;
    if (head !== lastSec) {
      h = html`${h}<h2>${head}</h2>`;
      lastSec = head;
    }
    const t = guessSettingType(e.v);
    h = html`${h}<div class="row"><div><div class="lab">${labelFromKey(e.k)}</div><div class="key">${e.k}</div></div><div class="ctl">${controlHtml('o:' + i, e.v, { t, label: labelFromKey(e.k) })}</div><div class="acts"><button type="button" class="btn small" data-odel="${i}" title="Remove this line">Remove</button></div></div>`;
  });
  if (!list.length) h = html`${h}${emptyStateHtml('Nothing extra found.', 'file')}`;
  h = html`${h}<h2>Add a custom setting</h2><div class="fam"><div class="help mb-8">For anything not listed in the editor, such as a mod’s settings or a rare ARK option. Check the exact spelling in the mod’s or ARK’s documentation.</div>\n    <div class="ctl wrap">\n      <select class="btn" id="cfWhere" aria-label="File and section">\n        <option value="G|ServerSettings">GameUserSettings.ini — [ServerSettings]</option>\n        <option value="M|${GAME_SECTION}">Game.ini — [${GAME_SECTION}]</option>\n        <option value="G|">GameUserSettings.ini — other section…</option>\n        <option value="M|">Game.ini — other section…</option>\n      </select>\n      <input class="w-220" type="text" id="cfSec" aria-label="Section name" placeholder="Section name, e.g. StructuresPlus" hidden>\n      <input class="w-240" type="text" id="cfKey" aria-label="Setting name" placeholder="Setting name" spellcheck="false">\n      <input class="w-160" type="text" id="cfVal" aria-label="Value" placeholder="Value" spellcheck="false">\n      <button type="button" class="btn" id="cfAdd">Add</button>\n    </div></div>`;
  return h;
}
/** @returns {Html} */
function rawFilesPageHtml() {
  let h = html`<div class="note warn">Direct text editing. Click “Apply text” to load your edits back into the editor.</div>`;
  for (const f of /** @type {FileId[]} */ (['G', 'M', 'env'])) {
    const file = state[f];
    if (file) {
      h = html`${h}<div class="fam"><div class="h"><b>${state.names[f]}</b><button type="button" class="btn small" data-rawapply="${f}">Apply text</button></div><textarea rows="18" data-raw="${f}" aria-label="${state.names[f]}" spellcheck="false">${file.text()}</textarea></div>`;
    }
  }
  return h;
}

/**
 * The page shown before any files are open: how to start.
 * @returns {Html}
 */
export function welcomeHtml() {
  if (state.mode === 'api')
    return html`<div class="welcome"><h2>No servers found</h2><p>Supply Crate looks for folders next to it that contain <code>compose.yaml</code> and a <code>config/</code> folder.</p></div>`;
  return html`<div class="welcome"><h2>Edit your ARK server's settings</h2>\n  <ol>\n    <li>Click <b>Open server folder</b> and choose a server's folder, e.g. <code>ArkServers/Island-Server</code>. (Chrome or Edge; allow edit access when asked.)</li>\n    <li>Change settings. Changed rows turn gold. Use the search box to find anything.</li>\n    <li>Click <b>Save</b>. The previous files are kept in <code>config-backups/</code>.</li>\n    <li>Restart the server so it picks them up: <code>./stop.sh</code> then <code>./start.sh</code>.</li>\n  </ol>\n  <p class="help">Using Firefox? Use <b>Open files…</b> to pick <code>GameUserSettings.ini</code>, <code>Game.ini</code> and optionally <code>server.env</code>. Save will download the edited files for you to copy back.</p></div>`;
}

/** @type {ReturnType<typeof setTimeout> | undefined} the timer that redraws the menu after a change */
let navRefreshTimer;
/**
 * Write a control's value to its file.
 * @param {string} id  c:KEY (a catalog setting), e:KEY (server.env) or o:N (the Other page's line N)
 * @param {string} t  its type
 * @param {string | boolean} raw  its value (checked for a switch)
 */
function applyControlValue(id, t, raw) {
  const v = controlValueText(t, raw);
  if (v === null) return;
  const [kind, key] = [id.slice(0, 1), id.slice(2)];
  if (kind === 'c') writeSetting(catalogSetting(key), v);
  else if (kind === 'e') openFile('env').set(key, v);
  else if (kind === 'o') {
    const e = otherFileEntries()[Number(key)];
    setKeepingOriginalText(e.f, e.sec, e.k, v);
  }
}
/**
 * The text to write for a control's value RAW (null: an empty number box, nothing to write).
 * @param {string} t
 * @param {string | boolean} raw
 * @returns {string | null}
 */
function controlValueText(t, raw) {
  if (t === 'b') return raw ? 'True' : 'False';
  if (t !== 'n' && t !== 'i') return String(raw);
  if (raw === '' || raw == null) return null;
  return t === 'i' ? String(Math.round(Number(raw))) : formatArkFloat(raw);
}

/** Wire every control of the settings pages (and their links to other pages). */
export function wireSettingsPage() {
  for (const p of PAGES) if (p.link) wirePageLinks(`[data-${p.link}]`, p.name);
  const main = $must('#main');
  wireSearchBoxAndFilter();
  $$('[data-id]', main).forEach(wireSettingControl);
  wireRowButtons(main);
  wireStatsAndLists(main);
  wireLaunchOptions(main);
  wireCustomSetting();
  wireEnvModList(main);
  wireImprintLink(render);
}
function wireSearchBoxAndFilter() {
  listen('#q', 'input', (q) => {
    state.q = q.value;
    const pos = q.selectionStart;
    render();
    const n = $must('#q');
    n.focus();
    n.setSelectionRange(pos, pos);
  });
  listen('#onlyChanged', 'change', (oc) => {
    state.onlyChanged = oc.checked;
    render();
  });
}
/**
 * A setting's control: write each change to its file and update the row, its twin control and the nav.
 * @param {PageElement} el
 */
function wireSettingControl(el) {
  const id = el.dataset.id ?? '',
    t = el.dataset.t ?? '';
  const ev = ['range', 'number', 'text', 'password'].includes(el.type) ? 'input' : 'change';
  if (el.type === 'range') paintSlider(el);
  el.addEventListener(ev, () => {
    const val = el.type === 'checkbox' ? el.checked : el.value;
    showControlValue(el, val);
    applyControlValue(id, t, val);
    markSettingRow(el);
    if (id === `c:${MATURE_KEY}`) showLinkedImprintInterval();
    updateSaveButton();
    clearTimeout(navRefreshTimer);
    navRefreshTimer = setTimeout(renderNav, 250);
  });
}
/**
 * Mark the row of a catalog setting's control EL as changed from the default and as unsaved.
 * @param {PageElement} el
 */
function markSettingRow(el) {
  const row = el.closest('.row'),
    id = el.dataset.id ?? '';
  if (!row || !id.startsWith('c:')) return;
  const c = catalogSetting(id.slice(2));
  row.classList.toggle('changed', !isDefaultValue(c, readSetting(c)));
  row.classList.toggle('edited', readSetting(c) !== originalSetting(c));
}
/** The mature speed changed: when the imprint interval follows it, write it and show it in its controls. */
function showLinkedImprintInterval() {
  const v = syncImprintInterval(),
    box = $(`input[type=number][data-id="c:${CUDDLE_KEY}"]`);
  if (v === null || !box) return;
  box.value = v;
  showControlValue(box, v);
  markSettingRow(box);
}
/**
 * Colour a slider's track up to its value (style.css reads --fill).
 * @param {PageElement} slider
 */
function paintSlider(slider) {
  const min = Number(slider.min),
    span = Number(slider.max) - min;
  const part = span > 0 ? (Number(slider.value) - min) / span : 0;
  slider.style.setProperty('--fill', `${Math.round(part * 1000) / 10}%`);
}
/**
 * Keep a slider and its number box together, and a switch's On/Off text, after a change.
 * @param {PageElement} el
 * @param {string | boolean} val
 */
function showControlValue(el, val) {
  const parent = /** @type {HTMLElement} */ (el.parentElement);
  if (el.type === 'range') {
    paintSlider(el);
    const n = $('input[type=number]', parent);
    if (n) {
      n.value = formatNumber(val);
      n.classList.remove('unset');
    }
  }
  if (el.type === 'number') {
    const r = $('input[type=range]', parent);
    if (r && el.value !== '') {
      r.value = el.value;
      paintSlider(r);
    }
    el.classList.remove('unset');
  }
  if (el.type === 'checkbox') {
    const lbl = $('.help', /** @type {HTMLElement} */ (el.closest('.ctl')));
    if (lbl) {
      lbl.textContent = el.checked ? 'On' : 'Off';
      lbl.classList.remove('unset');
    }
  }
}
/**
 * Show/Hide a password, Use default, and Remove on the Other page.
 * @param {HTMLElement} main
 */
function wireRowButtons(main) {
  $$('[data-peek]', main).forEach(
    (b) =>
      (b.onclick = () => {
        const i = /** @type {HTMLInputElement} */ (b.previousElementSibling);
        i.type = i.type === 'password' ? 'text' : 'password';
        b.textContent = i.type === 'password' ? 'Show' : 'Hide';
      }),
  );
  $$('[data-reset]', main).forEach(
    (b) =>
      (b.onclick = () => {
        clearSetting(catalogSetting(b.dataset.reset));
        syncImprintInterval();
        render();
      }),
  );
  $$('[data-odel]', main).forEach(
    (b) =>
      (b.onclick = () => {
        const e = otherFileEntries()[Number(b.dataset.odel)];
        openFile(e.f).remove(e.sec, e.k);
        render();
      }),
  );
}
/**
 * The Stats table, the Lists page's boxes, and the Raw files page.
 * @param {HTMLElement} main
 */
function wireStatsAndLists(main) {
  $$('[data-stat]', main).forEach(
    (el) =>
      (el.oninput = () => {
        const k = `${el.dataset.stat}[${el.dataset.i}]`;
        if (el.value === '') openFile('M').remove(GAME_SECTION, k);
        else setKeepingOriginalText('M', GAME_SECTION, k, formatArkFloat(el.value));
        el.classList.toggle('set', el.value !== '');
        updateSaveButton();
      }),
  );
  $$('[data-fam]', main).forEach(
    (el) =>
      (el.oninput = () => {
        openFile('M').setAll(
          GAME_SECTION,
          el.dataset.fam ?? '',
          el.value
            .split('\n')
            .map((s) => s.trim())
            .filter(Boolean),
        );
        updateSaveButton();
      }),
  );
  $$('[data-famdel]', main).forEach((b) => (b.onclick = () => deleteList(b.dataset.famdel ?? '')));
  listen('#famAddBtn', 'click', () => {
    const k = $must('#famAdd').value;
    if (k) {
      state.extraFams.add(k);
      render();
    }
  });
  $$('[data-rawapply]', main).forEach(
    (b) => (b.onclick = () => applyRawText(main, /** @type {FileId} */ (b.dataset.rawapply))),
  );
}
/**
 * Delete every entry of list K (after asking).
 * @param {string} k
 */
async function deleteList(k) {
  const n = openFile('M').getAll(GAME_SECTION, k).length;
  if (
    n &&
    !(await askToConfirm(`Delete all ${n} entries in “${LIST_FAMILIES[k]}”? (You can still undo by not saving.)`))
  )
    return;
  openFile('M').setAll(GAME_SECTION, k, []);
  state.extraFams.delete(k);
  render();
}
/**
 * Read file F back from its text box on the Raw files page.
 * @param {HTMLElement} main
 * @param {FileId} f
 */
function applyRawText(main, f) {
  const ta = $must(`[data-raw="${f}"]`, main);
  const orig = openFile(f).orig;
  const file = f === 'env' ? (state.env = new EnvFile(ta.value)) : (state[f] = new IniFile(ta.value));
  file.orig = orig;
  toast('Text applied.');
  render();
}
/**
 * BattlEye, the active event, the launch switches and the other launch options (server.env).
 * @param {HTMLElement} main
 */
function wireLaunchOptions(main) {
  listen('[data-be]', 'change', (be) => {
    openFile('env').set('DISABLE_BATTLEYE', be.checked ? 'true' : 'false');
    render();
  });
  listen('[data-event]', 'change', (evSel) => {
    const p = parseLaunchOptions();
    p.event = evSel.value;
    writeLaunchOptions(p);
    updateSaveButton();
  });
  $$('[data-flag]', main).forEach(
    (el) =>
      (el.onchange = () => {
        const p = parseLaunchOptions();
        const flag = el.dataset.flag ?? '';
        if (el.checked) p.flags.add(flag);
        else p.flags.delete(flag);
        writeLaunchOptions(p);
        render();
      }),
  );
  listen('[data-otherlaunch]', 'input', (ol) => {
    const p = parseLaunchOptions();
    p.other = ol.value
      .trim()
      .split(/\s+/)
      .filter(Boolean)
      .filter((tk) => !/^-ActiveEvent=/i.test(tk) && !LAUNCH_FLAGS.some(([f]) => f.toLowerCase() === tk.toLowerCase()));
    writeLaunchOptions(p);
    updateSaveButton();
    const n = $('#llLive');
    if (n) setHtml(n, launchLineLiveNote());
  });
}
/** Add a custom setting (Other page). */
function wireCustomSetting() {
  const cw = listen('#cfWhere', 'change', (w) => {
    $must('#cfSec').hidden = !w.value.endsWith('|');
  });
  if (cw) $must('#cfAdd').onclick = () => addCustomSetting(cw.value);
}
/**
 * Add the custom setting typed on the Other page to WHERE ("G|section", "M|section", or "G|" for the section typed).
 * @param {string} where
 */
async function addCustomSetting(where) {
  const [fileId, secFixed] = where.split('|');
  const sec = secFixed || $must('#cfSec').value.trim();
  const key = $must('#cfKey').value.trim();
  const val = $must('#cfVal').value.trim();
  if (!sec) {
    toast('Enter a section name.', true);
    return;
  }
  if (!/^[A-Za-z0-9_]+(\[\d+\])?$/.test(key)) {
    toast('Setting names use letters, numbers and _ only (e.g. MySettingName).', true);
    return;
  }
  const known = CATALOG.find((c) => c.k.toLowerCase() === key.toLowerCase());
  const file = openFile(/** @type {IniFileId} */ (fileId));
  if (file.get(sec, key) !== undefined && !(await askToConfirm(`${key} already exists there. Replace its value?`)))
    return;
  file.set(sec, key, val);
  updateSaveButton();
  toast(
    known
      ? `Added. “${known.l}” is a built-in setting, so it shows under ${known.c}.`
      : `Added ${key}=${val}. Remember to Save.`,
  );
  render();
}
/**
 * The mod list in server.env (file mode), and the links to the Mods and Schedules pages.
 * @param {HTMLElement} main
 */
function wireEnvModList(main) {
  listen('[data-mdgo]', 'click', () => goToPage(MODS_PAGE));
  listen('[data-scgo]', 'click', () => openSchedulesPage());
  $$('[data-mod]', main).forEach(
    (el) =>
      (el.oninput = () => {
        const a = getModIds();
        a[Number(el.dataset.mod)] = el.value.trim();
        setModIds(a);
      }),
  );
  $$('[data-moddel]', main).forEach(
    (b) =>
      (b.onclick = () => {
        const a = getModIds();
        a.splice(Number(b.dataset.moddel), 1);
        setModIds(a);
        render();
      }),
  );
  $$('[data-modup]', main).forEach(
    (b) =>
      (b.onclick = () => {
        const a = getModIds(),
          i = Number(b.dataset.modup);
        if (i > 0) {
          [a[i - 1], a[i]] = [a[i], a[i - 1]];
          setModIds(a);
          render();
        }
      }),
  );
  listen('[data-modadd]', 'click', async () => {
    const id = await askForText('Steam Workshop mod ID');
    if (id && /^\d+$/.test(id.trim())) {
      const a = getModIds();
      a.push(id.trim());
      setModIds(a);
      render();
    }
  });
}

/**
 * The open files with unsaved changes.
 * @returns {FileId[]}
 */
export function changedFiles() {
  return /** @type {FileId[]} */ (['G', 'M', 'env']).filter((f) => state[f] && state[f].dirty());
}
/** @type {(() => void)[]} what runs whenever the open files change (registered with onFilesChanged) */
const filesChangedListeners = [];
/**
 * Run FN whenever the open server's files change (an edit, an undo, a save, opening a server).
 * @param {() => void} fn
 */
export function onFilesChanged(fn) {
  filesChangedListeners.push(fn);
}
/** Show the number of changed files on the Save button and in the window title. */
export function updateSaveButton() {
  const n = changedFiles().length;
  const b = $must('#save');
  b.disabled = !n;
  b.textContent = n ? `Save (${n} file${n > 1 ? 's' : ''})` : 'Save';
  updateTabTitle();
  noteFileChange();
  $must('#undo').disabled = !canUndo();
  for (const fn of filesChangedListeners) fn();
}
/**
 * Undo the last change to the open files (or redo the last undone one) and show the page again.
 * @param {boolean} redo
 */
export function undoOrRedo(redo) {
  if (!(redo ? redoChange() : undoChange())) {
    toast(redo ? 'Nothing to redo.' : 'Nothing to undo.');
    return;
  }
  render();
  toast(redo ? 'Redone. Ctrl+Z undoes it again.' : `Undone.${canRedo() ? ' Ctrl+Y redoes it.' : ''}`);
}
/** The browser tab's title: ● for unsaved changes, then the open server and its status (from the manager). */
export function updateTabTitle() {
  const dot = changedFiles().length ? '● ' : '',
    status = $('#srvState')?.textContent?.trim();
  const where = state.mode === 'api' && state.server && status ? `${openServerName()} · ${status} – ` : '';
  document.title = `${dot}${where}ARK Server Settings`;
}
/** @type {ReturnType<typeof setTimeout> | undefined} the timer that hides the toast */
let toastTimer;
/**
 * Show a short message at the bottom of the page for a few seconds (longer for an error).
 * @param {string} msg
 * @param {boolean} [err]
 */
export function toast(msg, err) {
  const t = $must('#toast');
  t.textContent = msg;
  t.className = 'toast' + (err ? ' err' : '');
  t.style.display = 'block';
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.style.display = 'none'), err ? 9000 : 4000);
}

/* ---------- the settings pages (one per catalog category) and the advanced pages kept in this file ---------- */

/** The menu icon (icons.js) of each settings page; a category not listed gets the plain page icon. */
/** @type {Record<string, string>} */
const CATEGORY_ICONS = {
  Administration: 'shield',
  Rules: 'gavel',
  'Chat & Notifications': 'bell',
  'HUD & Visuals': 'eye',
  Players: 'user',
  'Wild & Tamed Dinos': 'paw',
  'Taming & Breeding': 'heart',
  Environment: 'leaf',
  Structures: 'home',
  'Engrams & Crafting': 'book',
  'Transfers (Cross-ARK)': 'swap',
  'Genesis & Map-specific': 'map',
};

/** Register the settings pages (one per catalog category) and the advanced pages kept in this file. Called once by startup.js. */
export function initSettingsPages() {
  for (const cat of CATEGORY_ORDER)
    registerPage({
      name: cat,
      icon: CATEGORY_ICONS[cat],
      group: 'settings',
      needsFiles: true,
      settingsLinks: true,
      html: settingsPageHtml,
      badge() {
        const ch =
          state.G || state.M ? CATALOG.filter((c) => c.c === cat && !isDefaultValue(c, readSetting(c))).length : 0;
        const count = CATALOG.filter((c) => c.c === cat && matchesSearch(c)).length;
        return html`<span>${ch ? html`<span class="d">${ch}✎</span> ` : ''}<span class="n">${count}</span></span>`;
      },
    });
  /** @type {[number, string, string, () => Html][]} */
  const advancedPages = [
    [6, 'Stats multipliers', 'bars', statsPageHtml],
    [7, 'Lists & overrides', 'list', listsPageHtml],
    [8, 'Other settings in your files', 'file', otherSettingsPageHtml],
    [9, 'Raw files', 'code', rawFilesPageHtml],
  ];
  for (const [order, name, icon, pageHtml] of advancedPages)
    registerPage({ name, icon, group: 'advanced', order, needsFiles: true, settingsLinks: true, html: pageHtml });
}
