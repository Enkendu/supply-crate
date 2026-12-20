/* ---------- Crafting costs page (ConfigOverrideItemCraftingCosts in Game.ini) ---------- */

import { GAME_SECTION } from './constants.js';
import { html } from './html.js';
import { $$, $must, CRAFTING_PAGE, formatArkFloat, formatNumber, state, openFile } from './state.js';
import {
  addPickerHtml,
  dropExactCopies,
  exactCopiesText,
  rerenderPage,
  wireAddPicker,
  wireSearchBox,
  countListedItems,
  listedTimesChipHtml,
  listen,
  onEachClick,
  emptyStateHtml,
  focusField,
} from './components.js';
import { registerPage } from './pages.js';
import {
  gameDataItemName,
  gameDataList,
  gameDataStatusHtml,
  isGameDataReady,
  normalRecipe,
  wireRescanLink,
} from './game-data.js';
import { askForText, askToConfirm } from './dialog.js';
import { toast, updateSaveButton } from './settings-pages.js';

const CRAFTING_COSTS_KEY = 'ConfigOverrideItemCraftingCosts';
// Common resources (class names are the game's own identifiers). Anything else (mod resources) is typed in.
const RESOURCES = [
  ['PrimalItemResource_Wood_C', 'Wood'],
  ['PrimalItemResource_Stone_C', 'Stone'],
  ['PrimalItemResource_Thatch_C', 'Thatch'],
  ['PrimalItemResource_Fibers_C', 'Fiber'],
  ['PrimalItemResource_Flint_C', 'Flint'],
  ['PrimalItemResource_Hide_C', 'Hide'],
  ['PrimalItemResource_Metal_C', 'Metal (ore)'],
  ['PrimalItemResource_MetalIngot_C', 'Metal Ingot'],
  ['PrimalItemResource_Crystal_C', 'Crystal'],
  ['PrimalItemResource_Obsidian_C', 'Obsidian'],
  ['PrimalItemResource_Gunpowder_C', 'Gunpowder'],
  ['PrimalItemResource_Sparkpowder_C', 'Sparkpowder'],
  ['PrimalItemResource_Charcoal_C', 'Charcoal'],
  ['PrimalItemResource_ChitinPaste_C', 'Cementing Paste'],
  ['PrimalItemResource_Chitin_C', 'Chitin'],
  ['PrimalItemResource_Keratin_C', 'Keratin'],
  ['PrimalItemResource_Polymer_C', 'Polymer'],
  ['PrimalItemResource_Polymer_Organic_C', 'Organic Polymer'],
  ['PrimalItemResource_Oil_C', 'Oil'],
  ['PrimalItemResource_Silicon_C', 'Silica Pearls'],
  ['PrimalItemResource_BlackPearl_C', 'Black Pearl'],
  ['PrimalItemResource_Electronics_C', 'Electronics'],
  ['PrimalItemResource_Element_C', 'Element'],
  ['PrimalItemResource_ElementShard_C', 'Element Shard'],
  ['PrimalItemResource_ElementDust_C', 'Element Dust'],
  ['PrimalItemResource_Pelt_C', 'Pelt'],
  ['PrimalItemResource_Silk_C', 'Silk'],
  ['PrimalItemResource_Sap_C', 'Sap'],
  ['PrimalItemResource_AnglerGel_C', 'Angler Gel'],
  ['PrimalItemResource_Clay_C', 'Clay'],
  ['PrimalItemResource_Sand_C', 'Sand'],
  ['PrimalItemConsumable_Narcotic_C', 'Narcotic'],
  ['PrimalItemConsumable_Stimulant_C', 'Stimulant'],
].sort((a, b) => a[1].localeCompare(b[1]));
/** @type {Record<string, string>} */
const RESOURCE_NAMES = Object.fromEntries(RESOURCES);
/**
 * The search box, the open entries (line numbers), whether the add picker is open, its search, and the items added
 * since the server was opened (lower-case class names, newest first: they're listed at the top).
 */
const craftingState = {
  q: '',
  open: /** @type {Set<number>} */ (new Set()),
  adding: false,
  pick: '',
  added: /** @type {string[]} */ ([]),
};
/** @import { Html } from './html.js' */
/** @import { GameItem } from './game-data.js' */
/**
 * One resource of a recipe: its class, how many, and whether only that exact resource counts.
 * @typedef {{ cls: string, amt: number, exact: boolean }} Resource
 */
/**
 * A crafting cost override: the item and its whole recipe.
 * @typedef {{ cls: string, res: Resource[] }} CraftingOverride
 */
/**
 * A line of the list: its index, its text, and what it says (null when it can't be read).
 * @typedef {{ i: number, raw: string, it: CraftingOverride | null }} CraftingLine
 */
/** @typedef {CraftingLine & { it: CraftingOverride }} ReadCraftingLine */
/**
 * @param {CraftingLine} e
 * @returns {e is ReadCraftingLine}
 */
const isRead = (e) => e.it !== null;
/** @type {Record<string, string>} item kinds by the word after PrimalItem in the class name */
const ITEM_KINDS = {
  Structure: 'Structure',
  Ammo: 'Ammo',
  Resource: 'Resource',
  Consumable: 'Consumable',
  Armor: 'Armor',
  Weapon: 'Weapon',
  Costume: 'Skin',
  Skin: 'Skin',
};
/**
 * An item's kind from its class name: Structure, Ammo, Resource, Consumable, Armor, Weapon, Skin or Item.
 * @param {string} cls
 * @returns {string}
 */
export function itemKind(cls) {
  const m = cls.match(/^PrimalItem(Structure|Ammo|Resource|Consumable|Armor|Weapon|Costume|Skin)_/);
  return (m && ITEM_KINDS[m[1]]) || 'Item';
}
/**
 * An item's name: from the game data, the known resources, or made from its class name.
 * @param {string} cls
 * @returns {string}
 */
export function itemName(cls) {
  const g = gameDataItemName(cls);
  if (g) return g;
  if (RESOURCE_NAMES[cls]) return RESOURCE_NAMES[cls];
  const s = cls
    .replace(/_C$/, '')
    .replace(/^PrimalItem(Structure|Ammo|Resource|Consumable|Armor|Weapon|Costume|Skin)?_/, '');
  return (
    s
      .split('_')
      .filter(Boolean)
      .map((w) => w.replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2'))
      .join(' ') || cls
  );
}
/**
 * @param {string} v  a ConfigOverrideItemCraftingCosts value
 * @returns {CraftingOverride | null}
 */
function parseCraftingOverride(v) {
  const m = String(v).match(
    /^\(\s*ItemClassString\s*=\s*"([^"]+)"\s*,\s*BaseCraftingResourceRequirements\s*=\s*\((.*)\)\s*\)\s*$/i,
  );
  if (!m) return null;
  const body = m[2].trim();
  /** @type {Resource[]} */
  const res = [];
  const re =
    /\(\s*ResourceItemTypeString\s*=\s*"([^"]+)"\s*,\s*BaseResourceRequirement\s*=\s*([-0-9.eE+]+)\s*(?:,\s*bCraftingRequireExactResourceType\s*=\s*(\w+)\s*)?\)/gi;
  let r;
  while ((r = re.exec(body))) res.push({ cls: r[1], amt: Number(r[2]), exact: /^true$/i.test(r[3] || '') });
  if ((body.match(/\(/g) || []).length !== res.length || res.some((x) => !isFinite(x.amt))) return null; // something we don't understand: leave the line alone
  return { cls: m[1], res };
}
/**
 * @param {CraftingOverride} it
 * @returns {string}  the ConfigOverrideItemCraftingCosts value
 */
function formatCraftingOverride(it) {
  const res = it.res
    .map(
      (r) =>
        `(ResourceItemTypeString="${r.cls}",BaseResourceRequirement=${formatArkFloat(r.amt)},` +
        `bCraftingRequireExactResourceType=${r.exact ? 'True' : 'False'})`,
    )
    .join(',');
  return `(ItemClassString="${it.cls}",BaseCraftingResourceRequirements=(${res}))`;
}
/** @returns {CraftingLine[]} the lines in Game.ini */
function craftingOverrides() {
  return (state.M?.getAll(GAME_SECTION, CRAFTING_COSTS_KEY) || []).map((raw, i) => ({
    i,
    raw,
    it: parseCraftingOverride(raw),
  }));
}
/** @param {string[]} raws  the new lines */
function writeCraftingOverrides(raws) {
  openFile('M').setAll(GAME_SECTION, CRAFTING_COSTS_KEY, raws);
  updateSaveButton();
}
/**
 * Change entry i with fn, write it back and redraw.
 * @param {number} i
 * @param {(it: CraftingOverride) => void} fn
 */
function editCraftingOverride(i, fn) {
  // change one entry; every other line stays exactly as it is
  const list = craftingOverrides(),
    e = list[i];
  if (!e?.it) return;
  fn(e.it);
  const raws = list.map((x) => x.raw);
  raws[i] = formatCraftingOverride(e.it);
  writeCraftingOverrides(raws);
  rerenderCraftingPage();
}
function rerenderCraftingPage() {
  rerenderPage(craftingPageHtml, wireCraftingPage);
}
/**
 * "10 Stone + 5 Wood", or Free.
 * @param {{ res: Resource[] }} it
 * @returns {Html | string}
 */
function craftingCostHtml(it) {
  return it.res.length
    ? it.res.map((r) => `${formatNumber(r.amt)} ${itemName(r.cls)}`).join(' + ')
    : html`<span class="mdwhy">Free: no resources</span>`;
}
/**
 * @param {CraftingOverride} it
 * @param {GameItem | null} n  the item's normal recipe
 * @returns {boolean}
 */
function isSameAsNormalRecipe(it, n) {
  if (!n) return false;
  const a = it.res
      .map((r) => `${r.cls}|${+r.amt}|${!!r.exact}`)
      .sort()
      .join(),
    b = n.recipe
      .map(([c, a2, e]) => `${c}|${+a2}|${!!e}`)
      .sort()
      .join();
  return a === b;
}
/**
 * @param {CraftingLine[]} list
 * @returns {Html}
 */
function craftingItemPickerHtml(list) {
  return addPickerHtml({
    prefix: 'cr',
    noun: 'item',
    matchNoun: 'craftable item',
    list: gameDataList('items'),
    have: new Set(list.filter(isRead).map((e) => e.it.cls.toLowerCase())),
    query: craftingState.pick,
    placeholder: 'Search the game’s and mods’ items, e.g. stone wall, tranq, generator…',
    addedWith: 'normal recipe',
    detail: (i) => html`Normal: ${craftingCostHtml({ res: normalResources(i) })}`,
    classHelp: html`The class name looks like <code>PrimalItemStructure_StoneWall_C</code>. A mod’s page or description usually lists them. A pasted blueprint path works too.`,
    classPlaceholder: 'PrimalItem…_C',
  });
}
/**
 * The options of a resource select: the common resources, the others used in the file, and Other.
 * @param {string} cur  the resource picked
 * @param {string[]} extra  the resources used in the file
 * @returns {Html}
 */
function resourceOptionsHtml(cur, extra) {
  const otherOption = (/** @type {string} */ c) =>
    html`<option value="${c}" ${c === cur ? 'selected' : ''}>${itemName(c)}</option>`;
  const known = new Set(RESOURCES.map((r) => r[0])),
    others = [...new Set(extra)].filter((c) => !known.has(c)).sort();
  return html`${RESOURCES.map(
    ([c, n]) => html`<option value="${c}" ${c === cur ? 'selected' : ''}>${gameDataItemName(c) || n}</option>`,
  )}${others.length ? html`<optgroup label="Also used in this file">${others.map(otherOption)}</optgroup>` : ''}<option value="__other">Other (type the class name)…</option>`;
}
/**
 * Whether override entry E matches search Q (its item's name or class, or its resources).
 * @param {CraftingLine} e
 * @param {string} q  the lower-case search
 * @returns {boolean}
 */
function matchesCraftingSearch(e, q) {
  if (!q) return true;
  if (!e.it) return e.raw.toLowerCase().includes(q);
  return (itemName(e.it.cls) + ' ' + e.it.cls + ' ' + e.it.res.map((r) => RESOURCE_NAMES[r.cls] || r.cls).join(' '))
    .toLowerCase()
    .includes(q);
}
/**
 * An item's normal recipe as the resources of an override.
 * @param {GameItem} nr
 * @returns {Resource[]}
 */
function normalResources(nr) {
  return nr.recipe.map(([c, a, x]) => ({ cls: c, amt: a, exact: x }));
}
/** @returns {Html} */
function craftingPageHtml() {
  if (!state.M) return emptyStateHtml('Open a server (or its Game.ini) first.', 'file');
  const list = craftingOverrides(),
    q = craftingState.q.toLowerCase();
  const { count, dups } = countListedItems(list);
  const usedRes = list.flatMap((e) => (e.it ? e.it.res.map((r) => r.cls) : []));
  const shown = addedFirst(list.filter((e) => matchesCraftingSearch(e, q)));
  let h = html`${craftingHeadHtml(list, dups)}<div class="help mb-8">${list.length} item${list.length === 1 ? '' : 's'}${q ? ` · ${shown.length} shown` : ''}</div>`;
  if (!list.length)
    h = html`${h}${emptyStateHtml(html`No crafting cost overrides yet. Click <b>Add an item</b>.`, 'hammer')}`;
  h = html`${h}<div class="crl">${shown.map((e) => (isRead(e) ? craftingRowHtml(e, count, usedRes) : unreadCraftingRowHtml(e)))}</div>`;
  const n = shown.filter((e) => e.it).length;
  if (n)
    h = html`${h}<h2>Change many at once</h2><div class="mssec"><div class="toolbar m-0 wrap">Multiply the costs of the ${n} item${n === 1 ? '' : 's'} shown${q ? ' (matching your search)' : ''} by\n    <input class="num-box w-90" type="number" id="crMul" aria-label="Multiply the costs by" value="0.5" min="0" step="0.1"><button type="button" class="btn" id="crMulGo">Apply</button></div>\n    <div class="help mt-6">Amounts are rounded to whole numbers and never drop below 1. Nothing is saved until you click <b>Save</b>.</div></div>`;
  return h;
}
/**
 * The entries with the items added since the server was opened first, newest first; the rest keep the file's order.
 * @param {CraftingLine[]} list
 * @returns {CraftingLine[]}
 */
function addedFirst(list) {
  const added = craftingState.added;
  const rank = (/** @type {CraftingLine} */ e) => {
    const k = e.it ? added.indexOf(e.it.cls.toLowerCase()) : -1;
    return k < 0 ? added.length : k;
  };
  return [...list].sort((a, b) => rank(a) - rank(b));
}
/**
 * The title, the note on items listed twice, the search box and the item picker.
 * @param {CraftingLine[]} list
 * @param {number} dups  how many items are listed more than once
 * @returns {Html}
 */
function craftingHeadHtml(list, dups) {
  let h = html`<div class="note">Change what an item costs to craft. Each entry replaces the item’s whole recipe, so list every resource it should need. Works for mod items too.\n  Changes take effect after <b>Save</b> and ${state.mode === 'api' ? html`a <b>Restart</b>` : 'a restart'}. Stored in Game.ini as <code>${CRAFTING_COSTS_KEY}</code>.</div>`;
  const copies = dropExactCopies(list).gone;
  if (dups)
    h = html`${h}<div class="note warn">${dups} item${dups > 1 ? 's are' : ' is'} listed more than once. ARK uses only one recipe per item, so keep one entry and remove the others to be sure which one counts. They’re marked in red below.${
      copies
        ? html`<div class="mt-8"><button type="button" class="btn small" id="crDedupe">Remove the ${exactCopiesText(copies)}</button> <span class="help">Identical lines: one of each is kept, so nothing changes in game.</span></div>`
        : ''
    }</div>`;
  h = html`${h}<div class="toolbar"><input type="search" id="crQ" placeholder="Search items or resources…" value="${craftingState.q}"><button type="button" class="btn primary" id="crAdd">＋ Add an item</button></div>`;
  h = html`${h}${gameDataStatusHtml()}`;
  return craftingState.adding ? html`${h}${craftingItemPickerHtml(list)}` : h;
}
/**
 * @param {CraftingLine} e
 * @returns {Html}
 */
function unreadCraftingRowHtml(e) {
  return html`<div class="crrow bad"><div class="crmain"><div><b>Couldn’t read this entry</b> <span class="help">It is kept exactly as it is. Edit it on the Lists &amp; overrides page.</span></div><div class="key break-all">${e.raw}</div></div><div class="crbtns"><button type="button" class="btn small" data-crdel="${e.i}">Remove</button></div></div>`;
}
/**
 * One item's row: name, cost, Edit and Remove; open, its editor too.
 * @param {ReadCraftingLine} e
 * @param {Record<string, number>} count  how many lines each item has
 * @param {string[]} usedRes  the resources used in the file
 * @returns {Html}
 */
function craftingRowHtml(e, count, usedRes) {
  const it = e.it,
    open = craftingState.open.has(e.i);
  const h = html`<div class="crrow ${open ? 'open' : ''}"><div class="crmain"><div class="crname"><b>${itemName(it.cls)}</b><span class="chip">${itemKind(it.cls)}</span>${listedTimesChipHtml(count[it.cls.toLowerCase()])}${craftingState.added.includes(it.cls.toLowerCase()) ? html`<span class="chip new">Just added</span>` : ''}</div>\n      <div class="crcost">${craftingCostHtml(it)}</div><div class="key">${it.cls}</div></div>\n      <div class="crbtns"><button type="button" class="btn small ${open ? 'primary' : ''}" data-cropen="${e.i}">${open ? 'Done' : 'Edit'}</button><button type="button" class="btn small" data-crdel="${e.i}">Remove</button></div>`;
  return html`${h}${open ? craftingEditorHtml(e, usedRes) : ''}</div>`;
}
/**
 * An open entry: each resource with its amount, the normal recipe, and Add a resource.
 * @param {ReadCraftingLine} e
 * @param {string[]} usedRes  the resources used in the file
 * @returns {Html}
 */
function craftingEditorHtml(e, usedRes) {
  const it = e.it;
  let h = html`<div class="cred">`;
  it.res.forEach((r, ri) => {
    h = html`${h}<div class="crres"><select class="btn" data-crres="${e.i}:${ri}">${resourceOptionsHtml(r.cls, usedRes)}</select>\n          <input type="number" min="0" step="1" value="${formatNumber(r.amt)}" data-cramt="${e.i}:${ri}" title="How many">\n          <label class="help" title="On: only this exact resource counts. Off: ARK also accepts resources it treats as the same kind."><input type="checkbox" data-crex="${e.i}:${ri}" ${r.exact ? 'checked' : ''}> Exact type only</label>\n          <button type="button" class="btn small" data-crrdel="${e.i}:${ri}" title="Remove this resource" aria-label="Remove this resource">✕</button></div>`;
  });
  const nr = normalRecipe(it.cls);
  h = html`${h}${normalRecipeHtml(e, nr)}`;
  const wiki = nr
    ? ''
    : html`<a class="btn small" href="https://ark.wiki.gg/index.php?search=${encodeURIComponent(itemName(it.cls))}" target="_blank" rel="noopener" title="Look up the item on the ARK wiki">Look it up on the wiki ↗</a>`;
  return html`${h}<div><button type="button" class="btn small" data-crradd="${e.i}">＋ Add a resource</button>\n        ${wiki}</div></div>`;
}
/**
 * The item's normal recipe, with Use the normal recipe when it differs.
 * @param {ReadCraftingLine} e
 * @param {GameItem | null} nr
 * @returns {Html}
 */
function normalRecipeHtml(e, nr) {
  if (!nr)
    return isGameDataReady()
      ? html`<div class="help">Normal recipe: not found in the game or mod files (not craftable, or from a mod the server doesn’t load).</div>`
      : html``;
  const normal = craftingCostHtml({ res: normalResources(nr) });
  const same = isSameAsNormalRecipe(e.it, nr)
    ? html` <span class="chip">Same as yours</span>`
    : html` <button type="button" class="btn small" data-crnormal="${e.i}">Use the normal recipe</button>`;
  return html`<div class="help">Normal recipe: ${normal}${same}</div>`;
}
/**
 * Adds an entry for the class name typed on the page (one resource, Stone, to change).
 * @param {string} cls
 */
function addCraftingItem(cls) {
  const list = craftingOverrides();
  if (list.some((e) => e.it && e.it.cls.toLowerCase() === cls.toLowerCase())) {
    toast(`${itemName(cls)} already has an entry: edit that one.`, true);
    craftingState.q = itemName(cls);
    craftingState.adding = false;
    rerenderCraftingPage();
    return;
  }
  const raws = list.map((x) => x.raw);
  raws.push(formatCraftingOverride({ cls: cls, res: [{ cls: 'PrimalItemResource_Stone_C', amt: 1, exact: false }] }));
  writeCraftingOverrides(raws);
  showAddedEntry(cls, raws.length - 1);
  toast(`Added ${itemName(cls)}. Set its resources, then click Save.`);
}
/**
 * Close the picker and clear the search, list the new entry I (item CLS) at the top, open, with the cursor in its
 * first amount.
 * @param {string} cls
 * @param {number} i
 */
function showAddedEntry(cls, i) {
  const key = cls.toLowerCase();
  craftingState.added = [key, ...craftingState.added.filter((c) => c !== key)];
  craftingState.adding = false;
  craftingState.pick = '';
  craftingState.q = '';
  craftingState.open = new Set([i]);
  rerenderCraftingPage();
  focusField(`[data-cramt="${i}:0"]`);
}
function wireCraftingPage() {
  wireSearchBox('#crQ', (v) => (craftingState.q = v), rerenderCraftingPage);
  listen('#crDedupe', 'click', () => {
    const { keep, gone } = dropExactCopies(craftingOverrides());
    writeCraftingOverrides(keep);
    craftingState.open = new Set();
    rerenderCraftingPage();
    toast(`Removed ${exactCopiesText(gone)}. Click Save to keep it.`);
  });
  wireRescanLink();
  wireAddPicker({
    prefix: 'cr',
    pageState: craftingState,
    rerender: rerenderCraftingPage,
    kind: 'an item',
    addClassName: addCraftingItem,
    onClassEscape: () => {
      craftingState.adding = false;
      rerenderCraftingPage();
    },
  });
  onEachClick('[data-crpickadd]', (b) => addWithNormalRecipe(b.dataset.crpickadd ?? ''));
  onEachClick('[data-crnormal]', (b) => useNormalRecipe(Number(b.dataset.crnormal)));
  onEachClick('[data-cropen]', (b) => {
    const i = Number(b.dataset.cropen);
    craftingState.open.has(i) ? craftingState.open.delete(i) : craftingState.open.add(i);
    rerenderCraftingPage();
  });
  onEachClick('[data-crdel]', (b) => removeCraftingEntry(Number(b.dataset.crdel)));
  wireCraftingResources();
  listen('#crMulGo', 'click', multiplyCraftingCosts);
}
/**
 * Add an item from the picker, starting from its normal recipe.
 * @param {string} cls
 */
function addWithNormalRecipe(cls) {
  const n = normalRecipe(cls);
  if (!n) return;
  const raws = craftingOverrides().map((x) => x.raw);
  raws.push(formatCraftingOverride({ cls: n.cls, res: normalResources(n) }));
  writeCraftingOverrides(raws);
  showAddedEntry(n.cls, raws.length - 1);
  toast(`Added ${n.name} with its normal recipe. Change it, then click Save.`);
}
/**
 * Entry i gets its item's normal recipe.
 * @param {number} i
 */
function useNormalRecipe(i) {
  const e = craftingOverrides()[i],
    n = e?.it && normalRecipe(e.it.cls);
  if (!n) return;
  editCraftingOverride(i, (it) => {
    it.res = normalResources(n);
  });
  toast('Normal recipe filled in. Click Save to keep it.');
}
/**
 * Remove entry i (after asking).
 * @param {number} i
 */
async function removeCraftingEntry(i) {
  const list = craftingOverrides(),
    e = list[i];
  if (
    !(await askToConfirm(
      `Remove the crafting cost override for ${e.it ? itemName(e.it.cls) : 'this entry'}?\n\nThe item ` +
        `goes back to its normal recipe (after Save and a restart).`,
    ))
  )
    return;
  writeCraftingOverrides(list.filter((x) => x.i !== i).map((x) => x.raw));
  craftingState.open = new Set();
  rerenderCraftingPage();
}
/** The resource rows of an open entry: which resource, how many, exact type, remove, add. */
function wireCraftingResources() {
  /** @type {(s: string | undefined) => [number, number]} entry and resource from "i:ri" */
  const ix = (s) => {
    const [i, ri] = (s ?? '').split(':').map(Number);
    return [i, ri];
  };
  $$('[data-crres]').forEach((s) => (s.onchange = () => changeResource(ix(s.dataset.crres), s.value)));
  $$('[data-cramt]').forEach(
    (n) =>
      (n.onchange = () => {
        const [i, ri] = ix(n.dataset.cramt),
          v = Number(n.value);
        if (!isFinite(v) || v < 0 || n.value === '') {
          toast('The amount must be 0 or more.', true);
          rerenderCraftingPage();
          return;
        }
        editCraftingOverride(i, (it) => {
          it.res[ri].amt = v;
        });
      }),
  );
  $$('[data-crex]').forEach(
    (c) =>
      (c.onchange = () => {
        const [i, ri] = ix(c.dataset.crex);
        editCraftingOverride(i, (it) => {
          it.res[ri].exact = c.checked;
        });
      }),
  );
  onEachClick('[data-crrdel]', (b) => {
    const [i, ri] = ix(b.dataset.crrdel);
    editCraftingOverride(i, (it) => {
      it.res.splice(ri, 1);
    });
  });
  onEachClick('[data-crradd]', (b) =>
    editCraftingOverride(Number(b.dataset.crradd), (it) => {
      const have = new Set(it.res.map((r) => r.cls));
      it.res.push({ cls: (RESOURCES.find((r) => !have.has(r[0])) || RESOURCES[0])[0], amt: 1, exact: false });
    }),
  );
}
/**
 * Resource RI of entry I becomes V ('__other': ask for a class name).
 * @param {[number, number]} where  [entry, resource]
 * @param {string} value
 */
async function changeResource([i, ri], value) {
  let v = value;
  if (v === '__other') {
    v = ((await askForText('Class name of the resource (e.g. a mod resource):', 'PrimalItemResource_')) || '')
      .trim()
      .replace(/^.*[/.]/, '');
    if (v && !/_C$/.test(v)) v += '_C';
    if (!/^[A-Za-z0-9_]+_C$/.test(v)) {
      if (v) toast('That doesn’t look like a class name.', true);
      rerenderCraftingPage();
      return;
    }
  }
  editCraftingOverride(i, (it) => {
    it.res[ri].cls = v;
  });
}
/** Change many at once: multiply the costs of the items shown. */
async function multiplyCraftingCosts() {
  const f = Number($must('#crMul').value);
  if (!isFinite(f) || f < 0) {
    toast('Give a number like 0.5 or 2.', true);
    return;
  }
  const list = craftingOverrides(),
    q = craftingState.q.toLowerCase();
  const hit = list.filter(isRead).filter((e) => matchesCraftingSearch(e, q));
  if (!hit.length) return;
  if (!(await askToConfirm(`Multiply the costs of ${hit.length} item${hit.length === 1 ? '' : 's'} by ${f}?`))) return;
  const raws = list.map((x) => x.raw);
  for (const e of hit) {
    e.it.res.forEach((r) => {
      if (r.amt > 0) r.amt = Math.max(1, Math.round(r.amt * f));
    });
    raws[e.i] = formatCraftingOverride(e.it);
  }
  writeCraftingOverrides(raws);
  rerenderCraftingPage();
  toast(`Changed ${hit.length} item${hit.length === 1 ? '' : 's'}. Click Save to keep it.`);
}

/** Register this module's page. Called once by startup.js. */
export function initCraftingCosts() {
  registerPage({
    name: CRAFTING_PAGE,
    icon: 'hammer',
    group: 'advanced',
    order: 1,
    link: 'crgo',
    needsFiles: true,
    needsGameData: true,
    settingsLinks: true,
    serverOpened: () => {
      craftingState.added = [];
      craftingState.open = new Set();
    },
    html: craftingPageHtml,
    wire: wireCraftingPage,
  });
}
