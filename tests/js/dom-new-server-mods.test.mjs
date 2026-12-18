// The New server and Mods pages in jsdom against the fake manager: filling in the wizard, creating a server (also
// after a failed first-start check), and editing and searching the mod list. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

/** Wait for the page's typing timers (the plan is asked 300 ms, the mod names 500 ms after the last change). */
async function afterTyping(page) {
  await new Promise((r) => setTimeout(r, 550));
  await page.settle();
}
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));

test('New server: the form asks the manager for a plan and fills in maps, settings, mods, passwords and ports', async (t) => {
  const page = await openEditorPage({
    views: t,
    answers: {
      'POST new-server': () => ({
        problems: [],
        plan: { name: 'My Server', folder: 'my-server', container: 'ark-my-server', world: '' },
      }),
    },
  });
  try {
    await page.open('New server');
    assert.match(page.$('#pageHead').textContent, /New server/);
    assert.equal(page.$('#nwAdmin').value, 'generatedpass123');
    assert.equal(page.$('#nwGame').value, '7800');
    await page.type('#nwName', 'My Server');
    await afterTyping(page);
    assert.match(page.$('#nwProblems').textContent, /Ready\. Creates \/servers\/my-server/);
    assert.equal(page.$('#nwCtr').textContent, 'ark-my-server');
    assert.equal(page.$('#nwCreate').disabled, false);
    assert.equal(sent(page, 'POST /api/new-server').at(-1).name, 'My Server');

    await page.type('#nwMap', '__mod');
    await page.type('#nwMapName', 'Caballus_P');
    await page.type('#nwMapMod', '123456789');
    await page.type('#nwGame', '7900');
    assert.equal(page.$('#nwRaw').value, '7901');
    await page.type('#nwCopy', 'test-center');
    assert.match(page.text(), /Copies Test Center’s GameUserSettings\.ini/);
    await page.type('#nwMods', '111111111\nhttps://steamcommunity.com/sharedfiles/filedetails/?id=222222222 nonsense');
    await afterTyping(page);
    assert.match(page.$('#nwModNames').textContent, /1\. Test Mod One · 2\. Test Mod Two/);
    await page.type('#nwCopy', '');
    assert.match(page.question(), /Replace the mod list with no mods\?/);
    await page.answer(false);
    assert.match(page.$('#nwMods').value, /111111111/);

    const admin = page.$('#nwAdmin').value;
    await page.click('#nwAdminGen');
    assert.notEqual(page.$('#nwAdmin').value, admin);
    assert.equal(page.$('#nwAdmin').value.length, 16);
    await page.click('#nwJoinGen');
    assert.equal(page.$('#nwJoin').value.length, 10);
    await page.click('#nwPorts');
    assert.equal(page.$('#nwGame').value, '7800');
    assert.match(page.toast(), /Picked free ports/);

    page.$('#nwStart').checked = true;
    page.$('#nwStart').dispatchEvent(new page.window.Event('change'));
    assert.equal(page.$('#nwCreate').textContent, 'Create and start');
    await page.click('[data-wm="import"]');
    await afterTyping(page);
    await page.type('#nwWorld', 'server:test-center');
    assert.match(page.question(), /mods this world was played with/);
    await page.answer(true);
    assert.equal(page.$('#nwMap').value, 'TheCenter');
    assert.equal(page.$('#nwCreate').textContent, 'Create, import and start');
    await page.click('[data-wm=""]');
    assert.equal(page.$('#nwCreate').textContent, 'Create and start');

    await page.click('#nwReset');
    await page.answer(true);
    assert.equal(page.$('#nwName').value, '');
    await page.click('#nwCancel');
    assert.equal(page.window.eval('state.cat'), 'Administration');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('New server: a failed first-start check can be overridden; the new server opens with a message', async (t) => {
  const page = await openEditorPage({
    views: t,
    answers: {
      'POST new-server': (body) => {
        if (body.dryRun) return { problems: [], plan: { name: 'Two', folder: 'two', container: 'ark-two', world: '' } };
        if (!body.startAnyway)
          return {
            status: 409,
            body: {
              error: 'Not enough room',
              code: 'preflight',
              checks: [
                { level: 'ok', text: 'Docker is running' },
                { level: 'bad', text: 'Only 4 GB of memory free' },
              ],
            },
          };
        return {
          status: 201,
          body: {
            server: 'test-center',
            path: '/servers/two',
            plan: { name: 'Two', folder: 'two', container: 'ark-two', world: '' },
            notes: ['A made-up note.'],
            job: null,
          },
        };
      },
    },
  });
  try {
    await page.open('New server');
    await page.type('#nwName', 'Two');
    await afterTyping(page);
    page.$('#nwStart').checked = true;
    page.$('#nwStart').dispatchEvent(new page.window.Event('change'));
    await page.click('#nwCreate');
    assert.match(page.question(), /may not be safe:\n\n• Only 4 GB of memory free\n\n/);
    await page.answer(false);
    assert.equal(page.window.eval('state.cat'), 'New server');
    await page.click('#nwCreate');
    await page.answer(true);
    assert.equal(sent(page, 'POST /api/new-server').at(-1).startAnyway, true);
    assert.match(page.toast(), /Created Two in \/servers\/two\. Start it with Start.*\nA made-up note\./s);
    assert.equal(page.window.eval('state.server'), 'test-center');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Mods: add by link or ID, move, remove, check again, and refuse what is not a mod', async (t) => {
  const page = await openEditorPage({
    views: t,
    answers: {
      'GET workshop': (_body, query) => ({
        items: Object.fromEntries(
          query
            .get('ids')
            .split(',')
            .map((id) => [
              id,
              id === '999999999'
                ? { found: false }
                : {
                    found: true,
                    title: id === '333333333' ? 'Other Game Thing' : `Mod ${id}`,
                    app: id === '333333333' ? 440 : 346110,
                  },
            ]),
        ),
        error: null,
      }),
    },
  });
  try {
    await page.open('Mods');
    assert.match(page.text(), /In the list \(2\)/);
    assert.match(page.text(), /1 mod has an update on the Workshop/);
    await page.type('#mdAdd', 'https://steamcommunity.com/sharedfiles/filedetails/?id=444444444 999999999 111111111');
    await page.click('#mdAddBtn');
    assert.match(
      page.toast(),
      /Added Mod 444444444\. Click Save.* 999999999 isn’t on the Workshop; .*already in the list/,
    );
    assert.equal(page.window.eval("state.env.get('GAME_MOD_IDS')"), '111111111,222222222,444444444');
    await page.type('#mdAdd', '333333333');
    await page.press('#mdAdd', 'Enter');
    assert.match(page.question(), /“Other Game Thing” isn’t an ARK: Survival Evolved mod/);
    await page.answer(false);
    assert.match(page.toast(), /Nothing added\. Other Game Thing\./);
    await page.type('#mdAdd', 'not-a-mod');
    await page.click('#mdAddBtn');
    assert.match(page.toast(), /“not-a-mod” isn’t a Workshop link or mod ID/);

    await page.click('[data-mddown="0"]');
    assert.equal(page.window.eval("state.env.get('GAME_MOD_IDS')"), '222222222,111111111,444444444');
    await page.click('[data-mdup="1"]');
    assert.equal(page.window.eval("state.env.get('GAME_MOD_IDS')"), '111111111,222222222,444444444');
    await page.click('[data-mddel="2"]');
    assert.match(page.question(), /Remove “444444444” from the list\?/);
    await page.answer(true);
    assert.equal(page.window.eval("state.env.get('GAME_MOD_IDS')"), '111111111,222222222');
    await page.click('#mdRefresh');
    assert.ok(page.fake.requests.some((r) => r === 'GET /api/servers/test-island/mods'));
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Mods: the Workshop search asks for a key, searches, shows more, adds a mod, and changes or removes the key', async (t) => {
  const fake = { key: { hasKey: false, keyEnd: '' } };
  const item = (id, extra = {}) => ({
    id,
    title: `Found ${id}`,
    url: `https://example.invalid/${id}`,
    preview: null,
    size: 2_500_000,
    updated: 1_700_000_000,
    subscriptions: 1_234_567,
    score: 91,
    votes: 40,
    tags: ['Gameplay'],
    description: 'A made-up mod.',
    ...extra,
  });
  const page = await openEditorPage({
    views: t,
    answers: {
      'GET steamkey': () => fake.key,
      'PUT steamkey': (body) =>
        (fake.key = body.clear ? { hasKey: false, keyEnd: '' } : { hasKey: true, keyEnd: 'WXYZ' }),
      'GET workshop/search': (_body, query) =>
        query.get('cursor') === '*'
          ? { items: [item('555555555'), item('111111111')], next: 'page2', total: 3, sort: query.get('sort') }
          : { items: [item('666666666', { size: null, votes: 0, tags: [] })], next: null, total: 3, sort: 'relevance' },
    },
  });
  try {
    await page.open('Mods');
    await page.click('#msOpen');
    assert.match(page.text(), /Steam Web API key/);
    await page.type('#msKey', 'ABCDWXYZ');
    await page.click('#msKeySave');
    assert.match(page.toast(), /Key saved/);
    assert.match(page.text(), /ending in WXYZ/);
    await page.type('#msQ', 'storage');
    await page.press('#msQ', 'Enter');
    assert.match(page.text(), /3 found\. Showing 2\./);
    assert.match(page.text(), /1\.2M subscribers · 91% positive · 2 MB · updated/);
    assert.match(page.text(), /In the list/);
    await page.click('#msMore');
    assert.match(page.text(), /Showing 3\./);
    await page.click('[data-msadd="555555555"]');
    assert.match(page.toast(), /Added Found 555555555 at the end of the list/);
    assert.match(page.window.eval("state.env.get('GAME_MOD_IDS')"), /555555555$/);
    await page.type('#msSort', 'popular');
    assert.equal(page.$('#msSort').value, 'popular');

    await page.click('#msKeyChange');
    assert.match(page.text(), /Paste your Steam Web API key|Steam Web API key/);
    await page.click('#msKeyCancel');
    await page.click('#msKeyRemove');
    assert.match(page.question(), /Remove your Steam Web API key/);
    await page.answer(true);
    assert.match(page.toast(), /Key removed/);
    await page.click('#msOpen');
    assert.doesNotMatch(page.text(), /Search the Steam Workshop/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
