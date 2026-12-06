/* ---------- open / save ---------- */

import { EnvFile, IniFile } from './ini-files.js';
import { $, state } from './state.js';
import { render } from './pages.js';
import { askToConfirm } from './dialog.js';
import { saveFilesToServer } from './server-api.js';
import { changedFiles, toast, updateSaveButton } from './settings-pages.js';
import { reviewChanges } from './review.js';

/** The folder opened with "Open server folder": its handles, so Save writes the files back (fsAccess). */
const localFolder = { root: null, cfgDir: null, handles: {}, fsAccess: false };
/**
 * The window, with the folder picker that only some browsers have.
 * @type {Window & { showDirectoryPicker?: (options: object) => Promise<FileSystemDirectoryHandle> }}
 */
const pickerWindow = window;
async function getFileHandleOrNull(dir, name) {
  try {
    return await dir.getFileHandle(name);
  } catch {
    return null;
  }
}
async function getFolderHandleOrNull(dir, name) {
  try {
    return await dir.getDirectoryHandle(name);
  } catch {
    return null;
  }
}
async function writeFile(handle, text) {
  const w = await handle.createWritable();
  await w.write(text);
  await w.close();
}

/** Wire the header buttons that open and save INI files. Called once by startup.js. */
export function initLocalFiles() {
  $('#openDir').onclick = async () => {
    if (!pickerWindow.showDirectoryPicker) {
      toast('This browser can’t open folders. Use “Open files…” instead, or use Chrome/Edge.', true);
      return;
    }
    if (changedFiles().length && !(await askToConfirm('Discard unsaved changes?'))) return;
    try {
      const root = await pickerWindow.showDirectoryPicker({ mode: 'readwrite', id: 'arkserver' });
      let cfg = root;
      if (
        !(await getFileHandleOrNull(root, 'GameUserSettings.ini')) &&
        !(await getFileHandleOrNull(root, 'Game.ini'))
      ) {
        const c = await getFolderHandleOrNull(root, 'config');
        if (c) cfg = c;
      }
      const g = await getFileHandleOrNull(cfg, 'GameUserSettings.ini'),
        m = await getFileHandleOrNull(cfg, 'Game.ini');
      if (!g && !m) {
        toast('No GameUserSettings.ini or Game.ini found here or in a “config” subfolder.', true);
        return;
      }
      localFolder.root = root;
      localFolder.cfgDir = cfg;
      localFolder.fsAccess = true;
      localFolder.handles = {};
      state.G = g ? new IniFile(await (await g.getFile()).text()) : new IniFile('[ServerSettings]\n');
      localFolder.handles.G = g || (await cfg.getFileHandle('GameUserSettings.ini', { create: true }));
      state.M = m
        ? new IniFile(await (await m.getFile()).text())
        : new IniFile('[/script/shootergame.shootergamemode]\n');
      localFolder.handles.M = m || (await cfg.getFileHandle('Game.ini', { create: true }));
      const e = await getFileHandleOrNull(root, 'server.env');
      state.env = e ? new EnvFile(await (await e.getFile()).text()) : null;
      localFolder.handles.env = e;
      state.names = { G: 'GameUserSettings.ini', M: 'Game.ini', env: 'server.env' };
      $('#where').textContent = root.name + (cfg !== root ? ' / config' : '');
      state.cat = 'Administration';
      render();
    } catch (err) {
      if (err.name !== 'AbortError') toast('Could not open folder: ' + err.message, true);
    }
  };
  $('#openFiles').onclick = async () => {
    if (changedFiles().length && !(await askToConfirm('Discard unsaved changes?'))) return;
    $('#filePick').click();
  };
  $('#filePick').onchange = async (ev) => {
    const pick = /** @type {HTMLInputElement} */ (ev.target);
    state.G = state.M = state.env = null;
    localFolder.fsAccess = false;
    state.names = { G: 'GameUserSettings.ini', M: 'Game.ini', env: 'server.env' };
    for (const f of pick.files) {
      const t = await f.text(),
        n = f.name.toLowerCase();
      if (n.includes('gameusersettings')) state.G = new IniFile(t);
      else if (n.startsWith('game')) state.M = new IniFile(t);
      else if (n.endsWith('.env')) state.env = new EnvFile(t);
    }
    if (!state.G && !state.M) {
      toast('Pick GameUserSettings.ini and/or Game.ini.', true);
      return;
    }
    if (!state.G) state.G = new IniFile('[ServerSettings]\n');
    if (!state.M) state.M = new IniFile('[/script/shootergame.shootergamemode]\n');
    $('#where').textContent = [...pick.files].map((f) => f.name).join(', ') + ' (download mode)';
    pick.value = '';
    state.cat = 'Administration';
    render();
  };
  $('#save').onclick = async () => {
    const files = changedFiles();
    if (!files.length || !(await reviewChanges(files))) return;
    if (state.mode === 'api') return saveFilesToServer(files);
    if (!localFolder.fsAccess) {
      for (const f of files) {
        const a = document.createElement('a');
        a.href = URL.createObjectURL(new Blob([state[f].text()], { type: 'text/plain' }));
        a.download = state.names[f];
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 2000);
      }
      files.forEach((f) => (state[f].orig = state[f].text()));
      updateSaveButton();
      toast('Downloaded. Copy the files back into the server’s config folder (server.env goes next to compose.yaml).');
      return;
    }
    try {
      const stamp = new Date().toISOString().replace(/[:T]/g, '-').slice(0, 19);
      const bdir = await (
        await localFolder.root.getDirectoryHandle('config-backups', { create: true })
      ).getDirectoryHandle(stamp, { create: true });
      for (const f of files) {
        await writeFile(await bdir.getFileHandle(state.names[f], { create: true }), state[f].orig);
      }
      for (const f of files) {
        await writeFile(localFolder.handles[f], state[f].text());
        state[f].orig = state[f].text();
      }
      updateSaveButton();
      render();
      toast(
        `Saved ${files.map((f) => state.names[f]).join(', ')}. Old versions are in ` +
          `config-backups/${stamp}. Restart the server to apply: ./stop.sh then ./start.sh`,
      );
    } catch (err) {
      toast('Save failed: ' + err.message, true);
    }
  };
}
