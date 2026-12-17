/* ---------- Dino spawns page (Game.ini: DinoSpawnWeightMultipliers, NPCReplacements, ConfigAdd- and
   ConfigSubtractNPCSpawnEntriesContainer) ---------- */

import { GAME_SECTION } from './constants.js';
import { html, joinHtml } from './html.js';
import { $, $$, $must, DINO_PAGE, formatNumber, state, openFile } from './state.js';
import {
  pickerHits,
  pickerHtml,
  pickerRowHtml,
  rerenderPage,
  wireSearchBox,
  wordsFromClassName,
  onEachClick,
  emptyStateHtml,
} from './components.js';
import { registerPage } from './pages.js';
import { currentGameData, dinoInfo, gameDataStatusHtml, wireRescanLink } from './game-data.js';
import {
  formatUe,
  parseUeValue,
  sameCls,
  ueBool,
  ueBoolNode,
  ueList,
  ueNum,
  ueNumNode,
  ueRaw,
  ueSet,
  ueStr,
  ueText,
  ueValues,
  asUeList,
  ueListNode,
} from './loot-crates.js';
import { toast, updateSaveButton } from './settings-pages.js';

const MULT_KEY = 'DinoSpawnWeightMultipliers';
const REPL_KEY = 'NPCReplacements';
const ADD_KEY = 'ConfigAddNPCSpawnEntriesContainer';
const SUB_KEY = 'ConfigSubtractNPCSpawnEntriesContainer';
const OVR_KEY = 'ConfigOverrideNPCSpawnEntriesContainer';
const AREA_ID = 'NPCSpawnEntriesContainerClassString';
/** @import { Html } from './html.js' */
/** @import { UeList, UeNode } from './loot-crates.js' */
/** @import { GameData, SpawnArea, SpawnEntry } from './game-data.js' */
/**
 * The area search, the spawn area open (null: the main page), where the creature picker is open (mult, repl,
 * area, or to:N for replacement N) and its search.
 * @type {{ q: string, open: string | null, pick: string | null, pickQ: string }}
 */
const dsState = { q: '', open: null, pick: null, pickQ: '' };

/* ---------- lines in Game.ini (parsed with parseUeValue from loot-crates.js) ---------- */
/**
 * A line of Game.ini: its index, text, and (when it can be read) its value and id.
 * @typedef {{ i: number, raw: string, node: UeList | null, id: string | null }} DsLine
 */
/** @typedef {DsLine & { node: UeList, id: string }} ReadDsLine */
/**
 * @param {DsLine} l
 * @returns {l is ReadDsLine}
 */
const isReadDs = (l) => l.node !== null;
/**
 * The lines of KEY, each with its id field IDKEY.
 * @param {string} key
 * @param {string} idKey
 * @returns {DsLine[]}
 */
function dsLines(key, idKey) {
  return (state.M?.getAll(GAME_SECTION, key) || []).map((raw, i) => {
    /** @type {UeNode | null} */
    let node;
    try {
      node = parseUeValue(raw);
    } catch {
      node = null;
    }
    const id = node && ueText(node, idKey);
    return { i, raw, node: node && id !== undefined ? asUeList(node) : null, id: id ?? null };
  });
}
/**
 * @param {string} key
 * @param {string[]} raws  its new lines
 */
function dsWrite(key, raws) {
  openFile('M').setAll(GAME_SECTION, key, raws);
  updateSaveButton();
}
/**
 * Change line I of KEY (FN gets its node); FN returning false removes the line.
 * @param {string} key
 * @param {string} idKey
 * @param {number} i
 * @param {(n: UeList) => unknown} fn
 */
function dsEditLine(key, idKey, i, fn) {
  const list = dsLines(key, idKey),
    node = list[i]?.node;
  if (!node) return;
  const keep = fn(node) !== false;
  dsWrite(
    key,
    list.flatMap((x) => (x.i === i ? (keep ? [formatUe(node)] : []) : [x.raw])),
  );
  rerenderDinoPage();
}
/**
 * @param {string} key
 * @param {UeList} node  the new line's value
 */
function dsAddLine(key, node) {
  dsWrite(key, [...(openFile('M').getAll(GAME_SECTION, key) || []), formatUe(node)]);
  rerenderDinoPage();
}
/**
 * The first line of KEY for spawn area CLS, or null.
 * @param {string} key
 * @param {string} cls
 * @returns {ReadDsLine | null}
 */
function dsAreaLine(key, cls) {
  return (
    dsLines(key, AREA_ID)
      .filter(isReadDs)
      .find((x) => sameCls(x.id, cls)) || null
  );
}

/**
 * The line of added creatures of area CLS, which the page's controls for them only show while it is there.
 * @param {string} cls
 * @returns {number}  its index
 */
function addedLineIndex(cls) {
  const add = dsAreaLine(ADD_KEY, cls);
  if (!add) throw new Error(`No creatures are added to ${cls}.`);
  return add.i;
}

/* ---------- names ---------- */
/**
 * A creature's name: from the game data, or made from its class name.
 * @param {string | null | undefined} cls
 * @returns {string}
 */
function dinoName(cls) {
  if (!cls) return 'Nothing';
  const d = dinoInfo(cls);
  if (d) return d.name;
  const m = String(cls)
    .replace(/_C$/i, '')
    .match(/^(.*?)_Character_BP_?(.*)$/i);
  if (!m) return cls;
  const nice = (/** @type {string} */ s) => s.replace(/_/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2');
  return nice(m[1]) + (m[2] ? ` (${nice(m[2])})` : '');
}
/**
 * The names of the creatures with spawn tag TAG.
 * @param {string | null} tag
 * @returns {string[]}
 */
function tagNames(tag) {
  const names = [
    ...new Set(
      (currentGameData()?.dinos || [])
        .filter((x) => x.tag.toLowerCase() === String(tag).toLowerCase())
        .map((x) => x.name),
    ),
  ];
  return names;
}
/**
 * A spawn area's name made from its class name.
 * @param {string} cls
 * @returns {string}
 */
function areaLabel(cls) {
  const s = cls
    .replace(/_C$/, '')
    .replace(/DinoSpawnEntries_?/i, '')
    .replace(/^_+|_+$/g, '');
  return wordsFromClassName(s, cls);
}
/**
 * @param {string} cls
 * @returns {SpawnArea | null}  the spawn area in the game files
 */
function normalArea(cls) {
  return (currentGameData()?.spawns || []).find((x) => sameCls(x.cls, cls)) || null;
}
/** @type {(v: number) => string} e.g. 12.5% or 40% */
const pct = (v) => (v >= 10 ? Math.round(v) : Math.round(v * 10) / 10) + '%';

/* ---------- a spawn area: normal creatures, what was removed or added, and the shares that result ---------- */
/**
 * A spawn area: its normal spawns, its lines in Game.ini, what was removed and added, and the shares.
 * @param {string} cls
 */
function areaState(cls) {
  const n = normalArea(cls),
    sub = dsAreaLine(SUB_KEY, cls),
    add = dsAreaLine(ADD_KEY, cls);
  const removed = sub?.node
    ? ueValues(ueList(sub.node, 'NPCSpawnEntries')).flatMap((e) =>
        ueValues(ueList(asUeList(e), 'NPCsToSpawnStrings')).map((v) => v.s),
      )
    : [];
  const isRemoved = (/** @type {string} */ c) => removed.some((r) => sameCls(r, c));
  const entries = n ? n.entries : [];
  const kept = entries.filter((e) => !e.dinos.some(isRemoved));
  const added = add?.node ? addedEntries(add.node) : [];
  const total = kept.reduce((a, e) => a + e.weight, 0) + added.reduce((a, e) => a + e.weight, 0) || 1;
  const per = creatureShares(entries, isRemoved, total);
  const limitOf = (/** @type {string} */ c) => n?.limits.find((l) => sameCls(l.dino, c))?.max;
  return { n, sub, add, removed, isRemoved, added, total, per, limitOf };
}
/** @typedef {ReturnType<typeof areaState>} AreaState */
/**
 * An added entry: its place, creatures and weight.
 * @typedef {{ j: number, dinos: (string | undefined)[], weight: number }} AddedEntry
 */
/**
 * The entries of an area's "added creatures" line.
 * @param {UeList} node
 * @returns {AddedEntry[]}
 */
function addedEntries(node) {
  return ueValues(ueList(node, 'NPCSpawnEntries')).map((e, j) => ({
    j,
    dinos: ueValues(ueList(asUeList(e), 'NPCsToSpawnStrings')).map((v) => v.s),
    weight: ueNum(e, 'EntryWeight', 1),
  }));
}
/**
 * A normal creature's share (in %) before and after the changes, and the sizes of the groups it comes in.
 * @typedef {{ cls: string, before: number, now: number, sizes: number[] }} CreatureShare
 */
/**
 * Per creature in the normal spawns: its share before and after the changes (of TOTAL weight), its group sizes.
 * @param {SpawnEntry[]} entries
 * @param {(c: string) => boolean} isRemoved
 * @param {number} total
 * @returns {CreatureShare[]}
 */
function creatureShares(entries, isRemoved, total) {
  const normalTotal = entries.reduce((a, e) => a + e.weight, 0) || 1;
  /** @type {Map<string, CreatureShare>} */
  const per = new Map();
  for (const e of entries)
    for (const c of new Set(e.dinos)) {
      const k = c.toLowerCase();
      let p = per.get(k);
      if (!p) per.set(k, (p = { cls: c, before: 0, now: 0, sizes: [] }));
      p.before += (e.weight / normalTotal) * 100;
      if (!e.dinos.some(isRemoved)) p.now += (e.weight / total) * 100;
      p.sizes.push(e.dinos.filter((x) => sameCls(x, c)).length);
    }
  return [...per.values()];
}

/* ---------- creature picker ---------- */
/**
 * The creature picker, for TARGET (see dsState.pick).
 * @param {string} target
 * @param {Html | string} [extra]  shown above it
 * @returns {Html}
 */
function dsPickerHtml(target, extra = '') {
  const all = currentGameData()?.dinos || [];
  return html`<div class="mssec mt-6 mb-10">${extra}${pickerHtml({
    id: 'dsPickQ',
    query: dsState.pickQ,
    placeholder: all.length
      ? 'Search creatures, e.g. rex, raptor, wyvern…'
      : 'Creature class name, e.g. Rex_Character_BP_C',
    toolbarClass: 'm-0 mb-6',
    buttons: html`<button type="button" class="btn" data-dspicknew="${target}" title="Use what you typed as a class name">Add by class name</button><button type="button" class="btn" id="dsPickClose">Close</button>`,
    hits: pickerHits(all, dsState.pickQ, 30, (d) => d.name + ' ' + d.cls + ' ' + d.tag + ' ' + (d.dlc || '')),
    row: (d) =>
      pickerRowHtml(
        d,
        html`<button type="button" class="btn small primary" data-dspick="${target}" data-cls="${d.cls}">Pick</button>`,
      ),
    noMatch: html`<div class="help">No creature matches. Mod creature? Type its class name and click <b>Add by class name</b>.</div>`,
  })}</div>`;
}

/* ---------- main page ---------- */
/**
 * A line of Game.ini that couldn't be read: shown as it is.
 * @param {DsLine} l
 * @returns {Html}
 */
function unreadLineHtml(l) {
  return html`<div class="crrow bad"><div class="crmain"><b>Couldn’t read this entry</b> <span class="help">Kept as it is.</span><div class="key">${l.raw}</div></div></div>`;
}
/** @returns {Html[]} the "spawn more or less" lines */
function multRowsHtml() {
  return dsLines(MULT_KEY, 'DinoNameTag').map((l) => (isReadDs(l) ? multRowHtml(l) : unreadLineHtml(l)));
}
/**
 * @param {ReadDsLine} l
 * @returns {Html}
 */
function multRowHtml(l) {
  const names = tagNames(l.id),
    lim = ueBool(l.node, 'OverrideSpawnLimitPercentage', false),
    m = ueNum(l.node, 'SpawnWeightMultiplier', 1);
  return html`<div class="crrow"><div class="crmain"><div class="crname"><b>${names[0] || l.id}</b>${otherKindsHtml(names)}</div><div class="crres mt-6">Spawns ×<input type="number" min="0" step="any" data-dsm="${l.i}" data-k="SpawnWeightMultiplier" value="${formatNumber(m)}" title="1 = normal, 2 = twice as often, 0.5 = half as often"><span class="help">${m > 1 ? 'more often' : m < 1 ? 'less often' : 'normal'}</span><label class="help"><input type="checkbox" data-dsm="${l.i}" data-k="OverrideSpawnLimitPercentage" ${lim ? 'checked' : ''}> At most</label>${
    lim
      ? html`<input type="number" min="0" max="100" step="any" data-dsm="${l.i}" data-k="SpawnLimitPercentage" value="${formatNumber(Math.round(ueNum(l.node, 'SpawnLimitPercentage', 0.1) * 1000) / 10)}"><span class="help">% of a spawn area</span>`
      : html`<span class="help">… of a spawn area</span>`
  }</div><div class="key">Tag ${l.id}</div></div><div class="crbtns"><button type="button" class="btn small" data-dsmdel="${l.i}">Remove</button></div></div>`;
}
/**
 * "and 2 other kinds (Aberrant Rex, Tek Rex)" for a tag shared by several creatures.
 * @param {string[]} names
 * @returns {Html | string}
 */
function otherKindsHtml(names) {
  if (names.length <= 1) return '';
  return html`<span class="help">and ${names.length - 1} other kind${names.length > 2 ? 's' : ''} (${names.slice(1, 4).join(', ')}${names.length > 4 ? '…' : ''})</span>`;
}
/** @returns {Html[]} the "replace or remove everywhere" lines */
function replRowsHtml() {
  return dsLines(REPL_KEY, 'FromClassName').map((l) => (isReadDs(l) ? replRowHtml(l) : unreadLineHtml(l)));
}
/**
 * @param {ReadDsLine} l
 * @returns {Html}
 */
function replRowHtml(l) {
  const to = (ueText(l.node, 'ToClassName') || '').trim();
  return html`<div class="crrow"><div class="crmain"><div class="crname"><b>${dinoName(l.id)}</b><span class="help">→</span>${to ? html`<b>${dinoName(to)}</b>` : html`<span class="chip bad">Doesn’t spawn</span>`}</div><div class="key">${l.id}${to ? ' → ' + to : ''}</div></div><div class="crbtns"><button type="button" class="btn small" data-dsreplto="${l.i}">${to ? 'Change' : 'Replace with…'}</button>${to ? html`<button type="button" class="btn small" data-dsreplnone="${l.i}">Remove instead</button>` : ''}<button type="button" class="btn small" data-dsrepldel="${l.i}">Undo</button></div></div>${dsState.pick === `to:${l.i}` ? dsPickerHtml(`to:${l.i}`) : ''}`;
}
/**
 * A spawn area on the list: its normal spawns (null when not in the game files) and its creatures' names.
 * @typedef {{ cls: string, n: SpawnArea | null, names: string[] }} AreaRow
 */
/**
 * Every spawn area: from the game files, and those only Game.ini names.
 * @param {GameData | null} d
 * @returns {AreaRow[]}
 */
function spawnAreaRows(d) {
  /** @type {Map<string, { cls: string, n: SpawnArea | null }>} */
  const areas = new Map();
  for (const s of d?.spawns || []) areas.set(s.cls.toLowerCase(), { cls: s.cls, n: s });
  for (const key of [ADD_KEY, SUB_KEY, OVR_KEY])
    for (const l of dsLines(key, AREA_ID))
      if (l.id && !areas.has(l.id.toLowerCase())) areas.set(l.id.toLowerCase(), { cls: l.id, n: null });
  return [...areas.values()].map((a) => {
    const names = a.n ? [...new Set(a.n.entries.flatMap((e) => e.dinos.map(dinoName)))] : [];
    return { ...a, names };
  });
}
/** @returns {Html} the search box and the spawn areas by DLC */
function areaListHtml() {
  const d = currentGameData(),
    rows = spawnAreaRows(d);
  const q = dsState.q.trim().toLowerCase();
  const shown = rows.filter(
    (r) =>
      !q ||
      (areaLabel(r.cls) + ' ' + r.cls + ' ' + (r.n?.dlc || '') + ' ' + r.names.join(' ')).toLowerCase().includes(q),
  );
  shown.sort(
    (a, b) =>
      (a.n?.dlc || '').localeCompare(b.n?.dlc || '') ||
      areaLabel(a.cls).localeCompare(areaLabel(b.cls), undefined, { numeric: true }),
  );
  let h = html`<div class="toolbar"><input type="search" id="dsQ" placeholder="Search areas or creatures, e.g. beach, rex, cave…" value="${dsState.q}"></div><div class="help mb-8">${rows.length} spawn area${rows.length === 1 ? '' : 's'}${q ? ` · ${shown.length} shown` : ''}</div>`;
  if (!rows.length)
    h = html`${h}${emptyStateHtml(state.mode === 'api' ? 'No spawn areas found yet.' : 'Spawn areas come from the server’s game files: open a server in the manager.', 'egg')}`;
  /** @type {string | null} */
  let group = null;
  h = html`${h}<div class="crl">`;
  for (const r of shown) {
    const g = r.n ? r.n.dlc || 'Base game' : 'Other areas';
    if (g !== group) {
      group = g;
      h = html`${h}</div><h2>${g}</h2><div class="crl">`;
    }
    h = html`${h}${areaRowHtml(r, d)}`;
  }
  return html`${h}</div>`;
}
/**
 * @param {AreaRow} r
 * @param {GameData | null} d
 * @returns {Html}
 */
function areaRowHtml(r, d) {
  return html`<div class="crrow"><div class="crmain"><div class="crname"><b>${areaLabel(r.cls)}</b>${areaChipsHtml(r, d)}</div><div class="help">${r.names.slice(0, 8).join(', ')}${r.names.length > 8 ? ` and ${r.names.length - 8} more` : ''}</div><div class="key">${r.cls}</div></div><div class="crbtns"><button type="button" class="btn small" data-dsopen="${r.cls}">Open</button></div></div>`;
}
/**
 * @param {AreaRow} r
 * @param {GameData | null} d
 * @returns {Html}  the area's chips: creatures added or removed, an override, not in the game files
 */
function areaChipsHtml(r, d) {
  return html`${dsAreaLine(ADD_KEY, r.cls) ? html`<span class="chip new">Creatures added</span>` : ''}${dsAreaLine(SUB_KEY, r.cls) ? html`<span class="chip new">Creatures removed</span>` : ''}${dsAreaLine(OVR_KEY, r.cls) ? html`<span class="chip bad">Replaced by an override</span>` : ''}${!r.n && d ? html`<span class="chip">Not in the game files</span>` : ''}`;
}
/** @returns {Html} the main page */
function dinoMainHtml() {
  let h = html`<h2 class="mt-4">Dino spawns</h2>\n  <div class="note">Change which creatures spawn and how often. Changes take effect after <b>Save</b> and ${state.mode === 'api' ? html`a <b>Restart</b>` : 'a restart'}. Creatures already in the world stay until they die or the wild creatures are wiped (the console command <code>DestroyWildDinos</code>).</div>`;
  h = html`${h}${gameDataStatusHtml()}`;
  h = html`${h}<h2>Spawn more or less</h2><div class="help mb-8">Everywhere on the map. A creature and its kinds (Aberrant, Tek…) change together. Stored as <code>${MULT_KEY}</code>.</div><div class="crl">${multRowsHtml()}</div><div class="my-8"><button type="button" class="btn" data-dsadd="mult">＋ Add a creature</button></div>${dsState.pick === 'mult' ? dsPickerHtml('mult') : ''}`;
  h = html`${h}<h2>Replace or remove everywhere</h2><div class="help mb-8">Wherever this creature would spawn, another one spawns instead, or nothing. Stored as <code>${REPL_KEY}</code>.</div><div class="crl">${replRowsHtml()}</div><div class="my-8"><button type="button" class="btn" data-dsadd="repl">＋ Add a creature</button></div>${dsState.pick === 'repl' ? dsPickerHtml('repl') : ''}`;
  h = html`${h}<h2>Spawn areas</h2><div class="help mb-8">Each part of a map draws its creatures from a spawn area. Open one to see what spawns there, then remove creatures from it or add new ones.</div>${areaListHtml()}`;
  return h;
}

/* ---------- one spawn area ---------- */
/**
 * One spawn area: its normal creatures and those added.
 * @param {string} cls
 * @returns {Html}
 */
function areaViewHtml(cls) {
  const a = areaState(cls),
    ovr = dsAreaLine(OVR_KEY, cls);
  let h = html`<div class="mt-4 mb-8"><a href="#" data-dsback>← Dino spawns</a></div><h2 class="mt-4">${areaLabel(cls)}</h2><div class="crname mb-8">${a.n?.dlc ? html`<span class="chip">${a.n.dlc}</span>` : ''}<span class="key">${cls}</span></div>`;
  if (ovr)
    h = html`${h}<div class="note warn">An override line replaces this area’s normal spawns (<code>${OVR_KEY}</code>). What’s shown as normal below may not apply. It is kept as it is; edit it on the Lists &amp; overrides page.</div>`;
  if (!a.n)
    h = html`${h}<div class="note">This area isn’t in the game files${currentGameData() ? '' : ' (they haven’t been read yet)'}, so its normal creatures can’t be shown. You can still add creatures.</div>`;
  else h = html`${h}${normalCreaturesHtml(a)}`;
  return html`${h}${addedCreaturesHtml(a)}`;
}
/**
 * The area's normal creatures with their shares, and Remove here / Undo.
 * @param {AreaState} a
 * @returns {Html}
 */
function normalCreaturesHtml(a) {
  let h = html`<h2>Normal creatures</h2><div class="help mb-8">Share = how often a spawn here is this creature (or a group with it). “Now” includes your changes.</div><div class="crl">`;
  for (const p of a.per.sort((x, y) => y.before - x.before)) h = html`${h}${normalCreatureRowHtml(a, p)}`;
  h = html`${h}</div>`;
  const odd = a.removed.filter((r) => !a.per.some((p) => sameCls(p.cls, r)));
  if (!odd.length) return h;
  return html`${h}<div class="help mdwhy">Also listed as removed (not a normal creature here): ${joinHtml(
    odd.map(
      (c) =>
        html`${dinoName(c)} <button type="button" class="ltx" data-dsunrm="${c}" title="Undo" aria-label="Undo">×</button>`,
    ),
    ', ',
  )}</div>`;
}
/**
 * @param {AreaState} a
 * @param {CreatureShare} p
 * @returns {Html}
 */
function normalCreatureRowHtml(a, p) {
  const rm = a.isRemoved(p.cls),
    lim = a.limitOf(p.cls);
  const facts = `Share ${pct(p.before)}${Math.abs(p.now - p.before) > 0.05 ? ` · now ${pct(p.now)}` : ''}${groupSizeText(p.sizes)}${lim !== undefined ? ` · at most ${pct(lim * 100)} of the area` : ''}`;
  return html`<div class="crrow${rm ? ' bad' : ''}"><div class="crmain"><div class="crname"><b>${rm ? html`<s>${dinoName(p.cls)}</s>` : dinoName(p.cls)}</b>${rm ? html`<span class="chip bad">Removed here</span>` : ''}</div><div class="help">${facts}</div><div class="key">${p.cls}</div></div><div class="crbtns">${
    rm
      ? html`<button type="button" class="btn small" data-dsunrm="${p.cls}">Undo</button>`
      : html`<button type="button" class="btn small" data-dsrm="${p.cls}">Remove here</button>`
  }</div></div>`;
}
/**
 * " · groups of 2–4", " · groups of up to 3", or '' for single creatures.
 * @param {number[]} all
 * @returns {string}
 */
function groupSizeText(all) {
  const sizes = [...new Set(all)].sort((x, y) => x - y);
  if (sizes.length > 1) return ` · groups of ${sizes[0]}–${sizes[sizes.length - 1]}`;
  return sizes[0] > 1 ? ` · groups of up to ${sizes[0]}` : '';
}
/**
 * The creatures added to the area, with their share and limit.
 * @param {AreaState} a
 * @returns {Html}
 */
function addedCreaturesHtml(a) {
  let h = html`<h2>Added creatures</h2><div class="help mb-8">Share = how often a spawn here is this creature. Max = the most of this area it may fill (empty = no limit). Stored as <code>${ADD_KEY}</code>.</div><div class="crl">`;
  const limits = a.add?.node ? ueValues(ueList(a.add.node, 'NPCSpawnLimits')) : [];
  for (const e of a.added) h = html`${h}${addedCreatureRowHtml(e, a.total, limits)}`;
  if (!a.added.length) h = html`${h}<div class="help">None yet.</div>`;
  return html`${h}</div><div class="my-8"><button type="button" class="btn" data-dsadd="area">＋ Add a creature here</button></div>${dsState.pick === 'area' ? dsPickerHtml('area') : ''}`;
}
/**
 * @param {AddedEntry} e
 * @param {number} total  the area's total weight
 * @param {UeNode[]} limits  the area's added limits
 * @returns {Html}
 */
function addedCreatureRowHtml(e, total, limits) {
  const c = e.dinos[0] || '',
    lim = limits.find((l) => sameCls(ueText(l, 'NPCClassString'), c)),
    limV = lim ? ueNum(lim, 'MaxPercentageOfDesiredNumToAllow', 1) : null;
  return html`<div class="crrow"><div class="crmain"><div class="crname"><b>${e.dinos.map(dinoName).join(' + ') || 'No creature'}</b></div><div class="crres mt-6">Share <input type="number" min="0.01" max="99" step="any" data-dsshare="${e.j}" value="${formatNumber(Math.round((e.weight / total) * 1000) / 10)}">% Max <input type="number" min="0" max="100" step="any" data-dslimit="${e.j}" data-cls="${c}" value="${limV === null ? '' : formatNumber(Math.round(limV * 1000) / 10)}" placeholder="no limit">%</div><div class="key">${e.dinos.join(', ')} · weight ${formatNumber(Math.round(e.weight * 10000) / 10000)}</div></div><div class="crbtns"><button type="button" class="btn small" data-dsadddel="${e.j}">Remove</button></div></div>`;
}
/** @returns {Html} */
function dinoPageHtml() {
  if (!state.M) return emptyStateHtml('Open a server (or its Game.ini) first.', 'file');
  return dsState.open ? areaViewHtml(dsState.open) : dinoMainHtml();
}
function rerenderDinoPage() {
  rerenderPage(dinoPageHtml, wireDinoPage);
}

/* ---------- changes ---------- */
/**
 * The weight that gives an added entry SHARE % of the area, given the other entries' weights.
 * @param {string} cls
 * @param {number} j
 * @param {number} share
 * @returns {number}
 */
function weightForShare(cls, j, share) {
  const a = areaState(cls),
    others = a.total - (a.added.find((e) => e.j === j)?.weight || 0);
  return (share / (100 - share)) * others;
}
/**
 * Add creature DINO to area CLS (about 5% of it).
 * @param {string} cls
 * @param {string} dino
 */
function addToArea(cls, dino) {
  const a = areaState(cls);
  if (a.added.some((e) => e.dinos.some((d) => sameCls(d, dino))))
    return toast(`${dinoName(dino)} is already added here.`, true);
  const w = Math.round((0.05 / 0.95) * a.total * 10000) / 10000 || 0.05; // about 5% of the area
  const entry = ueListNode([
    { k: 'AnEntryName', v: ueStr(dinoName(dino)) },
    { k: 'EntryWeight', v: ueNumNode(w) },
    { k: 'NPCsToSpawnStrings', v: ueListNode([{ k: null, v: ueStr(dino) }]) },
  ]);
  if (a.add)
    dsEditLine(ADD_KEY, AREA_ID, a.add.i, (n) => void ueList(n, 'NPCSpawnEntries').items.push({ k: null, v: entry }));
  else
    dsAddLine(
      ADD_KEY,
      ueListNode([
        { k: AREA_ID, v: ueStr(cls) },
        { k: 'NPCSpawnEntries', v: ueListNode([{ k: null, v: entry }]) },
      ]),
    );
}
/**
 * Stop creature DINO spawning in area CLS.
 * @param {string} cls
 * @param {string} dino
 */
function removeFromArea(cls, dino) {
  const entry = ueListNode([{ k: 'NPCsToSpawnStrings', v: ueListNode([{ k: null, v: ueStr(dino) }]) }]),
    limit = ueListNode([{ k: 'NPCClassString', v: ueStr(dino) }]),
    sub = dsAreaLine(SUB_KEY, cls);
  if (sub)
    dsEditLine(SUB_KEY, AREA_ID, sub.i, (n) => {
      ueList(n, 'NPCSpawnEntries').items.push({ k: null, v: entry });
      ueList(n, 'NPCSpawnLimits').items.push({ k: null, v: limit });
    });
  else
    dsAddLine(
      SUB_KEY,
      ueListNode([
        { k: AREA_ID, v: ueStr(cls) },
        { k: 'NPCSpawnEntries', v: ueListNode([{ k: null, v: entry }]) },
        { k: 'NPCSpawnLimits', v: ueListNode([{ k: null, v: limit }]) },
      ]),
    );
}
/**
 * Let creature DINO spawn in area CLS again.
 * @param {string} cls
 * @param {string} dino
 */
function undoRemove(cls, dino) {
  const sub = dsAreaLine(SUB_KEY, cls);
  if (!sub) return;
  dsEditLine(SUB_KEY, AREA_ID, sub.i, (n) => {
    const en = ueList(n, 'NPCSpawnEntries'),
      li = ueList(n, 'NPCSpawnLimits');
    en.items = en.items.filter(
      (it) => !ueValues(ueList(asUeList(it.v), 'NPCsToSpawnStrings')).some((v) => sameCls(v.s, dino)),
    );
    li.items = li.items.filter((it) => !sameCls(ueText(it.v, 'NPCClassString'), dino));
    return en.items.length > 0;
  });
}
/**
 * A new "spawn more or less" line for creature tag TAG: normal spawns, no limit.
 * @param {string} tag
 * @returns {UeList}
 */
function multLineNode(tag) {
  return ueListNode([
    { k: 'DinoNameTag', v: ueRaw(tag) },
    { k: 'SpawnWeightMultiplier', v: ueNumNode(1) },
    { k: 'OverrideSpawnLimitPercentage', v: ueBoolNode(false) },
    { k: 'SpawnLimitPercentage', v: ueNumNode(0.1) },
  ]);
}
/**
 * Creature CLS was picked for TARGET (see dsState.pick).
 * @param {string} target
 * @param {string} cls
 */
function pickDino(target, cls) {
  dsState.pick = null;
  dsState.pickQ = '';
  if (target === 'mult') {
    const tag = dinoInfo(cls)?.tag;
    if (!tag) return toast(`No tag is known for ${cls}. Spawn changes everywhere need the creature’s tag.`, true);
    if (dsLines(MULT_KEY, 'DinoNameTag').some((l) => l.id && l.id.toLowerCase() === tag.toLowerCase()))
      return (toast(`${dinoName(cls)} is already listed.`, true), rerenderDinoPage());
    return dsAddLine(MULT_KEY, multLineNode(tag));
  }
  if (target === 'repl') {
    if (dsLines(REPL_KEY, 'FromClassName').some((l) => sameCls(l.id, cls)))
      return (toast(`${dinoName(cls)} is already listed.`, true), rerenderDinoPage());
    return dsAddLine(
      REPL_KEY,
      ueListNode([
        { k: 'FromClassName', v: ueStr(cls) },
        { k: 'ToClassName', v: ueStr('') },
      ]),
    );
  }
  if (target.startsWith('to:'))
    return dsEditLine(
      REPL_KEY,
      'FromClassName',
      Number(target.slice(3)),
      (n) => void ueSet(n, 'ToClassName', ueStr(cls)),
    );
  if (target === 'area') return addToArea(/** @type {string} */ (dsState.open), cls);
}
function wireDinoPage() {
  wireSearchBox('#dsQ', (v) => (dsState.q = v), rerenderDinoPage);
  wireSearchBox('#dsPickQ', (v) => (dsState.pickQ = v), rerenderDinoPage);
  wireRescanLink();
  onEachClick('[data-dsopen]', (el) => openSpawnArea(el.dataset.dsopen ?? null));
  onEachClick('[data-dsback]', (el, e) => {
    e.preventDefault();
    openSpawnArea(null);
  });
  wireDinoPicker();
  wireSpawnChanges();
  const cls = dsState.open;
  if (cls) wireSpawnArea(cls);
}
/**
 * Open spawn area CLS (null: the main page).
 * @param {string | null} cls
 */
function openSpawnArea(cls) {
  dsState.open = cls;
  dsState.pick = null;
  dsState.pickQ = '';
  rerenderDinoPage();
  $must('#main').scrollTop = 0;
}
/** Open or close the creature picker, and pick a listed creature or a typed name. */
function wireDinoPicker() {
  const togglePicker = (/** @type {string} */ target) => {
    dsState.pick = dsState.pick === target ? null : target;
    dsState.pickQ = '';
    rerenderDinoPage();
    $('#dsPickQ')?.focus();
  };
  onEachClick('[data-dsadd]', (el) => togglePicker(el.dataset.dsadd ?? ''));
  onEachClick('[data-dsreplto]', (el) => togglePicker(`to:${el.dataset.dsreplto}`));
  onEachClick('#dsPickClose', () => {
    dsState.pick = null;
    rerenderDinoPage();
  });
  onEachClick('[data-dspick]', (el) => pickDino(el.dataset.dspick ?? '', el.dataset.cls ?? ''));
  onEachClick('[data-dspicknew]', (el) => pickTypedDino(el.dataset.dspicknew ?? ''));
}
/**
 * Use what was typed in the picker: a tag (spawn more or less) or a class name.
 * @param {string} target
 */
function pickTypedDino(target) {
  const raw = dsState.pickQ.trim();
  if (target === 'mult') {
    if (!/^[A-Za-z0-9_]+$/.test(raw)) return toast('Type the creature’s tag (letters, numbers and _), e.g. Rex.', true);
    dsState.pick = null;
    dsState.pickQ = '';
    return dsAddLine(MULT_KEY, multLineNode(raw));
  }
  let v = raw.replace(/^.*[/.]/, '');
  if (v && !/_C$/i.test(v)) v += '_C';
  if (!/^[A-Za-z0-9_]+_C$/i.test(v)) return toast('Type a creature class name first, like Rex_Character_BP_C.', true);
  pickDino(target, v);
}
/** Spawn more or less, and replace or remove everywhere. */
function wireSpawnChanges() {
  $$('[data-dsm]').forEach((el) => (el.onchange = () => multFieldChanged(el)));
  onEachClick('[data-dsmdel]', (el) => dsEditLine(MULT_KEY, 'DinoNameTag', Number(el.dataset.dsmdel), () => false));
  onEachClick('[data-dsrepldel]', (el) =>
    dsEditLine(REPL_KEY, 'FromClassName', Number(el.dataset.dsrepldel), () => false),
  );
  onEachClick('[data-dsreplnone]', (el) =>
    dsEditLine(
      REPL_KEY,
      'FromClassName',
      Number(el.dataset.dsreplnone),
      (n) => void ueSet(n, 'ToClassName', ueStr('')),
    ),
  );
}
/**
 * A box or switch of a "spawn more or less" line changed.
 * @param {HTMLInputElement} el
 */
function multFieldChanged(el) {
  const k = el.dataset.k ?? '';
  if (k === 'OverrideSpawnLimitPercentage')
    return dsEditLine(MULT_KEY, 'DinoNameTag', Number(el.dataset.dsm), (n) => void ueSet(n, k, ueBoolNode(el.checked)));
  const v = Number(el.value);
  if (k === 'SpawnWeightMultiplier' && (!(v > 0) || !isFinite(v))) {
    toast(
      'Give a number above 0 (ARK ignores 0). To stop a creature spawning, use Replace or remove everywhere.',
      true,
    );
    return rerenderDinoPage();
  }
  if (k === 'SpawnLimitPercentage' && !(v >= 0 && v <= 100)) {
    toast('Give a percentage from 0 to 100.', true);
    return rerenderDinoPage();
  }
  dsEditLine(
    MULT_KEY,
    'DinoNameTag',
    Number(el.dataset.dsm),
    (n) => void ueSet(n, k, ueNumNode(k === 'SpawnLimitPercentage' ? v / 100 : v)),
  );
}
/**
 * One spawn area: remove or bring back creatures, change what was added.
 * @param {string} cls
 */
function wireSpawnArea(cls) {
  onEachClick('[data-dsrm]', (el) => removeFromArea(cls, el.dataset.dsrm ?? ''));
  onEachClick('[data-dsunrm]', (el) => undoRemove(cls, el.dataset.dsunrm ?? ''));
  onEachClick('[data-dsadddel]', (el) => removeAdded(cls, Number(el.dataset.dsadddel)));
  $$('[data-dsshare]').forEach((el) => (el.onchange = () => shareChanged(cls, el)));
  $$('[data-dslimit]').forEach((el) => (el.onchange = () => limitChanged(cls, el)));
}
/**
 * Take added entry J out of the area, with its creatures' limits.
 * @param {string} cls
 * @param {number} j
 */
function removeAdded(cls, j) {
  const a = areaState(cls),
    dinos = a.added.find((e) => e.j === j)?.dinos || [];
  dsEditLine(ADD_KEY, AREA_ID, addedLineIndex(cls), (n) => {
    const en = ueList(n, 'NPCSpawnEntries'),
      li = ueList(n, 'NPCSpawnLimits');
    en.items.splice(j, 1);
    li.items = li.items.filter((it) => !dinos.some((d) => sameCls(d, ueText(it.v, 'NPCClassString'))));
    return en.items.length > 0;
  });
}
/**
 * The share box of an added creature changed: set its weight to give that share.
 * @param {string} cls
 * @param {HTMLInputElement} el
 */
function shareChanged(cls, el) {
  const s = Number(el.value),
    j = Number(el.dataset.dsshare);
  if (!(s > 0 && s < 100)) {
    toast('Give a share above 0 and below 100 %.', true);
    return rerenderDinoPage();
  }
  const w = Math.round(weightForShare(cls, j, s) * 10000) / 10000;
  dsEditLine(
    ADD_KEY,
    AREA_ID,
    addedLineIndex(cls),
    (n) => void ueSet(asUeList(ueValues(ueList(n, 'NPCSpawnEntries'))[j]), 'EntryWeight', ueNumNode(w)),
  );
}
/**
 * The Max box of an added creature changed: set or remove its limit.
 * @param {string} cls
 * @param {HTMLInputElement} el
 */
function limitChanged(cls, el) {
  const raw = el.value.trim(),
    v = Number(raw),
    dino = el.dataset.cls;
  if (raw !== '' && !(v >= 0 && v <= 100)) {
    toast('Give a percentage from 0 to 100, or leave it empty for no limit.', true);
    return rerenderDinoPage();
  }
  dsEditLine(ADD_KEY, AREA_ID, addedLineIndex(cls), (n) => {
    const li = ueList(n, 'NPCSpawnLimits');
    li.items = li.items.filter((it) => !sameCls(ueText(it.v, 'NPCClassString'), dino));
    if (raw !== '')
      li.items.push({
        k: null,
        v: ueListNode([
          { k: 'NPCClassString', v: ueStr(dino) },
          { k: 'MaxPercentageOfDesiredNumToAllow', v: ueNumNode(v / 100) },
        ]),
      });
    if (!li.items.length) n.items = n.items.filter((it) => it.v !== li);
  });
}

/** Register this module's page. Called once by startup.js. */
export function initDinoSpawns() {
  registerPage({
    name: DINO_PAGE,
    icon: 'egg',
    group: 'advanced',
    order: 5,
    link: 'dsgo',
    needsFiles: true,
    needsGameData: true,
    settingsLinks: true,
    html: dinoPageHtml,
    wire: wireDinoPage,
  });
}
