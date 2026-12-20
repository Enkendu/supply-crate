/* ---------- Engrams page (OverrideNamedEngramEntries and EngramEntryAutoUnlocks in Game.ini) ---------- */

import { GAME_SECTION } from './constants.js';
import { html } from './html.js';
import { $$, ENGRAMS_PAGE, isTruthy, state, openFile } from './state.js';
import {
  addPickerHtml,
  focusField,
  justAddedChipHtml,
  justAddedFirst,
  withJustAdded,
  onEachClick,
  rerenderPage,
  wireAddPicker,
  wirePageLinks,
  wireSearchBox,
  emptyStateHtml,
} from './components.js';
import { registerPage } from './pages.js';
import { gameDataList, gameDataStatusHtml, normalEngram, wireRescanLink } from './game-data.js';
import { askToConfirm } from './dialog.js';
import { toast, updateSaveButton } from './settings-pages.js';

const ENGRAM_KEY = 'OverrideNamedEngramEntries';
const AUTO_UNLOCK_KEY = 'EngramEntryAutoUnlocks';
/** The search box, whether the add picker is open, and its search. */
const engramsState = { q: '', adding: false, pick: '', added: /** @type {string[]} */ ([]) };
/** @import { Html } from './html.js' */
/** @import { EngramEntry } from './game-data.js' */
/** @typedef {[string, string][]} StructPairs  the key=value pairs of a "(A=1,B=2)" value, in file order */
/**
 * A line of OverrideNamedEngramEntries or EngramEntryAutoUnlocks: its key, index and text, and its pairs and
 * engram when it can be read (else null).
 * @typedef {{ key: string, i: number, raw: string, pairs: StructPairs | null, cls: string | null }} EngramLine
 */
/**
 * One engram on the page: its override lines and its auto-unlock lines.
 * @typedef {{ cls: string, ov: EngramLine[], au: EngramLine[] }} EngramRow
 */

/**
 * "(A="x",B=1)" -> [['A', '"x"'], ['B', '1']] in file order, or null if it isn't a flat list like that.
 * @param {string} v
 * @returns {StructPairs | null}
 */
function parseIniStruct(v) {
  const m = String(v)
    .trim()
    .match(/^\(([^()]*)\)$/);
  if (!m) return null;
  /** @type {StructPairs} */
  const out = [],
    re = /\s*([A-Za-z_]\w*)\s*=\s*("[^"]*"|[^,"]*?)\s*(,|$)/y;
  let last = '';
  while (re.lastIndex < m[1].length) {
    const p = re.exec(m[1]);
    if (!p) return null;
    out.push([p[1], p[2]]);
    last = p[3];
    if (!p[3]) break;
  }
  return re.lastIndex >= m[1].length && last === '' ? out : null;
}
/**
 * @param {StructPairs} pairs
 * @returns {string}  "(A=1,B=2)"
 */
function formatIniStruct(pairs) {
  return '(' + pairs.map(([k, v]) => `${k}=${v}`).join(',') + ')';
}
/**
 * The value of key K (case ignored, without quotes), or undefined.
 * @param {StructPairs} pairs
 * @param {string} k
 * @returns {string | undefined}
 */
function structValue(pairs, k) {
  const p = pairs.find((x) => x[0].toLowerCase() === k.toLowerCase());
  return p ? p[1].replace(/^"|"$/g, '') : undefined;
}
/**
 * Set key K to V (added at the end when missing).
 * @param {StructPairs} pairs
 * @param {string} k
 * @param {string} v
 */
function setStructValue(pairs, k, v) {
  const p = pairs.find((x) => x[0].toLowerCase() === k.toLowerCase());
  if (p) p[1] = v;
  else pairs.push([k, v]);
}
/**
 * The lines of KEY in Game.ini.
 * @param {string} key
 * @returns {EngramLine[]}
 */
function engramEntryList(key) {
  return (state.M?.getAll(GAME_SECTION, key) || []).map((raw, i) => {
    const pairs = parseIniStruct(raw),
      cls = pairs && structValue(pairs, 'EngramClassName');
    return { key, i, raw, pairs: cls ? pairs : null, cls: cls || null };
  });
}
/**
 * One row per engram, joining its override and its auto-unlock entries; and the lines that can't be read.
 * @returns {{ rows: EngramRow[], bad: EngramLine[] }}
 */
function engramRows() {
  /** @type {Map<string, EngramRow>} */
  const rows = new Map(),
    /** @type {EngramLine[]} */
    bad = [];
  for (const x of [...engramEntryList(ENGRAM_KEY), ...engramEntryList(AUTO_UNLOCK_KEY)]) {
    if (!x.cls) {
      bad.push(x);
      continue;
    }
    const k = x.cls.toLowerCase();
    let row = rows.get(k);
    if (!row) rows.set(k, (row = { cls: x.cls, ov: [], au: [] }));
    row[x.key === ENGRAM_KEY ? 'ov' : 'au'].push(x);
  }
  return { rows: [...rows.values()], bad };
}
/**
 * @param {string} key
 * @param {string[]} raws  its new lines
 */
function writeEngramList(key, raws) {
  openFile('M').setAll(GAME_SECTION, key, raws);
  updateSaveButton();
}

/**
 * An engram's name: from the game data, or made from its class name.
 * @param {string} cls
 * @returns {string}
 */
function engramName(cls) {
  const n = normalEngram(cls);
  if (n) return n.name;
  const s = cls.replace(/_C$/, '').replace(/^EngramEntry_?/, '');
  return (
    s
      .split('_')
      .filter(Boolean)
      .map((w) => w.replace(/([a-z0-9])([A-Z])/g, '$1 $2'))
      .join(' ') || cls
  );
}
/**
 * The pairs of a new override for engram CLS, with its normal level and cost.
 * @param {string} cls
 * @returns {StructPairs}
 */
function newEngramOverride(cls) {
  const n = normalEngram(cls);
  return [
    ['EngramClassName', `"${cls}"`],
    ['EngramHidden', 'False'],
    ['EngramPointsCost', String(n ? n.points : 0)],
    ['EngramLevelRequirement', String(n ? n.level : 0)],
    ['RemoveEngramPreReq', 'False'],
  ];
}
/**
 * Change the engram's override entry (made from its normal values if it has none yet).
 * @param {string} cls
 * @param {(pairs: StructPairs) => void} fn
 */
function editEngramOverride(cls, fn) {
  const list = engramEntryList(ENGRAM_KEY),
    raws = list.map((x) => x.raw),
    e = list.find((x) => x.cls && x.cls.toLowerCase() === cls.toLowerCase());
  const pairs = e?.pairs ?? newEngramOverride(cls);
  fn(pairs);
  if (e) raws[e.i] = formatIniStruct(pairs);
  else raws.push(formatIniStruct(pairs));
  writeEngramList(ENGRAM_KEY, raws);
  rerenderEngramsPage();
}
/**
 * Give engram CLS for free at LEVEL (null removes the auto-unlock).
 * @param {string} cls
 * @param {number | null} level
 */
function setEngramAutoUnlock(cls, level) {
  const list = engramEntryList(AUTO_UNLOCK_KEY),
    mine = (/** @type {EngramLine} */ x) => x.cls && x.cls.toLowerCase() === cls.toLowerCase(),
    e = list.find(mine);
  let raws = list.map((x) => x.raw);
  if (level === null) raws = list.filter((x) => !mine(x)).map((x) => x.raw);
  else if (e?.pairs) {
    setStructValue(e.pairs, 'LevelToAutoUnlock', String(level));
    raws[e.i] = formatIniStruct(e.pairs);
  } else raws.push(`(EngramClassName="${cls}",LevelToAutoUnlock=${level})`);
  writeEngramList(AUTO_UNLOCK_KEY, raws);
  rerenderEngramsPage();
}
function rerenderEngramsPage() {
  rerenderPage(engramsPageHtml, wireEngramsPage);
}
/**
 * @param {EngramRow} r
 * @param {string} q  the lower-case search
 * @returns {boolean}
 */
function matchesEngramSearch(r, q) {
  return !q || (engramName(r.cls) + ' ' + r.cls).toLowerCase().includes(q);
}
/**
 * @param {EngramRow[]} rows
 * @returns {Html}
 */
function engramPickerHtml(rows) {
  return addPickerHtml({
    prefix: 'en',
    noun: 'engram',
    list: gameDataList('engrams'),
    have: new Set(rows.map((r) => r.cls.toLowerCase())),
    query: engramsState.pick,
    placeholder: 'Search the game’s and mods’ engrams, e.g. campfire, saddle, metal…',
    addedWith: 'normal level and cost',
    detail: normalEngramText,
    classHelp: html`The class name looks like <code>EngramEntry_Campfire_C</code>. A pasted blueprint path works too.`,
    classPlaceholder: 'EngramEntry_…_C',
  });
}
/**
 * @param {EngramEntry} n
 * @returns {string}  the engram's normal level and cost
 */
function normalEngramText(n) {
  return n.manual
    ? `Normal: level ${n.level}, ${n.points} point${n.points === 1 ? '' : 's'}`
    : 'Normally unlocked by beating a boss, not with points';
}
/** @returns {Html} the notes on settings that change what this page does */
function engramNotesHtml() {
  const game = openFile('M');
  const on = (/** @type {string} */ k) => isTruthy(game.get(GAME_SECTION, k) ?? 'False');
  let h = html``;
  if (on('bOnlyAllowSpecifiedEngrams'))
    h = html`${h}<div class="note warn"><b>Only allow listed engrams</b> is on (<a href="#" data-engomain>Engrams &amp; Crafting</a>): players can learn only the engrams on this page that aren’t hidden. Every other engram is gone.</div>`;
  if (on('bAutoUnlockAllEngrams'))
    h = html`${h}<div class="note warn"><b>Auto-unlock all engrams</b> is on (<a href="#" data-engomain>Engrams &amp; Crafting</a>): players get engrams without spending points, so points costs here make no difference.</div>`;
  const byIndex = (game.getAll(GAME_SECTION, 'OverrideEngramEntries') || []).filter((v) => v !== '').length;
  if (byIndex)
    h = html`${h}<div class="note">This server also has ${byIndex} engram override${byIndex === 1 ? '' : 's'} by number (<code>OverrideEngramEntries</code>). Those are on the Lists &amp; overrides page.</div>`;
  return h;
}
/**
 * What an engram's override and auto-unlock lines set (undefined: not set).
 * @param {EngramRow} r
 */
function engramValues(r) {
  const pairs = r.ov[0]?.pairs,
    get = (/** @type {string} */ k) => (pairs ? structValue(pairs, k) : undefined);
  return {
    pairs,
    level: get('EngramLevelRequirement'),
    points: get('EngramPointsCost'),
    hidden: isTruthy(get('EngramHidden') ?? 'False'),
    noPre: isTruthy(get('RemoveEngramPreReq') ?? 'False'),
    auto: r.au[0]?.pairs ? structValue(r.au[0].pairs, 'LevelToAutoUnlock') : undefined,
  };
}
/**
 * A whole-number box of an engram's row (its normal value as the placeholder).
 * @param {string} attr  its data- attribute
 * @param {string} c  the engram
 * @param {string | undefined} v  its value
 * @param {{ normal: number | string | undefined, title: string }} opts
 * @returns {Html}
 */
function engramNumberHtml(attr, c, v, { normal, title }) {
  return html`<input class="w-90" type="number" min="0" step="1" value="${v !== undefined ? v : ''}" placeholder="${normal ?? ''}" data-${attr}="${c}" title="${title}">`;
}
/**
 * One engram's row: level, points, Hidden, No prerequisites, free at a level, Normal and Remove.
 * @param {EngramRow} r
 * @returns {Html}
 */
function engramRowHtml(r) {
  const n = normalEngram(r.cls),
    { pairs, level, points, hidden, noPre, auto } = engramValues(r),
    times = r.ov.length > 1 || r.au.length > 1,
    c = r.cls;
  const chips = engramChipsHtml(n, hidden, times);
  const normalBtn = pairs ? engramNormalButtonHtml(c, n, level, points) : '';
  return html`<div class="crrow${times ? ' bad' : ''}"><div class="crmain"><div class="crname"><b>${engramName(r.cls)}</b>${chips}${justAddedChipHtml(engramsState.added, c)}</div>\n      <div class="crres mt-6 mb-2">Level ${engramNumberHtml('enlevel', c, level, { normal: n?.level, title: 'Player level needed to learn it' })}\n        Points ${engramNumberHtml('enpoints', c, points, { normal: n?.points, title: 'Engram points it costs' })}\n        <label class="help"><input type="checkbox" data-enhide="${c}" ${hidden ? 'checked' : ''}> Hidden</label>\n        <label class="help" title="Players can learn it without the engrams that normally come first"><input type="checkbox" data-enprereq="${c}" ${noPre ? 'checked' : ''}> No prerequisites</label></div>\n      <div class="crres mt-4 mb-2"><label class="help"><input type="checkbox" data-enauto="${c}" ${auto !== undefined ? 'checked' : ''}> Give it for free at level</label> ${engramAutoLevelHtml(c, auto)}</div>\n      <div class="help">${engramFactsText(n, pairs)}</div>\n      <div class="key">${c}</div></div>\n      <div class="crbtns">${normalBtn}<button type="button" class="btn small" data-endel="${c}">Remove</button></div></div>`;
}
/**
 * @param {EngramEntry | null} n
 * @param {boolean} hidden
 * @param {boolean} times  listed more than once
 * @returns {Html}
 */
function engramChipsHtml(n, hidden, times) {
  return html`${n?.dlc ? html`<span class="chip">${n.dlc}</span>` : ''}${hidden ? html`<span class="chip bad">Hidden</span>` : ''}${times ? html`<span class="chip bad">Listed more than once</span>` : ''}`;
}
/**
 * Normal: shown when the level or cost differs from the engram's normal one.
 * @param {string} c
 * @param {EngramEntry | null} n
 * @param {string | undefined} level
 * @param {string | undefined} points
 * @returns {Html | string}
 */
function engramNormalButtonHtml(c, n, level, points) {
  if (!n || (Number(level) === n.level && Number(points) === n.points)) return '';
  return html`<button type="button" class="btn small" data-ennormal="${c}" title="Level ${n.level}, ${n.points} points">Normal</button>`;
}
/**
 * @param {string} c
 * @param {string | undefined} auto  the free-at level
 * @returns {Html | string}
 */
function engramAutoLevelHtml(c, auto) {
  if (auto === undefined) return '';
  return engramNumberHtml('enautolevel', c, auto, { normal: '', title: 'Level at which every player gets it' });
}
/**
 * "Normally level 10, 5 points · Level and cost not changed".
 * @param {EngramEntry | null} n
 * @param {StructPairs | null | undefined} pairs
 * @returns {string}
 */
function engramFactsText(n, pairs) {
  return `${n ? normalEngramText(n) : ''}${pairs ? '' : `${n ? ' · ' : ''}Level and cost not changed`}`;
}
/** @returns {Html} */
function engramsPageHtml() {
  if (!state.M) return emptyStateHtml('Open a server (or its Game.ini) first.', 'file');
  const { rows, bad } = engramRows(),
    q = engramsState.q.toLowerCase(),
    shown = justAddedFirst(
      rows.filter((r) => matchesEngramSearch(r, q)),
      engramsState.added,
      (r) => r.cls,
    );
  let h = html`<div class="note">Change the level and engram points an engram needs, hide it, or give it to every player for free at a level. Works for mod engrams too. Changes take effect after <b>Save</b> and ${state.mode === 'api' ? html`a <b>Restart</b>` : 'a restart'}. Stored in Game.ini as <code>${ENGRAM_KEY}</code> and <code>${AUTO_UNLOCK_KEY}</code>.</div>`;
  h = html`${h}${html`${gameDataStatusHtml()}${engramNotesHtml()}`}`;
  h = html`${h}<div class="toolbar"><input type="search" id="enQ" placeholder="Search engrams…" value="${engramsState.q}"><button type="button" class="btn primary" id="enAdd">＋ Add an engram</button></div>`;
  if (engramsState.adding) h = html`${h}${engramPickerHtml(rows)}`;
  h = html`${h}<div class="help mb-8">${rows.length} engram${rows.length === 1 ? '' : 's'}${q ? ` · ${shown.length} shown` : ''}</div>`;
  if (!rows.length && !bad.length)
    h = html`${h}${emptyStateHtml(html`No engram changes yet. Click <b>Add an engram</b>.`, 'spark')}`;
  h = html`${h}<div class="crl">`;
  for (const x of bad)
    h = html`${h}<div class="crrow bad"><div class="crmain"><div><b>Couldn’t read this entry</b> <span class="help">It is kept exactly as it is. Edit it on the Lists &amp; overrides page.</span></div><div class="key">${x.raw}</div></div></div>`;
  h = html`${h}${html`${shown.map(engramRowHtml)}</div>`}`;
  return h;
}
function wireEngramsPage() {
  wireSearchBox('#enQ', (v) => (engramsState.q = v), rerenderEngramsPage);
  wirePageLinks('[data-engomain]', 'Engrams & Crafting');
  wireRescanLink();
  onEachClick('[data-enpickadd]', (b) => addEngram(b.dataset.enpickadd ?? ''));
  wireAddPicker({
    prefix: 'en',
    pageState: engramsState,
    rerender: rerenderEngramsPage,
    kind: 'an engram',
    addClassName: addEngram,
  });
  wireEngramFields();
  onEachClick('[data-ennormal]', (b) => {
    const cls = b.dataset.ennormal ?? '';
    const n = normalEngram(cls);
    if (n)
      editEngramOverride(cls, (p) => {
        setStructValue(p, 'EngramLevelRequirement', String(n.level));
        setStructValue(p, 'EngramPointsCost', String(n.points));
      });
  });
  onEachClick('[data-endel]', (b) => removeEngram(b.dataset.endel ?? ''));
}
/**
 * Add an entry for engram CLS (no changes yet), then put the cursor in its Level box.
 * @param {string} cls
 */
function addEngram(cls) {
  if (engramRows().rows.some((r) => r.cls.toLowerCase() === cls.toLowerCase())) {
    toast(`${engramName(cls)} is already listed: change that one.`, true);
    engramsState.q = engramName(cls);
    engramsState.adding = false;
    rerenderEngramsPage();
    return;
  }
  engramsState.added = withJustAdded(engramsState.added, cls);
  engramsState.adding = false;
  engramsState.pick = '';
  engramsState.q = '';
  editEngramOverride(cls, () => {});
  focusField(`[data-enlevel="${cls}"]`);
  toast(`Added ${engramName(cls)}. Change it, then click Save.`);
}
/**
 * The whole number in box N, or null after saying it isn't one.
 * @param {HTMLInputElement} n
 * @param {string} what  the number's name in the message
 * @returns {number | null}
 */
function engramWholeNumber(n, what) {
  const v = Number(n.value);
  if (n.value.trim() === '' || !Number.isInteger(v) || v < 0 || v > 100000) {
    toast(`The ${what} must be a whole number of 0 or more.`, true);
    rerenderEngramsPage();
    return null;
  }
  return v;
}
/** Level, points, Hidden, No prerequisites and the free-at-level boxes of each engram. */
function wireEngramFields() {
  for (const [attr, key, what] of [
    ['enlevel', 'EngramLevelRequirement', 'level'],
    ['enpoints', 'EngramPointsCost', 'points cost'],
  ])
    $$(`[data-${attr}]`).forEach(
      (n) =>
        (n.onchange = () => {
          const v = engramWholeNumber(n, what);
          if (v !== null) editEngramOverride(n.dataset[attr] ?? '', (p) => setStructValue(p, key, String(v)));
        }),
    );
  for (const [attr, key] of [
    ['enhide', 'EngramHidden'],
    ['enprereq', 'RemoveEngramPreReq'],
  ])
    $$(`[data-${attr}]`).forEach(
      (c) =>
        (c.onchange = () =>
          editEngramOverride(c.dataset[attr] ?? '', (p) => setStructValue(p, key, c.checked ? 'True' : 'False'))),
    );
  $$('[data-enauto]').forEach(
    (c) =>
      (c.onchange = () => {
        const cls = c.dataset.enauto ?? '';
        const n = normalEngram(cls);
        setEngramAutoUnlock(cls, c.checked ? (n ? n.level : 1) : null);
      }),
  );
  $$('[data-enautolevel]').forEach(
    (n) =>
      (n.onchange = () => {
        const v = engramWholeNumber(n, 'level');
        if (v !== null) setEngramAutoUnlock(n.dataset.enautolevel ?? '', v);
      }),
  );
}
/**
 * Remove every line of engram CLS (after asking).
 * @param {string} cls
 */
async function removeEngram(cls) {
  const mine = (/** @type {EngramLine} */ x) => !(x.cls && x.cls.toLowerCase() === cls.toLowerCase());
  if (
    !(await askToConfirm(
      `Remove the changes to ${engramName(cls)}?\n\nIt goes back to its normal level and cost ` +
        `(after Save and a restart).`,
    ))
  )
    return;
  writeEngramList(
    ENGRAM_KEY,
    engramEntryList(ENGRAM_KEY)
      .filter(mine)
      .map((x) => x.raw),
  );
  writeEngramList(
    AUTO_UNLOCK_KEY,
    engramEntryList(AUTO_UNLOCK_KEY)
      .filter(mine)
      .map((x) => x.raw),
  );
  rerenderEngramsPage();
}

/** Register this module's page. Called once by startup.js. */
export function initEngrams() {
  registerPage({
    name: ENGRAMS_PAGE,
    icon: 'spark',
    group: 'advanced',
    order: 3,
    link: 'engo',
    needsFiles: true,
    needsGameData: true,
    settingsLinks: true,
    serverOpened: () => {
      engramsState.added = [];
    },
    html: engramsPageHtml,
    wire: wireEngramsPage,
  });
}
