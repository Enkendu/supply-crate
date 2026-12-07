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
  $('#openDir').onclick = () => openServerFolder();
  $('#openFiles').onclick = async () => {
    if (changedFiles().length && !(await askToConfirm('Discard unsaved changes?'))) return;
    $('#filePick').click();
  };
  $('#filePick').onchange = (ev) => openPickedFiles(/** @type {HTMLInputElement} */ (ev.target));
  $('#save').onclick = () => saveChangedFiles();
}
/** "Open server folder": pick a folder and read its INI files (and server.env), to save back in place later. */
async function openServerFolder() {
  if (!pickerWindow.showDirectoryPicker) {
    toast('This browser can’t open folders. Use “Open files…” instead, or use Chrome/Edge.', true);
    return;
  }
  if (changedFiles().length && !(await askToConfirm('Discard unsaved changes?'))) return;
  try {
    const root = await pickerWindow.showDirectoryPicker({ mode: 'readwrite', id: 'arkserver' });
    const cfg = await configFolderOf(root);
    const g = await getFileHandleOrNull(cfg, 'GameUserSettings.ini'),
      m = await getFileHandleOrNull(cfg, 'Game.ini');
    if (!g && !m) {
      toast('No GameUserSettings.ini or Game.ini found here or in a “config” subfolder.', true);
      return;
    }
    await readServerFolder(root, cfg, { g, m });
    $('#where').textContent = root.name + (cfg !== root ? ' / config' : '');
    state.cat = 'Administration';
    render();
  } catch (err) {
    if (err.name !== 'AbortError') toast('Could not open folder: ' + err.message, true);
  }
}
/** ROOT itself if it holds an INI file, else its "config" subfolder if there is one. */
async function configFolderOf(root) {
  if ((await getFileHandleOrNull(root, 'GameUserSettings.ini')) || (await getFileHandleOrNull(root, 'Game.ini')))
    return root;
  return (await getFolderHandleOrNull(root, 'config')) || root;
}
/** Read the INI files G and M (making empty ones if missing) and ROOT's server.env, keeping their handles. */
async function readServerFolder(root, cfg, { g, m }) {
  localFolder.root = root;
  localFolder.cfgDir = cfg;
  localFolder.fsAccess = true;
  localFolder.handles = {};
  state.G = g ? new IniFile(await (await g.getFile()).text()) : new IniFile('[ServerSettings]\n');
  localFolder.handles.G = g || (await cfg.getFileHandle('GameUserSettings.ini', { create: true }));
  state.M = m ? new IniFile(await (await m.getFile()).text()) : new IniFile('[/script/shootergame.shootergamemode]\n');
  localFolder.handles.M = m || (await cfg.getFileHandle('Game.ini', { create: true }));
  const e = await getFileHandleOrNull(root, 'server.env');
  state.env = e ? new EnvFile(await (await e.getFile()).text()) : null;
  localFolder.handles.env = e;
  state.names = { G: 'GameUserSettings.ini', M: 'Game.ini', env: 'server.env' };
}
/** "Open files…": read the picked INI files (and server.env); Save then downloads them. */
async function openPickedFiles(pick) {
  state.G = state.M = state.env = null;
  localFolder.fsAccess = false;
  state.names = { G: 'GameUserSettings.ini', M: 'Game.ini', env: 'server.env' };
  for (const f of pick.files) readPickedFile(f.name.toLowerCase(), await f.text());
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
}
/** Keep text T as the file its lower-case name N says it is (others are ignored). */
function readPickedFile(n, t) {
  if (n.includes('gameusersettings')) state.G = new IniFile(t);
  else if (n.startsWith('game')) state.M = new IniFile(t);
  else if (n.endsWith('.env')) state.env = new EnvFile(t);
}
/** Save: after the review, send the changed files to the server, write them back to the folder, or download them. */
async function saveChangedFiles() {
  const files = changedFiles();
  if (!files.length || !(await reviewChanges(files))) return;
  if (state.mode === 'api') return saveFilesToServer(files);
  if (!localFolder.fsAccess) {
    downloadFiles(files);
    return;
  }
  try {
    await writeFilesToFolder(files);
  } catch (err) {
    toast('Save failed: ' + err.message, true);
  }
}
function downloadFiles(files) {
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
}
/** Back up the old files into config-backups/<time>, then write the new ones in place. */
async function writeFilesToFolder(files) {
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
}
