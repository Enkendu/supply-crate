// The phone's bottom bar in jsdom: each button copies a header button (shown, on, clicked alike), and Menu opens
// the whole menu, which closes again when a page is picked. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

/** Each bottom-bar copy as "<header button id> shown|hidden on|off". */
function copies(page) {
  return [...page.$('#phoneBar').querySelectorAll('[data-same-as]')].map(
    (b) => `${b.dataset.sameAs} ${b.hidden ? 'hidden' : 'shown'} ${b.disabled ? 'off' : 'on'}`,
  );
}

test('with the manager, the bottom bar copies the header buttons and clicks them', async () => {
  const page = await openEditorPage();
  try {
    assert.deepEqual(copies(page), ['btnPlayers shown on', 'btnRestart shown on', 'btnLog shown on', 'save shown off']);
    await page.click('#phoneBar [data-same-as="btnPlayers"]');
    assert.equal(page.$('#nav a[aria-current]').dataset.cat, 'Players & console');
    // a header button turned off or hidden later is off or hidden in the bar too
    page.$('#btnRestart').disabled = true;
    page.$('#btnLog').hidden = true;
    await page.settle();
    assert.deepEqual(copies(page), [
      'btnPlayers shown on',
      'btnRestart shown off',
      'btnLog hidden on',
      'save shown off',
    ]);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('without the manager only Menu and Save show, and Menu opens and closes the whole menu', async () => {
  const page = await openEditorPage({ api: false });
  try {
    assert.deepEqual(copies(page), [
      'btnPlayers hidden on',
      'btnRestart hidden on',
      'btnLog hidden on',
      'save shown off',
    ]);
    await page.openFiles([['Game.ini', '[/script/shootergame.shootergamemode]\n']]);
    const menu = page.$('#phoneMenu');
    await page.click('#phoneMenu');
    assert.ok(page.$('#nav').classList.contains('open'));
    assert.equal(menu.getAttribute('aria-expanded'), 'true');
    await page.click('#phoneMenu');
    assert.ok(!page.$('#nav').classList.contains('open'));
    await page.click('#phoneMenu');
    await page.open('Rules');
    assert.ok(!page.$('#nav').classList.contains('open'), 'picking a page leaves the whole menu open');
    assert.equal(menu.getAttribute('aria-expanded'), 'false');
    assert.equal(page.$('#nav a[aria-current]').dataset.cat, 'Rules');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
