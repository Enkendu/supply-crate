// The ban list on Players & console, in jsdom against the fake manager: everyone banned (names where known), Unban
// after asking (only while the server runs), and the list read again after a ban or an unban. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

const SID = 'test-island';
const ONLINE = '0002000000000000';
const OTHER = '76561198000000009';
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));

/** A fake manager whose ban list follows BanPlayer and UnbanPlayer, like the game's. */
function banningManager() {
  const bans = [OTHER];
  const lists = () => ({
    whitelist: { ids: [], path: 'w.txt', exists: false },
    admins: { ids: [], path: 'a.txt', exists: false },
    bans: { ids: [...bans], path: 'data/.../BanList.txt', exists: true },
    names: { [OTHER]: 'Old Griefer' },
  });
  return {
    [`GET servers/${SID}/player-lists`]: lists,
    [`POST servers/${SID}/unban`]: (body) => {
      bans.splice(bans.indexOf(body.id), 1);
      return { reply: `${body.id} Unbanned`, command: `UnbanPlayer ${body.id}` };
    },
    [`POST servers/${SID}/ban`]: (body) => {
      bans.push(body.id);
      return { reply: `${body.id} Banned`, command: `BanPlayer ${body.id}` };
    },
  };
}

test('Ban list: listed with names; Unban asks first, then the list is read again; a ban shows up', async () => {
  const page = await openEditorPage({ answers: banningManager() });
  try {
    await page.open('Players & console');
    const box = () => page.$('#plLists').textContent;
    assert.match(box(), /Banned players.*Old Griefer76561198000000009Unban/s);
    await page.click(`[data-plunban="${OTHER}"]`);
    assert.match(page.question(), /Unban Old Griefer\?.*ID: 76561198000000009/s);
    await page.answer(false);
    assert.deepEqual(sent(page, `POST /api/servers/${SID}/unban`), []);
    await page.click(`[data-plunban="${OTHER}"]`);
    await page.answer(true);
    assert.deepEqual(sent(page, `POST /api/servers/${SID}/unban`), [{ id: OTHER, name: 'Old Griefer' }]);
    assert.equal(page.toast(), 'Unbanned Old Griefer.');
    assert.match(box(), /Nobody is banned\./);
    await page.click('[data-ban="0"]');
    await page.answer(true);
    assert.match(box(), /Banned players.*Player One0002000000000000Unban/s);
    assert.ok(sent(page, `POST /api/servers/${SID}/ban`).some((b) => b.id === ONLINE));
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Ban list: Unban only while the server runs', async () => {
  const page = await openEditorPage({ answers: banningManager() });
  try {
    await page.open('Players & console');
    page.window.eval(`state.servers.find((s) => s.id === '${SID}').state = 'exited'`);
    await page.open('Backups');
    await page.open('Players & console');
    assert.equal(page.$(`[data-plunban="${OTHER}"]`).disabled, true);
    assert.match(page.$('#plLists').textContent, /Unban works while the server is running\./);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
