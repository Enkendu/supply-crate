// The Launch line page in jsdom against the fake manager: the running and next lines, copying them, changes
// waiting for a restart, the save-format checks (also on Administration and in the menu), the last logged line of
// a stopped server, and refreshing. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { NOW, startFakeManager } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

const SID = 'test-island';

/** The fake manager's launch report for the test server. */
async function defaultReport() {
  const fake = await startFakeManager();
  try {
    return await (await fetch(new URL(`api/servers/${SID}/launch`, fake.url))).json();
  } finally {
    await fake.close();
  }
}

test('Launch line: the lines and their parts, copying, refreshing, and a change found by the 20 s refresh', async (t) => {
  const report = await defaultReport();
  const fake = { report };
  const page = await openEditorPage({ views: t, answers: { [`GET servers/${SID}/launch`]: () => fake.report } });
  try {
    await page.open('Launch line');
    assert.match(page.text(), /Running now/);
    assert.match(page.text(), /Classic save format · v9/);
    assert.ok(page.repeatingTimers().includes(20000));
    await page.click('[data-llcopy="running"]');
    assert.match(page.toast(), /Copied \(passwords hidden\)\./);
    page.window.navigator.clipboard.writeText = async () => {
      throw new page.window.Error('not allowed');
    };
    await page.click('[data-llcopy="next"]');
    assert.match(page.question(), /Launch line \(passwords hidden\):/);
    await page.answer(true);
    await page.click('#llReload');
    assert.match(page.toast(), /Refreshing…/);

    fake.report = {
      ...report,
      world: { ...report.world, format: 'new', version: 11 },
      pending: [
        { what: 'Max players', from: '10', to: '20' },
        { what: '-servergamelog', from: null, to: 'on' },
        { what: '-ForceAllowCaveFlyers', from: 'on', to: null },
      ],
      checks: [
        {
          level: 'danger',
          id: 'newsave-missing',
          text: 'TheIsland.ark needs -newsaveformat, which the next start leaves out.',
        },
        { level: 'info', id: 'made-up', text: 'A made-up note.' },
      ],
    };
    await page.runRepeatingTimers();
    assert.match(page.text(), /Changes at the next restart/);
    assert.match(page.text(), /Max players1020/);
    assert.match(page.text(), /New save format · v11/);
    assert.equal(page.$('#nav a[data-cat="Launch line"] .n').textContent, '⚠ check');
    await page.open('Administration');
    assert.ok(!page.repeatingTimers().includes(20000));
    assert.match(page.$('#llAdmin').textContent, /needs -newsaveformat.*Open Launch line/);
    assert.match(
      page.text(),
      /TheIsland\.ark needs -newsaveformat\.\s*It was saved in the new save format \(version 11\)/,
    );
    await page.click('[data-golaunch]');
    assert.equal(page.window.eval('state.cat'), 'Launch line');
    await page.click('[data-goadmin]');
    assert.equal(page.window.eval('state.cat'), 'Administration');

    fake.report = { ...fake.report, checks: [] };
    await page.open('Launch line');
    await page.click('#llReload');
    assert.equal(page.$('#nav a[data-cat="Launch line"] .n').textContent, 'restart to apply');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Launch line: a stopped server shows its last logged line; a world not saved yet; a failed load', async (t) => {
  const report = await defaultReport();
  const fake = {
    report: {
      ...report,
      state: 'exited',
      running: null,
      logged: { ...report.next, file: 'ShooterGame.log', time: NOW - 86400, newer: 2 },
      world: { file: 'TheIsland.ark', exists: false },
      checks: [],
    },
  };
  const page = await openEditorPage({
    views: t,
    answers: {
      [`GET servers/${SID}/launch`]: () => fake.report ?? { status: 500, body: { error: 'Made-up failure' } },
    },
  });
  try {
    await page.open('Launch line');
    assert.match(page.text(), /Last logged/);
    assert.match(
      page.text(),
      /The server is stopped\. This is the newest command line ARK wrote to its own log\. 2 newer logs don’t have it/,
    );
    assert.match(page.text(), /No saved world yet/);
    assert.match(page.text(), /Stopped/);
    assert.match(page.text(), /What’s in the next line/);
    fake.report = {
      ...fake.report,
      state: 'running',
      logged: { ...fake.report.logged, newer: 1 },
      world: { ...report.world, format: 'other', version: 7 },
    };
    await page.click('#llReload');
    assert.match(
      page.text(),
      /The game process isn’t up yet, so this is the newest command line ARK wrote to its own log\. 1 newer log doesn’t have it/,
    );
    assert.match(page.text(), /Unknown format · v7/);
    fake.report = { ...fake.report, logged: null };
    await page.click('#llReload');
    assert.doesNotMatch(page.text(), /Last logged/);

    fake.report = null;
    await page.type('#serverSel', 'test-center');
    await page.type('#serverSel', SID);
    await page.open('Launch line');
    assert.match(page.text(), /Couldn’t load the launch line: Made-up failure/);
    fake.report = report;
    await page.click('#llReload');
    assert.match(page.text(), /Running now/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
