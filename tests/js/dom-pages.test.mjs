// The whole page in jsdom against the fake manager: every page in the menu opens without an error. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

/** Open every page in the menu, in order (the menu can change on the way); returns the pages shown. */
async function visitEveryPage(page) {
  const shown = [];
  for (let next; (next = page.menu().find((c) => !shown.includes(c)));) {
    shown.push(next);
    await page.open(next);
    assert.ok(page.text().trim().length > 0, `${next}: the page is empty`);
  }
  return shown;
}

test('with the manager, every page opens without an error', async () => {
  const page = await openEditorPage();
  try {
    assert.match(page.$('#serverSel').textContent, /Test Island/);
    const shown = await visitEveryPage(page);
    assert.ok(shown.length >= 25, `only ${shown.length} pages`);
    assert.deepEqual(page.errors, []);
    assert.deepEqual(page.fake.missing, []);
  } finally {
    await page.close();
  }
});
