// The Remove server page in jsdom against the fake manager: the typed name unlocks Remove, the job's log is
// followed, a failed removal can be left, and a finished one opens the next server. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { NOW } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

const SID = 'test-island';
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

/** Answers where the remove job's state is FAKE.job, and GET servers drops the removed server once it worked. */
function removeAnswers(fake) {
  return {
    [`POST servers/${SID}/remove`]: () => {
      fake.job = { action: 'remove', started: NOW, running: true, exitCode: null, log: 'Stopping…\n' };
      return { job: fake.job };
    },
    [`GET jobs/${SID}`]: () => ({ job: fake.job }),
  };
}

test('Remove server: the name unlocks Remove; a failed removal shows its log and can be left', async (t) => {
  const fake = { job: null };
  const page = await openEditorPage({ views: t, answers: removeAnswers(fake) });
  try {
    await page.open('Remove server');
    assert.match(page.text(), /Remove Test Island/);
    assert.equal(page.$('#rmGo').disabled, true);
    await page.type('#rmName', 'Test Isla');
    assert.equal(page.$('#rmGo').disabled, true);
    await page.type('#rmName', 'Test Island');
    assert.equal(page.$('#rmGo').disabled, false);
    await page.type('#rmWarn', '2');
    await page.click('#rmGo');
    assert.match(page.question(), /Remove Test Island from the manager\?/);
    await page.answer(true);
    assert.deepEqual(JSON.parse(page.fake.bodies.at(-1)[1]), { confirm: 'Test Island', warnMinutes: 2 });
    assert.match(page.text(), /Removing…/);
    await wait(1100);
    await page.settle();
    assert.match(page.$('.rmlog').textContent, /Stopping…/);
    fake.job = { ...fake.job, running: false, exitCode: 1, log: 'Stopping…\nThe container would not stop.\n' };
    await wait(1600);
    await page.settle();
    assert.match(page.text(), /Not removed/);
    assert.match(page.toast(), /Remove stopped: .*would not stop/s);
    await page.click('#rmAgain');
    assert.equal(page.$('#rmGo').disabled, true);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Remove server: a finished removal opens the next server and says where the folder went', async (t) => {
  const fake = { job: null };
  const page = await openEditorPage({ views: t, answers: removeAnswers(fake) });
  try {
    await page.open('Remove server');
    await page.type('#rmName', SID);
    await page.click('#rmGo');
    await page.answer(false);
    assert.equal(page.fake.bodies.length, 0);
    await page.click('#rmGo');
    await page.answer(true);
    fake.job = {
      ...fake.job,
      running: false,
      exitCode: 0,
      log: 'Moved the server folder to Archive/test-island-removed-1. Nothing was deleted.\n',
    };
    await wait(1100);
    await page.settle();
    assert.match(page.toast(), /Removed Test Island\. The folder was moved to Archive\/test-island-removed-1\./);
    assert.equal(page.window.eval('state.cat'), 'Administration');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
