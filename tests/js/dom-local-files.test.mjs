// Opening and saving files without the manager, in jsdom: "Open server folder" with a made-up folder in memory
// (the browser's folder picker), saving back in place with a backup, and "Open files…" with Save downloading them.
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { FIXTURE_FILES } from '../browser/fake-manager.mjs';
import { openEditorPage } from './dom-page.mjs';

/**
 * A made-up folder: names map to text (a file) or to another such object (a folder). Its errors are made with
 * FakeFolder.Error, the page's Error class, as a browser's would be.
 */
class FakeFolder {
  static Error = Error;
  constructor(name, entries = {}, { failWrites = false } = {}) {
    this.name = name;
    this.entries = entries;
    this.failWrites = failWrites;
  }
  async getFileHandle(name, { create = false } = {}) {
    if (typeof this.entries[name] !== 'string') {
      if (!create) throw new FakeFolder.Error(`no file ${name}`);
      this.entries[name] = '';
    }
    return {
      getFile: async () => ({ text: async () => this.entries[name] }),
      createWritable: async () => {
        if (this.failWrites) throw new FakeFolder.Error('the disk is full');
        let text = '';
        return { write: async (t) => (text += t), close: async () => (this.entries[name] = text) };
      },
    };
  }
  async getDirectoryHandle(name, { create = false } = {}) {
    if (!(this.entries[name] instanceof FakeFolder)) {
      if (!create) throw new FakeFolder.Error(`no folder ${name}`);
      this.entries[name] = new FakeFolder(name, {}, { failWrites: this.failWrites });
    }
    return this.entries[name];
  }
}

/** Let the page's folder picker answer with PICK (a FakeFolder, or a function that throws). */
function pickFolder(page, pick) {
  FakeFolder.Error = page.window.Error;
  page.window.showDirectoryPicker = async () => (typeof pick === 'function' ? pick() : pick);
}
const where = (page) => page.$('#where').textContent;

test('Open server folder: refuses without a picker or INI files, and reads a server folder with config/', async (t) => {
  const page = await openEditorPage({ api: false, views: t });
  try {
    await page.click('#openDir');
    assert.match(page.toast(), /This browser can’t open folders/);
    pickFolder(page, new FakeFolder('empty', { 'notes.txt': 'x' }));
    await page.click('#openDir');
    assert.match(page.toast(), /No GameUserSettings\.ini or Game\.ini found here or in a “config” subfolder\./);
    pickFolder(page, () => {
      const err = new page.window.Error('cancelled');
      err.name = 'AbortError';
      throw err;
    });
    await page.click('#openDir');
    assert.match(page.toast(), /No GameUserSettings\.ini/);
    pickFolder(page, () => {
      throw new page.window.Error('made-up failure');
    });
    await page.click('#openDir');
    assert.match(page.toast(), /Could not open folder: made-up failure/);

    const config = new FakeFolder('config', { 'GameUserSettings.ini': FIXTURE_FILES.GUS });
    const server = new FakeFolder('my-server', { config, 'server.env': FIXTURE_FILES.ENV });
    pickFolder(page, server);
    await page.click('#openDir');
    assert.equal(where(page), 'my-server / config');
    assert.equal(page.window.eval('state.cat'), 'Administration');
    assert.equal(config.entries['Game.ini'], '');
    assert.equal(page.window.eval('state.M.text()'), '[/script/shootergame.shootergamemode]\n');

    page.window.eval("state.G.set('ServerSettings', 'XPMultiplier', '3'); updateSaveButton();");
    await page.click('#save');
    assert.ok(page.$('#review').open);
    await page.click('#reviewSave');
    assert.match(config.entries['GameUserSettings.ini'], /XPMultiplier=3/);
    const backups = server.entries['config-backups'].entries;
    assert.deepEqual(Object.keys(backups), ['2027-01-15-08-00-00']);
    assert.equal(backups['2027-01-15-08-00-00'].entries['GameUserSettings.ini'], FIXTURE_FILES.GUS);
    assert.match(
      page.toast(),
      /Saved GameUserSettings\.ini\. Old versions are in config-backups\/2027-01-15-08-00-00\./,
    );
    await page.click('#save');
    assert.equal(page.$('#review').open, false);

    page.window.eval("state.G.set('ServerSettings', 'XPMultiplier', '4'); updateSaveButton();");
    await page.click('#openDir');
    assert.match(page.question(), /Discard unsaved changes\?/);
    await page.answer(false);
    assert.equal(where(page), 'my-server / config');
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Open server folder: INI files in the folder itself, without server.env; a failed write says why', async (t) => {
  const page = await openEditorPage({ api: false, views: t });
  try {
    const folder = new FakeFolder('flat', { 'Game.ini': FIXTURE_FILES.GAME }, { failWrites: true });
    pickFolder(page, folder);
    await page.click('#openDir');
    assert.equal(where(page), 'flat');
    assert.equal(page.window.eval('state.env'), null);
    assert.equal(page.window.eval('state.G.text()'), '[ServerSettings]\n');
    page.window.eval("state.G.set('ServerSettings', 'XPMultiplier', '3'); updateSaveButton();");
    await page.click('#save');
    await page.click('#reviewSave');
    assert.match(page.toast(), /Save failed: the disk is full/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Open files: only INI files and server.env are read, and Save downloads the changed ones', async (t) => {
  const page = await openEditorPage({ api: false, views: t });
  try {
    await page.openFiles([['notes.txt', 'nothing here']]);
    assert.match(page.toast(), /Pick GameUserSettings\.ini and\/or Game\.ini\./);
    await page.openFiles([['game.INI', FIXTURE_FILES.GAME]]);
    assert.equal(where(page), 'game.INI (download mode)');
    assert.equal(page.window.eval('state.G.text()'), '[ServerSettings]\n');
    assert.equal(page.window.eval('state.env'), null);
    page.window.eval(
      "state.M.set('/script/shootergame.shootergamemode', 'bDisableFriendlyFire', 'True'); updateSaveButton();",
    );
    const downloads = [];
    page.window.HTMLAnchorElement.prototype.click = function click() {
      downloads.push(this.download);
    };
    await page.click('#save');
    await page.click('#reviewSave');
    assert.deepEqual(downloads, ['Game.ini']);
    assert.match(page.toast(), /Downloaded\. Copy the files back/);
    page.window.eval(
      "state.M.set('/script/shootergame.shootergamemode', 'bDisableFriendlyFire', 'False'); updateSaveButton();",
    );
    let picked = 0;
    page.$('#filePick').click = () => picked++;
    await page.click('#openFiles');
    await page.answer(false);
    assert.equal(picked, 0);
    await page.click('#openFiles');
    await page.answer(true);
    assert.equal(picked, 1);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
