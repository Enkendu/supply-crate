// The Players & console and Clusters pages in jsdom against the fake manager: who is online, kick and ban, the
// message to everyone, the admin console with its history, and making, changing and removing a cluster.
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

const SID = 'test-island';
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));
const output = (page) =>
  [...page.document.querySelectorAll('#conOut div')].map((d) => `${d.className}|${d.textContent}`);

test('Players & console: kick, ban, message everyone and run admin commands', async (t) => {
  const page = await openEditorPage({
    views: t,
    answers: {
      [`POST servers/${SID}/kick`]: (body) => ({ command: `KickPlayer ${body.id}`, reply: '' }),
      [`POST servers/${SID}/ban`]: () => ({ status: 409, body: { error: 'Made-up refusal' } }),
      [`POST servers/${SID}/broadcast`]: () => ({ ok: true }),
      [`POST servers/${SID}/rcon`]: (body) =>
        body.command === 'Broken'
          ? { status: 502, body: { error: 'RCON did not answer' } }
          : { reply: `ran ${body.command}` },
    },
  });
  try {
    await page.open('Players & console');
    assert.match(page.text(), /Player One/);
    assert.equal(page.$('#nav a[data-cat="Players & console"] .n').textContent, '1 online');
    await page.click('[data-kick="0"]');
    assert.match(page.question(), /Kick Player One\?\n\nID: 0002000000000000\n\nThey are removed/);
    await page.answer(false);
    await page.click('[data-kick="0"]');
    await page.answer(true);
    assert.deepEqual(sent(page, `POST /api/servers/${SID}/kick`), [{ id: '0002000000000000', name: 'Player One' }]);
    assert.match(page.toast(), /Kicked Player One\./);
    await page.click('[data-ban="0"]');
    assert.match(page.question(), /Ban Player One\?.*until unbanned \(under Banned players on this page\)/s);
    await page.answer(true);
    assert.match(page.toast(), /Made-up refusal/);
    assert.deepEqual(output(page), ['c|> KickPlayer 0002000000000000', '|(no reply)', 'e|Made-up refusal']);

    await page.click('#bcSend');
    assert.equal(page.question(), '');
    await page.type('#bcMsg', '  Hello all  ');
    await page.press('#bcMsg', 'Enter');
    assert.match(page.question(), /Send this to everyone on the server\?\n\nHello all/);
    await page.answer(true);
    assert.deepEqual(sent(page, `POST /api/servers/${SID}/broadcast`), [{ message: 'Hello all' }]);
    assert.equal(page.$('#bcMsg').value, '');

    await page.type('#conCmd', 'GetChat');
    await page.press('#conCmd', 'Enter');
    await page.click('[data-quick="ListPlayers"]');
    await page.type('#conCmd', 'Broken');
    await page.click('#conRun');
    await page.type('#conCmd', 'DestroyWildDinos');
    await page.click('#conRun');
    assert.match(page.question(), /Run this command on Test Island\?\n\nDestroyWildDinos/);
    await page.answer(false);
    assert.deepEqual(output(page).slice(-7), [
      'c|> ServerChat Hello all',
      'c|> GetChat',
      '|ran GetChat',
      'c|> ListPlayers',
      '|ran ListPlayers',
      'c|> Broken',
      'e|RCON did not answer',
    ]);

    await page.press('#conCmd', 'ArrowUp');
    assert.equal(page.$('#conCmd').value, 'Broken');
    await page.press('#conCmd', 'ArrowUp');
    assert.equal(page.$('#conCmd').value, 'ListPlayers');
    await page.press('#conCmd', 'ArrowDown');
    assert.equal(page.$('#conCmd').value, 'Broken');
    await page.press('#conCmd', 'ArrowDown');
    assert.equal(page.$('#conCmd').value, '');

    await page.open('Administration');
    await page.open('Players & console');
    assert.equal(output(page).at(-1), 'e|RCON did not answer');
    await page.click('#conClear');
    assert.deepEqual(output(page), []);
    await page.click('#plRefresh');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Clusters: make a cluster after checking the name and servers, then change and remove it', async (t) => {
  const page = await openEditorPage({ views: t });
  try {
    await page.open('Clusters');
    assert.match(page.text(), /New cluster/);
    await page.click('#clNew');
    await page.click('#clShow');
    assert.match(page.toast(), /Give the cluster a name first\./);
    await page.type('#clName', 'MadeUp');
    await page.click('#clShow');
    assert.match(page.toast(), /Tick the servers to put in the cluster\./);
    for (const sid of [SID, 'test-center']) {
      page.$(`[data-clmember="${sid}"]`).checked = true;
      page.$(`[data-clmember="${sid}"]`).dispatchEvent(new page.window.Event('change'));
    }
    page.$('[data-clkind="dinos"]').checked = false;
    page.$('[data-clkind="dinos"]').dispatchEvent(new page.window.Event('change'));
    await page.click('#clShow');
    assert.ok(page.$('#review').open);
    assert.match(page.$('#reviewBody').textContent, /Test Island: server\.env.*CLUSTER_ID=MadeUp/s);
    await page.click('#reviewBack');
    assert.equal(sent(page, 'POST /api/clusters/apply').length, 0);
    await page.click('#clShow');
    await page.click('#reviewSave');
    assert.deepEqual(sent(page, 'POST /api/clusters/apply')[0].members, [SID, 'test-center']);
    assert.deepEqual(sent(page, 'POST /api/clusters/apply')[0].transfers, {
      survivors: true,
      items: true,
      dinos: false,
    });
    assert.match(page.toast(), /Saved\. (Restart|It applies)/);
    assert.match(page.text(), /MadeUp/);

    await page.click('#clNew');
    await page.type('#clName', 'madeup');
    page.$(`[data-clmember="${SID}"]`).checked = true;
    page.$(`[data-clmember="${SID}"]`).dispatchEvent(new page.window.Event('change'));
    await page.click('#clShow');
    assert.match(page.toast(), /There's already a cluster called madeup/);
    await page.click('#clCancel');

    await page.click('[data-cledit="0"]');
    for (const sid of [SID, 'test-center']) {
      page.$(`[data-clmember="${sid}"]`).checked = false;
      page.$(`[data-clmember="${sid}"]`).dispatchEvent(new page.window.Event('change'));
    }
    await page.click('#clShow');
    assert.match(page.toast(), /Tick at least one server, or remove the cluster\./);
    await page.click('#clRemove');
    assert.match(page.question(), /Take every server out of MadeUp\?/);
    await page.answer(false);
    await page.click('#clRemove');
    await page.answer(true);
    assert.deepEqual(sent(page, 'POST /api/clusters/plan').at(-1).members, []);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
