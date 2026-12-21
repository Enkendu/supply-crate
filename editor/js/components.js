/* ---------- shared page parts: re-render, page links, search boxes, pickers ---------- */

import { html, raw, setHtml } from './html.js';
import { $, $$, $must, state } from './state.js';
import { render } from './pages.js';
import { toast, wireSettingsPage } from './settings-pages.js';
import { icon } from './icons.js';
/** @import { Html } from './html.js' */
/** @import { PageElement } from './state.js' */

/**
 * An entry of a picker list (items, engrams, creatures…).
 * @typedef {{ name: string, cls: string, dlc?: string }} PickerItem
 */

/**
 * Draw the open page again from its state (pageHtml, then wirePage), keeping the scroll position.
 * @param {() => Html} pageHtml
 * @param {() => void} wirePage
 */
export function rerenderPage(pageHtml, wirePage) {
  const m = $must('#main'),
    y = m.scrollTop;
  setHtml(m, pageHtml());
  wireSettingsPage();
  wirePage();
  m.scrollTop = y;
}

/**
 * A framed message under an icon, for a page or list with nothing in it (yet).
 * @param {string | Html} message
 * @param {string} [iconName]  the icon (icons.js)
 * @returns {Html}
 */
export function emptyStateHtml(message, iconName = 'box') {
  return html`<div class="empty empty-state">${icon(iconName)}<div>${message}</div></div>`;
}

/**
 * One row of a form page (New server, Discord bot): label, help text and the control.
 * @param {string | Html} lab
 * @param {string | Html} help
 * @param {Html} ctl
 * @returns {Html}
 */
export function formRowHtml(lab, help, ctl) {
  return html`<div class="row"><div><div class="lab">${lab}</div>${help ? html`<div class="help">${help}</div>` : ''}</div><div class="ctl nwctl">${ctl}</div><div></div></div>`;
}

/**
 * Give the element matching SELECTOR a handler for EVENT, when the page has that element.
 * @template {'click' | 'input' | 'change' | 'keydown' | 'toggle'} K
 * @param {string} selector
 * @param {K} event
 * @param {(el: PageElement, e: HTMLElementEventMap[K]) => unknown} handler  gets the element and the event
 * @returns {PageElement | null} the element, or null
 */
export function listen(selector, event, handler) {
  const el = $(selector);
  // The handler's result is dropped: an `on...` handler that returns false would cancel the event. The `on...`
  // property (not addEventListener) so that wiring a page again replaces the handler instead of adding one.
  if (el)
    /** @type {Record<string, unknown>} */ (/** @type {unknown} */ (el))['on' + event] = (
      /** @type {HTMLElementEventMap[K]} */ e,
    ) => {
      handler(el, e);
    };
  return el;
}

/**
 * Give every element matching SELECTOR a click handler.
 * @param {string} selector
 * @param {(el: PageElement, e: MouseEvent) => unknown} fn  gets the element and the event
 */
export function onEachClick(selector, fn) {
  $$(selector).forEach((el) => (el.onclick = (e) => fn(el, e)));
}

/**
 * Scroll to the field matching SELECTOR and select its text, ready to type over (after adding an entry).
 * @param {string} selector
 */
export function focusField(selector) {
  const inp = $(selector);
  if (inp) {
    inp.scrollIntoView({ block: 'center' });
    inp.focus();
    inp.select();
  }
}

/**
 * Run FN when Enter is pressed in the field matching SELECTOR.
 * @param {string} selector
 * @param {() => unknown} fn
 * @returns {PageElement | null} the field, or null
 */
export function onEnter(selector, fn) {
  return listen(selector, 'keydown', (_el, e) => {
    if (e.key === 'Enter') fn();
  });
}

/**
 * Open another page at its top.
 * @param {string} name
 */
export function goToPage(name) {
  state.cat = name;
  render();
  $must('#main').scrollTop = 0;
}

/**
 * Every link matching selector opens the page called name.
 * @param {string} selector
 * @param {string} name
 */
export function wirePageLinks(selector, name) {
  $$(selector).forEach(
    (a) =>
      (a.onclick = (e) => {
        e.preventDefault();
        goToPage(name);
      }),
  );
}

/**
 * A search box that redraws the page on every key, and keeps its focus and cursor while it does.
 * @param {string} selector
 * @param {(value: string) => void} setValue
 * @param {() => void} rerender
 */
export function wireSearchBox(selector, setValue, rerender) {
  const el = $(selector);
  if (!el) return;
  el.oninput = () => {
    setValue(el.value);
    const pos = el.selectionStart;
    rerender();
    const n = $must(selector);
    n.focus();
    n.setSelectionRange(pos, pos);
  };
}

/**
 * The first `limit` entries of list whose text (name, class and DLC unless given) contains the query.
 * @template {PickerItem} T
 * @param {T[]} list
 * @param {string} query
 * @param {number} limit
 * @param {(item: T) => string} [text]
 * @returns {T[]}
 */
export function pickerHits(list, query, limit, text = (i) => i.name + ' ' + i.cls + ' ' + (i.dlc || '')) {
  const q = query.trim().toLowerCase();
  return q ? list.filter((i) => text(i).toLowerCase().includes(q)).slice(0, limit) : [];
}

/**
 * One row of a picker: name, DLC, a detail line (left out when not given), class name and an action button.
 * @param {PickerItem} item
 * @param {Html} action
 * @param {unknown} [detail]
 * @returns {Html}
 */
export function pickerRowHtml(item, action, detail) {
  const dlc = item.dlc ? html`<span class="chip">${item.dlc}</span>` : '';
  const main =
    detail === undefined
      ? html`<b>${item.name}</b>${dlc ? html` ${dlc}` : ''}`
      : html`<div class="crname"><b>${item.name}</b>${dlc}</div><div class="help">${detail}</div>`;
  return html`<div class="crprow"><div class="crmain">${main}<div class="key">${item.cls}</div></div><div class="crbtns">${action}</div></div>`;
}

/**
 * The picker used for items, engrams and creatures: a search box with buttons, then the matching rows (and
 * `more` under them), or noMatch when the search finds nothing, or hint while the box is empty.
 * @template {PickerItem} T
 * @param {object} picker
 * @param {string} picker.id  the search box's id
 * @param {string} picker.query  what is in the search box
 * @param {string} picker.placeholder
 * @param {string} picker.toolbarClass  more classes for the toolbar (spacing)
 * @param {Html} picker.buttons  after the search box
 * @param {T[]} picker.hits
 * @param {(item: T) => Html} picker.row
 * @param {Html} picker.noMatch
 * @param {Html | string} [picker.more]
 * @param {Html | string} [picker.hint]
 * @returns {Html}
 */
export function pickerHtml({
  id,
  query,
  placeholder,
  toolbarClass,
  buttons,
  hits,
  row,
  noMatch,
  more = '',
  hint = '',
}) {
  const box = html`<div class="toolbar ${toolbarClass}"><input type="search" id="${id}" placeholder="${placeholder}" value="${query}" spellcheck="false">${buttons}</div>`;
  if (hits.length) return html`${box}<div class="crpick">${hits.map(row)}</div>${more}`;
  return html`${box}${query.trim() ? noMatch : hint}`;
}

/**
 * A class name from what was typed or pasted (also a blueprint path), or '' if it isn't one.
 * @param {string} text
 * @returns {string}
 */
function classNameFromText(text) {
  let v = text.trim().replace(/^["']|["']$/g, '');
  const bp = v.match(/([A-Za-z0-9_]+)\.\1(?:_C)?'?$/);
  if (bp) v = bp[1]; // Blueprint'/Game/.../X.X'
  v = v.replace(/^.*[/.]/, '');
  if (v && !/_C$/.test(v)) v += '_C';
  return /^[A-Za-z0-9_]+_C$/.test(v) ? v : '';
}

/**
 * The "add by class name" box (#<prefix>New and its Add button): calls add(className) when it is one, and
 * onEscape (if given) when Escape is pressed in it.
 * @param {string} prefix
 * @param {string} kind  'an item', 'an engram'…, for the message about a bad class name
 * @param {(className: string) => void} add
 * @param {() => void} [onEscape]
 */
export function wireClassNameInput(prefix, kind, add, onEscape) {
  const addTyped = () => {
    const v = classNameFromText($must(`#${prefix}New`).value);
    if (!v) {
      toast(`That doesn’t look like ${kind} class name (letters, numbers and _ ending in _C).`, true);
      return;
    }
    add(v);
  };
  const ok = $(`#${prefix}NewOk`);
  if (ok) ok.onclick = addTyped;
  const nw = $(`#${prefix}New`);
  if (nw)
    nw.onkeydown = (e) => {
      if (e.key === 'Enter') addTyped();
      if (e.key === 'Escape') onEscape?.();
    };
}

/**
 * The "Add an item" box of Crafting costs, Stack sizes and Engrams: search the game's list (ids start with
 * prefix), or type a class name, which always works (mods). noun is "item" or "engram"; classHelp is the line
 * above the class name field.
 * @template {PickerItem} T
 * @param {object} opts
 * @param {string} opts.prefix
 * @param {string} opts.noun
 * @param {string} [opts.matchNoun]  in “No … matches”, if not noun
 * @param {T[]} opts.list  the game's list
 * @param {Set<string>} opts.have  lower-case class names already on the page
 * @param {string} opts.query
 * @param {string} opts.placeholder
 * @param {string} opts.addedWith  what a new entry starts with, e.g. 'normal recipe'
 * @param {(item: T) => unknown} opts.detail  the line under a row's name
 * @param {Html | string} opts.classHelp
 * @param {string} opts.classPlaceholder
 * @returns {Html}
 */
export function addPickerHtml(opts) {
  const { prefix, noun, matchNoun = noun, list, have, query, placeholder, addedWith, detail } = opts;
  const listed = (/** @type {string} */ cls) => have.has(cls.toLowerCase());
  const action = (/** @type {string} */ cls) =>
    listed(cls)
      ? html`<span class="help">Already listed</span>`
      : html`<button type="button" class="btn small primary" ${raw(`data-${prefix}pickadd`)}="${cls}">Add</button>`;
  let h = html`<div class="mssec"><b>Add an ${noun}</b>`;
  if (list.length) {
    const hits = pickerHits(list, query, 40);
    h = html`${h}${pickerHtml({
      id: `${prefix}Pick`,
      query,
      placeholder,
      toolbarClass: 'mt-6 mb-8',
      buttons: html`<button type="button" class="btn" id="${prefix}NewCancel">Close</button>`,
      hits,
      row: (i) => pickerRowHtml(i, action(i.cls), detail(i)),
      noMatch: html`<div class="help">No ${matchNoun} matches “${query}”.</div>`,
      more: hits.length === 40 ? html`<div class="help">Showing the first 40. Type more to narrow it down.</div>` : '',
      hint: html`<div class="help">Type part of the ${noun}’s name. It’s added with its ${addedWith}, ready to change.</div>`,
    })}`;
    h = html`${h}<details class="mt-10"><summary class="help">Mod ${noun}, or not in this list? Add it by class name</summary>`;
  } else
    h = html`${h}<div class="help mt-6 mb-8">${
      state.mode === 'api'
        ? `The ${noun} list isn’t ready yet, but you can add an ${noun} by its class name:`
        : `Add an ${noun} by its class name:`
    }</div><div>`;
  const cancel = list.length ? '' : html`<button type="button" class="btn" id="${prefix}NewCancel">Cancel</button>`;
  return html`${h}<div class="help mt-6 mb-8">${opts.classHelp}</div>\n    <div class="toolbar m-0"><input type="text" id="${prefix}New" placeholder="${opts.classPlaceholder}" spellcheck="false"><button type="button" class="btn primary" id="${prefix}NewOk">Add</button>${cancel}</div>${list.length ? html`</details>` : html`</div>`}</div>`;
}

/**
 * Wires the add box of addPickerHtml: the search (pageState.pick), Escape / Close / Cancel, the #<prefix>Add
 * button that opens it (pageState.adding), and adding by class name.
 * @param {object} picker
 * @param {string} picker.prefix
 * @param {{ adding: boolean, pick: string }} picker.pageState  the page's state
 * @param {() => void} picker.rerender
 * @param {string} picker.kind  see wireClassNameInput
 * @param {(className: string) => void} picker.addClassName
 * @param {() => void} [picker.onClassEscape]
 */
export function wireAddPicker({ prefix, pageState, rerender, kind, addClassName, onClassEscape }) {
  wireSearchBox(`#${prefix}Pick`, (v) => (pageState.pick = v), rerender);
  const close = () => {
    pageState.adding = false;
    pageState.pick = '';
    rerender();
  };
  const pk = $(`#${prefix}Pick`);
  if (pk)
    pk.onkeydown = (e) => {
      if (e.key === 'Escape') close();
    };
  $$(`#${prefix}NewCancel`).forEach((b) => (b.onclick = close));
  const add = $(`#${prefix}Add`);
  if (add)
    add.onclick = () => {
      pageState.adding = true;
      rerender();
      ($(`#${prefix}Pick`) || $(`#${prefix}New`))?.focus();
    };
  wireClassNameInput(prefix, kind, addClassName, onClassEscape);
}

/**
 * Words from the rest of a class name: `Snow_CaveEntries` -> `Snow Cave Entries`. FALLBACK when nothing is left.
 * @param {string} rest what is left of the class name after the caller took its own prefixes off
 * @param {string} fallback
 * @returns {string}
 */
export function wordsFromClassName(rest, fallback) {
  return (
    rest
      .split('_')
      .filter(Boolean)
      .map((w) => w.replace(/([a-z])([A-Z])/g, '$1 $2'))
      .join(' ') || fallback
  );
}

/**
 * Split override lines into the ones to keep and how many exact copies (same text) of an earlier line there are.
 * @param {{ raw: string }[]} entries
 * @returns {{ keep: string[], gone: number }}
 */
export function dropExactCopies(entries) {
  const seen = new Set(),
    keep = [];
  let gone = 0;
  for (const e of entries) {
    const k = e.raw.trim();
    if (seen.has(k)) {
      gone++;
      continue;
    }
    seen.add(k);
    keep.push(e.raw);
  }
  return { keep, gone };
}

/**
 * How many entries each item class has in an override list ({lower-case class: count}), and how many classes
 * are listed more than once.
 * @param {{ it?: { cls: string } | null }[]} entries
 * @returns {{ count: Record<string, number>, dups: number }}
 */
export function countListedItems(entries) {
  /** @type {Record<string, number>} */
  const count = {};
  for (const e of entries) if (e.it) count[e.it.cls.toLowerCase()] = (count[e.it.cls.toLowerCase()] || 0) + 1;
  return { count, dups: Object.values(count).filter((n) => n > 1).length };
}

/**
 * The red "Listed twice" / "Listed 3 times" chip, or '' for an item listed once.
 * @param {number} times
 * @returns {Html | string}
 */
export function listedTimesChipHtml(times) {
  return times > 1 ? html`<span class="chip bad">Listed ${times === 2 ? 'twice' : times + ' times'}</span>` : '';
}

/**
 * "1 exact copy" / "3 exact copies".
 * @param {number} n
 * @returns {string}
 */
export function exactCopiesText(n) {
  return `${n} exact cop${n === 1 ? 'y' : 'ies'}`;
}

/* ---------- items added since the server was opened: listed first, marked "Just added" ---------- */
/**
 * ADDED (lower-case class names, newest first) with CLS put first.
 * @param {string[]} added
 * @param {string} cls
 * @returns {string[]}
 */
export function withJustAdded(added, cls) {
  const key = cls.toLowerCase();
  return [key, ...added.filter((c) => c !== key)];
}
/**
 * LIST with the entries added since the server was opened first, newest first; the rest keep their order.
 * @template T
 * @param {T[]} list
 * @param {string[]} added  lower-case class names, newest first
 * @param {(e: T) => string | null | undefined} clsOf  an entry's class name (none for unreadable entries)
 * @returns {T[]}
 */
export function justAddedFirst(list, added, clsOf) {
  const rank = (/** @type {T} */ e) => {
    const k = added.indexOf(clsOf(e)?.toLowerCase() ?? '');
    return k < 0 ? added.length : k;
  };
  return [...list].sort((a, b) => rank(a) - rank(b));
}
/**
 * The "Just added" chip for item CLS, or nothing.
 * @param {string[]} added
 * @param {string} cls
 * @returns {Html}
 */
export function justAddedChipHtml(added, cls) {
  return added.includes(cls.toLowerCase()) ? html`<span class="chip new">Just added</span>` : html``;
}
/**
 * Whether EL is a box the browser undoes typing in by itself (text, search, password, a text area).
 * @param {EventTarget | null} el
 * @returns {boolean}
 */
export function isTypingIn(el) {
  if (!(el instanceof HTMLElement)) return false;
  if (el.isContentEditable || el instanceof HTMLTextAreaElement) return true;
  return el instanceof HTMLInputElement && ['text', 'search', 'password', 'email', 'url'].includes(el.type);
}

/**
 * Let the browser download TEXT as a file called NAME.
 * @param {string} name
 * @param {string} text
 * @param {string} [type]  its MIME type
 */
export function downloadText(name, text, type = 'text/plain') {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
