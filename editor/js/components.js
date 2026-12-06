/* ---------- shared page parts: re-render, page links, search boxes, pickers ---------- */

import { html, raw, setHtml } from './html.js';
import { $, state } from './state.js';
import { render } from './pages.js';
import { toast, wireSettingsPage } from './settings-pages.js';

/** Draw the open page again from its state (pageHtml, then wirePage), keeping the scroll position. */
export function rerenderPage(pageHtml, wirePage) {
  const m = $('#main'),
    y = m.scrollTop;
  setHtml(m, pageHtml());
  wireSettingsPage();
  wirePage();
  m.scrollTop = y;
}

/** Open another page at its top. */
export function goToPage(name) {
  state.cat = name;
  render();
  $('#main').scrollTop = 0;
}

/** Every link matching selector opens the page called name. */
export function wirePageLinks(selector, name) {
  document.querySelectorAll(selector).forEach(
    (a) =>
      (a.onclick = (e) => {
        e.preventDefault();
        goToPage(name);
      }),
  );
}

/** A search box that redraws the page on every key, and keeps its focus and cursor while it does. */
export function wireSearchBox(selector, setValue, rerender) {
  const el = $(selector);
  if (!el) return;
  el.oninput = () => {
    setValue(el.value);
    const pos = el.selectionStart;
    rerender();
    const n = $(selector);
    n.focus();
    n.setSelectionRange(pos, pos);
  };
}

/** The first `limit` entries of list whose text (name, class and DLC unless given) contains the query. */
export function pickerHits(list, query, limit, text = (i) => i.name + ' ' + i.cls + ' ' + (i.dlc || '')) {
  const q = query.trim().toLowerCase();
  return q ? list.filter((i) => text(i).toLowerCase().includes(q)).slice(0, limit) : [];
}

/** One row of a picker: name, DLC, a detail line (left out when not given), class name and an action button. */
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
 */
export function pickerHtml({ id, query, placeholder, style, buttons, hits, row, noMatch, more = '', hint = '' }) {
  const box = html`<div class="toolbar" style="${style}"><input type="search" id="${id}" placeholder="${placeholder}" value="${query}" spellcheck="false">${buttons}</div>`;
  if (hits.length) return html`${box}<div class="crpick">${hits.map(row)}</div>${more}`;
  return html`${box}${query.trim() ? noMatch : hint}`;
}

/** A class name from what was typed or pasted (also a blueprint path), or '' if it isn't one. */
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
 */
export function wireClassNameInput(prefix, kind, add, onEscape) {
  const addTyped = () => {
    const v = classNameFromText($(`#${prefix}New`).value);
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
 */
export function addPickerHtml(opts) {
  const { prefix, noun, matchNoun = noun, list, have, query, placeholder, addedWith, detail } = opts;
  const listed = (cls) => have.has(cls.toLowerCase());
  const action = (cls) =>
    listed(cls)
      ? html`<span class="help">Already listed</span>`
      : html`<button class="btn small primary" ${raw(`data-${prefix}pickadd`)}="${cls}">Add</button>`;
  let h = html`<div class="mssec"><b>Add an ${noun}</b>`;
  if (list.length) {
    const hits = pickerHits(list, query, 40);
    h = html`${h}${pickerHtml({
      id: `${prefix}Pick`,
      query,
      placeholder,
      style: 'margin:6px 0 8px',
      buttons: html`<button class="btn" id="${prefix}NewCancel">Close</button>`,
      hits,
      row: (i) => pickerRowHtml(i, action(i.cls), detail(i)),
      noMatch: html`<div class="help">No ${matchNoun} matches “${query}”.</div>`,
      more: hits.length === 40 ? html`<div class="help">Showing the first 40. Type more to narrow it down.</div>` : '',
      hint: html`<div class="help">Type part of the ${noun}’s name. It’s added with its ${addedWith}, ready to change.</div>`,
    })}`;
    h = html`${h}<details style="margin-top:10px"><summary class="help" style="cursor:pointer">Mod ${noun}, or not in this list? Add it by class name</summary>`;
  } else
    h = html`${h}<div class="help" style="margin:6px 0 8px">${
      state.mode === 'api'
        ? `The ${noun} list isn’t ready yet, but you can add an ${noun} by its class name:`
        : `Add an ${noun} by its class name:`
    }</div><div>`;
  const cancel = list.length ? '' : html`<button class="btn" id="${prefix}NewCancel">Cancel</button>`;
  return html`${h}<div class="help" style="margin:6px 0 8px">${opts.classHelp}</div>\n    <div class="toolbar" style="margin:0"><input type="text" id="${prefix}New" placeholder="${opts.classPlaceholder}" spellcheck="false"><button class="btn primary" id="${prefix}NewOk">Add</button>${cancel}</div>${list.length ? html`</details>` : html`</div>`}</div>`;
}

/**
 * Wires the add box of addPickerHtml: the search (pageState.pick), Escape / Close / Cancel, the #<prefix>Add
 * button that opens it (pageState.adding), and adding by class name.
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
  document.querySelectorAll(`#${prefix}NewCancel`).forEach((b) => (b.onclick = close));
  const add = $(`#${prefix}Add`);
  if (add)
    add.onclick = () => {
      pageState.adding = true;
      rerender();
      ($(`#${prefix}Pick`) || $(`#${prefix}New`))?.focus();
    };
  wireClassNameInput(prefix, kind, addClassName, onClassEscape);
}
