// Tests for the page registry in editor/js/pages.js. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import vm from 'node:vm';
import { runEditorCode } from './editor-source.mjs';

/** A fresh page script with a stub #nav, so renderNav can be checked. */
function loadPages(mode, server) {
  const nav = { innerHTML: '' };
  const page = vm.createContext({ state: { mode, server, cat: 'Mods' }, $: () => nav, $must: () => nav, $$: () => [] });
  runEditorCode(page, [
    'html.js',
    'icons.js',
    'pages.js',
    'this.api = { registerPage, findPage, pagesIn, isPageIn, renderNav };',
  ]);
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

test('a menu entry has its icon, label, class, badge and "on" when open', () => {
  const { registerPage, renderNav, nav } = loadPages('api', 's1');
  registerPage({ name: 'Mods', group: 'server', icon: 'puzzle', badge: () => '<3>' });
  registerPage({ name: 'Remove', group: 'server', label: 'Remove…', navClass: 'rmnav' });
  renderNav();
  const withoutIcons = nav.innerHTML.replace(/<svg [^]*?<\/svg>/g, '');
  assert.ok(
    withoutIcons.includes('<a href="#" class="on" data-cat="Mods" aria-current="page"><span>Mods</span>&lt;3&gt;</a>'),
  );
  assert.ok(withoutIcons.includes('<a href="#" class="rmnav " data-cat="Remove" ><span>Remove…</span></a>'));
  // each entry starts with its icon (the plain page icon when it has none), hidden from screen readers
  const icons = nav.innerHTML.match(/<span><svg class="icon" viewBox="0 0 24 24" aria-hidden="true"[^]*?<\/svg>/g);
  assert.equal(icons.length, 2);
  assert.notEqual(icons[0], icons[1]);
});
