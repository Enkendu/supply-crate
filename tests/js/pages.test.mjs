// Tests for the page registry in editor/js/pages.js. Run with: npm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

const read = (name) => readFileSync(new URL(`../../editor/js/${name}`, import.meta.url), 'utf8');

/** A fresh page script with a stub #nav, so renderNav can be checked. */
function loadPages(mode, server) {
  const nav = { innerHTML: '', querySelectorAll: () => [] };
  const page = vm.createContext({ state: { mode, server, cat: 'Mods' }, $: () => nav });
  vm.runInContext(
    `${read('html.js')}\n${read('pages.js')}\nthis.api = { registerPage, findPage, pagesIn, isPageIn, renderNav };`,
    page,
  );
  return { ...page.api, nav };
}

test('pages are found by name and listed by group in menu order', () => {
  const { registerPage, findPage, pagesIn, isPageIn } = loadPages('api', 's1');
  registerPage({ name: 'B', group: 'server', order: 2 });
  registerPage({ name: 'A', group: 'server', order: 1 });
  registerPage({ name: 'Rules', group: 'settings' });
  assert.equal(findPage('Rules').group, 'settings');
  assert.equal(findPage('Nope'), undefined);
  assert.equal(
    pagesIn('server')
      .map((p) => p.name)
      .join(),
    'A,B',
  );
  assert.ok(isPageIn(['server', 'manager'], 'A'));
  assert.ok(!isPageIn(['manager'], 'A'));
  assert.ok(!isPageIn(['server'], 'Nope'));
});

test('the menu shows the manager groups only with the manager and an open server', () => {
  for (const [mode, server, headings] of [
    ['api', 's1', 'Servers,Server,Settings,Advanced'],
    ['api', null, 'Servers,Settings,Advanced'],
    ['local', null, 'Settings,Advanced'],
  ]) {
    const { registerPage, renderNav, nav } = loadPages(mode, server);
    for (const group of ['manager', 'server', 'settings', 'advanced']) registerPage({ name: group, group });
    renderNav();
    assert.equal(
      nav.innerHTML
        .match(/<h3>[^<]*/g)
        .join()
        .replaceAll('<h3>', ''),
      headings,
    );
  }
});

test('a menu entry has its label, class, badge and "on" when open', () => {
  const { registerPage, renderNav, nav } = loadPages('api', 's1');
  registerPage({ name: 'Mods', group: 'server', badge: () => '<3>' });
  registerPage({ name: 'Remove', group: 'server', label: 'Remove…', navClass: 'rmnav' });
  renderNav();
  assert.ok(nav.innerHTML.includes('<a class="on" data-cat="Mods"><span>Mods</span>&lt;3&gt;</a>'));
  assert.ok(nav.innerHTML.includes('<a class="rmnav " data-cat="Remove"><span>Remove…</span></a>'));
});
