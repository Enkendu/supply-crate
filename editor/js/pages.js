/* ---------- page registry: every page registers itself once; the menu, page switching, game-data refresh
   and links to pages come from here, so adding a page means adding one file ---------- */

import { html, setHtml } from './html.js';
import { $, NEW_PAGE, state } from './state.js';
import { goToPage, rerenderPage } from './components.js';
import { settingsPageHtml, updateSaveButton, welcomeHtml, wireSettingsPage } from './settings-pages.js';
import { gameData, loadGameData } from './crafting-costs.js';

/**
 * The registered pages. Each one is an object with:
 *   name           the page's name, shown in the menu and kept in state.cat
 *   group          the menu group (MENU_GROUPS); order sorts the pages inside it
 *   label          menu text if not the name; navClass an extra class; badge() HTML after the label
 *   html()         the page's HTML; wire() its event handlers; load() runs after it is shown (fetch data)
 *   available()    for pages that need the manager: whether they can show now (else the settings show)
 *   needsFiles     shown only once INI files are open (else the welcome page)
 *   needsGameData  reads the game data, which is loaded first and redraws the page when it arrives
 *   settingsLinks  the page has setting rows and links like the settings pages (wireSettingsPage)
 *   link           data-<link> attribute of links to this page on the settings pages
 *   open()         what a menu click does, if not just going to the page
 *   autoRefresh(isOpen)  starts or stops the page's own refresh timer
 *   headerButton   [selector, label] of a header button that says "Settings" while the page is open
 */
export const PAGES = [];
/** Menu groups in menu order: [group, heading, shown now?]. */
const MENU_GROUPS = [
  ['manager', 'Servers', () => state.mode === 'api'],
  ['server', 'Server', () => state.mode === 'api' && state.server],
  ['settings', 'Settings', () => true],
  ['advanced', 'Advanced', () => true],
];

/** Add a page (see PAGES). */
export function registerPage(page) {
  PAGES.push({ order: PAGES.length, ...page });
}
/** The page called name, or undefined. */
function findPage(name) {
  return PAGES.find((p) => p.name === name);
}
/** The pages of a menu group, in menu order. */
function pagesIn(group) {
  return PAGES.filter((p) => p.group === group).sort((a, b) => a.order - b.order);
}
/** Whether the page called name is in one of the menu groups. */
export function isPageIn(groups, name) {
  return groups.includes(findPage(name)?.group);
}

/** The left-hand menu: every group that shows now, with its pages. */
export function renderNav() {
  let h = html``;
  for (const [group, heading, shown] of MENU_GROUPS) {
    if (!shown()) continue;
    h = html`${h}<h3>${heading}</h3>`;
    for (const p of pagesIn(group)) {
      const on = state.cat === p.name ? 'on' : '';
      h = html`${h}<a class="${p.navClass ? `${p.navClass} ${on}` : on}" data-cat="${p.name}"><span>${p.label ?? p.name}</span>${p.badge ? p.badge() : ''}</a>`;
    }
  }
  setHtml($('#nav'), h);
  $('#nav')
    .querySelectorAll('a')
    .forEach((a) => (a.onclick = () => (findPage(a.dataset.cat)?.open ?? (() => goToPage(a.dataset.cat)))()));
}

/** Show a page in #main: its HTML, then its handlers, then its data. */
function showPage(page) {
  if (page.needsGameData && state.mode === 'api' && (gameData.sid !== state.server || !gameData.data)) loadGameData();
  setHtml($('#main'), page.html());
  if (page.settingsLinks) wireSettingsPage();
  page.wire?.();
  page.load?.();
  updateSaveButton();
}

/** Draw the menu and the open page (state.cat). */
export function render() {
  renderNav();
  for (const p of PAGES) p.autoRefresh?.(state.cat === p.name);
  for (const p of PAGES)
    if (p.headerButton) $(p.headerButton[0]).textContent = state.cat === p.name ? 'Settings' : p.headerButton[1];
  if (state.mode === 'api') {
    const sel = $('#serverSel');
    const v = state.cat === NEW_PAGE ? '__new' : state.server || '__new';
    if (sel.value !== v) sel.value = v;
  }
  const page = findPage(state.cat);
  if (page?.available?.()) return showPage(page);
  if (!(state.G || state.M)) {
    setHtml($('#main'), welcomeHtml());
    updateSaveButton();
    return;
  }
  // a page that can't show now, or an unknown name, shows as an (empty) settings page
  showPage(page?.needsFiles ? page : { html: settingsPageHtml, settingsLinks: true });
}

/** Redraw the open page if it uses the game data (called when the game data arrives). */
export function rerenderGameDataPage() {
  const page = findPage(state.cat);
  if (page?.needsGameData) rerenderPage(page.html, page.wire);
}
