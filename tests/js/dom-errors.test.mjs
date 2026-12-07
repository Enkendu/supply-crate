// What the pages show when the manager answers with an error: each page says why, offers to try again where it
// can, and nothing throws. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

const SID = 'test-island';
const fail = () => ({ status: 500, body: { error: 'Made-up failure' } });

test('every page that asks the manager for its data says why when that fails', async (t) => {
  const page = await openEditorPage({
    views: t,
    answers: {
      [`GET servers/${SID}/backups`]: fail,
      [`GET servers/${SID}/mods`]: fail,
      'GET new-server': fail,
      'GET schedules': fail,
      'GET discord': fail,
      'GET steamkey': fail,
      'GET worlds': fail,
      'GET clusters': fail,
      'GET presets': fail,
      [`GET servers/${SID}/players`]: fail,
      [`GET servers/${SID}/launch`]: fail,
    },
  });
  try {
    for (const name of page.menu()) {
      await page.open(name);
      assert.ok(page.text().length > 0, name);
    }
    await page.open('Backups');
    assert.match(page.text(), /Made-up failure/);
    await page.open('Mods');
    assert.match(page.text(), /Made-up failure/);
    await page.click('#msOpen');
    assert.match(page.text(), /Steam Web API key/);
    await page.open('Schedules');
    assert.match(page.text(), /Couldn’t load the schedules: Made-up failure/);
    await page.open('Presets');
    assert.match(page.text(), /Couldn't load the presets: Made-up failure/);
    const asked = page.fake.requests.filter((r) => r === 'GET /api/presets').length;
    await page.click('#psRetry');
    assert.equal(page.fake.requests.filter((r) => r === 'GET /api/presets').length, asked + 1);
    await page.open('New server');
    assert.match(page.text(), /Couldn’t prepare a new server: Made-up failure/);
    await page.click('#nwReload');
    assert.match(page.text(), /Couldn’t prepare a new server/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('actions the manager refuses show its reason', async (t) => {
  const refuse = () => ({ status: 409, body: { error: 'Made-up refusal' } });
  const page = await openEditorPage({
    views: t,
    answers: {
      [`POST servers/${SID}/backups/create`]: refuse,
      [`POST servers/${SID}/backups/delete`]: refuse,
      [`POST servers/${SID}/backups/restore`]: refuse,
      [`GET servers/${SID}/backups/format`]: fail,
      'POST new-server': refuse,
      'PUT steamkey': refuse,
      'GET workshop': fail,
    },
  });
  try {
    await page.open('Backups');
    await page.click('#bkNow');
    assert.match(page.toast(), /Made-up refusal/);
    await page.click('[data-restore="0"]');
    assert.match(page.question(), /Restore the .* backup\?/);
    await page.answer(true);
    await page.answer(true, '0');
    await page.answer(true);
    assert.match(page.toast(), /Made-up refusal/);

    await page.open('Mods');
    await page.type('#mdAdd', '777777777');
    await page.click('#mdAddBtn');
    assert.match(page.toast(), /Added 777777777/);
    await page.click('#msOpen');
    await page.type('#msKey', 'BADKEY');
    await page.press('#msKey', 'Enter');
    assert.match(page.toast(), /Made-up refusal/);

    await page.open('New server');
    await page.type('#nwName', 'Refused');
    await new Promise((r) => setTimeout(r, 350));
    await page.settle();
    assert.match(page.$('#nwProblems').textContent, /Made-up refusal/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
