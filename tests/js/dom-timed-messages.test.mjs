// In-game messages on the Schedules page, in jsdom against the fake manager: timed messages save their switch,
// interval and lines; the Message of the day is shown in game now (only while the server runs). Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

const SID = 'test-island';
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));
const change = async (page, selector, value) => {
  const el = page.$(selector);
  if (el.type === 'checkbox') el.checked = value;
  else el.value = value;
  el.dispatchEvent(new page.window.Event('change'));
  await page.settle();
};

test('Timed messages: the switch, the interval and the lines save right away', async () => {
  const page = await openEditorPage();
  try {
    await page.open('Schedules');
    assert.equal(page.$('#tmLines').value, 'Made-up message');
    page.$('#tmLines').value = '  First line \n\n Second line';
    await page.click('#tmSave');
    await change(page, '#tmEvery', '60');
    await change(page, '#tmOn', false);
    page.$('#tmLines').value = 'Again';
    await change(page, '#tmOn', true);
    assert.deepEqual(sent(page, `PUT /api/schedules/${SID}`), [
      { messages: { lines: ['First line', 'Second line'] } },
      { messages: { every: 60 } },
      { messages: { on: false } },
      { messages: { on: true, lines: ['Again'] } },
    ]);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Message of the day: shown in game now; a refusal is shown; unsaved changes are pointed out', async () => {
  let refuse = false;
  const page = await openEditorPage({
    answers: {
      [`POST servers/${SID}/motd`]: () =>
        refuse ? { status: 502, body: { error: 'RCON not reachable' } } : { motd: 'Welcome' },
    },
  });
  try {
    await page.open('Schedules');
    assert.match(page.text(), /Message of the day.*“Welcome”/s);
    await page.click('#tmMotd');
    assert.equal(page.toast(), 'Shown in game: Welcome');
    refuse = true;
    await page.click('#tmMotd');
    assert.equal(page.toast(), 'RCON not reachable');
    page.window.eval("state.G.set('MessageOfTheDay', 'Message', 'Changed')");
    await page.click('[data-toadmin]');
    await page.open('Schedules');
    assert.match(page.text(), /Save your changes first/);
    assert.equal(sent(page, `POST /api/servers/${SID}/motd`).length, 2);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
