/* ---------- Engrams page (OverrideNamedEngramEntries and EngramEntryAutoUnlocks in Game.ini) ---------- */

import { GAME_SECTION } from './constants.js';
import { html } from './html.js';
import { $$, ENGRAMS_PAGE, isTruthy, state } from './state.js';
import {
  addPickerHtml,
  focusField,
  onEachClick,
  rerenderPage,
  wireAddPicker,
  wirePageLinks,
  wireSearchBox,
} from './components.js';
import { registerPage } from './pages.js';
import { gameDataList, gameDataStatusHtml, normalEngram, wireRescanLink } from './game-data.js';
import { askToConfirm } from './dialog.js';
import { toast, updateSaveButton } from './settings-pages.js';

const ENGRAM_KEY = 'OverrideNamedEngramEntries';
const AUTO_UNLOCK_KEY = 'EngramEntryAutoUnlocks';
const engramsState = { q: '', adding: false, pick: '' };

// "(A="x",B=1)" -> [['A', '"x"'], ['B', '1']] in file order, or null if it isn't a flat list like that.
function parseIniStruct(v) {
  const m = String(v)
    .trim()
    .match(/^\(([^()]*)\)$/);
  if (!m) return null;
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
function formatIniStruct(pairs) {
  return '(' + pairs.map(([k, v]) => `${k}=${v}`).join(',') + ')';
}
function structValue(pairs, k) {
  const p = pairs.find((x) => x[0].toLowerCase() === k.toLowerCase());
  return p ? p[1].replace(/^"|"$/g, '') : undefined;
}
function setStructValue(pairs, k, v) {
  const p = pairs.find((x) => x[0].toLowerCase() === k.toLowerCase());
  if (p) p[1] = v;
  else pairs.push([k, v]);
}
function engramEntryList(key) {
  return (state.M?.getAll(GAME_SECTION, key) || []).map((raw, i) => {
    const pairs = parseIniStruct(raw),
      cls = pairs && structValue(pairs, 'EngramClassName');
    return { key, i, raw, pairs: cls ? pairs : null, cls: cls || null };
  });
}
// One row per engram, joining its override and its auto-unlock entries.
function engramRows() {
  const rows = new Map(),
    bad = [];
  for (const x of [...engramEntryList(ENGRAM_KEY), ...engramEntryList(AUTO_UNLOCK_KEY)]) {
    if (!x.cls) {
      bad.push(x);
      continue;
    }
    const k = x.cls.toLowerCase();
    if (!rows.has(k)) rows.set(k, { cls: x.cls, ov: [], au: [] });
    rows.get(k)[x.key === ENGRAM_KEY ? 'ov' : 'au'].push(x);
  }
  return { rows: [...rows.values()], bad };
}
function writeEngramList(key, raws) {
  state.M.setAll(GAME_SECTION, key, raws);
  updateSaveButton();
}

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
// Change the engram's override entry (made from its normal values if it has none yet).
function editEngramOverride(cls, fn) {
  const list = engramEntryList(ENGRAM_KEY),
    raws = list.map((x) => x.raw),
    e = list.find((x) => x.cls && x.cls.toLowerCase() === cls.toLowerCase());
  const pairs = e ? e.pairs : newEngramOverride(cls);
  fn(pairs);
  if (e) raws[e.i] = formatIniStruct(pairs);
  else raws.push(formatIniStruct(pairs));
  writeEngramList(ENGRAM_KEY, raws);
  rerenderEngramsPage();
}
// LEVEL null removes the auto-unlock.
function setEngramAutoUnlock(cls, level) {
  const list = engramEntryList(AUTO_UNLOCK_KEY),
    mine = (x) => x.cls && x.cls.toLowerCase() === cls.toLowerCase(),
    e = list.find(mine);
  let raws = list.map((x) => x.raw);
  if (level === null) raws = list.filter((x) => !mine(x)).map((x) => x.raw);
  else if (e) {
    setStructValue(e.pairs, 'LevelToAutoUnlock', String(level));
    raws[e.i] = formatIniStruct(e.pairs);
  } else raws.push(`(EngramClassName="${cls}",LevelToAutoUnlock=${level})`);
  writeEngramList(AUTO_UNLOCK_KEY, raws);
  rerenderEngramsPage();
}
function rerenderEngramsPage() {
  rerenderPage(engramsPageHtml, wireEngramsPage);
}
function matchesEngramSearch(r, q) {
  return !q || (engramName(r.cls) + ' ' + r.cls).toLowerCase().includes(q);
}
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
function normalEngramText(n) {
  return n.manual
    ? `Normal: level ${n.level}, ${n.points} point${n.points === 1 ? '' : 's'}`
    : 'Normally unlocked by beating a boss, not with points';
}
function engramNotesHtml() {
  const on = (k) => isTruthy(state.M.get(GAME_SECTION, k) ?? 'False');
  let h = html``;
  if (on('bOnlyAllowSpecifiedEngrams'))
    h = html`${h}<div class="note warn"><b>Only allow listed engrams</b> is on (<a href="#" data-engomain>Engrams &amp; Crafting</a>): players can learn only the engrams on this page that aren’t hidden. Every other engram is gone.</div>`;
  if (on('bAutoUnlockAllEngrams'))
    h = html`${h}<div class="note warn"><b>Auto-unlock all engrams</b> is on (<a href="#" data-engomain>Engrams &amp; Crafting</a>): players get engrams without spending points, so points costs here make no difference.</div>`;
  const byIndex = (state.M.getAll(GAME_SECTION, 'OverrideEngramEntries') || []).filter((v) => v !== '').length;
  if (byIndex)
    h = html`${h}<div class="note">This server also has ${byIndex} engram override${byIndex === 1 ? '' : 's'} by number (<code>OverrideEngramEntries</code>). Those are on the Lists &amp; overrides page.</div>`;
  return h;
}
/** What an engram's override and auto-unlock lines set (undefined: not set). */
function engramValues(r) {
  const pairs = r.ov[0]?.pairs,
    get = (k) => (pairs ? structValue(pairs, k) : undefined);
  return {
    pairs,
    level: get('EngramLevelRequirement'),
    points: get('EngramPointsCost'),
    hidden: isTruthy(get('EngramHidden') ?? 'False'),
    noPre: isTruthy(get('RemoveEngramPreReq') ?? 'False'),
    auto: r.au[0]?.pairs ? structValue(r.au[0].pairs, 'LevelToAutoUnlock') : undefined,
  };
}
/** A whole-number box of an engram's row (its normal value as the placeholder). */
function engramNumberHtml(attr, c, v, { normal, title }) {
  return html`<input class="w-90" type="number" min="0" step="1" value="${v !== undefined ? v : ''}" placeholder="${normal ?? ''}" data-${attr}="${c}" title="${title}">`;
}
function engramRowHtml(r) {
  const n = normalEngram(r.cls),
    { pairs, level, points, hidden, noPre, auto } = engramValues(r),
    times = r.ov.length > 1 || r.au.length > 1,
    c = r.cls;
  const chips = engramChipsHtml(n, hidden, times);
  const normalBtn = pairs ? engramNormalButtonHtml(c, n, level, points) : '';
  return html`<div class="crrow${times ? ' bad' : ''}"><div class="crmain"><div class="crname"><b>${engramName(r.cls)}</b>${chips}</div>\n      <div class="crres mt-6 mb-2">Level ${engramNumberHtml('enlevel', c, level, { normal: n?.level, title: 'Player level needed to learn it' })}\n        Points ${engramNumberHtml('enpoints', c, points, { normal: n?.points, title: 'Engram points it costs' })}\n        <label class="help"><input type="checkbox" data-enhide="${c}" ${hidden ? 'checked' : ''}> Hidden</label>\n        <label class="help" title="Players can learn it without the engrams that normally come first"><input type="checkbox" data-enprereq="${c}" ${noPre ? 'checked' : ''}> No prerequisites</label></div>\n      <div class="crres mt-4 mb-2"><label class="help"><input type="checkbox" data-enauto="${c}" ${auto !== undefined ? 'checked' : ''}> Give it for free at level</label> ${engramAutoLevelHtml(c, auto)}</div>\n      <div class="help">${engramFactsText(n, pairs)}</div>\n      <div class="key">${c}</div></div>\n      <div class="crbtns">${normalBtn}<button type="button" class="btn small" data-endel="${c}">Remove</button></div></div>`;
}
function engramChipsHtml(n, hidden, times) {
  return html`${n?.dlc ? html`<span class="chip">${n.dlc}</span>` : ''}${hidden ? html`<span class="chip bad">Hidden</span>` : ''}${times ? html`<span class="chip bad">Listed more than once</span>` : ''}`;
}
/** Normal: shown when the level or cost differs from the engram's normal one. */
function engramNormalButtonHtml(c, n, level, points) {
  if (!n || (Number(level) === n.level && Number(points) === n.points)) return '';
  return html`<button type="button" class="btn small" data-ennormal="${c}" title="Level ${n.level}, ${n.points} points">Normal</button>`;
}
function engramAutoLevelHtml(c, auto) {
  if (auto === undefined) return '';
  return engramNumberHtml('enautolevel', c, auto, { normal: '', title: 'Level at which every player gets it' });
}
/** "Normally level 10, 5 points · Level and cost not changed". */
function engramFactsText(n, pairs) {
  return `${n ? normalEngramText(n) : ''}${pairs ? '' : `${n ? ' · ' : ''}Level and cost not changed`}`;
}
function engramsPageHtml() {
  if (!state.M) return html`<div class="empty">Open a server (or its Game.ini) first.</div>`;
  const { rows, bad } = engramRows(),
    q = engramsState.q.toLowerCase(),
    shown = rows.filter((r) => matchesEngramSearch(r, q));
  let h = html`<h2 class="mt-4">Engrams</h2>\n  <div class="note">Change the level and engram points an engram needs, hide it, or give it to every player for free at a level. Works for mod engrams too. Changes take effect after <b>Save</b> and ${state.mode === 'api' ? html`a <b>Restart</b>` : 'a restart'}. Stored in Game.ini as <code>${ENGRAM_KEY}</code> and <code>${AUTO_UNLOCK_KEY}</code>.</div>`;
  h = html`${h}${html`${gameDataStatusHtml()}${engramNotesHtml()}`}`;
  h = html`${h}<div class="toolbar"><input type="search" id="enQ" placeholder="Search engrams…" value="${engramsState.q}"><button type="button" class="btn primary" id="enAdd">＋ Add an engram</button></div>`;
  if (engramsState.adding) h = html`${h}${engramPickerHtml(rows)}`;
  h = html`${h}<div class="help mb-8">${rows.length} engram${rows.length === 1 ? '' : 's'}${q ? ` · ${shown.length} shown` : ''}</div>`;
  if (!rows.length && !bad.length)
    h = html`${h}<div class="empty">No engram changes yet. Click <b>Add an engram</b>.</div>`;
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
  onEachClick('[data-enpickadd]', (b) => addEngram(b.dataset.enpickadd));
  wireAddPicker({
    prefix: 'en',
    pageState: engramsState,
    rerender: rerenderEngramsPage,
    kind: 'an engram',
    addClassName: addEngram,
  });
  wireEngramFields();
  onEachClick('[data-ennormal]', (b) => {
    const n = normalEngram(b.dataset.ennormal);
    if (n)
      editEngramOverride(b.dataset.ennormal, (p) => {
        setStructValue(p, 'EngramLevelRequirement', String(n.level));
        setStructValue(p, 'EngramPointsCost', String(n.points));
      });
  });
  onEachClick('[data-endel]', (b) => removeEngram(b.dataset.endel));
}
/** Add an entry for engram CLS (no changes yet), then put the cursor in its Level box. */
function addEngram(cls) {
  if (engramRows().rows.some((r) => r.cls.toLowerCase() === cls.toLowerCase())) {
    toast(`${engramName(cls)} is already listed: change that one.`, true);
    engramsState.q = engramName(cls);
    engramsState.adding = false;
    rerenderEngramsPage();
    return;
  }
  engramsState.adding = false;
  engramsState.pick = '';
  engramsState.q = '';
  editEngramOverride(cls, () => {});
  focusField(`[data-enlevel="${cls}"]`);
  toast(`Added ${engramName(cls)}. Change it, then click Save.`);
}
/** The whole number in box N, or null after saying it isn't one. */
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
          if (v !== null) editEngramOverride(n.dataset[attr], (p) => setStructValue(p, key, String(v)));
        }),
    );
  for (const [attr, key] of [
    ['enhide', 'EngramHidden'],
    ['enprereq', 'RemoveEngramPreReq'],
  ])
    $$(`[data-${attr}]`).forEach(
      (c) =>
        (c.onchange = () =>
          editEngramOverride(c.dataset[attr], (p) => setStructValue(p, key, c.checked ? 'True' : 'False'))),
    );
  $$('[data-enauto]').forEach(
    (c) =>
      (c.onchange = () => {
        const n = normalEngram(c.dataset.enauto);
        setEngramAutoUnlock(c.dataset.enauto, c.checked ? (n ? n.level : 1) : null);
      }),
  );
  $$('[data-enautolevel]').forEach(
    (n) =>
      (n.onchange = () => {
        const v = engramWholeNumber(n, 'level');
        if (v !== null) setEngramAutoUnlock(n.dataset.enautolevel, v);
      }),
  );
}
async function removeEngram(cls) {
  const mine = (x) => !(x.cls && x.cls.toLowerCase() === cls.toLowerCase());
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
    group: 'advanced',
    order: 3,
    link: 'engo',
    needsFiles: true,
    needsGameData: true,
    settingsLinks: true,
    html: engramsPageHtml,
    wire: wireEngramsPage,
  });
}
