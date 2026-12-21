// Switching the open server to a preset in one go from the header, and back, in jsdom against the fake manager.
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

const SERVER = 'test-island';
const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));
const setting = (page, key) => page.window.eval(`state.G.get('ServerSettings', ${JSON.stringify(key)})`);
const button = (page) => page.$('#btnPreset').textContent.trim();
const PRESET = {
  name: 'Relaxed',
  saved: 0,
  source: 'Test Center',
  settings: [
    { file: 'G', section: 'ServerSettings', key: 'MaxTamedDinos', values: ['8000'] },
    { file: 'G', section: 'ServerSettings', key: 'XPMultiplier', values: ['2'] },
  ],
};

/** A fake manager that keeps the switch it is sent, like the real one. */
function keepingSwitch() {
  let active = {};
  const answer = () => ({ presets: [PRESET], excluded: { keys: [], sections: [] }, active });
  return {
    'GET presets': answer,
    [`PUT servers/${SERVER}/active-preset`]: (body) => {
      active = { [SERVER]: { ...body, switched: 0 } };
      return answer();
    },
    [`POST servers/${SERVER}/active-preset/clear`]: () => {
      active = {};
      return answer();
    },
  };
}

test('Preset switch: switch to a preset in one go, see it active, then switch back', async () => {
  const page = await openEditorPage({ answers: keepingSwitch() });
  try {
    const before = setting(page, 'XPMultiplier');
    assert.equal(button(page), 'Presets');
    await page.click('#btnPreset');
    assert.match(page.$('#presetSwitchBody').textContent, /Relaxed.*2 settings/s);
    await page.click('[data-switch="0"]');
    assert.match(
      page.$('#presetSwitchBody').textContent,
      /Switch to Relaxed\?.*keeps its current settings until it restarts/s,
    );
    await page.click('#switchGo');
    assert.equal(page.$('#presetSwitch').open, false);
    const files = sent(page, `PUT /api/servers/${SERVER}/files`);
    assert.equal(files.length, 1);
    assert.match(files[0].files.G, /XPMultiplier=2/);
    const remembered = sent(page, `PUT /api/servers/${SERVER}/active-preset`)[0];
    assert.equal(remembered.preset, 'Relaxed');
    const xp = remembered.previous.find((s) => s.key === 'XPMultiplier');
    assert.deepEqual(xp.values, before == null ? [] : [before]);
    assert.equal(button(page), 'Preset: Relaxed');
    assert.equal(setting(page, 'XPMultiplier'), '2');

    await page.click('#btnPreset');
    assert.match(page.$('#presetSwitchBody').textContent, /active.*runs on the preset Relaxed/s);
    await page.click('#switchBack');
    assert.match(page.$('#presetSwitchBody').textContent, /Switch back to the settings from before\?/);
    await page.click('#switchGo');
    assert.equal(sent(page, `PUT /api/servers/${SERVER}/files`).length, 2);
    assert.equal(sent(page, `POST /api/servers/${SERVER}/active-preset/clear`).length, 1);
    assert.equal(setting(page, 'XPMultiplier'), before);
    assert.equal(button(page), 'Presets');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Preset switch: an edit by hand ends "active"; a second switch keeps the first settings to go back to', async () => {
  const page = await openEditorPage({ answers: keepingSwitch() });
  try {
    await page.click('#btnPreset');
    await page.click('[data-switch="0"]');
    await page.click('#switchGo');
    assert.equal(button(page), 'Preset: Relaxed');
    page.window.eval("state.G.set('ServerSettings', 'XPMultiplier', '3'); updateSaveButton()");
    assert.equal(button(page), 'Presets');
    page.window.eval("state.G.set('ServerSettings', 'XPMultiplier', '2'); updateSaveButton()");
    assert.equal(button(page), 'Preset: Relaxed');

    const earlier = [{ file: 'G', section: 'ServerSettings', key: 'XPMultiplier', values: ['1'] }];
    const changes = [
      { file: 'G', section: 'serversettings', key: 'xpmultiplier', now: ['2'], after: ['5'] },
      { file: 'M', section: 'S', key: 'New', now: [], after: ['1'] },
    ];
    const kept = page.window.eval(`settingsToSwitchBack(${JSON.stringify(earlier)}, ${JSON.stringify(changes)})`);
    assert.deepEqual(JSON.parse(JSON.stringify(kept)), [
      ...earlier,
      { file: 'M', section: 'S', key: 'New', values: [] },
    ]);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Preset switch: switch and restart now runs the safe restart', async () => {
  const page = await openEditorPage({ answers: keepingSwitch() });
  try {
    await page.click('#btnPreset');
    await page.click('[data-switch="0"]');
    await page.click('#switchRestart');
    assert.match(page.question(), /Warn players how many minutes/);
    await page.answer(true, '5');
    assert.deepEqual(sent(page, `POST /api/servers/${SERVER}/restart`), [{ warnMinutes: 5 }]);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Preset switch: refused with unsaved changes; a failed save leaves the editor as it was', async () => {
  const page = await openEditorPage({
    answers: {
      ...keepingSwitch(),
      [`PUT servers/${SERVER}/files`]: () => ({ status: 409, body: { error: 'Made-up: changed on disk' } }),
    },
  });
  try {
    const before = page.window.eval('state.G.text()');
    await page.click('#btnPreset');
    await page.click('[data-switch="0"]');
    await page.click('#switchGo');
    assert.match(page.toast(), /Save failed: Made-up: changed on disk/);
    assert.equal(page.window.eval('state.G.text()'), before);
    assert.equal(sent(page, `PUT /api/servers/${SERVER}/active-preset`).length, 0);

    page.window.eval("state.G.set('ServerSettings', 'XPMultiplier', '9')");
    await page.click('#btnPreset');
    assert.match(page.toast(), /Save or undo your changes first/);
    assert.equal(page.$('#presetSwitch').open, false);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
