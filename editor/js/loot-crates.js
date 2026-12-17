/* ---------- Loot crates page (ConfigOverrideSupplyCrateItems in Game.ini) ---------- */

import { GAME_SECTION } from './constants.js';
import { html, joinHtml } from './html.js';
import { $, $$, $must, LOOT_PAGE, formatNumber, isTruthy, state, openFile } from './state.js';
import {
  pickerHits,
  pickerHtml,
  pickerRowHtml,
  rerenderPage,
  wireClassNameInput,
  wireSearchBox,
  wordsFromClassName,
  onEachClick,
} from './components.js';
import { registerPage } from './pages.js';
import {
  currentGameData,
  gameDataArrived,
  gameDataList,
  gameDataStatusHtml,
  normalCrate,
  wireRescanLink,
} from './game-data.js';
import { itemName } from './crafting-costs.js';
import { askToConfirm } from './dialog.js';
import { toast, updateSaveButton } from './settings-pages.js';

/** @import { Html } from './html.js' */
/** @import { CrateEntry, LootEntry, LootSet } from './game-data.js' */

const LOOT_KEY = 'ConfigOverrideSupplyCrateItems';
/**
 * The search box, the crate open (null: the list), the entry whose item picker is open and its search, whether
 * the add-a-crate box is open, and the entries whose item chances are shown.
 * @type {{
 *   q: string, open: string | null, pick: string | null, pickQ: string, adding: boolean, chances: Set<string>
 * }}
 */
const lootState = { q: '', open: null, pick: null, pickQ: '', adding: false, chances: new Set() };

/**
 * One of ARK's nested values, e.g. (A=1,B="x",C=((D=2),(D=3))): a list of fields (k is null for an item without a
 * name), a quoted text, or anything else as it was written. Fields this page doesn't know stay in the node, in their
 * place, and are written back as they were.
 * @typedef {UeList | UeText} UeNode
 */
/**
 * A list value: its fields in order.
 * @typedef {{ t: 'list', items: UeItem[], s?: undefined }} UeList
 */
/**
 * A quoted text (str) or anything else as it was written (raw).
 * @typedef {{ t: 'str' | 'raw', s: string, items?: undefined }} UeText
 */
/**
 * A field of a list: its name (null for an item without one) and value.
 * @typedef {{ k: string | null, v: UeNode }} UeItem
 */
/**
 * A list value with these fields.
 * @param {UeItem[]} items
 * @returns {UeList}
 */
export const ueListNode = (items) => ({ t: 'list', items });
/**
 * Read one of ARK's nested values. Throws an Error when the text isn't one.
 * @param {unknown} text
 * @returns {UeNode}
 */
export function parseUeValue(text) {
  const s = String(text);
  let i = 0;
  const ws = () => {
    while (i < s.length && /\s/.test(s[i])) i++;
  };
  /** @returns {UeNode} */
  const value = () => {
    ws();
    if (s[i] === '(') {
      i++;
      /** @type {UeItem[]} */
      const items = [];
      ws();
      if (s[i] === ')') {
        i++;
        return ueListNode(items);
      }
      for (;;) {
        ws();
        const m = /^([A-Za-z_]\w*(?:\[\d+\])?)\s*=/.exec(s.slice(i));
        if (m) i += m[0].length;
        items.push({ k: m ? m[1] : null, v: value() });
        ws();
        if (s[i] === ',') i++;
        else if (s[i] === ')') {
          i++;
          return ueListNode(items);
        } else throw new Error('expected , or )');
      }
    }
    if (s[i] === '"') {
      const j = s.indexOf('"', i + 1);
      if (j < 0) throw new Error('unclosed quote');
      /** @type {UeText} */
      const v = { t: 'str', s: s.slice(i + 1, j) };
      i = j + 1;
      return v;
    }
    return rawValue();
  };
  /** @returns {UeText} a value written as it is, up to the next , ( ) or quote */
  const rawValue = () => {
    const m = /^[^,()"]*/.exec(s.slice(i));
    const raw = m ? m[0] : '';
    i += raw.length;
    return { t: 'raw', s: raw.trim() };
  };
  const v = value();
  ws();
  if (i !== s.length) throw new Error('extra text after the value');
  return v;
}
/**
 * A value as ARK writes it, e.g. (A=1,B="x").
 * @param {UeNode} n
 * @returns {string}
 */
export function formatUe(n) {
  if (n.t === 'list') return '(' + n.items.map((it) => (it.k ? it.k + '=' : '') + formatUe(it.v)).join(',') + ')';
  return n.t === 'str' ? `"${n.s}"` : n.s;
}
/**
 * A value written as it is (a number, True, a class name…).
 * @param {unknown} s
 * @returns {UeText}
 */
export const ueRaw = (s) => ({ t: 'raw', s: String(s) });
/**
 * A value written in quotes (a quote inside becomes ').
 * @param {unknown} s
 * @returns {UeText}
 */
export const ueStr = (s) => ({ t: 'str', s: String(s).replace(/"/g, "'") });
/**
 * True or False.
 * @param {unknown} b
 * @returns {UeNode}
 */
export const ueBoolNode = (b) => ueRaw(b ? 'True' : 'False');
/**
 * A number, short (see formatNumber).
 * @param {unknown} v
 * @returns {UeNode}
 */
export const ueNumNode = (v) => ueRaw(formatNumber(v));
/**
 * The value of field k of a list node, or undefined.
 * @param {UeNode} node
 * @param {string} k  the field's name (any case)
 * @returns {UeNode | undefined}
 */
function ueField(node, k) {
  return node?.t === 'list' ? node.items.find((it) => it.k && it.k.toLowerCase() === k.toLowerCase())?.v : undefined;
}
/**
 * The text of field k (quotes removed), or undefined when it is missing or a list.
 * @param {UeNode} node
 * @param {string} k  the field's name (any case)
 * @returns {string | undefined}
 */
export function ueText(node, k) {
  const v = ueField(node, k);
  return v && v.t !== 'list' ? v.s : undefined;
}
/**
 * Field k as a number, or d when it is missing or not a number.
 * @param {UeNode} node
 * @param {string} k  the field's name (any case)
 * @param {number} d
 * @returns {number}
 */
export function ueNum(node, k, d) {
  const t = ueText(node, k),
    v = Number(t);
  return t !== undefined && t !== '' && isFinite(v) ? v : d;
}
/**
 * Field k as true/false, or d when it is missing.
 * @param {UeNode} node
 * @param {string} k  the field's name (any case)
 * @param {boolean} d
 * @returns {boolean}
 */
export function ueBool(node, k, d) {
  const t = ueText(node, k);
  return t === undefined ? d : isTruthy(t);
}
/**
 * Set field k of a list node to v, in its place, or add it at the end.
 * @param {UeList} node
 * @param {string} k  the field's name (any case)
 * @param {UeNode} v
 */
export function ueSet(node, k, v) {
  const it = node.items.find((x) => x.k && x.k.toLowerCase() === k.toLowerCase());
  if (it) it.v = v;
  else node.items.push({ k, v });
}
/**
 * Field k of a list node as a list, made empty first if it is missing or not a list.
 * @param {UeList} node
 * @param {string} k  the field's name (any case)
 * @returns {UeList}
 */
export function ueList(node, k) {
  const v = ueField(node, k);
  if (v && v.t === 'list') return v;
  const empty = ueListNode([]);
  ueSet(node, k, empty);
  return empty;
}
/**
 * Node N as a list (an empty one for a text, which a list node's list fields never are).
 * @param {UeNode} n
 * @returns {UeList}
 */
export function asUeList(n) {
  return n.t === 'list' ? n : ueListNode([]);
}
/**
 * The values of a list node's items.
 * @param {UeList} list
 * @returns {UeNode[]}
 */
export const ueValues = (list) => list.items.map((it) => it.v);

/* ---------- overrides in Game.ini ---------- */
/**
 * A line of the overrides: its index, its text, and (when it can be read) its value and crate.
 * @typedef {{ i: number, raw: string, node: UeList | null, cls: string | null }} LootLine
 */
/** @typedef {LootLine & { node: UeList, cls: string }} ReadLootLine */
/** @returns {LootLine[]} the overrides in Game.ini */
function lootOverrides() {
  return (state.M?.getAll(GAME_SECTION, LOOT_KEY) || []).map((raw, i) => {
    /** @type {UeNode | null} */
    let node;
    try {
      node = parseUeValue(raw);
    } catch {
      node = null;
    }
    const cls = node && ueText(node, 'SupplyCrateClassString');
    return { i, raw, node: cls ? asUeList(/** @type {UeNode} */ (node)) : null, cls: cls || null };
  });
}
/**
 * @param {LootLine} o
 * @returns {o is ReadLootLine}
 */
const isReadLoot = (o) => o.node !== null && o.cls !== null;
/** @param {string[]} raws  the new lines */
function writeLootOverrides(raws) {
  openFile('M').setAll(GAME_SECTION, LOOT_KEY, raws);
  updateSaveButton();
}
/**
 * Whether two class names are the same (any case); false when one is missing.
 * @param {string | null | undefined} a
 * @param {string | null | undefined} b
 * @returns {boolean}
 */
export const sameCls = (a, b) => !!a && !!b && a.toLowerCase() === b.toLowerCase();
/**
 * Change the override of crate CLS with FN, write it back and redraw.
 * @param {string} cls
 * @param {(n: UeList) => unknown} fn
 */
function editLootOverride(cls, fn) {
  const list = lootOverrides(),
    e = list.filter(isReadLoot).find((x) => sameCls(x.cls, cls));
  if (!e) return;
  fn(e.node);
  const raws = list.map((x) => x.raw);
  raws[e.i] = formatUe(e.node);
  writeLootOverrides(raws);
  rerenderLootPage();
}

/**
 * A crate's name made from its class name, e.g. "Level 45".
 * @param {string} cls
 * @returns {string}
 */
function crateLabel(cls) {
  const s = cls
    .replace(/_C$/, '')
    .replace(/^Supply(Crate|Create)_?/, '')
    .replace(/Level0*(\d+)/g, 'Level $1')
    .replace(/Tier(\d+)/g, 'Tier $1');
  return wordsFromClassName(s, cls);
}
/**
 * @param {number} a
 * @param {number} b
 * @returns {string}  "a–b", or a when they are the same
 */
function lootRange(a, b) {
  return a === b ? formatNumber(a) : `${formatNumber(a)}–${formatNumber(b)}`;
}

/* ---------- a new override, from the crate's normal loot or empty ---------- */
// What a new entry, set or crate starts with when there is no normal loot to copy.
/** @type {Partial<LootEntry> & Omit<LootEntry, 'items' | 'weights'>} */
const NEW_LOOT_ENTRY = { weight: 1, minQty: 1, maxQty: 1, minQ: 0, maxQ: 0, bp: false, bpChance: 0 };
/** @type {Omit<LootSet, 'entries'> & { entries: (LootEntry | null)[] }} */
const NEW_LOOT_SET = { name: 'New set', min: 1, max: 1, power: 1, weight: 1, noRepeat: true, entries: [null] };
/** @type {{ minSets: number, maxSets: number, setsPower: number, noRepeat: boolean, sets: (LootSet | null)[] }} */
const NEW_LOOT_CRATE = { minSets: 1, maxSets: 1, setsPower: 1, noRepeat: true, sets: [null] };
/**
 * An entry's value for Game.ini, from normal loot E (or a new entry when null).
 * @param {LootEntry | null} e
 * @returns {UeList}
 */
function lootEntryNode(e) {
  const d = e || NEW_LOOT_ENTRY,
    items = d.items || [],
    w = d.weights || [];
  const n = ueListNode([
    { k: 'EntryWeight', v: ueNumNode(d.weight) },
    { k: 'ItemClassStrings', v: { t: 'list', items: items.map((c) => ({ k: null, v: ueStr(c) })) } },
    { k: 'ItemsWeights', v: { t: 'list', items: items.map((_, j) => ({ k: null, v: ueNumNode(w[j] ?? 1) })) } },
    { k: 'MinQuantity', v: ueNumNode(d.minQty) },
    { k: 'MaxQuantity', v: ueNumNode(d.maxQty) },
    { k: 'MinQuality', v: ueNumNode(d.minQ) },
    { k: 'MaxQuality', v: ueNumNode(d.maxQ) },
    { k: 'bForceBlueprint', v: ueBoolNode(d.bp) },
    { k: 'ChanceToBeBlueprintOverride', v: ueNumNode(d.bpChance) },
  ]);
  if (d.name) n.items.unshift({ k: 'ItemEntryName', v: ueStr(d.name) });
  return n;
}
/**
 * A set's value for Game.ini, from normal loot ST (or a new set when null).
 * @param {(Omit<LootSet, 'entries'> & { entries: (LootEntry | null)[] }) | null} st
 * @returns {UeList}
 */
function lootSetNode(st) {
  const d = st || NEW_LOOT_SET;
  return ueListNode([
    { k: 'SetName', v: ueStr(d.name) },
    { k: 'MinNumItems', v: ueNumNode(d.min) },
    { k: 'MaxNumItems', v: ueNumNode(d.max) },
    { k: 'NumItemsPower', v: ueNumNode(d.power) },
    { k: 'SetWeight', v: ueNumNode(d.weight) },
    { k: 'bItemsRandomWithoutReplacement', v: ueBoolNode(d.noRepeat) },
    { k: 'ItemEntries', v: ueListNode(d.entries.map((e) => ({ k: null, v: lootEntryNode(e) }))) },
  ]);
}
/**
 * A crate override for Game.ini: a copy of its normal loot C, or (APPEND, or no normal loot) one new set.
 * @param {string} cls
 * @param {CrateEntry | null} c
 * @param {boolean} append
 * @returns {UeList}
 */
function lootCrateNode(cls, c, append) {
  const d = c && !append ? c : NEW_LOOT_CRATE;
  return ueListNode([
    { k: 'SupplyCrateClassString', v: ueStr(cls) },
    { k: 'MinItemSets', v: ueNumNode(d.minSets) },
    { k: 'MaxItemSets', v: ueNumNode(d.maxSets) },
    { k: 'NumItemSetsPower', v: ueNumNode(d.setsPower) },
    { k: 'bSetsRandomWithoutReplacement', v: ueBoolNode(d.noRepeat) },
    { k: 'bAppendItemSets', v: ueBoolNode(append) },
    { k: 'ItemSets', v: ueListNode(d.sets.map((st) => ({ k: null, v: lootSetNode(st) }))) },
  ]);
}
/**
 * Add an override for crate CLS (see lootCrateNode) and open it.
 * @param {string} cls
 * @param {boolean} append
 */
function addLootOverride(cls, append) {
  const raws = lootOverrides().map((x) => x.raw);
  raws.push(formatUe(lootCrateNode(cls, normalCrate(cls), append)));
  writeLootOverrides(raws);
  lootState.open = cls;
  rerenderLootPage();
}

/* ---------- where a page control points in an override: c, s2, s2.e1, s2.e1.w3 ---------- */
/**
 * The node a page control points at: c (the crate), s2 (set 2), s2.e1 (its entry 1); null when it is gone.
 * @param {UeList} root
 * @param {string} path
 * @returns {UeList | null}
 */
function lootNodeAt(root, path) {
  let n = root;
  for (const p of path.split('.')) {
    if (p === 'c') continue;
    const m = /^([se])(\d+)$/.exec(p);
    if (!m) break;
    const next = ueValues(ueList(n, m[1] === 's' ? 'ItemSets' : 'ItemEntries'))[Number(m[2])];
    if (!next) return null;
    n = asUeList(next);
  }
  return n;
}
/**
 * The items an entry can drop: by path (Items) first, then by class name, as ARK counts them for ItemsWeights.
 * @param {UeList} e
 * @returns {{ src: string, idx: number, cls: string }[]}
 */
function lootEntryItems(e) {
  /** @type {{ src: string, idx: number, cls: string }[]} */
  const out = [];
  ueValues(ueList(e, 'Items')).forEach((v, idx) =>
    out.push({ src: 'Items', idx, cls: (v.s || '').replace(/^.*[./]|'$/g, '') }),
  );
  ueValues(ueList(e, 'ItemClassStrings')).forEach((v, idx) =>
    out.push({ src: 'ItemClassStrings', idx, cls: /** @type {string} */ (v.s) }),
  );
  return out;
}
/**
 * The weights of an entry's N items (1 when missing).
 * @param {UeList} e
 * @param {number} n
 * @returns {number[]}
 */
function lootWeights(e, n) {
  const w = ueValues(ueList(e, 'ItemsWeights')).map((v) => Number(v.s));
  return Array.from({ length: n }, (_, j) => (isFinite(w[j]) ? w[j] : 1));
}
/**
 * The items, with each one's chance when they differ.
 * @param {string[]} items
 * @param {number[]} weights
 * @returns {Html}
 */
function itemsDropText(items, weights) {
  const total = weights.reduce((a, b) => a + b, 0) || 1,
    even = weights.every((w) => w === weights[0]);
  return joinHtml(
    items.map(
      (c, j) =>
        html`${itemName(c)}${items.length > 1 && !even ? html` <span class="help">${Math.round((weights[j] / total) * 100)}%</span>` : ''}`,
    ),
    ', ',
  );
}

/* ---------- normal loot (read from the game files) ---------- */
/**
 * @param {CrateEntry} c
 * @returns {Html}  the crate's normal loot
 */
function normalLootHtml(c) {
  let h = html`<div class="help mt-4 mb-8">Gives ${lootRange(c.minSets, c.maxSets)} of these ${c.sets.length} set${c.sets.length === 1 ? '' : 's'}${c.noRepeat ? ', never the same set twice' : ''}. Item quality ×${lootRange(c.minQ, c.maxQ)}.</div>`;
  if (c.missing)
    h = html`${h}<div class="note warn">This crate’s loot file (<code>${c.missing}</code>) wasn’t found, so its normal loot can’t be shown.</div>`;
  return html`${h}${c.sets.map(normalSetHtml)}`;
}
/**
 * @param {LootSet} st
 * @returns {Html}
 */
function normalSetHtml(st) {
  let h = html`<div class="ltset"><div class="crname"><b>${st.name || 'Set'}</b><span class="help">${lootRange(st.min, st.max)} item${st.max === 1 ? '' : 's'} · weight ${formatNumber(st.weight)}</span></div>`;
  if (st.missing) h = html`${h}<div class="help mdwhy">Its loot file (<code>${st.missing}</code>) wasn’t found.</div>`;
  return html`${h}${st.entries.map(normalEntryHtml)}</div>`;
}
/**
 * @param {LootEntry} e
 * @returns {Html}
 */
function normalEntryHtml(e) {
  const blueprint = e.bp ? ' · always a blueprint' : e.bpChance ? ` · ${Math.round(e.bpChance * 100)}% blueprint` : '';
  return html`<div class="ltent"><div>${
    e.items.length
      ? itemsDropText(
          e.items,
          e.items.map((_, j) => e.weights[j] ?? 1),
        )
      : html`<span class="help">No items</span>`
  }</div><div class="help">Quantity ${lootRange(e.minQty, e.maxQty)} · quality ${lootRange(e.minQ, e.maxQ)}${blueprint} · weight ${formatNumber(e.weight)}</div></div>`;
}

/* ---------- the override editor ---------- */
/**
 * A number box of an override.
 * @param {string} path  where it points (see lootNodeAt)
 * @param {string} k  its field
 * @param {number} v
 * @param {string} title
 * @returns {Html}
 */
function lootNum(path, k, v, title) {
  return html`<input type="number" min="0" step="any" data-lf="${path}" data-lk="${k}" data-lt="n" value="${formatNumber(v)}" title="${title}">`;
}
/**
 * A number box for a chance stored as 0–1 and shown in %.
 * @param {string} path
 * @param {string} k
 * @param {number} v
 * @param {string} title
 * @returns {Html}
 */
function lootPercent(path, k, v, title) {
  return html`<input type="number" min="0" step="any" data-lf="${path}" data-lk="${k}" data-lt="pct" value="${formatNumber(Math.round(v * 1000) / 10)}" title="${title}">`;
}
/**
 * @param {string} path
 * @param {string} k
 * @param {boolean} on
 * @param {{ label: string, title: string }} text
 * @returns {Html}  a check box of an override
 */
function lootCheck(path, k, on, { label, title }) {
  return html`<label class="help" title="${title}"><input type="checkbox" data-lf="${path}" data-lk="${k}" data-lt="b" ${on ? 'checked' : ''}> ${label}</label>`;
}
/**
 * @param {string} path  the entry the item goes to
 * @returns {Html}  the item picker
 */
function lootPickerHtml(path) {
  const items = gameDataList('stacks');
  return html`<div class="mssec my-6">${pickerHtml({
    id: 'ltPickQ',
    query: lootState.pickQ,
    placeholder: items.length
      ? 'Search the game’s and mods’ items…'
      : 'Item class name, e.g. PrimalItemResource_Stone_C',
    toolbarClass: 'm-0 mb-6',
    buttons: html`<button type="button" class="btn" data-ltpicknew="${path}" title="Add what you typed as a class name">Add by class name</button><button type="button" class="btn" id="ltPickClose">Close</button>`,
    hits: pickerHits(items, lootState.pickQ, 30, (i) => i.name + ' ' + i.cls),
    row: (i) =>
      pickerRowHtml(
        i,
        html`<button type="button" class="btn small primary" data-ltpickadd="${path}" data-cls="${i.cls}">Add</button>`,
      ),
    noMatch: html`<div class="help">No item matches. Mod item? Type its class name and click <b>Add by class name</b>.</div>`,
  })}</div>`;
}
/**
 * An entry of the override: its items (and their chances), quantity, quality, blueprint and weight.
 * @param {UeList} e
 * @param {string} path
 * @returns {Html}
 */
function lootEntryHtml(e, path) {
  const items = lootEntryItems(e),
    w = lootWeights(e, items.length),
    total = w.reduce((a, b) => a + b, 0) || 1,
    edit = lootState.chances.has(path),
    even = w.every((x) => x === w[0]);
  const chips = items.map(
    (it, j) =>
      html`<span class="ltitem"><b>${itemName(it.cls)}</b>${
        items.length > 1 && edit
          ? html` <input type="number" min="0" step="any" data-lf="${path}" data-lk="w${j}" data-lt="n" value="${formatNumber(w[j])}" title="Weight: how often this item is picked (${Math.round((w[j] / total) * 100)}%)">`
          : items.length > 1 && !even
            ? html` <span class="help">${Math.round((w[j] / total) * 100)}%</span>`
            : ''
      }<button type="button" class="ltx" data-ltdelitem="${path}" data-j="${j}" title="Remove ${itemName(it.cls)}" aria-label="Remove ${itemName(it.cls)}">×</button></span>`,
  );
  return html`<div class="ltent"><div class="crres">${items.length ? chips : html`<span class="chip bad">No items yet</span>`}<button type="button" class="btn small" data-ltpick="${path}">＋ Item</button>${
    items.length > 1
      ? html`<button type="button" class="btn small" data-ltchances="${path}" title="How often each item is picked, when the entry gives one">${edit ? 'Done' : 'Chances'}</button>`
      : ''
  }</div>${lootState.pick === path ? lootPickerHtml(path) : ''}<div class="crres mt-6">Quantity ${lootNum(path, 'MinQuantity', ueNum(e, 'MinQuantity', 1), 'Smallest amount')}–${lootNum(path, 'MaxQuantity', ueNum(e, 'MaxQuantity', 1), 'Largest amount')} Quality ${lootNum(path, 'MinQuality', ueNum(e, 'MinQuality', 0), 'Lowest quality (0 = primitive)')}–${lootNum(path, 'MaxQuality', ueNum(e, 'MaxQuality', 0), 'Highest quality')} Blueprint ${lootPercent(path, 'ChanceToBeBlueprintOverride', ueNum(e, 'ChanceToBeBlueprintOverride', 0), 'Chance it is a blueprint instead of the item, in %')}% ${lootCheck(path, 'bForceBlueprint', ueBool(e, 'bForceBlueprint', false), { label: 'Always a blueprint', title: 'Always give a blueprint, never the item itself' })} Weight ${lootNum(path, 'EntryWeight', ueNum(e, 'EntryWeight', 1), 'How often this entry is picked compared with the others in the set')}<button type="button" class="btn small" data-ltdelent="${path}">Remove</button></div></div>`;
}
/**
 * A set of the override: name, number of items, weight and its entries.
 * @param {UeNode} node
 * @param {number} si  its place
 * @returns {Html}
 */
function lootSetHtml(node, si) {
  const st = asUeList(node);
  const p = `s${si}`,
    entries = ueValues(ueList(st, 'ItemEntries')).map(asUeList);
  return html`<div class="ltset"><div class="crres"><input class="grow min-w-160" type="text" data-lf="${p}" data-lk="SetName" data-lt="s" value="${ueText(st, 'SetName') || ''}" placeholder="Set name"> Gives ${lootNum(p, 'MinNumItems', ueNum(st, 'MinNumItems', 1), 'Fewest entries it gives')}–${lootNum(p, 'MaxNumItems', ueNum(st, 'MaxNumItems', 1), 'Most entries it gives')} items Weight ${lootNum(p, 'SetWeight', ueNum(st, 'SetWeight', 1), 'How often this set is picked compared with the other sets')} ${lootCheck(p, 'bItemsRandomWithoutReplacement', ueBool(st, 'bItemsRandomWithoutReplacement', true), { label: 'Never the same entry twice', title: 'Each entry can be picked only once per crate' })}<button type="button" class="btn small" data-ltdelset="${si}">Remove set</button></div>${entries.length ? '' : html`<div class="help mdwhy">This set has no entries.</div>`}${entries.map((e, ei) => lootEntryHtml(e, `${p}.e${ei}`))}<div class="mt-8"><button type="button" class="btn small" data-ltaddent="${si}">＋ Add an entry</button></div></div>`;
}
/**
 * The override's editor: replace or append, number of sets, and the sets.
 * @param {ReadLootLine} o
 * @returns {Html}
 */
function lootEditorHtml(o) {
  const n = o.node,
    append = ueBool(n, 'bAppendItemSets', false),
    sets = ueValues(ueList(n, 'ItemSets'));
  return html`<div class="crres mt-4 mb-10"><button type="button" class="btn ${append ? '' : 'primary'}" data-ltmode="replace">Replace the normal loot</button><button type="button" class="btn ${append ? 'primary' : ''}" data-ltmode="append">Add to the normal loot</button></div><div class="help mb-8">${
    append
      ? 'The sets below are added to the crate’s normal sets.'
      : 'The crate gives only the sets below, instead of its normal loot.'
  }</div><div class="crres mb-10">Gives ${lootNum('c', 'MinItemSets', ueNum(n, 'MinItemSets', 1), 'Fewest sets per crate')}–${lootNum('c', 'MaxItemSets', ueNum(n, 'MaxItemSets', 1), 'Most sets per crate')} sets per crate ${lootCheck('c', 'bSetsRandomWithoutReplacement', ueBool(n, 'bSetsRandomWithoutReplacement', true), { label: 'Never the same set twice', title: 'Each set can be picked only once per crate' })}</div>${sets.length ? '' : html`<div class="note warn">No sets: this crate will be empty.</div>`}${sets.map(lootSetHtml)}<div class="my-10"><button type="button" class="btn" data-ltaddset>＋ Add a set</button></div>`;
}

/* ---------- the pages ---------- */
/**
 * A crate on the list: its normal loot (null when not in the game files) and its overrides.
 * @typedef {{ cls: string, normal: CrateEntry | null, ov: ReadLootLine[] }} CrateRow
 */
/** @returns {{ rows: CrateRow[], bad: LootLine[] }} every crate, and the lines that can't be read */
function crateListRows() {
  const overrides = lootOverrides(),
    /** @type {Map<string, CrateRow>} */
    rows = new Map();
  for (const c of currentGameData()?.crates || []) rows.set(c.cls.toLowerCase(), { cls: c.cls, normal: c, ov: [] });
  for (const o of overrides.filter(isReadLoot)) {
    const k = o.cls.toLowerCase();
    let row = rows.get(k);
    if (!row) rows.set(k, (row = { cls: o.cls, normal: null, ov: [] }));
    row.ov.push(o);
  }
  return { rows: [...rows.values()], bad: overrides.filter((o) => !o.cls) };
}
/**
 * @param {CrateRow} r
 * @returns {Html}  the crate's chips: level, DLC, changed, listed twice, not in the game files
 */
function crateChipsHtml(r) {
  const c = r.normal,
    o = r.ov[0];
  let h = c ? normalCrateChipsHtml(c) : html``;
  if (o)
    h = html`${h}<span class="chip new">${ueBool(o.node, 'bAppendItemSets', false) ? 'Extra loot added' : 'Loot changed'}</span>`;
  if (r.ov.length > 1) h = html`${h}<span class="chip bad">Listed ${r.ov.length} times</span>`;
  if (!c && state.mode === 'api' && gameDataArrived()) h = html`${h}<span class="chip">Not in the game files</span>`;
  return h;
}
/**
 * @param {CrateEntry} c
 * @returns {Html}
 */
function normalCrateChipsHtml(c) {
  let h = html``;
  if (c.level) h = html`${h}<span class="chip">Needs level ${c.level}</span>`;
  if (c.dlc) h = html`${h}<span class="chip">${c.dlc}</span>`;
  return h;
}
/** @returns {Html} the list of crates */
function crateListHtml() {
  const { rows, bad } = crateListRows(),
    q = lootState.q.toLowerCase(),
    shown = rows.filter(
      (r) => !q || (crateLabel(r.cls) + ' ' + r.cls + ' ' + (r.normal?.dlc || '')).toLowerCase().includes(q),
    );
  let h = html`${crateListHeadHtml()}${crateCountHtml(rows, shown, q)}`;
  for (const o of bad)
    h = html`${h}<div class="crrow bad"><div class="crmain"><div><b>Couldn’t read this entry</b> <span class="help">It is kept exactly as it is. Edit it on the Lists &amp; overrides page.</span></div><div class="key">${o.raw.slice(0, 300)}${o.raw.length > 300 ? '…' : ''}</div></div></div>`;
  if (!rows.length && !bad.length)
    h = html`${h}<div class="empty">${state.mode === 'api' ? 'No crates yet.' : 'No crate changes in this Game.ini. Add a crate by its class name.'}</div>`;
  return html`${h}${crateGroupsHtml(shown)}`;
}
/**
 * The title, the search box and the "add by class name" box.
 * @returns {Html}
 */
function crateListHeadHtml() {
  let h = html`<h2 class="mt-4">Loot crates</h2>\n  <div class="note">Change what supply drops (beacons), cave crates and ocean crates give. Open a crate to see its normal loot, read from this server’s game files, then change it or add to it. Changes take effect after <b>Save</b> and ${state.mode === 'api' ? html`a <b>Restart</b>` : 'a restart'}. Stored in Game.ini as <code>${LOOT_KEY}</code>.</div>`;
  h = html`${h}${gameDataStatusHtml()}`;
  h = html`${h}<div class="toolbar"><input type="search" id="ltQ" placeholder="Search crates, e.g. level 45, cave, ocean…" value="${lootState.q}"><button type="button" class="btn" id="ltAdd">＋ Crate by class name</button></div>`;
  if (lootState.adding)
    h = html`${h}<div class="mssec"><b>Add a crate by its class name</b><div class="help mt-6 mb-8">For mod crates, or crates of maps whose files aren’t installed. It looks like <code>SupplyCrate_Level03_C</code>.</div><div class="toolbar m-0"><input type="text" id="ltNew" placeholder="SupplyCrate_…_C" spellcheck="false"><button type="button" class="btn primary" id="ltNewOk">Add</button><button type="button" class="btn" id="ltNewCancel">Cancel</button></div></div>`;
  return h;
}
/**
 * @param {CrateRow[]} rows
 * @param {CrateRow[]} shown
 * @param {string} q  the search
 * @returns {Html}  "40 crates · 2 changed · 5 shown"
 */
function crateCountHtml(rows, shown, q) {
  const changed = rows.filter((r) => r.ov.length).length;
  return html`<div class="help mb-8">${rows.length} crate${rows.length === 1 ? '' : 's'}${changed ? ` · ${changed} changed` : ''}${q ? ` · ${shown.length} shown` : ''}</div>`;
}
/**
 * The crates by DLC (Base game first by name), then crates that are only in Game.ini.
 * @param {CrateRow[]} shown
 * @returns {Html}
 */
function crateGroupsHtml(shown) {
  /** @type {string | null} */
  let group = null;
  let h = html`<div class="crl">`;
  for (const r of shown.sort(
    (a, b) =>
      (a.normal?.dlc || '').localeCompare(b.normal?.dlc || '') ||
      crateLabel(a.cls).localeCompare(crateLabel(b.cls), undefined, { numeric: true }),
  )) {
    const g = r.normal ? r.normal.dlc || 'Base game' : 'Other crates';
    if (g !== group) {
      group = g;
      h = html`${h}</div><h2>${g}</h2><div class="crl">`;
    }
    h = html`${h}${crateRowHtml(r)}`;
  }
  return html`${h}</div>`;
}
/**
 * @param {CrateRow} r
 * @returns {Html}
 */
function crateRowHtml(r) {
  const c = r.normal,
    sum = c ? `${c.sets.length} set${c.sets.length === 1 ? '' : 's'} · gives ${lootRange(c.minSets, c.maxSets)}` : '';
  return html`<div class="crrow"><div class="crmain"><div class="crname"><b>${crateLabel(r.cls)}</b>${crateChipsHtml(r)}</div><div class="help">${sum}</div><div class="key">${r.cls}</div></div><div class="crbtns"><button type="button" class="btn small" data-ltopen="${r.cls}">Open</button></div></div>`;
}
/**
 * One crate: its override's editor, or its normal loot with Change and Add.
 * @param {string} cls
 * @returns {Html}
 */
function crateViewHtml(cls) {
  const c = normalCrate(cls),
    ovs = lootOverrides()
      .filter(isReadLoot)
      .filter((o) => sameCls(o.cls, cls)),
    o = ovs[0];
  let h = html`<div class="mt-4 mb-8"><a href="#" data-ltback>← All crates</a></div><h2 class="mt-4">${crateLabel(cls)}</h2><div class="crname mb-8">${crateChipsHtml({ cls, normal: c, ov: ovs })}<span class="key">${cls}</span></div>`;
  if (ovs.length > 1)
    h = html`${h}<div class="note warn">This crate is listed ${ovs.length} times in Game.ini. ARK uses only one; this page edits the first. Remove the others on the Lists &amp; overrides page.</div>`;
  if (!o) {
    if (!c) return html`${h}<div class="empty">This crate has no changes, and it isn’t in the game files.</div>`;
    return html`${h}<div class="crres mb-10"><button type="button" class="btn primary" data-ltcopy>Change this crate’s loot</button><button type="button" class="btn" data-ltappend>Add extra loot</button></div><div class="help mb-8"><b>Change</b> starts from the normal loot below. <b>Add</b> keeps the normal loot and adds sets of your own.</div><h2>Normal loot</h2>${normalLootHtml(c)}`;
  }
  h = html`${h}${lootEditorHtml(o)}`;
  if (c)
    h = html`${h}<details class="mt-10"><summary class="help">Normal loot (for comparison)</summary>${normalLootHtml(c)}</details>`;
  return html`${h}<div class="mt-14"><button type="button" class="btn" data-ltreset>Undo all changes to this crate</button></div>`;
}
/** @returns {Html} */
function lootPageHtml() {
  if (!state.M) return html`<div class="empty">Open a server (or its Game.ini) first.</div>`;
  return lootState.open ? crateViewHtml(lootState.open) : crateListHtml();
}
function rerenderLootPage() {
  rerenderPage(lootPageHtml, wireLootPage);
}
/**
 * Open crate CLS (null: the list).
 * @param {string | null} cls
 */
function openLootView(cls) {
  lootState.open = cls;
  lootState.pick = null;
  lootState.pickQ = '';
  lootState.chances.clear();
  rerenderLootPage();
  $must('#main').scrollTop = 0;
}

/* ---------- events ---------- */
/**
 * Set field K of NODE from box EL (type T: b, s, n or pct; field w3: item 3's weight). False when the number
 * isn't one.
 * @param {UeList} node
 * @param {string} k
 * @param {string} t
 * @param {HTMLInputElement} el
 * @returns {false | void}
 */
function setLootValue(node, k, t, el) {
  if (t === 'b') return ueSet(node, k, ueBoolNode(el.checked));
  if (t === 's') return ueSet(node, k, ueStr(el.value.trim()));
  const v = Number(el.value);
  if (el.value.trim() === '' || !isFinite(v) || v < 0) {
    toast('Give a number of 0 or more.', true);
    return false;
  }
  if (/^w\d+$/.test(k)) {
    const j = Number(k.slice(1)),
      w = lootWeights(node, lootEntryItems(node).length);
    w[j] = v;
    ueSet(node, 'ItemsWeights', ueListNode(w.map((x) => ({ k: null, v: ueNumNode(x) }))));
    return;
  }
  ueSet(node, k, ueNumNode(t === 'pct' ? Math.min(v, 100) / 100 : v));
}
function wireLootPage() {
  const cls = lootState.open;
  wireSearchBox('#ltQ', (v) => (lootState.q = v), rerenderLootPage);
  wireSearchBox('#ltPickQ', (v) => (lootState.pickQ = v), rerenderLootPage);
  wireRescanLink();
  wireCrateList();
  if (!cls) return;
  wireCrateEditor(cls);
  wireLootSets(cls);
  wireLootItemPicker(cls);
  wireLootFields(cls);
}
/** The list of crates: open one, add one by its class name. */
function wireCrateList() {
  onEachClick('[data-ltopen]', (el) => openLootView(el.dataset.ltopen ?? ''));
  onEachClick('[data-ltback]', (el, e) => {
    e.preventDefault();
    openLootView(null);
  });
  onEachClick('#ltAdd', () => {
    lootState.adding = true;
    rerenderLootPage();
    $('#ltNew')?.focus();
  });
  onEachClick('#ltNewCancel', () => {
    lootState.adding = false;
    rerenderLootPage();
  });
  wireClassNameInput('lt', 'a crate', (v) => {
    lootState.adding = false;
    if (!lootOverrides().some((o) => sameCls(o.cls, v)) && !normalCrate(v)) addLootOverride(v, false);
    else openLootView(v);
  });
}
/**
 * One crate: change or add to its loot, undo all, replace or append.
 * @param {string} cls
 */
function wireCrateEditor(cls) {
  onEachClick('[data-ltcopy]', () => addLootOverride(cls, false));
  onEachClick('[data-ltappend]', () => addLootOverride(cls, true));
  onEachClick('[data-ltreset]', async () => {
    if (
      !(await askToConfirm(
        `Undo all changes to ${crateLabel(cls)}?\n\nIt goes back to its normal loot (after Save and a restart).`,
      ))
    )
      return;
    writeLootOverrides(
      lootOverrides()
        .filter((o) => !sameCls(o.cls, cls))
        .map((o) => o.raw),
    );
    rerenderLootPage();
  });
  onEachClick('[data-ltmode]', (el) =>
    editLootOverride(cls, (n) => ueSet(n, 'bAppendItemSets', ueBoolNode(el.dataset.ltmode === 'append'))),
  );
}
/**
 * The node at PATH of override N, which the page's buttons only point at while it is there.
 * @param {UeList} n
 * @param {string | undefined} path
 * @returns {UeList}
 */
function lootNodeShown(n, path) {
  const node = lootNodeAt(n, path ?? '');
  if (!node) throw new Error(`The crate has no ${path}.`);
  return node;
}
/**
 * Add and remove sets, entries and items; show or hide an entry's chances.
 * @param {string} cls
 */
function wireLootSets(cls) {
  onEachClick('[data-ltaddset]', () =>
    editLootOverride(cls, (n) => ueList(n, 'ItemSets').items.push({ k: null, v: lootSetNode(null) })),
  );
  onEachClick('[data-ltdelset]', async (el) => {
    if (!(await askToConfirm('Remove this set and all its entries?'))) return;
    editLootOverride(cls, (n) => ueList(n, 'ItemSets').items.splice(Number(el.dataset.ltdelset), 1));
  });
  onEachClick('[data-ltaddent]', (el) =>
    editLootOverride(cls, (n) =>
      ueList(lootNodeShown(n, `s${el.dataset.ltaddent}`), 'ItemEntries').items.push({
        k: null,
        v: lootEntryNode(null),
      }),
    ),
  );
  onEachClick('[data-ltdelent]', (el) => {
    const [s, e] = (el.dataset.ltdelent ?? '').split('.');
    editLootOverride(cls, (n) => ueList(lootNodeShown(n, s), 'ItemEntries').items.splice(Number(e.slice(1)), 1));
  });
  onEachClick('[data-ltdelitem]', (el) =>
    editLootOverride(cls, (n) => removeLootItem(lootNodeShown(n, el.dataset.ltdelitem), Number(el.dataset.j))),
  );
  onEachClick('[data-ltchances]', (el) => {
    const p = el.dataset.ltchances ?? '';
    if (!lootState.chances.delete(p)) lootState.chances.add(p);
    rerenderLootPage();
  });
}
/**
 * Take item J out of entry E, with its weight (and an Items list it empties).
 * @param {UeList} e
 * @param {number} j
 */
function removeLootItem(e, j) {
  const items = lootEntryItems(e),
    w = lootWeights(e, items.length);
  const from = ueList(e, items[j].src);
  from.items.splice(items[j].idx, 1);
  if (items[j].src === 'Items' && !from.items.length) e.items = e.items.filter((x) => x.v !== from);
  w.splice(j, 1);
  ueSet(e, 'ItemsWeights', ueListNode(w.map((x) => ({ k: null, v: ueNumNode(x) }))));
}
/**
 * The item picker of an entry: open, close, add a listed item or a typed class name.
 * @param {string} cls
 */
function wireLootItemPicker(cls) {
  onEachClick('[data-ltpick]', (el) => {
    lootState.pick = lootState.pick === el.dataset.ltpick ? null : (el.dataset.ltpick ?? null);
    lootState.pickQ = '';
    rerenderLootPage();
    $('#ltPickQ')?.focus();
  });
  onEachClick('#ltPickClose', () => {
    lootState.pick = null;
    rerenderLootPage();
  });
  /** @type {(path: string | undefined, itemCls: string | undefined) => void} */
  const addItem = (path, itemCls) =>
    editLootOverride(cls, (n) => {
      const e = lootNodeShown(n, path),
        w = lootWeights(e, lootEntryItems(e).length);
      ueList(e, 'ItemClassStrings').items.push({ k: null, v: ueStr(itemCls) });
      w.push(1);
      ueSet(e, 'ItemsWeights', ueListNode(w.map((x) => ({ k: null, v: ueNumNode(x) }))));
      lootState.pickQ = '';
    });
  onEachClick('[data-ltpickadd]', (el) => addItem(el.dataset.ltpickadd, el.dataset.cls));
  onEachClick('[data-ltpicknew]', (el) => {
    let v = lootState.pickQ.trim().replace(/^.*[/.]/, '');
    if (v && !/_C$/.test(v)) v += '_C';
    if (!/^[A-Za-z0-9_]+_C$/.test(v)) {
      toast('Type an item class name first, like PrimalItemResource_Stone_C.', true);
      return;
    }
    addItem(el.dataset.ltpicknew, v);
  });
}
/**
 * Every number box and switch of the crate's override.
 * @param {string} cls
 */
function wireLootFields(cls) {
  $$('[data-lf]').forEach(
    (el) =>
      (el.onchange = () => {
        let ok = true;
        const list = lootOverrides(),
          o = list.filter(isReadLoot).find((x) => sameCls(x.cls, cls));
        if (!o) return;
        const node = lootNodeAt(o.node, el.dataset.lf ?? '');
        if (node) ok = setLootValue(node, el.dataset.lk ?? '', el.dataset.lt ?? '', el) !== false;
        if (!ok) return rerenderLootPage();
        const raws = list.map((x) => x.raw);
        raws[o.i] = formatUe(o.node);
        writeLootOverrides(raws);
        rerenderLootPage();
      }),
  );
}

/** Register this module's page. Called once by startup.js. */
export function initLootCrates() {
  registerPage({
    name: LOOT_PAGE,
    icon: 'box',
    group: 'advanced',
    order: 4,
    link: 'ltgo',
    needsFiles: true,
    needsGameData: true,
    settingsLinks: true,
    html: lootPageHtml,
    wire: wireLootPage,
  });
}
