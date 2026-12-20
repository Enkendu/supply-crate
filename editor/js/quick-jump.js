/* ---------- Go to… (Ctrl+K): type a page or setting name, then Enter or a click goes there ---------- */

import { CATALOG } from './constants.js';
import { html, setHtml } from './html.js';
import { $, $$, $must, state } from './state.js';
import { menuPages, openMenuPage } from './pages.js';

/** @import { Html } from './html.js' */

/** A place to go: its name, where it is (shown after it), and how to get there. */
/** @typedef {{ label: string, where: string, go: () => void }} JumpHit */

/** The hits for the search box, and the one picked with the arrow keys. */
const jumpState = { hits: /** @type {JumpHit[]} */ ([]), at: 0 };
/** At most this many hits are listed. */
const MAX_HITS = 40;

/**
 * The pages, then the settings (once files are open), whose name (or INI key) has Q in it.
 * @param {string} q
 * @returns {JumpHit[]}
 */
export function jumpHits(q) {
  const has = (/** @type {string} */ s) => s.toLowerCase().includes(q.toLowerCase().trim());
  /** @type {JumpHit[]} */
  const hits = menuPages()
    .filter((p) => has(p.label ?? p.name))
    .map((p) => ({ label: p.label ?? p.name, where: 'Page', go: () => openMenuPage(p.name) }));
  if (state.G || state.M)
    for (const c of CATALOG)
      if (has(c.l) || has(c.k)) hits.push({ label: c.l, where: c.c, go: () => goToSetting(c.c, c.k) });
  return hits.slice(0, MAX_HITS);
}
/**
 * Open settings page PAGE and put the cursor in setting KEY, its row lit up for a moment.
 * @param {string} page
 * @param {string} key
 */
function goToSetting(page, key) {
  openMenuPage(page);
  const el = $$(`[data-id="c:${key}"]`).at(-1);
  const row = el?.closest('.row');
  if (!el || !row) return;
  row.classList.remove('flash');
  void (/** @type {HTMLElement} */ (row).offsetWidth); // start the animation again
  row.classList.add('flash');
  el.scrollIntoView({ block: 'center' });
  el.focus();
}
/** @returns {HTMLDialogElement} */
function jumpDialog() {
  return /** @type {HTMLDialogElement} */ (/** @type {unknown} */ ($must('#jump')));
}
/** @returns {Html}  the hits, the picked one marked */
function jumpListHtml() {
  if (!jumpState.hits.length) return html`<div class="help">Nothing matches.</div>`;
  return html`${jumpState.hits.map(
    (h, i) =>
      html`<button type="button" class="jump-row ${i === jumpState.at ? 'on' : ''}" data-jump="${i}"><span>${h.label}</span><span class="help">${h.where}</span></button>`,
  )}`;
}
/** List the hits for the search box. */
function showJumpHits() {
  jumpState.hits = jumpHits($must('#jumpQ').value);
  jumpState.at = Math.min(jumpState.at, Math.max(0, jumpState.hits.length - 1));
  setHtml($must('#jumpList'), jumpListHtml());
  $('#jumpList .on')?.scrollIntoView({ block: 'nearest' });
  for (const b of $$('[data-jump]')) b.onclick = () => goToHit(Number(b.dataset.jump));
}
/**
 * Close the box and go to hit I.
 * @param {number} i
 */
function goToHit(i) {
  const hit = jumpState.hits[i];
  if (!hit) return;
  jumpDialog().close();
  hit.go();
}
/**
 * The arrow keys pick a hit, Enter goes there (Escape closes the box by itself).
 * @param {KeyboardEvent} e
 */
function jumpKey(e) {
  const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (step) {
    e.preventDefault();
    const n = jumpState.hits.length;
    jumpState.at = n ? (jumpState.at + step + n) % n : 0;
    showJumpHits();
  } else if (e.key === 'Enter') {
    e.preventDefault();
    goToHit(jumpState.at);
  }
}
/** Open the Go to… box with an empty search. */
export function openQuickJump() {
  const dialog = jumpDialog(),
    q = $must('#jumpQ');
  if (dialog.open) return q.focus();
  q.value = '';
  jumpState.at = 0;
  q.oninput = () => {
    jumpState.at = 0;
    showJumpHits();
  };
  q.onkeydown = jumpKey;
  showJumpHits();
  dialog.showModal();
  q.focus();
}
