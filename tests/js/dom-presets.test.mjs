// The Presets page in jsdom against the fake manager: copy settings from another server, apply a preset, pick
// which changes to apply, and save, replace and delete presets. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));
const tick = async (page, i, on) => {
  page.$(`[data-pstick="${i}"]`).checked = on;
  page.$(`[data-pstick="${i}"]`).dispatchEvent(new page.window.Event('change'));
  await page.settle();
};
const setting = (page, key) => page.window.eval(`state.G.get('ServerSettings', ${JSON.stringify(key)})`);

test('Presets: show and apply some of a preset, copy from another server, and close without changes', async (t) => {
  const page = await openEditorPage({ views: t });
  try {
    await page.open('Presets');
    assert.match(page.text(), /Relaxed.*from Test Center.*3 settings/s);
    await page.click('[data-psshow="0"]');
    assert.match(page.text(), /Changes from the preset Relaxed/);
    const changes = page.document.querySelectorAll('[data-pstick]').length;
    assert.ok(changes >= 1);
    assert.equal(page.$('#psApply').textContent, `Apply ${changes} change${changes === 1 ? '' : 's'}`);
    await page.click('#psNone');
    assert.equal(page.$('#psApply').disabled, true);
    await tick(page, 0, true);
    assert.equal(page.$('#psApply').textContent, 'Apply 1 change');
    await tick(page, 0, false);
    assert.equal(page.$('#psApply').disabled, true);
    await page.click('#psAll');
    await tick(page, changes - 1, false);
    await page.click('#psApply');
    assert.match(page.toast(), /^Changed \d+ settings?\. Check them, then click Save to write them\.$/);
    assert.match(page.text(), /including changes you haven't saved yet/);

    await page.click('[data-psshow="0"]');
    await page.click('#psClose');
    assert.match(page.text(), /Copy from another server/);
    await page.type('#psSource', 'test-center');
    await page.click('#psCopy');
    assert.match(page.text(), /Changes from Test Center/);
    await page.click('#psClose');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Presets: applying a preset changes the settings in the editor', async (t) => {
  const page = await openEditorPage({ views: t });
  try {
    await page.open('Presets');
    await page.click('[data-psshow="0"]');
    await page.click('#psAll');
    await page.click('#psApply');
    assert.equal(setting(page, 'XPMultiplier'), '2');
    assert.equal(setting(page, 'MaxTamedDinos'), '8000');
    await page.click('[data-psshow="0"]');
    assert.match(page.text(), /Nothing to change: this server already has the same settings\./);
    await page.click('#psClose');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Presets: save, replace and delete a preset', async (t) => {
  const page = await openEditorPage({
    views: t,
    answers: { 'GET servers/test-center/files': () => ({ status: 500, body: { error: 'Made-up failure' } }) },
  });
  try {
    await page.open('Presets');
    await page.click('#psSave');
    assert.match(page.toast(), /Type a name for the preset first\./);
    await page.type('#psName', ' relaxed ');
    await page.press('#psName', 'Enter');
    assert.match(page.question(), /There's already a preset called relaxed\. Replace it\?/);
    await page.answer(false);
    assert.equal(sent(page, 'PUT /api/presets').length, 0);
    await page.click('#psSave');
    await page.answer(true);
    const saved = sent(page, 'PUT /api/presets')[0];
    assert.equal(saved.name, 'relaxed');
    assert.equal(saved.source, 'Test Island');
    assert.ok(saved.settings.every((s) => !/password|port/i.test(s.key)));
    assert.match(page.toast(), /Saved the preset Saved \(3 settings\)\./);

    await page.click('[data-psdel="0"]');
    assert.match(page.question(), /Delete the preset Relaxed\?/);
    await page.answer(false);
    await page.click('[data-psdel="0"]');
    await page.answer(true);
    assert.deepEqual(sent(page, 'POST /api/presets/delete'), [{ name: 'Relaxed' }]);
    assert.match(page.text(), /No presets yet\./);

    await page.type('#psSource', 'test-center');
    await page.click('#psCopy');
    assert.match(page.toast(), /Couldn't read that server's settings: Made-up failure/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
