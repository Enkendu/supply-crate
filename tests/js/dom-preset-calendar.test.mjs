// The preset calendar on the Schedules page, in jsdom against the fake manager: the plans and the coming switches
// are listed, a plan is added (weekly or once, with when the settings apply) and deleted after asking, and the
// Discord bot page has its alert switch. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

const SID = 'test-island';
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));
const change = async (page, selector, value) => {
  const el = page.$(selector);
  el.value = value;
  el.dispatchEvent(new page.window.Event('change'));
  await page.settle();
};
test('Preset calendar: plans and coming switches are listed; a weekly and a one-off plan are added', async () => {
  const page = await openEditorPage();
  try {
    await page.open('Schedules');
    assert.match(page.text(), /Relaxed\s*Every week, Friday 18:00 to Monday 06:00\s*Applies at the next restart/);
    assert.match(page.text(), /Coming switches\s*Fri 18:00\s*Switch to Relaxed/);
    await change(page, '[data-pc-day="start"]', '5');
    await change(page, '[data-pc-time="start"]', '12:00');
    await page.click('[data-pc-apply="restart"]');
    await page.click('#pcAdd');
    await page.click('[data-pc-repeat="once"]');
    assert.equal(page.document.querySelector('[data-pc-day]'), null, 'a one-off plan has dates, not days');
    await change(page, '[data-pc-date="start"]', '2026-12-24');
    await change(page, '[data-pc-date="end"]', '2026-12-26');
    await page.click('[data-pc-apply="next"]');
    assert.doesNotMatch(page.text(), /no daily restart/, 'this server has a daily restart');
    await page.click('#pcAdd');
    const [weekly, once] = sent(page, `PUT /api/schedules/${SID}`);
    assert.deepEqual(weekly.presetPlans[1], {
      preset: 'Relaxed',
      repeat: 'weekly',
      start: { day: 5, date: '', time: '12:00' },
      end: { day: 0, date: '', time: '06:00' },
      apply: 'restart',
    });
    assert.deepEqual(once.presetPlans.at(-1), {
      preset: 'Relaxed',
      repeat: 'once',
      start: { day: 0, date: '2026-12-24', time: '12:00' },
      end: { day: 0, date: '2026-12-26', time: '06:00' },
      apply: 'next',
    });
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Preset calendar: Delete asks first; the Discord bot page has the alert switch', async () => {
  const page = await openEditorPage();
  try {
    await page.open('Schedules');
    await page.click('[data-pc-del="0"]');
    assert.match(page.question(), /Delete the plan for Relaxed/);
    await page.answer(false);
    assert.deepEqual(sent(page, `PUT /api/schedules/${SID}`), []);
    await page.click('[data-pc-del="0"]');
    await page.answer(true);
    assert.deepEqual(sent(page, `PUT /api/schedules/${SID}`), [{ presetPlans: [] }]);
    await page.open('Discord bot');
    const sw = page.$('[data-al="presets"]');
    assert.equal(sw.checked, false);
    sw.checked = true;
    sw.dispatchEvent(new page.window.Event('change'));
    await page.settle();
    assert.deepEqual(sent(page, 'PUT /api/schedules/alerts'), [{ presets: true }]);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
