// The Discord bot page's status in jsdom: each bot state, the Discord servers it's in, recent activity, the
// refresh every 3 s (which leaves the form alone), a failed load, and leaving the page. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

/** Discord settings as GET discord answers them, with EXTRA. */
const settings = (extra = {}) => ({
  enabled: true,
  hasToken: true,
  tokenEnd: 'abcd',
  access: 'list',
  allowedUsers: ['100000000000000009'],
  allowedRoles: [],
  channelId: '',
  invite: '',
  configFile: 'discord.json',
  status: { state: 'connected', message: '', guilds: [], events: [] },
  ...extra,
});
const status = (page) => page.$('#dcStatus').textContent.replace(/\s+/g, ' ').trim();

/** A page whose GET discord answers FAKE.data, or fails while FAKE.fail is set. */
async function discordPage(t, fake) {
  return openEditorPage({
    views: t,
    answers: {
      // { status, body }: the settings have a status field of their own, which the fake would take for the HTTP one
      'GET discord': () =>
        fake.fail ? { status: 500, body: { error: 'Made-up failure' } } : { status: 200, body: fake.data },
    },
  });
}

test('Discord bot: the status of each bot state, its Discord servers and its recent activity', async (t) => {
  const fake = { data: settings({ status: { state: 'connected', message: '', guilds: [{ name: 'Tribe A' }] } }) };
  const page = await discordPage(t, fake);
  try {
    await page.open('Discord bot');
    assert.equal(
      status(page),
      'Connected In Discord server: Tribe A. The commands are /status, /players, /start, /stop, /restart, /save and /backup.',
    );
    assert.equal(page.$('#dcStatus .chip').className, 'chip run');

    const states = [
      [
        { state: 'connected', message: '', guilds: [{ name: 'Tribe A' }, { name: 'Tribe B' }] },
        /^Connected In Discord servers: Tribe A, Tribe B\./,
        'run',
      ],
      [{ state: 'connecting', message: '' }, /^Connecting…$/, 'busy'],
      [{ state: 'error', message: 'Made-up error.' }, /^Not working Made-up error\.$/, 'bad'],
      [{ state: 'off', message: '' }, /^Off$/, 'off'],
      [{ state: 'made-up', message: '' }, /^made-up$/, ''],
    ];
    for (const [st, text, chip] of states) {
      fake.data = settings({ status: st });
      await page.runRepeatingTimers();
      assert.match(status(page), text);
      assert.equal(page.$('#dcStatus .chip').className.trim(), `chip ${chip}`.trim());
    }
    fake.data = settings({ enabled: false, status: { state: 'off', message: '' } });
    await page.runRepeatingTimers();
    assert.equal(status(page), 'Off Switched off.');
    fake.data = settings({ hasToken: false, enabled: false, status: undefined });
    await page.runRepeatingTimers();
    assert.equal(status(page), 'Not set up yet.');

    fake.data = settings({ status: { state: 'off', message: '', events: ['10:00 first', '10:05 second'] } });
    await page.runRepeatingTimers();
    assert.equal(page.$('#dcLogBox summary').textContent, 'Recent activity (2)');
    assert.equal(page.$('#dcLogBox pre').textContent, '10:05 second\n10:00 first');
    assert.equal(page.$('#dcLogBox').open, false);
    page.$('#dcLogBox').open = true;
    page.$('#dcLogBox').dispatchEvent(new page.window.Event('toggle'));
    await page.runRepeatingTimers();
    assert.equal(page.$('#dcLogBox').open, true);
    page.$('#dcLogBox').open = false;
    page.$('#dcLogBox').dispatchEvent(new page.window.Event('toggle'));
    await page.runRepeatingTimers();
    assert.equal(page.$('#dcLogBox').open, false);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Discord bot: the 3 s refresh keeps what is being typed; it stops when the page is left', async (t) => {
  const fake = { data: settings() };
  const page = await discordPage(t, fake);
  try {
    await page.open('Players');
    assert.ok(!page.repeatingTimers().includes(3000));
    await page.click('#btnDiscord');
    assert.equal(page.window.eval('state.cat'), 'Discord bot');
    assert.ok(page.repeatingTimers().includes(3000));
    assert.equal(page.$('#dcBackBtn').textContent, '← Back to Test Island');
    await page.type('#dcUsers', '100000000000000011');
    fake.data = settings({ status: { state: 'error', message: 'Made-up error.' } });
    await page.runRepeatingTimers();
    assert.equal(page.$('#dcUsers').value, '100000000000000011');
    assert.match(status(page), /Made-up error\./);

    Object.defineProperty(page.document, 'hidden', { value: true, configurable: true });
    const asked = () => page.fake.requests.filter((r) => r === 'GET /api/discord').length;
    const before = asked();
    await page.runRepeatingTimers();
    assert.equal(asked(), before);
    Object.defineProperty(page.document, 'hidden', { value: false, configurable: true });

    await page.click('#dcBackBtn');
    assert.equal(page.window.eval('state.cat'), 'Players');
    assert.ok(!page.repeatingTimers().includes(3000));
    await page.click('#btnDiscord');
    await page.click('#btnDiscord');
    assert.equal(page.window.eval('state.cat'), 'Players');

    await page.open('Schedules');
    await page.click('#btnDiscord');
    await page.click('#dcBackBtn');
    assert.equal(page.window.eval('state.cat'), 'Players', 'Back skips the manager-wide Schedules page');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Discord bot: a failed load says why; with no server open, Back opens New server', async (t) => {
  const fake = { data: settings(), fail: true };
  const page = await discordPage(t, fake);
  try {
    await page.open('Discord bot');
    assert.equal(page.text(), 'Couldn’t load the Discord settings: Made-up failure');
    fake.fail = false;
    await page.runRepeatingTimers();
    assert.match(page.text(), /Bot token/);
    fake.fail = true;
    await page.runRepeatingTimers();
    assert.match(page.text(), /Bot token/);
    await page.click('#dcBackBtn');
    assert.equal(page.window.eval('state.cat'), 'Administration', 'no page to go back to');

    page.window.eval('state.server = null');
    await page.open('Discord bot');
    assert.equal(page.$('#dcBackBtn').textContent, '← Back');
    await page.click('#dcBackBtn');
    assert.equal(page.window.eval('state.cat'), 'New server');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
