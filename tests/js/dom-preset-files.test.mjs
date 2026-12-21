// Presets as files on the Presets page, in jsdom against the fake manager: export one, import one (asking before
// replacing one of the same name, saying how many settings were left out) and refuse files that aren't presets.
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

const sent = (page, request) => page.fake.bodies.filter(([r]) => r === request).map(([, b]) => JSON.parse(b));

/** Pick a file called NAME with TEXT in the Presets page's import box. */
async function pickFile(page, name, text) {
  const input = page.$('#psImportFile');
  Object.defineProperty(input, 'files', { value: [new page.window.File([text], name)], configurable: true });
  input.dispatchEvent(new page.window.Event('change'));
  await page.settle();
}
const presetFile = (name, settings) => JSON.stringify({ kind: 'supply-crate-preset', version: 1, name, settings });
const SETTING = { file: 'G', section: 'ServerSettings', key: 'XPMultiplier', values: ['3'] };

test('Preset files: export a preset as a file', async () => {
  const page = await openEditorPage();
  try {
    await page.open('Presets');
    const downloads = [];
    let blob = null;
    page.window.URL.createObjectURL = (b) => ((blob = b), 'blob:made-up');
    page.window.HTMLAnchorElement.prototype.click = function click() {
      downloads.push(this.download);
    };
    await page.click('[data-psexport="0"]');
    assert.deepEqual(downloads, ['preset-relaxed.json']);
    const file = JSON.parse(await blob.text());
    assert.equal(file.kind, 'supply-crate-preset');
    assert.equal(file.name, 'Relaxed');
    assert.equal(file.settings.length, 3);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Preset files: import a preset, asking before replacing one of the same name', async () => {
  const page = await openEditorPage({
    answers: {
      'PUT presets': (body) => ({
        preset: { ...body, saved: 0, settings: body.settings.filter((s) => !/password/i.test(s.key)) },
        presets: [{ name: 'Relaxed', saved: 0, source: '', settings: [SETTING] }],
        excluded: { keys: [], sections: [] },
      }),
    },
  });
  try {
    await page.open('Presets');
    const secret = { ...SETTING, key: 'ServerAdminPassword', values: ['x'] };
    await pickFile(page, 'weekend.json', presetFile('Breeding weekend', [SETTING, secret]));
    assert.deepEqual(sent(page, 'PUT /api/presets'), [
      { name: 'Breeding weekend', source: '', settings: [SETTING, secret] },
    ]);
    assert.equal(
      page.toast(),
      'Imported the preset Breeding weekend (1 settings). 1 left out: passwords, ports and the like are never part of a preset.',
    );

    await page.open('Presets');
    await pickFile(page, 'relaxed.json', presetFile('relaxed', [SETTING]));
    assert.match(page.question(), /There's already a preset called relaxed\. Replace it\?/);
    await page.answer(false);
    assert.equal(sent(page, 'PUT /api/presets').length, 1);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Preset files: files that are not preset files are refused, and so are presets the manager refuses', async () => {
  const page = await openEditorPage({
    answers: {
      'PUT presets': () => ({ status: 400, body: { error: 'There are no settings to keep in this preset.' } }),
    },
  });
  try {
    await page.open('Presets');
    for (const [text, why] of [
      ['{not json', "it isn't JSON"],
      ['{"name": "A", "settings": []}', "isn't a Supply Crate preset file"],
      ['{"kind": "supply-crate-preset", "name": " ", "settings": []}', 'has no name'],
      ['{"kind": "supply-crate-preset", "name": "A"}', 'has no settings'],
    ]) {
      await pickFile(page, 'x.json', text);
      assert.ok(page.toast().startsWith("Couldn't import x.json: ") && page.toast().includes(why), page.toast());
    }
    assert.equal(sent(page, 'PUT /api/presets').length, 0);
    await pickFile(page, 'x.json', presetFile('Only secrets', [{ ...SETTING, key: 'ServerPassword' }]));
    assert.equal(page.toast(), "Couldn't import x.json: There are no settings to keep in this preset.");
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
