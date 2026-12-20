/* ---------- page registry: every page registers itself once; the menu, page switching, game-data refresh
   and links to pages come from here, so adding a page means adding one file ---------- */

import { html, setHtml } from './html.js';
import { $$, $must, NEW_PAGE, openServerName, state } from './state.js';
import { goToPage, rerenderPage } from './components.js';
import { loadGameData, needsGameData } from './game-data.js';
import { icon, setButtonText } from './icons.js';
import { settingsPageHtml, updateSaveButton, welcomeHtml, wireSettingsPage } from './settings-pages.js';
/** @import { Html } from './html.js' */

/**
 * A page of the editor. Every page module registers its pages with registerPage.
 * @typedef {object} Page
 * @property {string} name  the page's name, shown in the menu and kept in state.cat
 * @property {string} group  the menu group (MENU_GROUPS)
 * @property {number} [order]  sorts the pages inside their group (registration order if not given)
 * @property {string} [label]  menu text, if not the name
 * @property {string} [icon]  the icon (icons.js) in the menu and the page title
 * @property {string} [navClass]  an extra class for its menu entry
 * @property {() => Html} [badge]  HTML after the menu label
 * @property {() => Html} html  the page's HTML
 * @property {() => void} [wire]  its event handlers, after html()
 * @property {() => void} [load]  runs after it is shown (to fetch data)
 * @property {() => unknown} [available]  for pages that need the manager: whether they can show now (else the
 *   settings show)
 * @property {boolean} [needsFiles]  shown only once INI files are open (else the welcome page)
 * @property {boolean} [needsGameData]  reads the game data, which is loaded first and redraws the page when it
 *   arrives
 * @property {boolean} [settingsLinks]  the page has setting rows and links like the settings pages (wireSettingsPage)
 * @property {string} [link]  data-<link> attribute of links to this page on the settings pages
 * @property {() => void} [open]  what a menu click does, if not just going to the page
 * @property {(isOpen: boolean) => void} [autoRefresh]  starts or stops the page's own refresh timer
 * @property {[string, string]} [headerButton]  [selector, label] of a header button that says "Settings" while the
 *   page is open
 * @property {(id: string) => void} [serverOpened]  another server was opened: drop what the page loaded for the last
 *   one
 * @property {(id: string) => boolean} [closesOnServer]  whether the page closes (back to the settings) when server id
 *   is opened
 */
/** @type {Page[]} the registered pages */
export const PAGES = [];
/**
 * Menu groups in menu order: [group, heading, shown now?].
 * @type {[string, string, () => unknown][]}
 */
const MENU_GROUPS = [
  ['manager', 'Servers', () => state.mode === 'api'],
  ['server', 'Server', () => state.mode === 'api' && state.server],
  ['settings', 'Settings', () => true],
  ['advanced', 'Advanced', () => true],
];

/**
 * Add a page (see PAGES).
 * @param {Page} page
 */
export function registerPage(page) {
  PAGES.push({ order: PAGES.length, ...page });
}
/**
 * The page called name, or undefined.
 * @param {string} name
 * @returns {Page | undefined}
 */
export function findPage(name) {
  return PAGES.find((p) => p.name === name);
}
/**
 * The pages of a menu group, in menu order.
 * @param {string} group
 * @returns {Page[]}
 */
function pagesIn(group) {
  return PAGES.filter((p) => p.group === group).sort((a, b) => (a.order ?? 0) - (b.order ?? 0));
}
/**
 * Whether the page called name is in one of the menu groups.
 * @param {string[]} groups
 * @param {string} name
 * @returns {boolean}
 */
export function isPageIn(groups, name) {
  const group = findPage(name)?.group;
  return group !== undefined && groups.includes(group);
}

/** The page to go back to when a manager or server page is closed (see rememberPageToReturnTo). */
/** @type {{ page: string | null }} */
const returnTo = { page: null };
/**
 * Remember the open page to come back to later, unless it is in one of the menu groups skipGroups.
 * @param {string[]} skipGroups
 */
export function rememberPageToReturnTo(skipGroups) {
  if (!isPageIn(skipGroups, state.cat)) returnTo.page = state.cat;
}
/**
 * The page remembered by rememberPageToReturnTo, or null.
 * @returns {string | null}
 */
export function pageToReturnTo() {
  return returnTo.page;
}

/**
 * Tell every page that server id is now the open server.
 * @param {string} id
 */
export function tellPagesServerOpened(id) {
  for (const p of PAGES) p.serverOpened?.(id);
}

/**
 * The pages in the menu now, in menu order.
 * @returns {Page[]}
 */
export function menuPages() {
  return MENU_GROUPS.filter(([, , shown]) => shown()).flatMap(([group]) => pagesIn(group));
}
/**
 * Open the page called NAME as its menu entry does.
 * @param {string} name
 */
export function openMenuPage(name) {
  (findPage(name)?.open ?? (() => goToPage(name)))();
}
/** The left-hand menu: every group that shows now, with its pages. */
export function renderNav() {
  let h = html``;
  for (const [group, heading, shown] of MENU_GROUPS) {
    if (!shown()) continue;
    h = html`${h}<h3>${heading}</h3>`;
    for (const p of pagesIn(group)) {
      const on = state.cat === p.name ? 'on' : '';
      h = html`${h}<a href="#" class="${p.navClass ? `${p.navClass} ${on}` : on}" data-cat="${p.name}" ${on ? html`aria-current="page"` : ''}><span>${icon(p.icon)}${p.label ?? p.name}</span>${p.badge ? p.badge() : ''}</a>`;
    }
  }
  setHtml($must('#nav'), h);
  $$('#nav a').forEach(
    (a) =>
      (a.onclick = (e) => {
        e.preventDefault();
        openMenuPage(a.dataset.cat ?? '');
      }),
  );
}

/**
 * The title above the open page: its icon, its menu group and the open server, and its name. Hidden for the
 * welcome page (PAGE null).
 * @param {Page | null} page
 */
function renderPageHead(page) {
  const head = $must('#pageHead');
  head.hidden = !page;
  if (!page) return setHtml(head, html``);
  const group = MENU_GROUPS.find(([g]) => g === page.group)?.[1] ?? '';
  const server = page.group !== 'manager' && state.mode === 'api' ? openServerName() : '';
  setHtml(
    head,
    html`<div class="page-icon">${icon(page.icon)}</div><div><div class="crumb">${[group, server].filter(Boolean).join(' · ')}</div><h1 class="page-title">${page.name}</h1></div>`,
  );
}

/**
 * Show a page in #main: its HTML, then its handlers, then its data. TITLE is the page named above it.
 * @param {Pick<Page, 'html' | 'needsGameData' | 'settingsLinks' | 'wire' | 'load'>} page
 * @param {Page | null} title
 */
function showPage(page, title) {
  renderPageHead(title);
  if (page.needsGameData && state.mode === 'api' && needsGameData()) loadGameData();
  setHtml($must('#main'), page.html());
  if (page.settingsLinks) wireSettingsPage();
  page.wire?.();
  page.load?.();
  updateSaveButton();
}

/** Where the open page is remembered, to open it again after a reload. */
const LAST_PAGE_KEY = 'arkPage';
/** @returns {string | null}  the page open before the last reload, or null */
export function rememberedPage() {
  try {
    return localStorage.getItem(LAST_PAGE_KEY);
  } catch {
    return null; // storage blocked (private window)
  }
}
/** Remember the open page (state.cat) for the next reload. */
function rememberPage() {
  try {
    localStorage.setItem(LAST_PAGE_KEY, state.cat);
  } catch {
    // storage blocked (private window)
  }
}
/** Draw the menu and the open page (state.cat). */
export function render() {
  rememberPage();
  renderNav();
  updatePageControls();
  const page = findPage(state.cat);
  if (page?.available?.()) return showPage(page, page);
  if (!(state.G || state.M)) {
    renderPageHead(null);
    setHtml($must('#main'), welcomeHtml());
    updateSaveButton();
    return;
  }
  // a page that can't show now, or an unknown name, shows as an (empty) settings page
  showPage(page?.needsFiles ? page : { html: settingsPageHtml, settingsLinks: true }, page?.needsFiles ? page : null);
}

/** Tell each page whether it is open (auto-refresh), name the header buttons, pick the open server in the list. */
function updatePageControls() {
  for (const p of PAGES) p.autoRefresh?.(state.cat === p.name);
  for (const p of PAGES)
    if (p.headerButton) setButtonText($must(p.headerButton[0]), state.cat === p.name ? 'Settings' : p.headerButton[1]);
  if (state.mode === 'api') showOpenServerInList();
}
/** Pick the open server (or "New server") in the server dropdown. */
function showOpenServerInList() {
  const sel = $must('#serverSel');
  const v = state.cat === NEW_PAGE ? '__new' : state.server || '__new';
  if (sel.value !== v) sel.value = v;
}
/** Redraw the open page if it uses the game data (called when the game data arrives). */
export function rerenderGameDataPage() {
  const page = findPage(state.cat);
  if (page?.needsGameData) rerenderPage(page.html, page.wire ?? (() => undefined));
}
