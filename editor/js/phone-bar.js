/* ---------- the phone's bottom bar: the menu and the most used header buttons, within reach of a thumb. Each
   button is a copy of a header button (data-same-as): shown, on and clicked exactly like it ---------- */

import { $$, $must } from './state.js';
/** @import { PageElement } from './state.js' */

/**
 * Make COPY follow SOURCE: shown and on when it is, and a click is a click on SOURCE.
 * @param {PageElement} copy
 * @param {PageElement} source
 */
function followButton(copy, source) {
  const sync = () => {
    copy.hidden = source.hidden;
    copy.disabled = source.disabled;
  };
  sync();
  new MutationObserver(sync).observe(source, { attributes: true, attributeFilter: ['hidden', 'disabled'] });
  copy.onclick = () => source.click();
}

/**
 * Open or close the whole menu over the page (on a phone the menu is otherwise one scrolling row).
 * @param {boolean} open
 */
function showFullMenu(open) {
  $must('#nav').classList.toggle('open', open);
  $must('#phoneMenu').setAttribute('aria-expanded', String(open));
}

/** Wire the bottom bar's buttons. Called once by startup.js. */
export function initPhoneBar() {
  for (const copy of $$('#phoneBar [data-same-as]')) followButton(copy, $must('#' + copy.dataset.sameAs));
  $must('#phoneMenu').onclick = () => showFullMenu(!$must('#nav').classList.contains('open'));
  // picking a page closes the whole menu again
  $must('#nav').addEventListener('click', (e) => {
    if (e.target instanceof Element && e.target.closest('a')) showFullMenu(false);
  });
}
