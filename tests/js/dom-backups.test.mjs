// The Backups page in jsdom against the fake manager: back up now, restore a backup (with the save-format check),
// restore settings, delete undo points, and import a world. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { NOW } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

const SID = 'test-island';
const item = (id, kind, scope, ago, note = '') => ({
  id,
  kind,
  scope,
  name: id,
  time: NOW - ago,
  size: 30_000_000,
  restorable: true,
  note,
});
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));

/** Answers for the backups of the test server: two backups, a settings backup and three undo points. */
function backupsAnswers(extra = {}) {
  return {
    [`GET servers/${SID}/backups`]: () => ({
      current: {
        map: 'TheIsland',
        file: 'TheIsland.ark',
        exists: true,
        warnings: ['A made-up warning.'],
        time: NOW - 60,
        size: 50_000_000,
      },
      items: [
        item('backup-1', 'backup', 'full', 3600),
        item('backup-2', 'backup', 'world', 7200),
        item('settings-1', 'settings', 'settings', 1800, 'GameUserSettings.ini, Game.ini'),
        item('aside-1', 'aside', 'full', 600),
        item('aside-2', 'aside', 'world', 1200),
        item('aside-3', 'aside', 'full', 2400),
      ],
      state: 'running',
      job: null,
    }),
    [`GET servers/${SID}/backups/format`]: (_b, q) =>
      q.get('id') === 'backup-1'
        ? { match: false, format: 'new', text: 'This world uses the new save format.' }
        : { match: true, format: 'classic', text: '' },
    [`POST servers/${SID}/backups/restore`]: (body) =>
      body.id === 'settings-1'
        ? { settings: { restored: ['Game.ini'], previous: 'config-backups/x' } }
        : { job: { action: 'restore', started: NOW, running: true, log: '' } },
    [`POST servers/${SID}/backups/create`]: () => ({ job: { action: 'backup', started: NOW, running: true, log: '' } }),
    [`POST servers/${SID}/backups/delete`]: (body) => ({ deleted: body.ids, freed: 60_000_000 }),
    [`POST servers/${SID}/import`]: () => ({ job: { action: 'import', started: NOW, running: true, log: '' } }),
    'GET worlds': () => ({
      sources: [
        {
          id: 'server:test-center',
          kind: 'server',
          group: 'Your servers',
          label: 'Test Center: current world',
          map: 'TheIsland',
          time: NOW - 7200,
          size: 50_000_000,
          format: 'new',
          version: 11,
          players: 2,
          tribes: 1,
          full: true,
          mods: ['111111111'],
        },
      ],
    }),
    ...extra,
  };
}

test('Backups: back up now, restore a backup whose save format differs, and restore settings', async (t) => {
  const page = await openEditorPage({ views: t, answers: backupsAnswers() });
  try {
    await page.open('Backups');
    assert.match(page.text(), /A made-up warning\./);
    await page.click('[data-restore="0"]');
    assert.match(page.question(), /Save format doesn’t match/);
    await page.answer(true);
    assert.match(page.question(), /include -newsaveformat to fit this world/);
    await page.answer(true);
    await page.answer(true, '3');
    await page.answer(false);
    assert.deepEqual(sent(page, `POST /api/servers/${SID}/backups/restore`).at(-1), {
      id: 'backup-1',
      warnMinutes: 3,
      startAfter: false,
      matchFormat: true,
    });
    assert.match(page.toast(), /the server warns players, saves and stops first/);

    await page.click('[data-restore="1"]');
    assert.match(page.question(), /the world only/);
    await page.answer(false);

    await page.click('[data-restore="2"]');
    assert.match(page.question(), /Restore settings from .*Replaces: GameUserSettings\.ini, Game\.ini/s);
    await page.answer(true);
    assert.match(page.toast(), /Restored Game\.ini\. Previous versions: config-backups\/x\./);
    await page.click('#bkNow');
    assert.match(page.toast(), /Saving the world, then backing up/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Backups: delete one undo point or the older ones, and import a world with its mods', async (t) => {
  const page = await openEditorPage({ views: t, answers: backupsAnswers() });
  try {
    await page.open('Backups');
    await page.click('[data-bkdel="4"]');
    assert.match(page.question(), /Delete the undo point from .*permanently deletes the world that/s);
    await page.answer(true);
    assert.deepEqual(sent(page, `POST /api/servers/${SID}/backups/delete`).at(-1), { ids: ['aside-2'] });
    assert.match(page.toast(), /Deleted 1 undo point, freed/);
    await page.click('#bkDelOld');
    assert.match(page.question(), /Delete 2 older undo points/);
    await page.answer(true);
    assert.deepEqual(sent(page, `POST /api/servers/${SID}/backups/delete`).at(-1), { ids: ['aside-2', 'aside-3'] });

    await page.click('#imOpen');
    await page.settle();
    assert.match(page.text(), /1 world for TheIsland found\./);
    await page.type('#imSrc', 'server:test-center');
    assert.match(page.text(), /The mods this world was played with: 111111111/);
    page.$('#imMods').checked = true;
    page.$('#imMods').dispatchEvent(new page.window.Event('change'));
    await page.click('#imGo');
    assert.match(page.question(), /Import “Test Center: current world” into Test Island\?.*new save format/s);
    await page.answer(true);
    await page.answer(true, '0');
    await page.answer(true);
    assert.deepEqual(sent(page, `POST /api/servers/${SID}/import`).at(-1), {
      source: 'server:test-center',
      warnMinutes: 0,
      startAfter: true,
      copyMods: true,
    });
    assert.match(page.toast(), /Importing… follow along/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
