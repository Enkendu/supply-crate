/* ---------- Stack sizes page (ConfigOverrideItemMaxQuantity in Game.ini) ---------- */

import { GAME_SECTION, GUS_SECTION } from './constants.js';
import { html } from './html.js';
import { $$, $must, STACK_SIZES_PAGE, formatNumber, state, openFile } from './state.js';
import {
  addPickerHtml,
  dropExactCopies,
  exactCopiesText,
  rerenderPage,
  wireAddPicker,
  wirePageLinks,
  wireSearchBox,
  countListedItems,
  listedTimesChipHtml,
  listen,
  onEachClick,
  focusField,
  justAddedChipHtml,
  justAddedFirst,
  withJustAdded,
  emptyStateHtml,
} from './components.js';
import { registerPage } from './pages.js';
import { gameDataList, gameDataStatusHtml, normalStackSize, wireRescanLink } from './game-data.js';
import { itemKind, itemName } from './crafting-costs.js';
import { askToConfirm } from './dialog.js';
import { toast, updateSaveButton } from './settings-pages.js';

/** @import { Html } from './html.js' */
/** @import { StackEntry } from './game-data.js' */

const STACK_SIZE_KEY = 'ConfigOverrideItemMaxQuantity';
/** The search box, whether the add picker is open, and its search. */
const stackSizesState = { q: '', adding: false, pick: '', added: /** @type {string[]} */ ([]) };
/**
 * One stack size override: the item, its stack size, and whether the server's multiplier is ignored.
 * @typedef {{ cls: string, max: number, ignore: boolean }} StackOverride
 */
/**
 * A line of the list: its index, its text, and what it says (null when it can't be read).
 * @typedef {{ i: number, raw: string, it: StackOverride | null }} StackLine
 */
/**
 * @param {string} v  a ConfigOverrideItemMaxQuantity value
 * @returns {StackOverride | null}
 */
function parseStackOverride(v) {
  const m = String(v).match(
    /^\(\s*ItemClassString\s*=\s*"([^"]+)"\s*,\s*Quantity\s*=\s*\(\s*MaxItemQuantity\s*=\s*([0-9.eE+]+)\s*(?:,\s*bIgnoreMultiplier\s*=\s*(\w+)\s*)?\)\s*\)\s*$/i,
  );
  if (!m || !isFinite(Number(m[2]))) return null;
  return { cls: m[1], max: Number(m[2]), ignore: /^true$/i.test(m[3] || '') };
}
/**
 * @param {StackOverride} it
 * @returns {string}  the ConfigOverrideItemMaxQuantity value
 */
function formatStackOverride(it) {
  return (
    `(ItemClassString="${it.cls}",Quantity=(MaxItemQuantity=${Math.round(it.max)}` +
    `,bIgnoreMultiplier=${it.ignore ? 'True' : 'False'}))`
  );
}
/** @returns {StackLine[]} the lines in Game.ini */
function stackOverrides() {
  return (state.M?.getAll(GAME_SECTION, STACK_SIZE_KEY) || []).map((raw, i) => ({
    i,
    raw,
    it: parseStackOverride(raw),
  }));
}
/** @param {string[]} raws  the new lines */
function writeStackOverrides(raws) {
  openFile('M').setAll(GAME_SECTION, STACK_SIZE_KEY, raws);
  updateSaveButton();
}
/**
 * Change entry i with fn, write it back and redraw.
 * @param {number} i
 * @param {(it: StackOverride) => void} fn
 */
function editStackOverride(i, fn) {
  const list = stackOverrides(),
    e = list[i];
  if (!e?.it) return;
  fn(e.it);
  const raws = list.map((x) => x.raw);
  raws[i] = formatStackOverride(e.it);
  writeStackOverrides(raws);
  rerenderStackSizesPage();
}
function rerenderStackSizesPage() {
  rerenderPage(stackSizesPageHtml, wireStackSizesPage);
}
function stackSizeMultiplier() {
  const v = Number(state.G?.get(GUS_SECTION, 'ItemStackSizeMultiplier'));
  return isFinite(v) && v > 0 ? v : 1;
}

/**
 * @param {number} n
 * @returns {string}  e.g. 1,000
 */
function formatInteger(n) {
  return Number(n).toLocaleString();
}
/**
 * The stack in game: the number, times the server's multiplier unless it is ignored.
 * @param {StackOverride} it
 * @returns {Html | string}
 */
function inGameStackHtml(it) {
  const m = stackSizeMultiplier();
  return it.ignore || m === 1
    ? `${formatInteger(it.max)}`
    : html`${formatInteger(it.max)} × ${formatNumber(m)} = <b>${formatInteger(Math.round(it.max * m))}</b>`;
}
/**
 * @param {StackLine} e
 * @param {string} q  the lower-case search
 * @returns {boolean}
 */
function matchesStackSearch(e, q) {
  return (
    !q || (e.it ? (itemName(e.it.cls) + ' ' + e.it.cls).toLowerCase().includes(q) : e.raw.toLowerCase().includes(q))
  );
}
/**
 * @param {StackLine[]} list
 * @returns {Html}
 */
function stackItemPickerHtml(list) {
  return addPickerHtml({
    prefix: 'st',
    noun: 'item',
    list: gameDataList('stacks'),
    have: new Set(list.flatMap((e) => (e.it ? [e.it.cls.toLowerCase()] : []))),
    query: stackSizesState.pick,
    placeholder: 'Search the game’s and mods’ items, e.g. stone, element, narcotic…',
    addedWith: 'normal stack size',
    detail: (i) => `Normal stack: ${formatInteger(i.stack)}`,
    classHelp: html`The class name looks like <code>PrimalItemResource_Stone_C</code>. A pasted blueprint path works too.`,
    classPlaceholder: 'PrimalItem…_C',
  });
}
/** @returns {Html} */
function stackSizesPageHtml() {
  if (!state.M) return emptyStateHtml('Open a server (or its Game.ini) first.', 'file');
  const list = stackOverrides(),
    q = stackSizesState.q.toLowerCase(),
    m = stackSizeMultiplier();
  const { count, dups } = countListedItems(list);
  const shown = justAddedFirst(
    list.filter((e) => matchesStackSearch(e, q)),
    stackSizesState.added,
    (e) => e.it?.cls,
  );
  let h = html`${stackHeadHtml(list, dups, m)}<div class="help mb-8">${list.length} item${list.length === 1 ? '' : 's'}${q ? ` · ${shown.length} shown` : ''}</div>`;
  if (!list.length)
    h = html`${h}${emptyStateHtml(html`No stack size overrides yet. Click <b>Add an item</b>.`, 'stack')}`;
  h = html`${h}<div class="crl">${shown.map((e) => (e.it ? stackRowHtml(e.i, e.it, count, m) : unreadStackRowHtml(e)))}</div>`;
  const nShown = shown.filter((e) => e.it).length;
  if (nShown)
    h = html`${h}<h2>Change many at once</h2><div class="mssec"><div class="toolbar m-0 wrap">For the ${nShown} item${nShown === 1 ? '' : 's'} shown${q ? ' (matching your search)' : ''}:\n    <input class="num-box w-100" type="number" id="stBulk" aria-label="Stack size or multiplier" value="2" min="0" step="any">\n    <button type="button" class="btn" id="stBulkSet">Set the stack size to this</button><button type="button" class="btn" id="stBulkMul">Multiply the stack size by this</button></div>\n    <div class="help mt-6">Results are rounded to whole numbers and never drop below 1. Nothing is saved until you click <b>Save</b>.</div></div>`;
  return h;
}
/**
 * The title with the server's multiplier, the note on items listed twice, the search box and the picker.
 * @param {StackLine[]} list
 * @param {number} dups  how many items are listed more than once
 * @param {number} m  the server's stack size multiplier
 * @returns {Html}
 */
function stackHeadHtml(list, dups, m) {
  let h = html`<div class="note">Change how many of an item fit in one inventory slot. Works for mod items too. Changes take effect after <b>Save</b> and ${state.mode === 'api' ? html`a <b>Restart</b>` : 'a restart'}. Stored in Game.ini as <code>${STACK_SIZE_KEY}</code>.\n  <div class="mt-6">This server’s <b>Item stack size</b> multiplier is <b>×${formatNumber(m)}</b> (<a href="#" data-stgomult>Engrams &amp; Crafting</a>). It multiplies every normal stack size, and your numbers here too unless <b>Ignore the multiplier</b> is on.</div></div>`;
  h = html`${h}${gameDataStatusHtml()}`;
  const copies = dropExactCopies(list).gone;
  if (dups)
    h = html`${h}<div class="note warn">${dups} item${dups > 1 ? 's are' : ' is'} listed more than once. ARK uses only one stack size per item, so keep one entry. They’re marked in red below.${
      copies
        ? html`<div class="mt-8"><button type="button" class="btn small" id="stDedupe">Remove the ${exactCopiesText(copies)}</button></div>`
        : ''
    }</div>`;
  h = html`${h}<div class="toolbar"><input type="search" id="stQ" placeholder="Search items…" value="${stackSizesState.q}"><button type="button" class="btn primary" id="stAdd">＋ Add an item</button></div>`;
  return stackSizesState.adding ? html`${h}${stackItemPickerHtml(list)}` : h;
}
/**
 * @param {StackLine} e
 * @returns {Html}
 */
function unreadStackRowHtml(e) {
  return html`<div class="crrow bad"><div class="crmain"><div><b>Couldn’t read this entry</b> <span class="help">It is kept exactly as it is. Edit it on the Lists &amp; overrides page.</span></div><div class="key">${e.raw}</div></div><div class="crbtns"><button type="button" class="btn small" data-stdel="${e.i}">Remove</button></div></div>`;
}
/**
 * One item's row: its stack size, the multiplier switch, what it is in game, Normal and Remove.
 * @param {number} i  its line
 * @param {StackOverride} it
 * @param {Record<string, number>} count  how many lines each item has
 * @param {number} m  the server's stack size multiplier
 * @returns {Html}
 */
function stackRowHtml(i, it, count, m) {
  const n = normalStackSize(it.cls);
  const noStack =
      n && n.stack === 1
        ? html`<div class="help mdwhy">This item normally doesn’t stack. Some of these stay at 1 whatever the setting.</div>`
        : '',
    normalBtn =
      n && n.stack !== it.max
        ? html`<button type="button" class="btn small" data-stnormal="${i}" title="Set it back to ${formatInteger(n.stack)}">Normal</button>`
        : '';
  return html`<div class="crrow"><div class="crmain"><div class="crname"><b>${itemName(it.cls)}</b><span class="chip">${itemKind(it.cls)}</span>${listedTimesChipHtml(count[it.cls.toLowerCase()])}${justAddedChipHtml(stackSizesState.added, it.cls)}</div>\n      <div class="crres mt-6 mb-2">Stack <input type="number" min="1" step="1" value="${Math.round(it.max)}" data-stmax="${i}" title="How many fit in one slot">\n        <label class="help" title="On: the stack is exactly this number. Off: ARK multiplies it by the server’s Item stack size multiplier."><input type="checkbox" data-stign="${i}" ${it.ignore ? 'checked' : ''}> Ignore the multiplier</label>\n        <span class="help">In game: ${inGameStackHtml(it)}${normalStackText(n, m)}</span></div>\n      ${noStack}\n      <div class="key">${it.cls}</div></div>\n      <div class="crbtns">${normalBtn}<button type="button" class="btn small" data-stdel="${i}">Remove</button></div></div>`;
}
/**
 * " · normal 100 (300 with ×3)", or '' when the normal stack size isn't known.
 * @param {StackEntry | null | undefined} n
 * @param {number} m  the server's stack size multiplier
 * @returns {string}
 */
function normalStackText(n, m) {
  if (!n) return '';
  const withMul = m !== 1 ? ` (${formatInteger(Math.round(n.stack * m))} with ×${formatNumber(m)})` : '';
  return ` · normal ${formatInteger(n.stack)}${withMul}`;
}
function wireStackSizesPage() {
  wireSearchBox('#stQ', (v) => (stackSizesState.q = v), rerenderStackSizesPage);
  wirePageLinks('[data-stgomult]', 'Engrams & Crafting');
  wireRescanLink();
  const addWithNormalStack = (/** @type {string} */ cls) => {
    const n = normalStackSize(cls);
    addStackItem(cls, n ? n.stack : 100);
  };
  onEachClick('[data-stpickadd]', (b) => addWithNormalStack(b.dataset.stpickadd ?? ''));
  wireAddPicker({
    prefix: 'st',
    pageState: stackSizesState,
    rerender: rerenderStackSizesPage,
    kind: 'an item',
    addClassName: addWithNormalStack,
  });
  wireStackRows();
  listen('#stDedupe', 'click', () => {
    const { keep, gone } = dropExactCopies(stackOverrides());
    writeStackOverrides(keep);
    rerenderStackSizesPage();
    toast(`Removed ${exactCopiesText(gone)}. Click Save to keep it.`);
  });
  listen('#stBulkSet', 'click', () => changeStackSizes('set'));
  listen('#stBulkMul', 'click', () => changeStackSizes('mul'));
}
/**
 * Add an entry for item CLS with stack size MAX, then put the cursor in its box.
 * @param {string} cls
 * @param {number} max
 */
function addStackItem(cls, max) {
  const list = stackOverrides();
  if (list.some((e) => e.it && e.it.cls.toLowerCase() === cls.toLowerCase())) {
    toast(`${itemName(cls)} already has an entry: change that one.`, true);
    stackSizesState.q = itemName(cls);
    stackSizesState.adding = false;
    rerenderStackSizesPage();
    return;
  }
  const raws = list.map((x) => x.raw);
  raws.push(formatStackOverride({ cls, max, ignore: true }));
  writeStackOverrides(raws);
  stackSizesState.added = withJustAdded(stackSizesState.added, cls);
  stackSizesState.adding = false;
  stackSizesState.pick = '';
  stackSizesState.q = '';
  rerenderStackSizesPage();
  focusField(`[data-stmax="${raws.length - 1}"]`);
  toast(`Added ${itemName(cls)}. Set its stack size, then click Save.`);
}
/** Each entry's stack size, Ignore the multiplier, Normal and Remove. */
function wireStackRows() {
  $$('[data-stmax]').forEach(
    (n) =>
      (n.onchange = () => {
        const i = Number(n.dataset.stmax),
          v = Math.round(Number(n.value));
        if (!isFinite(v) || v < 1 || v > 2147483647) {
          toast('The stack size must be a whole number of 1 or more.', true);
          rerenderStackSizesPage();
          return;
        }
        editStackOverride(i, (it) => {
          it.max = v;
        });
      }),
  );
  $$('[data-stign]').forEach(
    (c) =>
      (c.onchange = () => {
        editStackOverride(Number(c.dataset.stign), (it) => {
          it.ignore = c.checked;
        });
      }),
  );
  onEachClick('[data-stnormal]', (b) => {
    const i = Number(b.dataset.stnormal),
      e = stackOverrides()[i],
      n = e?.it && normalStackSize(e.it.cls);
    if (n)
      editStackOverride(i, (it) => {
        it.max = n.stack;
      });
  });
  onEachClick('[data-stdel]', (b) => removeStackEntry(Number(b.dataset.stdel)));
}
/**
 * Remove entry i (after asking).
 * @param {number} i
 */
async function removeStackEntry(i) {
  const list = stackOverrides(),
    e = list[i];
  if (
    !(await askToConfirm(
      `Remove the stack size override for ${e.it ? itemName(e.it.cls) : 'this entry'}?\n\nThe item ` +
        `goes back to its normal stack size (after Save and a restart).`,
    ))
  )
    return;
  writeStackOverrides(list.filter((x) => x.i !== i).map((x) => x.raw));
  rerenderStackSizesPage();
}
/**
 * @param {'set' | 'mul'} how
 * @param {number} n  how many items
 * @param {number} f  the number given
 * @returns {string}
 */
function stackChangeQuestion(how, n, f) {
  const items = `${n} item${n === 1 ? '' : 's'}`;
  return how === 'set'
    ? `Set the stack size of ${items} to ${formatInteger(Math.max(1, Math.round(f)))}?`
    : `Multiply the stack size of ${items} by ${f}?`;
}
/**
 * Change many at once: set ('set') or multiply ('mul') the stack size of the items shown.
 * @param {'set' | 'mul'} how
 */
async function changeStackSizes(how) {
  const f = Number($must('#stBulk').value);
  if (!isFinite(f) || f <= 0) {
    toast('Give a number greater than 0.', true);
    return;
  }
  const list = stackOverrides(),
    q = stackSizesState.q.toLowerCase(),
    hit = list.filter((e) => e.it && matchesStackSearch(e, q));
  if (!hit.length) return;
  if (!(await askToConfirm(stackChangeQuestion(how, hit.length, f)))) return;
  const raws = list.map((x) => x.raw);
  for (const e of hit) {
    if (!e.it) continue;
    e.it.max = Math.max(1, Math.round(how === 'set' ? f : e.it.max * f));
    raws[e.i] = formatStackOverride(e.it);
  }
  writeStackOverrides(raws);
  rerenderStackSizesPage();
  toast(`Changed ${hit.length} item${hit.length === 1 ? '' : 's'}. Click Save to keep it.`);
}

/** Register this module's page. Called once by startup.js. */
export function initStackSizes() {
  registerPage({
    name: STACK_SIZES_PAGE,
    icon: 'stack',
    group: 'advanced',
    order: 2,
    link: 'stgo',
    needsFiles: true,
    needsGameData: true,
    settingsLinks: true,
    serverOpened: () => {
      stackSizesState.added = [];
    },
    html: stackSizesPageHtml,
    wire: wireStackSizesPage,
  });
}
