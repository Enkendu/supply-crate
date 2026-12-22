// The join list and the admin list on Players & console, in jsdom against the fake manager: names of players
// online, add by ID or from the players online (an admin after asking), remove after asking, refusals.
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

const SID = 'test-island';
const ONLINE = '0002000000000000';
const OTHER = '76561198000000009';
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));

/** A fake manager that keeps the lists it is sent, like the real one. */
function keepingLists() {
  const lists = {
    whitelist: { ids: [ONLINE], path: 'data/.../PlayersJoinNoCheckList.txt', exists: true },
    admins: { ids: [], path: 'data/.../AllowedCheaterSteamIDs.txt', exists: false },
    bans: { ids: [], path: 'data/.../BanList.txt', exists: false },
  };
  const put = (kind) => (body) => {
    lists[kind] = { ...lists[kind], ids: body.ids, exists: true };
    return { ...lists, backup: 'config-backups/2027-01-15-08-00-00' };
  };
  return {
    [`GET servers/${SID}/player-lists`]: () => lists,
    [`PUT servers/${SID}/player-lists/whitelist`]: put('whitelist'),
    [`PUT servers/${SID}/player-lists/admins`]: put('admins'),
  };
}

test('Player lists: names where known, add by ID or from the players online, remove after asking', async () => {
  const page = await openEditorPage({ answers: keepingLists() });
  try {
    await page.open('Players & console');
    const lists = () => page.$('#plLists').textContent;
    assert.match(lists(), /Join without the password.*Player One0002000000000000Remove/s);
    assert.match(lists(), /Admins.*Nobody yet\./s);

    page.$('#pl-whitelist-id').value = 'not an id!';
    await page.click('[data-pladd="whitelist"]');
    assert.match(page.toast(), /doesn't look like a player ID/);
    page.$('#pl-whitelist-id').value = ` ${OTHER} `;
    await page.press('#pl-whitelist-id', 'Enter');
    assert.deepEqual(sent(page, `PUT /api/servers/${SID}/player-lists/whitelist`), [{ ids: [ONLINE, OTHER] }]);
    assert.match(page.toast(), /Saved\. It applies from the server’s next start\. Old file: config-backups\//);
    assert.match(lists(), /name not known76561198000000009/);

    const pick = page.$('[data-plonline="admins"]');
    pick.value = ONLINE;
    pick.dispatchEvent(new page.window.Event('change'));
    await page.settle();
    assert.match(page.question(), /Make Player One an admin\?/);
    await page.answer(false);
    assert.equal(sent(page, `PUT /api/servers/${SID}/player-lists/admins`).length, 0);
    pick.value = ONLINE;
    pick.dispatchEvent(new page.window.Event('change'));
    await page.settle();
    await page.answer(true);
    assert.deepEqual(sent(page, `PUT /api/servers/${SID}/player-lists/admins`), [{ ids: [ONLINE] }]);

    await page.click(`[data-plremove="whitelist:${OTHER}"]`);
    assert.match(page.question(), /Take 76561198000000009 off “Join without the password”\?/);
    await page.answer(true);
    assert.deepEqual(sent(page, `PUT /api/servers/${SID}/player-lists/whitelist`).at(-1), { ids: [ONLINE] });
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Player lists: a refused save and a failed load say why', async () => {
  const answers = keepingLists();
  answers[`PUT servers/${SID}/player-lists/admins`] = () => ({
    status: 409,
    body: { error: 'Start the server once first.' },
  });
  const page = await openEditorPage({ answers });
  try {
    await page.open('Players & console');
    page.$('#pl-admins-id').value = OTHER;
    await page.click('[data-pladd="admins"]');
    await page.answer(true);
    assert.equal(page.toast(), "Couldn't save the list: Start the server once first.");
    assert.match(page.$('#plLists').textContent, /Admins.*Nobody yet\./s);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
  const failing = await openEditorPage({
    answers: { [`GET servers/${SID}/player-lists`]: () => ({ status: 500, body: { error: 'Made-up failure' } }) },
  });
  try {
    await failing.open('Players & console');
    assert.match(failing.$('#plLists').textContent, /Couldn't read the lists: Made-up failure/);
    assert.deepEqual(failing.errors, []);
  } finally {
    await failing.close();
  }
});
