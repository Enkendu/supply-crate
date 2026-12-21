// The admin console's own buttons on Players & console, in jsdom against the fake manager: run one, add, rename
// and remove buttons, and see a refusal. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

const SERVER = 'test-island';
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));
const NOON = { label: 'Noon', command: 'SetTimeOfDay 12:00' };

/** A fake manager that keeps the buttons it is sent, like the real one; a DoExit button is refused. */
function keepingButtons() {
  let buttons = [NOON];
  return {
    'GET console-buttons': () => ({ buttons }),
    'PUT console-buttons': (body) => {
      if (body.buttons.some((b) => /^doexit/i.test(b.command)))
        return { status: 400, body: { error: "DoExit can't be a button." } };
      buttons = body.buttons;
      return { buttons };
    },
    [`POST servers/${SERVER}/rcon`]: (body) => ({ reply: `ran ${body.command}`, command: body.command }),
  };
}

test('Console buttons: run one (asking first: it changes the game), add, rename and remove', async () => {
  const page = await openEditorPage({ answers: keepingButtons() });
  try {
    await page.open('Players & console');
    assert.match(page.$('#myButtons').textContent, /Yours:\s*Noon/);
    await page.click('[data-mybtn="0"]');
    assert.match(page.question(), /SetTimeOfDay 12:00.*This can change or remove things/s);
    await page.answer(true);
    assert.deepEqual(sent(page, `POST /api/servers/${SERVER}/rcon`), [{ command: 'SetTimeOfDay 12:00' }]);
    assert.match(page.$('#conOut').textContent, /ran SetTimeOfDay 12:00/);

    await page.click('#mbEdit');
    page.$('#conCmd').value = 'GetChat';
    await page.click('#mbAdd');
    assert.equal(page.$('#askInput').value, 'GetChat');
    await page.answer(true);
    await page.answer(true, 'Chat');
    assert.deepEqual(sent(page, 'PUT /api/console-buttons').at(-1), {
      buttons: [NOON, { label: 'Chat', command: 'GetChat' }],
    });
    assert.match(page.$('#myButtons').textContent, /Noon\s*Chat/);

    await page.click('[data-mbrename="1"]');
    await page.answer(true, 'Read chat');
    assert.equal(sent(page, 'PUT /api/console-buttons').at(-1).buttons[1].label, 'Read chat');
    await page.click('[data-mbremove="0"]');
    assert.match(page.question(), /Remove the button Noon\?/);
    await page.answer(true);
    assert.deepEqual(sent(page, 'PUT /api/console-buttons').at(-1), {
      buttons: [{ label: 'Read chat', command: 'GetChat' }],
    });
    await page.click('[data-mybtn="0"]');
    assert.equal(page.question(), '');
    assert.match(page.$('#conOut').textContent, /ran GetChat/);
    await page.click('#mbDone');
    assert.ok(page.$('#mbEdit'));
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Console buttons: cancelling changes nothing; a shutdown command is refused; a failed load can be retried', async () => {
  let fail = true;
  const answers = keepingButtons();
  const get = answers['GET console-buttons'];
  answers['GET console-buttons'] = () => (fail ? { status: 500, body: { error: 'Made-up failure' } } : get());
  const page = await openEditorPage({ answers });
  try {
    await page.open('Players & console');
    assert.match(page.$('#myButtons').textContent, /Couldn't load your buttons: Made-up failure/);
    fail = false;
    await page.click('#mbRetry');
    assert.match(page.$('#myButtons').textContent, /Noon/);

    await page.click('#mbEdit');
    await page.click('#mbAdd');
    await page.answer(false);
    await page.click('#mbAdd');
    await page.answer(true, 'GetChat');
    await page.answer(false);
    await page.click('[data-mbrename="0"]');
    await page.answer(true, '  ');
    await page.click('[data-mbremove="0"]');
    await page.answer(false);
    assert.equal(sent(page, 'PUT /api/console-buttons').length, 0);

    await page.click('#mbAdd');
    await page.answer(true, 'DoExit');
    await page.answer(true, '');
    assert.match(page.toast(), /Couldn't save the buttons: DoExit can't be a button\./);
    assert.deepEqual(sent(page, 'PUT /api/console-buttons')[0].buttons[1], { label: 'DoExit', command: 'DoExit' });
    assert.doesNotMatch(page.$('#myButtons').textContent, /DoExit/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
