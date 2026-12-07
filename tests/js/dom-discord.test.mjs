// The Discord bot page in jsdom against the fake manager: the access choice, saving the settings (with the
// warnings), checking and removing the token, and the alert switches. Run with: npm test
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
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));

test('Discord bot: choose who may use the commands, save, check and remove the token', async (t) => {
  const fake = { data: settings() };
  const page = await openEditorPage({
    views: t,
    answers: {
      // { status, body }: the settings have a status field of their own, which the fake would take for the HTTP one
      'GET discord': () => ({ status: 200, body: fake.data }),
      'PUT discord': (body) => {
        fake.data = body.clearToken
          ? settings({ hasToken: false, enabled: false, status: { state: '', message: '' } })
          : settings({
              access: body.access,
              allowedUsers: body.allowedUsers ? body.allowedUsers.split('\n') : [],
              enabled: body.enabled,
              warning: body.channelId === 'bad' ? 'A made-up warning.' : undefined,
            });
        return { status: 200, body: fake.data };
      },
      'POST discord/test': () => ({ name: 'Made-up bot' }),
    },
  });
  try {
    await page.open('Discord bot');
    assert.match(page.text(), /isn’t in any Discord server yet/);
    await page.type('#dcUsers', '');
    await page.click('#dcSave');
    assert.match(page.toast(), /Add your Discord user ID/);
    await page.type('#dcUsers', '100000000000000009');
    page.$('#dcOn').checked = false;
    page.$('#dcOn').dispatchEvent(new page.window.Event('change'));
    await page.click('#dcSave');
    assert.match(page.toast(), /Saved\. The bot is off\./);
    assert.equal(sent(page, 'PUT /api/discord').at(-1).enabled, false);

    await page.click('[data-acc="discord"]');
    assert.match(page.text(), /Control access in Discord/);
    await page.click('#dcSave');
    assert.match(page.question(), /everyone in your Discord server/);
    await page.answer(false);
    await page.type('#dcChannel', 'bad');
    await page.click('#dcSave');
    assert.match(page.toast(), /A made-up warning\./);
    await page.click('[data-acc="list"]');
    await page.type('#dcRoles', '100000000000000010');
    await page.type('#dcToken', 'new-token');
    page.$('#dcOn').checked = true;
    page.$('#dcOn').dispatchEvent(new page.window.Event('change'));
    await page.click('#dcSave');
    assert.equal(sent(page, 'PUT /api/discord').at(-1).token, 'new-token');
    assert.match(page.toast(), /The bot is connecting/);

    await page.click('#dcCheck');
    assert.match(page.toast(), /the bot is called “Made-up bot”/);
    await page.click('#dcClear');
    await page.answer(true);
    assert.match(page.toast(), /Token removed\./);
    assert.match(page.text(), /Not set up yet\./);
    await page.click('#dcSave');
    assert.match(page.toast(), /Paste the bot token first/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Discord bot: the alert switches, the alert channel and a test message are saved right away', async (t) => {
  const fake = { schedules: null };
  const page = await openEditorPage({
    views: t,
    answers: {
      'PUT schedules/alerts': (body) => ({ ...fake.schedules, alerts: { ...fake.schedules.alerts, ...body } }),
      'POST schedules/alerts/test': () => ({ ok: true }),
    },
  });
  try {
    fake.schedules = await (await fetch(new URL('api/schedules', page.fake.url))).json();
    await page.open('Discord bot');
    await page.click('#scTest');
    assert.match(page.toast(), /Test message sent/);
    page.$('[data-al="crashes"]').checked = false;
    page.$('[data-al="crashes"]').dispatchEvent(new page.window.Event('change'));
    await page.settle();
    assert.deepEqual(
      page.fake.bodies.filter(([r]) => r === 'PUT /api/schedules/alerts').map(([, b]) => JSON.parse(b)),
      [{ crashes: false }],
    );
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
