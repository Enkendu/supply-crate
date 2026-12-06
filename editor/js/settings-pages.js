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
} from './state.js';
import { goToPage, wirePageLinks } from './components.js';
import { PAGES, registerPage, render, renderNav } from './pages.js';
import { askForText, askToConfirm } from './dialog.js';
import { launchLineAdminNotes, launchLineLiveNote } from './launch-line.js';
import { loadModsIfNeeded, modsSummaryHtml } from './mods.js';
import { openSchedulesPage, schedulesAdminRowHtml } from './schedules.js';

/** @import { FileId } from './state.js' */
/** @import { Html } from './html.js' */

function matchesSearch(c) {
  if (!state.q) return true;
  const q = state.q.toLowerCase();
  return c.l.toLowerCase().includes(q) || c.k.toLowerCase().includes(q) || c.h?.toLowerCase().includes(q);
}

function controlHtml(id, t, v, c, disabled, label) {
  const dis = disabled ? 'disabled' : '';
  const unset = v === undefined,
    shown = unset ? (c?.d ?? '') : v;
  if (t === 'b')
    return html`<label class="sw"><input type="checkbox" data-id="${id}" data-t="b" aria-label="${label}" ${isTruthy(shown) ? 'checked' : ''} ${dis}><span></span></label><span class="help ${unset ? 'unset' : ''}">${isTruthy(shown) ? 'On' : 'Off'}</span>`;
  if (t === 'n' || t === 'i') {
    const has = c && c.mn !== '' && c.mx !== '';
    const num = shown === '' ? '' : formatNumber(shown);
    const step = t === 'i' ? c?.st || 1 : Number(c?.mx) > 100 && Number(c?.st) > 0.1 ? c.st : 0.1;
    const slider = has
      ? html`<input type="range" data-id="${id}" data-t="${t}" aria-label="${label} (slider)" min="${c.mn}" max="${c.mx}" step="${step}" value="${num === '' ? c.mn : Math.min(Math.max(Number(num), Number(c.mn)), Number(c.mx))}" ${dis}>`
      : '';
    return html`${slider}<input type="number" class="${unset ? 'unset' : ''}" data-id="${id}" data-t="${t}" aria-label="${label}" step="${t === 'i' ? 1 : 0.1}" value="${num}" ${dis}>`;
  }
  return html`<input type="${t === 'p' ? 'password' : 'text'}" class="${unset ? 'unset' : ''}" data-id="${id}" data-t="${t}" aria-label="${label}" value="${shown}" ${dis} ${t === 'p' ? html`autocomplete="off"` : ''}>${t === 'p' ? html`<button type="button" class="btn small" data-peek="${id}">Show</button>` : ''}`;
}

function settingRowHtml(c) {
  const v = readSetting(c),
    changed = !isDefaultValue(c, v);
  const envKey = ENV_OVERRIDES[c.k.toLowerCase()],
    envOn = envKey && state.env;
  const edited = v !== originalSetting(c);
  const tags = html`${edited ? html`<span class="tag uns">unsaved</span>` : ''}${v === undefined ? html`<span class="tag def">default</span>` : ''}${envOn ? html`<span class="tag env">server.env wins</span>` : ''}`;
  const help = c.h && !envOn ? html`<div class="help">${c.h}</div>` : '';
  const envHelp = envOn
    ? html`<div class="help">Set at the top of this page (server.env) — that value is what the server uses.</div>`
    : '';
  const reset =
    v !== undefined
      ? html`<button type="button" class="btn small" data-reset="${c.k}" title="Remove from file and use the game default">Use default</button>`
      : '';
  return html`<div class="row ${changed ? 'changed' : ''} ${edited ? 'edited' : ''}">\n    <div><div class="lab">${c.l}${tags}</div><div class="key">${c.k} · ${settingFilesLabel(c)}${c.d !== '' ? ` · default ${c.d}` : ''}</div>${help}${envHelp}</div>\n    <div class="ctl">${controlHtml('c:' + c.k, c.t, v, c, false, c.l)}</div>\n    <div class="acts">${reset}</div>\n  </div>`;
}

/**
 * The launch options in server.env (ARK_EXTRA_OPTS), one per entry.
 * @returns {string[]}
 */
export function launchOptionTokens() {
  return (state.env?.get('ARK_EXTRA_OPTS') || '').trim().split(/\s+/).filter(Boolean);
}
function parseLaunchOptions() {
  const toks = launchOptionTokens(),
    flags = new Set(),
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
function writeLaunchOptions(p) {
  const toks = [...LAUNCH_FLAGS.map(([f]) => f).filter((f) => p.flags.has(f))];
  if (p.event) toks.push('-ActiveEvent=' + p.event);
  toks.push(...p.other);
  state.env.set('ARK_EXTRA_OPTS', toks.join(' '));
}
function launchOptionsHtml() {
  const p = parseLaunchOptions(),
    be = isTruthy(state.env.get('DISABLE_BATTLEYE') || 'false');
  const sw = (attr, on, label) =>
    html`<label class="sw"><input type="checkbox" ${attr} aria-label="${label}" ${on ? 'checked' : ''}><span></span></label><span class="help">${on ? 'On' : 'Off'}</span>`;
  let h = html`<h2>Launch options (server.env)</h2><div class="note">Switches passed to the server when it starts. They apply after a Restart.${state.mode === 'api' ? html` See the whole command line under <a href="#" data-golaunch>Launch line</a>.` : ''}</div>`;
  h = html`${h}<div id="llLive">${launchLineLiveNote()}</div>`;
  h = html`${h}<div class="row"><div><div class="lab">Disable BattlEye anti-cheat</div><div class="key">DISABLE_BATTLEYE</div></div><div class="ctl">${sw(html`data-be`, be, 'Disable BattlEye anti-cheat')}</div><div></div></div>`;
  const evs = [...ACTIVE_EVENTS];
  if (p.event && !evs.some(([v]) => v.toLowerCase() === p.event.toLowerCase())) evs.push([p.event, p.event]);
  const eventOption = ([v, l]) =>
    html`<option value="${v}" ${v.toLowerCase() === p.event.toLowerCase() ? 'selected' : ''}>${l}</option>`;
  h = html`${h}<div class="row"><div><div class="lab">Active event</div><div class="key">-ActiveEvent</div><div class="help">Seasonal decorations, dinos and loot</div></div><div class="ctl"><select class="btn" data-event aria-label="Active event">${evs.map(eventOption)}</select></div><div></div></div>`;
  for (const [f, l, hl] of LAUNCH_FLAGS) {
    h = html`${h}<div class="row"><div><div class="lab">${l}</div><div class="key">${f}</div>${hl ? html`<div class="help">${hl}</div>` : ''}</div><div class="ctl">${sw(html`data-flag="${f}"`, p.flags.has(f), l)}</div><div></div></div>`;
  }
  h = html`${h}<div class="row"><div><div class="lab">Other launch options</div><div class="key">ARK_EXTRA_OPTS</div><div class="help">Anything else, separated by spaces, e.g. <code>-clusterid=mycluster</code></div></div><div class="ctl"><input type="text" data-otherlaunch aria-label="Other launch options" value="${p.other.join(' ')}" spellcheck="false"></div><div></div></div>`;
  return h;
}
function serverEnvHtml() {
  if (!state.env) return html``;
  let h = html`<h2>Launch settings (server.env)</h2><div class="note">These are passed on the command line and override the same settings in the INI files.</div>`;
  for (const [k, l, t] of ENV_FIELDS) {
    const v = state.env.get(k) ?? '';
    if (t === 'mods' && state.mode === 'api') {
      h = html`${h}<div class="row"><div><div class="lab">${l}</div><div class="key">${k}</div><div class="help">Names, pictures and updates from the Steam Workshop are on the Mods page.</div></div><div class="ctl" style="flex-direction:column;align-items:flex-start;gap:8px"><div id="modSummary">${modsSummaryHtml()}</div><button type="button" class="btn small" data-mdgo>Manage mods…</button></div><div></div></div>`;
      loadModsIfNeeded();
    } else if (t === 'mods') {
      const ids = v
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      const modRow = (id, i) =>
        html`<div class="m"><input type="text" value="${id}" data-mod="${i}" aria-label="Mod ID ${i + 1}"><button type="button" class="btn small" data-modup="${i}" title="Move up" aria-label="Move up">↑</button><button type="button" class="btn small" data-moddel="${i}" title="Remove" aria-label="Remove">✕</button></div>`;
      h = html`${h}<div class="row"><div><div class="lab">${l}</div><div class="key">${k}</div><div class="help">First in the list loads first. Find IDs in the Steam Workshop URL.</div></div><div class="ctl"><div class="modlist">${ids.map(modRow)}<div><button type="button" class="btn small" data-modadd>+ Add mod</button></div></div></div><div></div></div>`;
    } else
      h = html`${h}<div class="row"><div><div class="lab">${l}</div><div class="key">${k}</div></div><div class="ctl">${controlHtml('e:' + k, t, v, null, false, l)}</div><div></div></div>`;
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
  if (!state.q && state.cat === 'Administration' && state.warnings?.length)
    h = html`${h}${state.warnings.map((w) => html`<div class="note warn">${w}</div>`)}`;
  if (!state.q && state.cat === 'Administration' && state.mode === 'api')
    h = html`${h}${launchLineAdminNotes()}${schedulesAdminRowHtml()}`;
  if (!state.q && state.cat === 'Administration') h = html`${h}${serverEnvHtml()}`;
  if (!state.q && state.cat === 'Engrams & Crafting')
    h = html`${h}<div class="note">Item recipes are changed on the <a href="#" data-crgo>Crafting costs</a> page, single items’ stack sizes on the <a href="#" data-stgo>Stack sizes</a> page, and single engrams’ levels and costs on the <a href="#" data-engo>Engrams</a> page.</div>`;
  if (state.q) {
    for (const cat of CATEGORY_ORDER) {
      const l = list.filter((c) => c.c === cat);
      if (l.length) h = html`${h}<h2>${cat}</h2>${l.map(settingRowHtml)}`;
    }
  } else h = html`${h}${list.map(settingRowHtml)}`;
  if (!list.length) h = html`${h}<div class="empty">No settings match.</div>`;
  return h;
}
function settingsToolbarHtml() {
  return html`<div class="toolbar"><input type="search" id="q" placeholder="Search all settings (name or INI key)…" value="${state.q}"><label><input type="checkbox" id="onlyChanged" ${state.onlyChanged ? 'checked' : ''}> Only changed from default</label></div><div class="help" style="margin:-4px 0 12px">Gold rows differ from the game default. A blue edge marks unsaved edits. Settings take effect ${state.mode === 'api' ? html`after you click <b>Restart</b>` : html`after <code>./stop.sh</code> then <code>./start.sh</code>`}.</div>`;
}

function statsPageHtml() {
  let h = html`<div class="note">Multipliers for each stat (Game.ini). 1 = default. Leave blank to use the game default.</div><div class="statwrap"><table class="stats"><tr><th></th>${STAT_NAMES.map((n) => html`<th>${n}</th>`)}</tr>`;
  for (const [key, label] of STAT_ROWS) {
    h = html`${h}<tr><td style="white-space:nowrap">${label}<div class="key">${key}</div></td>`;
    for (let i = 0; i < 12; i++) {
      const v = state.M?.get(GAME_SECTION, `${key}[${i}]`);
      h = html`${h}<td><input type="number" step="0.1" class="${v !== undefined ? 'set' : ''}" data-stat="${key}" data-i="${i}" aria-label="${label}: ${STAT_NAMES[i]}" value="${v !== undefined ? formatNumber(v) : ''}" placeholder="1"></td>`;
    }
    h = html`${h}</tr>`;
  }
  return html`${h}</table></div>`;
}

function listsPageHtml() {
  let h = html`<div class="note">Settings that repeat once per entry (Game.ini). One entry per line, exactly as ARK expects. Blank lines are dropped. Crafting costs, stack sizes, engrams, loot and spawns are easier to change on the <a href="#" data-crgo>Crafting costs</a>, <a href="#" data-stgo>Stack sizes</a>, <a href="#" data-engo>Engrams</a>, <a href="#" data-ltgo>Loot crates</a> and <a href="#" data-dsgo>Dino spawns</a> pages.</div>`;
  const present = new Set((state.M?.entries(GAME_SECTION) || []).map(([k]) => k.replace(/\[\d+\]$/, '')));
  const shown = Object.keys(LIST_FAMILIES).filter((k) => present.has(k) || state.extraFams.has(k));
  for (const k of shown) {
    const vals = state.M.getAll(GAME_SECTION, k).filter((v) => v !== '');
    h = html`${h}<div class="fam"><div class="h"><div><b>${LIST_FAMILIES[k]}</b> <span class="key">${k} · ${vals.length} entr${vals.length === 1 ? 'y' : 'ies'}</span></div><button type="button" class="btn small" data-famdel="${k}" title="${vals.length ? 'Delete every entry in this list' : 'Remove this empty box'}">${vals.length ? 'Delete list' : 'Remove'}</button></div><textarea rows="${Math.min(14, Math.max(3, vals.length + 1))}" data-fam="${k}" aria-label="${LIST_FAMILIES[k]}" spellcheck="false" wrap="off">${vals.join('\n')}</textarea></div>`;
  }
  const missing = Object.keys(LIST_FAMILIES).filter((k) => !present.has(k) && !state.extraFams.has(k));
  h = html`${h}<div class="fam"><div class="h"><b>Add a list</b></div><div class="ctl"><select id="famAdd" class="btn" aria-label="List to add">${missing.map((k) => html`<option value="${k}">${LIST_FAMILIES[k]} (${k})</option>`)}</select><button type="button" class="btn" id="famAddBtn">Add</button></div></div>`;
  return h;
}

function otherFileEntries() {
  const out = [];
  const fam = new Set(Object.keys(LIST_FAMILIES).map((k) => k.toLowerCase()));
  const stat = new Set(STAT_ROWS.map((r) => r[0].toLowerCase()));
  for (const f of ['G', 'M']) {
    if (!state[f]) continue;
    for (const sec of state[f].sections()) {
      const sl = sec.toLowerCase();
      if (CLIENT_SECTIONS.includes(sl)) continue;
      const seen = new Set();
      for (const [k, v] of state[f].entries(sec)) {
        const base = k.replace(/\[\d+\]$/, '').toLowerCase();
        if (fam.has(base) || stat.has(base)) continue;
        const known =
          KNOWN_KEYS.has(k.toLowerCase()) &&
          (sl === GUS_SECTION.toLowerCase() ||
            sl === GAME_SECTION ||
            sl === 'sessionsettings' ||
            sl === 'messageoftheday' ||
            sl === '/script/engine.gamesession');
        if (known || seen.has(k.toLowerCase())) continue;
        seen.add(k.toLowerCase());
        out.push({ f, sec, k, v });
      }
    }
  }
  return out;
}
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
    h = html`${h}<div class="row"><div><div class="lab">${labelFromKey(e.k)}</div><div class="key">${e.k}</div></div><div class="ctl">${controlHtml('o:' + i, t, e.v, null, false, labelFromKey(e.k))}</div><div class="acts"><button type="button" class="btn small" data-odel="${i}" title="Remove this line">Remove</button></div></div>`;
  });
  if (!list.length) h = html`${h}<div class="empty">Nothing extra found.</div>`;
  h = html`${h}<h2>Add a custom setting</h2><div class="fam"><div class="help" style="margin-bottom:8px">For anything not listed in the editor, such as a mod’s settings or a rare ARK option. Check the exact spelling in the mod’s or ARK’s documentation.</div>\n    <div class="ctl" style="flex-wrap:wrap">\n      <select class="btn" id="cfWhere" aria-label="File and section">\n        <option value="G|ServerSettings">GameUserSettings.ini — [ServerSettings]</option>\n        <option value="M|${GAME_SECTION}">Game.ini — [${GAME_SECTION}]</option>\n        <option value="G|">GameUserSettings.ini — other section…</option>\n        <option value="M|">Game.ini — other section…</option>\n      </select>\n      <input type="text" id="cfSec" aria-label="Section name" placeholder="Section name, e.g. StructuresPlus" style="width:220px" hidden>\n      <input type="text" id="cfKey" aria-label="Setting name" placeholder="Setting name" style="width:240px" spellcheck="false">\n      <input type="text" id="cfVal" aria-label="Value" placeholder="Value" style="width:160px" spellcheck="false">\n      <button type="button" class="btn" id="cfAdd">Add</button>\n    </div></div>`;
  return h;
}
function rawFilesPageHtml() {
  let h = html`<div class="note warn">Direct text editing. Click “Apply text” to load your edits back into the editor.</div>`;
  for (const f of ['G', 'M', 'env'])
    if (state[f]) {
      h = html`${h}<div class="fam"><div class="h"><b>${state.names[f]}</b><button type="button" class="btn small" data-rawapply="${f}">Apply text</button></div><textarea rows="18" data-raw="${f}" aria-label="${state.names[f]}" spellcheck="false">${state[f].text()}</textarea></div>`;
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

let navRefreshTimer;
function applyControlValue(id, t, raw) {
  let v = raw;
  if (t === 'b') v = raw ? 'True' : 'False';
  else if (t === 'n' || t === 'i') {
    if (raw === '' || raw == null) return;
    v = t === 'i' ? String(Math.round(Number(raw))) : formatArkFloat(raw);
  }
  const [kind, key] = [id.slice(0, 1), id.slice(2)];
  if (kind === 'c')
    writeSetting(
      CATALOG.find((c) => c.k === key),
      v,
    );
  else if (kind === 'e') state.env.set(key, v);
  else if (kind === 'o') {
    const e = otherFileEntries()[Number(key)];
    setKeepingOriginalText(e.f, e.sec, e.k, v);
  }
}

/** Wire every control of the settings pages (and their links to other pages). */
export function wireSettingsPage() {
  for (const p of PAGES) if (p.link) wirePageLinks(`[data-${p.link}]`, p.name);
  const main = $('#main');
  const q = $('#q');
  if (q) {
    q.oninput = () => {
      state.q = q.value;
      const pos = q.selectionStart;
      render();
      const n = $('#q');
      n.focus();
      n.setSelectionRange(pos, pos);
    };
  }
  const oc = $('#onlyChanged');
  if (oc)
    oc.onchange = () => {
      state.onlyChanged = oc.checked;
      render();
    };
  $$('[data-id]', main).forEach((el) => {
    const id = el.dataset.id,
      t = el.dataset.t;
    const ev =
      el.type === 'range' || el.type === 'number' || el.type === 'text' || el.type === 'password' ? 'input' : 'change';
    el.addEventListener(ev, () => {
      const val = el.type === 'checkbox' ? el.checked : el.value;
      if (el.type === 'range') {
        const n = $('input[type=number]', el.parentElement);
        if (n) {
          n.value = formatNumber(val);
          n.classList.remove('unset');
        }
      }
      if (el.type === 'number') {
        const r = $('input[type=range]', el.parentElement);
        if (r && el.value !== '') r.value = el.value;
        el.classList.remove('unset');
      }
      if (el.type === 'checkbox') {
        const lbl = $('.help', el.closest('.ctl'));
        if (lbl) {
          lbl.textContent = el.checked ? 'On' : 'Off';
          lbl.classList.remove('unset');
        }
      }
      applyControlValue(id, t, val);
      const row = el.closest('.row');
      if (row && id.startsWith('c:')) {
        const c = CATALOG.find((x) => x.k === id.slice(2));
        row.classList.toggle('changed', !isDefaultValue(c, readSetting(c)));
        row.classList.toggle('edited', readSetting(c) !== originalSetting(c));
      }
      updateSaveButton();
      clearTimeout(navRefreshTimer);
      navRefreshTimer = setTimeout(renderNav, 250);
    });
  });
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
        clearSetting(CATALOG.find((c) => c.k === b.dataset.reset));
        render();
      }),
  );
  $$('[data-odel]', main).forEach(
    (b) =>
      (b.onclick = () => {
        const e = otherFileEntries()[Number(b.dataset.odel)];
        state[e.f].remove(e.sec, e.k);
        render();
      }),
  );
  $$('[data-stat]', main).forEach(
    (el) =>
      (el.oninput = () => {
        const k = `${el.dataset.stat}[${el.dataset.i}]`;
        if (el.value === '') state.M.remove(GAME_SECTION, k);
        else setKeepingOriginalText('M', GAME_SECTION, k, formatArkFloat(el.value));
        el.classList.toggle('set', el.value !== '');
        updateSaveButton();
      }),
  );
  $$('[data-fam]', main).forEach(
    (el) =>
      (el.oninput = () => {
        state.M.setAll(
          GAME_SECTION,
          el.dataset.fam,
          el.value
            .split('\n')
            .map((s) => s.trim())
            .filter(Boolean),
        );
        updateSaveButton();
      }),
  );
  $$('[data-famdel]', main).forEach(
    (b) =>
      (b.onclick = async () => {
        const k = b.dataset.famdel,
          n = state.M.getAll(GAME_SECTION, k).length;
        if (
          n &&
          !(await askToConfirm(`Delete all ${n} entries in “${LIST_FAMILIES[k]}”? (You can still undo by not saving.)`))
        )
          return;
        state.M.setAll(GAME_SECTION, k, []);
        state.extraFams.delete(k);
        render();
      }),
  );
  const fa = $('#famAddBtn');
  if (fa)
    fa.onclick = () => {
      const k = $('#famAdd').value;
      if (k) {
        state.extraFams.add(k);
        render();
      }
    };
  $$('[data-rawapply]', main).forEach(
    (b) =>
      (b.onclick = () => {
        const f = b.dataset.rawapply,
          ta = $(`[data-raw="${f}"]`, main);
        const orig = state[f].orig;
        state[f] = f === 'env' ? new EnvFile(ta.value) : new IniFile(ta.value);
        state[f].orig = orig;
        toast('Text applied.');
        render();
      }),
  );
  // launch options
  const be = $('[data-be]', main);
  if (be)
    be.onchange = () => {
      state.env.set('DISABLE_BATTLEYE', be.checked ? 'true' : 'false');
      render();
    };
  const evSel = $('[data-event]', main);
  if (evSel)
    evSel.onchange = () => {
      const p = parseLaunchOptions();
      p.event = evSel.value;
      writeLaunchOptions(p);
      updateSaveButton();
    };
  $$('[data-flag]', main).forEach(
    (el) =>
      (el.onchange = () => {
        const p = parseLaunchOptions();
        if (el.checked) p.flags.add(el.dataset.flag);
        else p.flags.delete(el.dataset.flag);
        writeLaunchOptions(p);
        render();
      }),
  );
  const ol = $('[data-otherlaunch]', main);
  if (ol)
    ol.oninput = () => {
      const p = parseLaunchOptions();
      p.other = ol.value
        .trim()
        .split(/\s+/)
        .filter(Boolean)
        .filter(
          (tk) => !/^-ActiveEvent=/i.test(tk) && !LAUNCH_FLAGS.some(([f]) => f.toLowerCase() === tk.toLowerCase()),
        );
      writeLaunchOptions(p);
      updateSaveButton();
      const n = $('#llLive');
      if (n) setHtml(n, launchLineLiveNote());
    };
  // custom setting
  const cw = $('#cfWhere');
  if (cw) {
    cw.onchange = () => {
      $('#cfSec').hidden = !cw.value.endsWith('|');
    };
    $('#cfAdd').onclick = async () => {
      const [f, secFixed] = cw.value.split('|');
      const sec = secFixed || $('#cfSec').value.trim();
      const key = $('#cfKey').value.trim();
      const val = $('#cfVal').value.trim();
      if (!sec) {
        toast('Enter a section name.', true);
        return;
      }
      if (!/^[A-Za-z0-9_]+(\[\d+\])?$/.test(key)) {
        toast('Setting names use letters, numbers and _ only (e.g. MySettingName).', true);
        return;
      }
      const known = CATALOG.find((c) => c.k.toLowerCase() === key.toLowerCase());
      if (
        state[f].get(sec, key) !== undefined &&
        !(await askToConfirm(`${key} already exists there. Replace its value?`))
      )
        return;
      state[f].set(sec, key, val);
      updateSaveButton();
      toast(
        known
          ? `Added. “${known.l}” is a built-in setting, so it shows under ${known.c}.`
          : `Added ${key}=${val}. Remember to Save.`,
      );
      render();
    };
  }
  // mods
  const mg = $('[data-mdgo]', main);
  if (mg) mg.onclick = () => goToPage(MODS_PAGE);
  const sg = $('[data-scgo]', main);
  if (sg) sg.onclick = openSchedulesPage;
  const modsGet = () =>
    (state.env.get('GAME_MOD_IDS') || '')
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
  const modsSet = (a) => {
    state.env.set('GAME_MOD_IDS', a.filter(Boolean).join(','));
  };
  $$('[data-mod]', main).forEach(
    (el) =>
      (el.oninput = () => {
        const a = modsGet();
        a[Number(el.dataset.mod)] = el.value.trim();
        modsSet(a);
        updateSaveButton();
      }),
  );
  $$('[data-moddel]', main).forEach(
    (b) =>
      (b.onclick = () => {
        const a = modsGet();
        a.splice(Number(b.dataset.moddel), 1);
        modsSet(a);
        render();
      }),
  );
  $$('[data-modup]', main).forEach(
    (b) =>
      (b.onclick = () => {
        const a = modsGet(),
          i = Number(b.dataset.modup);
        if (i > 0) {
          [a[i - 1], a[i]] = [a[i], a[i - 1]];
          modsSet(a);
          render();
        }
      }),
  );
  const ma = $('[data-modadd]', main);
  if (ma)
    ma.onclick = async () => {
      const id = await askForText('Steam Workshop mod ID');
      if (id && /^\d+$/.test(id.trim())) {
        const a = modsGet();
        a.push(id.trim());
        modsSet(a);
        render();
      }
    };
}

/**
 * The open files with unsaved changes.
 * @returns {FileId[]}
 */
export function changedFiles() {
  return /** @type {FileId[]} */ (['G', 'M', 'env']).filter((f) => state[f] && state[f].dirty());
}
/** Show the number of changed files on the Save button and in the window title. */
export function updateSaveButton() {
  const n = changedFiles().length;
  const b = $('#save');
  b.disabled = !n;
  b.textContent = n ? `Save (${n} file${n > 1 ? 's' : ''})` : 'Save';
  document.title = (n ? '● ' : '') + 'ARK Server Settings';
}
/** The timer that hides the toast. */
let toastTimer;
/**
 * Show a short message at the bottom of the page for a few seconds (longer for an error).
 * @param {string} msg
 * @param {boolean} [err]
 */
export function toast(msg, err) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'toast' + (err ? ' err' : '');
  t.style.display = 'block';
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.style.display = 'none'), err ? 9000 : 4000);
}

/* ---------- the settings pages (one per catalog category) and the advanced pages kept in this file ---------- */

/** Register the settings pages (one per catalog category) and the advanced pages kept in this file. Called once by startup.js. */
export function initSettingsPages() {
  for (const cat of CATEGORY_ORDER)
    registerPage({
      name: cat,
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
  /** @type {[number, string, () => Html][]} */
  const advancedPages = [
    [6, 'Stats multipliers', statsPageHtml],
    [7, 'Lists & overrides', listsPageHtml],
    [8, 'Other settings in your files', otherSettingsPageHtml],
    [9, 'Raw files', rawFilesPageHtml],
  ];
  for (const [order, name, pageHtml] of advancedPages)
    registerPage({ name, group: 'advanced', order, needsFiles: true, settingsLinks: true, html: pageHtml });
}
