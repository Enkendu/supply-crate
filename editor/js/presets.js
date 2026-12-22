/* ---------- presets and copying settings: from another server or a saved preset into the open server's files ---------- */

import { html } from './html.js';
import { CATALOG, GAME_SECTION, GUS_SECTION, LIST_FAMILIES } from './constants.js';
import { $, $$, $must, PRESETS_PAGE, labelFromKey, openServerName, state } from './state.js';
import { IniFile } from './ini-files.js';
import { registerPage, render } from './pages.js';
import { apiGet, apiPath, apiPost, apiPut, errorMessage } from './api.js';
import { askToConfirm } from './dialog.js';
import { changedFiles, toast, updateSaveButton } from './settings-pages.js';
import { emptyStateHtml, onEnter } from './components.js';
import { downloadPreset, presetFromFile } from './preset-files.js';
/** @import { Html } from './html.js' */

/**
 * One setting of a preset or a copy: its file ('G' or 'M'), section, key and values (one per line).
 * @typedef {object} PresetSetting
 * @property {'G' | 'M'} file
 * @property {string} section
 * @property {string} key
 * @property {string[]} values
 */
/**
 * A saved preset, as the manager lists it.
 * @typedef {object} Preset
 * @property {string} name
 * @property {number} saved  when it was saved (seconds since 1970)
 * @property {string} source  the server it was made from
 * @property {PresetSetting[]} settings
 */
/**
 * Which settings are never copied (from the manager): these keys, these sections, and any key naming a password.
 * @typedef {object} ExcludedRule
 * @property {string[]} keys
 * @property {string[]} sections
 */
/**
 * One change a preset or copy would make: the setting's values now and after.
 * @typedef {object} PresetChange
 * @property {'G' | 'M'} file
 * @property {string} section
 * @property {string} key
 * @property {string[]} now
 * @property {string[]} after
 */
/**
 * The preset a server was switched to in one go (preset-switch.js), and the settings that switch replaced.
 * @typedef {object} ActivePreset
 * @property {string} preset  the preset's name
 * @property {number} switched  when (seconds since 1970)
 * @property {PresetSetting[]} previous  the replaced settings as they were (values [] = the key wasn't set)
 */
/**
 * What GET presets (and the requests that change presets) answer.
 * @typedef {object} PresetsAnswer
 * @property {Preset[]} presets
 * @property {ExcludedRule} excluded
 * @property {Record<string, ActivePreset>} [active]  by server id
 */
/** @typedef {{ G: IniFile | null, M: IniFile | null }} IniPair */

const presetState = {
  /** @type {Preset[] | null} */ presets: null,
  /** @type {ExcludedRule} */ excluded: { keys: [], sections: [] },
  /** @type {Record<string, ActivePreset>} */ active: {},
  error: '',
  loading: false,
  source: '',
  /** @type {PresetChange[] | null} */ changes: null,
  changesFrom: '',
  /** @type {Set<number>} */ ticked: new Set(),
};

/**
 * The sections a preset or copy takes settings from: [file, section] (those the settings pages show).
 * @returns {['G' | 'M', string][]}
 */
export function presetSections() {
  const g = new Set([GUS_SECTION]);
  for (const c of CATALOG) if (c.f.startsWith('G:')) g.add(c.f.slice(2));
  return [...[...g].map((s) => /** @type {['G', string]} */ (['G', s])), ['M', GAME_SECTION]];
}
/**
 * Whether a setting is never copied: it belongs to one server (password, port, name, mods ...).
 * @param {ExcludedRule} rule
 * @param {string} section
 * @param {string} key
 * @returns {boolean}
 */
export function isExcluded(rule, section, key) {
  const k = key.trim().toLowerCase();
  return (
    k.includes('password') ||
    rule.keys.some((x) => x.toLowerCase() === k) ||
    rule.sections.some((x) => x.toLowerCase() === section.trim().toLowerCase())
  );
}
/**
 * Every setting of the files that a preset or copy takes (each key once, with all its lines).
 * @param {IniPair} files
 * @param {ExcludedRule} rule
 * @returns {PresetSetting[]}
 */
export function settingsOf(files, rule) {
  /** @type {PresetSetting[]} */
  const out = [];
  for (const [file, section] of presetSections()) {
    const ini = files[file];
    if (!ini) continue;
    const seen = new Set();
    for (const [key] of ini.entries(section)) {
      if (seen.has(key.toLowerCase()) || isExcluded(rule, section, key)) continue;
      seen.add(key.toLowerCase());
      out.push({ file, section, key, values: ini.getAll(section, key) });
    }
  }
  return out;
}
/**
 * Whether two lists of values mean the same to ARK (True = true, 1.0 = 1).
 * @param {string[]} a
 * @param {string[]} b
 * @returns {boolean}
 */
function sameValues(a, b) {
  if (a.length !== b.length) return false;
  return a.every((x, i) => {
    const p = x.trim(),
      q = b[i].trim();
    if (p.toLowerCase() === q.toLowerCase() && /^(true|false)$/i.test(p)) return true;
    return p === q || (p !== '' && q !== '' && isFinite(Number(p)) && Number(p) === Number(q));
  });
}
/**
 * The changes SETTINGS would make to FILES (settings that are already the same are left out).
 * @param {IniPair} files
 * @param {PresetSetting[]} settings
 * @returns {PresetChange[]}
 */
export function presetChanges(files, settings) {
  /** @type {PresetChange[]} */
  const out = [];
  for (const s of settings) {
    const ini = files[s.file];
    if (!ini) continue;
    const now = ini.getAll(s.section, s.key);
    if (!sameValues(now, s.values)) out.push({ ...s, now, after: s.values });
  }
  return out;
}
/**
 * Make the changes in FILES (in the editor only: nothing is saved).
 * @param {IniPair} files
 * @param {PresetChange[]} changes
 */
export function applyChanges(files, changes) {
  for (const c of changes) {
    const ini = files[c.file];
    if (!ini) continue;
    if (c.after.length === 1) ini.set(c.section, c.key, c.after[0]);
    else ini.setAll(c.section, c.key, c.after);
  }
}

/**
 * A setting's name for people: its label on the settings pages, else made from the key.
 * @param {string} key
 * @returns {string}
 */
export function settingLabel(key) {
  const k = key.toLowerCase();
  const c = CATALOG.find((x) => x.k.toLowerCase() === k);
  if (c) return c.l;
  const fam = Object.keys(LIST_FAMILIES).find((x) => x.toLowerCase() === k);
  return fam ? LIST_FAMILIES[fam] : labelFromKey(key);
}
/**
 * Values in a table cell: the value, "n lines", or "not set".
 * @param {string[]} values
 * @returns {Html}
 */
export function valuesHtml(values) {
  if (!values.length) return html`<span class="help">not set</span>`;
  if (values.length > 1) return html`${values.length} lines`;
  const v = values[0];
  return html`<code>${v.length > 60 ? v.slice(0, 57) + '…' : v}</code>`;
}
/** @returns {IniPair} the open server's files */
export const openIniFiles = () => ({ G: state.G, M: state.M });

/**
 * Keep what the manager answered about presets (the list, the rule, each server's switch).
 * @param {PresetsAnswer} j
 */
export function takePresetsAnswer(j) {
  presetState.presets = j.presets;
  presetState.excluded = j.excluded;
  presetState.active = j.active ?? {};
}

/** @returns {Html} */
function changesHtml() {
  const ch = presetState.changes ?? [];
  let h = html`<h2>Changes from ${presetState.changesFrom}</h2>`;
  if (!ch.length)
    return html`${h}<div class="note">Nothing to change: this server already has the same settings.</div>\n  <div class="toolbar"><button type="button" class="btn" id="psClose">Close</button></div>`;
  h = html`${h}<div class="help mb-6">Untick what you don't want. Applying changes the settings here in the editor; nothing is written until you click <b>Save</b>.</div>\n  <div class="toolbar"><button type="button" class="btn small" id="psAll">Tick all</button><button type="button" class="btn small" id="psNone">Untick all</button></div>`;
  const rows = ch.map(
    (c, i) =>
      html`<tr><td class="shrink"><input type="checkbox" data-pstick="${i}" aria-label="Apply ${settingLabel(c.key)}" ${presetState.ticked.has(i) ? 'checked' : ''}></td><td>${settingLabel(c.key)}<div class="help">${c.file === 'G' ? 'GameUserSettings.ini' : 'Game.ini'} · ${c.key}</div></td><td>${valuesHtml(c.now)}</td><td>${valuesHtml(c.after)}</td></tr>`,
  );
  return html`${h}<table class="bk"><thead><tr><th></th><th class="w">Setting</th><th>Now</th><th>After</th></tr></thead><tbody>${rows}</tbody></table>\n  <div class="toolbar"><button type="button" class="btn primary" id="psApply" ${presetState.ticked.size ? '' : 'disabled'}>Apply ${presetState.ticked.size} change${presetState.ticked.size === 1 ? '' : 's'}</button><button type="button" class="btn" id="psClose">Cancel</button></div>`;
}
/** @returns {boolean} whether the saved presets have been loaded */
export const presetsLoaded = () => presetState.presets !== null;
/** @returns {Preset[]} the saved presets as last loaded */
export function savedPresets() {
  return presetState.presets ?? [];
}
/**
 * The open server's switch record (preset-switch.js), if it has one.
 * @returns {ActivePreset | null}
 */
export function switchRecord() {
  return presetState.active[state.server ?? ''] ?? null;
}
/**
 * The preset the open server was switched to, while its settings are still the preset's (null once any of them is
 * changed, here in the editor or by hand in the files).
 * @returns {Preset | null}
 */
export function activePreset() {
  const rec = switchRecord();
  const p = rec && presetState.presets?.find((x) => x.name === rec.preset);
  return p && !presetChanges(openIniFiles(), p.settings).length ? p : null;
}
/** @returns {Html} */
function presetListHtml() {
  if (presetState.error)
    return html`<div class="note warn">${presetState.error}</div><div class="toolbar"><button type="button" class="btn" id="psRetry">Try again</button></div>`;
  if (!presetState.presets) return html`<div class="help">Loading…</div>`;
  if (!presetState.presets.length) return html`<div class="help">No presets yet.</div>`;
  const rows = presetState.presets.map(
    (p, i) =>
      html`<tr><td class="nm">${p.name}${activePreset()?.name === p.name ? html` <span class="tag uns">active</span>` : ''}</td><td>${p.source ? html`from ${p.source}` : ''}<div class="help">${new Date(p.saved * 1000).toLocaleString()} · ${p.settings.length} settings</div></td><td class="a"><button type="button" class="btn small" data-psshow="${i}">Show the changes</button> <button type="button" class="btn small" data-psexport="${i}" title="Download this preset as a file to keep or share">Export</button> <button type="button" class="btn small" data-psdel="${i}">Delete</button></td></tr>`,
  );
  return html`<table class="bk"><thead><tr><th>Preset</th><th class="w">Made from</th><th></th></tr></thead><tbody>${rows}</tbody></table>`;
}
/** @returns {Html} */
function presetsPageHtml() {
  if (!state.G && !state.M) return emptyStateHtml('No server selected.', 'layers');
  let h = html`<h2 class="mt-4">Presets and copying settings</h2>\n  <div class="note">Copy settings from another server, or keep this server's settings as a preset to use on any server later. You see every change first, and nothing is written until you click <b>Save</b>.\n  Passwords, ports, the server name, mods, RCON and cluster settings are never copied, and neither is server.env (launch options, the session name).</div>`;
  if (presetState.changes) return html`${h}${changesHtml()}`;
  const others = state.servers.filter((s) => s.id !== state.server);
  h = html`${h}<h2>Copy from another server</h2>`;
  h = others.length
    ? html`${h}<div class="toolbar"><select class="btn" id="psSource" aria-label="Server to copy from">${others.map((s) => html`<option value="${s.id}" ${s.id === presetState.source ? 'selected' : ''}>${s.name}</option>`)}</select><button type="button" class="btn" id="psCopy">Show the changes</button></div>`
    : html`${h}<div class="help">There's no other server to copy from.</div>`;
  h = html`${h}<h2>Presets</h2>${presetListHtml()}\n  <div class="toolbar"><input type="text" id="psName" aria-label="Preset name" placeholder="Name for a new preset, e.g. Relaxed PvE" maxlength="60" autocomplete="off"><button type="button" class="btn" id="psSave">Save this server's settings as a preset</button><button type="button" class="btn" id="psImport" title="Add a preset from a file exported here or on another Supply Crate">Import a preset file…</button><input type="file" id="psImportFile" accept=".json,application/json" hidden></div>`;
  if (changedFiles().length)
    h = html`${h}<div class="help">The preset takes the settings as they are here now, including changes you haven't saved yet.</div>`;
  return h;
}

/** Fetch the presets (and the rule for what is never copied) from the manager, once: saving and deleting
 * update the list from their answers. After a failure it waits for Try again. */
async function loadPresets() {
  if (presetState.presets || presetState.loading || presetState.error) return;
  presetState.loading = true;
  try {
    takePresetsAnswer(await apiGet(apiPath('presets')));
    presetState.error = '';
  } catch (err) {
    presetState.error = "Couldn't load the presets: " + errorMessage(err);
  }
  presetState.loading = false;
  if (state.cat === PRESETS_PAGE) render();
  else updateSaveButton(); // tells preset-switch.js to show the active preset
}
/**
 * Show the changes SETTINGS would make to the open server, all ticked.
 * @param {PresetSetting[]} settings
 * @param {string} from  where they come from, for the heading
 */
function showChanges(settings, from) {
  presetState.changes = presetChanges(openIniFiles(), settings);
  presetState.changesFrom = from;
  presetState.ticked = new Set(presetState.changes.map((_, i) => i));
  render();
}
/** Show what copying the chosen server's settings would change. */
async function copyFromServer() {
  const sid = $must('#psSource').value;
  presetState.source = sid;
  try {
    const j = await apiGet(apiPath('servers', sid, 'files'));
    const files = {
      G: j.files.G != null ? new IniFile(j.files.G) : null,
      M: j.files.M != null ? new IniFile(j.files.M) : null,
    };
    showChanges(settingsOf(files, presetState.excluded), state.servers.find((s) => s.id === sid)?.name || sid);
  } catch (err) {
    toast("Couldn't read that server's settings: " + errorMessage(err), true);
  }
}
/** Save the open server's settings as a preset under the typed name. */
async function savePreset() {
  const name = $must('#psName').value.trim();
  if (!name) {
    toast('Type a name for the preset first.', true);
    $must('#psName').focus();
    return;
  }
  if (!(await okToReplace(name))) return;
  const source = openServerName();
  try {
    const j = await apiPut(apiPath('presets'), {
      name,
      source,
      settings: settingsOf(openIniFiles(), presetState.excluded),
    });
    takePresetsAnswer(j);
    toast(`Saved the preset ${j.preset.name} (${j.preset.settings.length} settings).`);
    render();
  } catch (err) {
    toast("Couldn't save the preset: " + errorMessage(err), true);
  }
}
/**
 * Whether a preset called NAME may be saved: yes when there is none of that name (any case), else ask.
 * @param {string} name
 * @returns {Promise<boolean>}
 */
async function okToReplace(name) {
  const k = name.trim().toLowerCase();
  if (!presetState.presets?.some((p) => p.name.toLowerCase() === k)) return true;
  return askToConfirm(`There's already a preset called ${name.trim()}. Replace it?`, { ok: 'Replace' });
}
/**
 * Add the preset in a file the user picked (asking before replacing one of the same name). The manager checks it
 * as any preset and leaves out what is never copied; the message says how many settings that was.
 * @param {File} file
 */
async function importPreset(file) {
  let p;
  try {
    p = presetFromFile(await file.text());
  } catch (err) {
    toast(`Couldn't import ${file.name}: ${errorMessage(err)}`, true);
    return;
  }
  if (!(await okToReplace(p.name))) return;
  try {
    const j = await apiPut(apiPath('presets'), p);
    takePresetsAnswer(j);
    const left = p.settings.length - j.preset.settings.length;
    toast(
      `Imported the preset ${j.preset.name} (${j.preset.settings.length} settings).` +
        (left > 0 ? ` ${left} left out: passwords, ports and the like are never part of a preset.` : ''),
    );
    render();
  } catch (err) {
    toast(`Couldn't import ${file.name}: ${errorMessage(err)}`, true);
  }
}
/**
 * Delete a preset after asking.
 * @param {Preset} p
 */
async function deletePreset(p) {
  if (!(await askToConfirm(`Delete the preset ${p.name}?`, { ok: 'Delete' }))) return;
  try {
    takePresetsAnswer(await apiPost(apiPath('presets', 'delete'), { name: p.name }));
    render();
  } catch (err) {
    toast("Couldn't delete the preset: " + errorMessage(err), true);
  }
}
/** Apply the ticked changes in the editor. */
function applyTicked() {
  const picked = (presetState.changes ?? []).filter((_, i) => presetState.ticked.has(i));
  applyChanges(openIniFiles(), picked);
  presetState.changes = null;
  updateSaveButton();
  render();
  toast(
    `Changed ${picked.length} setting${picked.length === 1 ? '' : 's'}. Check them, then click Save to write them.`,
  );
}
function wirePresetsPage() {
  /**
   * @param {string} sel
   * @param {() => unknown} fn
   */
  const on = (sel, fn) => {
    const el = $(sel);
    if (el) el.onclick = fn;
  };
  on('#psRetry', () => {
    presetState.error = '';
    loadPresets();
  });
  on('#psCopy', copyFromServer);
  on('#psSave', savePreset);
  on('#psApply', applyTicked);
  on('#psAll', () => {
    presetState.ticked = new Set((presetState.changes ?? []).map((_, i) => i));
    render();
  });
  on('#psNone', () => {
    presetState.ticked = new Set();
    render();
  });
  on('#psClose', () => {
    presetState.changes = null;
    render();
  });
  onEnter('#psName', savePreset);
  const presets = presetState.presets ?? [];
  for (const b of $$('[data-psshow]')) {
    const p = presets[Number(b.dataset.psshow)];
    b.onclick = () => showChanges(p.settings, `the preset ${p.name}`);
  }
  for (const b of $$('[data-psdel]')) b.onclick = () => deletePreset(presets[Number(b.dataset.psdel)]);
  for (const b of $$('[data-psexport]')) b.onclick = () => downloadPreset(presets[Number(b.dataset.psexport)]);
  on('#psImport', () => $must('#psImportFile').click());
  const pick = /** @type {HTMLInputElement | null} */ ($('#psImportFile'));
  if (pick)
    pick.onchange = () => {
      const file = pick.files?.[0];
      pick.value = '';
      if (file) importPreset(file);
    };
  for (const c of $$('[data-pstick]'))
    c.onchange = () => {
      const i = Number(c.dataset.pstick);
      if (c.checked) presetState.ticked.add(i);
      else presetState.ticked.delete(i);
      const b = $must('#psApply');
      const n = presetState.ticked.size;
      b.disabled = !n;
      b.textContent = `Apply ${n} change${n === 1 ? '' : 's'}`;
    };
}

/** Register the Presets page. Called once by startup.js. */
export function initPresets() {
  registerPage({
    name: PRESETS_PAGE,
    icon: 'layers',
    group: 'server',
    order: 5.5,
    available: () => state.mode === 'api' && state.server,
    serverOpened: () => {
      presetState.changes = null;
      loadPresets(); // once: the header's Presets button shows the server's active preset (preset-switch.js)
    },
    html: presetsPageHtml,
    wire: wirePresetsPage,
    load: loadPresets,
  });
}
