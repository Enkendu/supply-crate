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

/** The title above the page: its group and server line, and its name. */
function pageHead(page) {
  const head = page.$('#pageHead');
  return head.hidden ? null : `${head.querySelector('.crumb').textContent} / ${head.querySelector('h1').textContent}`;
}

test('the title above each page names its group, the open server and the page', async () => {
  const page = await openEditorPage();
  try {
    assert.equal(pageHead(page), 'Settings · Test Island / Administration');
    await page.open('Schedules');
    assert.equal(pageHead(page), 'Server · Test Island / Schedules');
    await page.open('New server');
    assert.equal(pageHead(page), 'Servers / New server');
    await page.open('Loot crates');
    assert.equal(pageHead(page), 'Advanced · Test Island / Loot crates');
    assert.ok(page.$('#pageHead .page-icon svg[aria-hidden="true"]'), 'the title has no icon');
  } finally {
    await page.close();
  }
});

test('without the manager, the welcome page has no title and a settings page has one', async () => {
  const page = await openEditorPage({ api: false });
  try {
    assert.equal(pageHead(page), null);
    await page.openFiles([['Game.ini', '[/script/shootergame.shootergamemode]\n']]);
    assert.equal(pageHead(page), 'Settings / Administration');
  } finally {
    await page.close();
  }
});
