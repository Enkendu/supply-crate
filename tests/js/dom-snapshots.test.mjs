// Every page as it looks with the fake manager's made-up data, and with files opened from disk, compared with the
// views saved in dom-snapshots.test.mjs.snapshot: a change to any page's text, markup or numbers shows up here.
// After a change on purpose, check the diff and save the new views with: npm run test:update-snapshots
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { FIXTURE_FILES } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

/** Open every page in the menu, in order (the menu can change on the way); each view is compared as it shows. */
async function openEveryPage(page) {
  const shown = [];
  for (let next; (next = page.menu().find((c) => !shown.includes(c)));) {
    shown.push(next);
    await page.open(next);
  }
  assert.deepEqual(page.errors, []);
}

test('every page with the manager', async (t) => {
  const page = await openEditorPage({ views: t, opening: false });
  try {
    await openEveryPage(page);
  } finally {
    await page.close();
  }
});

test('every page with files opened from disk', async (t) => {
  const page = await openEditorPage({ api: false, views: t, opening: false });
  try {
    await page.openFiles([
      ['GameUserSettings.ini', FIXTURE_FILES.GUS],
      ['Game.ini', FIXTURE_FILES.GAME],
      ['server.env', FIXTURE_FILES.ENV],
    ]);
    await openEveryPage(page);
  } finally {
    await page.close();
  }
});
