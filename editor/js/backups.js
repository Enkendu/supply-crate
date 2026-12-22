/* ---------- backups ---------- */

import { html, setHtml } from './html.js';
import { $$, $must, BACKUPS_PAGE, REMOVE_PAGE, formatDateTime, state, openServerId } from './state.js';
import { goToPage, listen, emptyStateHtml } from './components.js';
import { registerPage, renderNav } from './pages.js';
import { apiGet, apiPath, apiPost, errorMessage } from './api.js';
import { askToConfirm, askWarnMinutes } from './dialog.js';
import { loadServer, refreshServerStatus, watchJob } from './server-api.js';
import { openServerLog } from './server-log.js';
import { changedFiles, toast } from './settings-pages.js';
import { undoCleanupHtml, wireUndoCleanup } from './undo-cleanup.js';
import { diskMemoryHtml, wireDiskMemory } from './disk-memory.js';
import { cloneServer } from './new-server.js';
import {
  findWorld,
  forgetWorlds,
  loadWorlds,
  saveFormatLabel,
  worldInfoHtml,
  worldSelectHtml,
  worldsError,
  worldsList,
  worldsListedFor,
} from './worlds.js';

/** @import { Html } from './html.js' */
/** @import { World } from './worlds.js' */

/**
 * One restorable thing: a backup, an undo point (kind aside), ARK's dated or recovery copy, or a settings backup.
 * scope says what restoring it puts back: full (world and players), world, or settings.
 * @typedef {object} BackupItem
 * @property {string} id
 * @property {string} kind  backup, aside, save, bak or settings
 * @property {string} scope
 * @property {string} name
 * @property {number} time  Unix seconds
 * @property {number} size  bytes
 * @property {boolean} restorable
 * @property {string} note
 */
/**
 * The saved world now: its file, whether it exists, when it was saved, its size, warnings and map.
 * @typedef {{ file: string, exists: boolean, time: number, size: number, warnings: string[], map: string }} CurrentWorld
 */
/**
 * GET servers/<id>/backups: the backups, the current world and the container's state.
 * @typedef {{ items: BackupItem[], current: CurrentWorld, state: string }} BackupsList
 */
/**
 * Whether a backup's world fits the launch options (match false: it doesn't), its format and a sentence on it.
 * @typedef {{ match?: boolean, format?: string, text?: string }} FormatCheck
 */
/**
 * The server shown, its backups (or why they couldn't be read), which tables show all their rows, and whether a
 * request runs.
 * @type {{
 *   srv: string | null, data: BackupsList | null, err: string | null, showAll: Record<string, boolean>,
 *   busy: boolean
 * }}
 */
const backupsState = { srv: null, data: null, err: null, showAll: {}, busy: false };
/**
 * The backups, which the page's parts and handlers only use once they are loaded.
 * @returns {BackupsList}
 */
function loadedBackups() {
  if (!backupsState.data) throw new Error('The backups are not loaded.');
  return backupsState.data;
}
const BK_SECTIONS = [
  [
    'backup',
    'Backups',
    'World, players, tribes and mod data. arkmanager makes these on a timer and on every stop; “Back up now” adds one.',
  ],
  ['aside', 'Undo points', 'What a restore moved out of the way. Restore one to undo that restore.'],
  ['save', 'ARK’s dated world copies', 'World only: players and tribes stay as they are now.'],
  [
    'bak',
    'ARK’s recovery copies',
    'World only. ARK writes these itself; the “failed to load” one is kept for diagnosis and can’t be restored.',
  ],
  [
    'settings',
    'Settings backups',
    'Your INI files / server.env from before each Save in the editor. Restoring takes effect on the next start.',
  ],
];
/**
 * A size in bytes, short: 1.2 GB, 340.0 MB or 12 KB.
 * @param {number} n
 * @returns {string}
 */
export function formatBackupSize(n) {
  return n >= 1e9
    ? (n / 1e9).toFixed(1) + ' GB'
    : n >= 1e6
      ? (n / 1e6).toFixed(1) + ' MB'
      : Math.max(1, Math.round(n / 1e3)) + ' KB';
}
/** The kinds of backup in the Space used table: kind, what it is called there. */
const SPACE_KINDS = [
  ['backup', 'Backups'],
  ['aside', 'Undo points'],
  ['save', 'ARK’s dated copies'],
  ['bak', 'ARK’s recovery copies'],
  ['settings', 'Settings backups'],
];
/**
 * The Space used table: how many of each kind of backup there are and the space they take.
 * @param {BackupItem[]} items
 * @returns {Html}
 */
export function spaceUsedHtml(items) {
  /** @param {BackupItem[]} of */
  const total = (of) => formatBackupSize(of.reduce((a, i) => a + i.size, 0));
  const rows = SPACE_KINDS.map(([kind, name]) => {
    const of = items.filter((i) => i.kind === kind);
    return of.length ? html`<tr><td>${name}</td><td>${of.length}</td><td class="sz">${total(of)}</td></tr>` : '';
  });
  return html`<table class="bk"><thead><tr><th class="w">Kind</th><th>How many</th><th>Space</th></tr></thead><tbody>${rows}<tr><td><b>All</b></td><td>${items.length}</td><td class="sz"><b>${total(items)}</b></td></tr></tbody></table>`;
}
/**
 * How long ago a time (Unix seconds) was: just now, 5 min ago, 3 h ago, 2 days ago.
 * @param {number} t
 * @returns {string}
 */
function formatTimeAgo(t) {
  const s = Date.now() / 1000 - t;
  return s < 90
    ? 'just now'
    : s < 5400
      ? Math.round(s / 60) + ' min ago'
      : s < 172800
        ? Math.round(s / 3600) + ' h ago'
        : Math.round(s / 86400) + ' days ago';
}
/**
 * Whether the open server has a job running.
 * @returns {boolean}
 */
function isServerBusy() {
  const s = state.servers.find((x) => x.id === state.server);
  return !!s?.job?.running;
}
/**
 * Ask the manager for the open server's backups and undo points, and redraw the Backups page.
 * @returns {Promise<void>}
 */
export async function loadBackups() {
  const srv = openServerId();
  try {
    const j = await apiGet(apiPath('servers', srv, 'backups'));
    if (srv !== state.server) return;
    backupsState.data = j;
    backupsState.err = null;
  } catch (err) {
    if (srv !== state.server) return;
    backupsState.err = errorMessage(err);
  }
  if (state.cat === BACKUPS_PAGE) {
    setHtml($must('#main'), backupsPageHtml());
    wireBackupsPage();
  }
  renderNav();
}
/**
 * The table of one kind of backup (the newest 8 unless Show all).
 * @param {string} kind
 * @returns {Html}
 */
function backupsTableHtml(kind) {
  const items = loadedBackups().items;
  const all = items.filter((i) => i.kind === kind),
    LIM = 8;
  const rows = backupsState.showAll[kind] ? all : all.slice(0, LIM);
  let h = html`<table class="bk"><thead><tr><th>When</th><th class="w">What</th><th>Size</th><th></th></tr></thead><tbody>`;
  for (const it of rows) {
    const i = items.indexOf(it);
    h = html`${h}<tr class="${it.restorable ? '' : 'no'}"><td><div class="when">${formatDateTime(it.time)}</div><div class="ago">${formatTimeAgo(it.time)}</div></td>\n      <td class="w">${it.note}<div class="nm">${it.name}</div></td><td class="sz">${formatBackupSize(it.size)}</td>\n      <td class="a"><a class="btn small" href="${apiPath('servers', openServerId(), 'backups', 'download', { id: it.id })}" download title="Download a copy to this device">Download</a>\n      ${it.restorable ? html`<button type="button" class="btn small" data-restore="${i}">Restore</button>` : ''}${kind === 'aside' ? html` <button type="button" class="btn small danger" data-bkdel="${i}" title="Permanently delete this undo point">Delete</button>` : ''}</td></tr>`;
  }
  h = html`${h}</tbody></table>`;
  if (all.length > LIM)
    h = html`${h}<div class="toolbar"><button type="button" class="btn small" data-more="${kind}">${backupsState.showAll[kind] ? 'Show fewer' : `Show all ${all.length}`}</button></div>`;
  return h;
}
/** @returns {Html} */
function backupsPageHtml() {
  if (backupsState.err && !backupsState.data)
    return html`<div class="note warn">Couldn’t load backups: ${backupsState.err}</div><div class="toolbar"><button type="button" class="btn" id="bkReload">Try again</button></div>`;
  if (!backupsState.data) return html`<div class="empty">Loading backups…</div>`;
  const busy = isServerBusy();
  let h = html`${currentWorldHtml(backupsState.data, busy)}${backupSectionsHtml(backupsState.data.items, busy)}`;
  h = html`${h}<h2>Space used <span class="help">in this server’s folder</span></h2>${spaceUsedHtml(backupsState.data.items)}`;
  h = html`${h}<h2>Clean up undo points <span class="help">off unless you switch it on</span></h2>${undoCleanupHtml()}`;
  h = html`${h}${diskMemoryHtml()}`;
  h = html`${h}${importSectionHtml()}`;
  h = html`${h}<div class="note mt-18">A restore never deletes anything: the current world is moved to <code>saves-set-aside/</code> in the server folder and shows up above under <b>Undo points</b>, where it stays until you delete it (or the clean-up does, if you switch it on). Backups live in <code>data/backup/</code>; arkmanager removes the oldest ones when they pass <code>MAX_BACKUP_SIZE_MB</code> in compose.yaml.</div>`;
  h = html`${h}<div class="toolbar mt-22"><button type="button" class="btn small" id="bkClone">Clone this server…</button><span class="help">A new server with this one’s settings and mods, and an empty world or a copy of this one.</span></div>`;
  h = html`${h}<div class="toolbar"><button type="button" class="btn small danger" id="bkRemove">Remove this server…</button><span class="help">Takes it out of the manager and moves its folder to Archive/. Nothing is deleted.</span></div>`;
  return h;
}
/**
 * The saved world now, its warnings, and Back up now.
 * @param {BackupsList} d
 * @param {boolean} busy  whether the server has a job running
 * @returns {Html}
 */
function currentWorldHtml(d, busy) {
  const c = d.current,
    running = d.state === 'running';
  let h = html`<h2 class="mt-4">Current world</h2><div class="cur">`;
  h = html`${h}${savedWorldHtml(c)}`;
  h = html`${h}<span class="grow"></span><span class="chip ${running ? 'run' : 'off'}">${running ? 'Running' : 'Stopped'}</span></div>`;
  for (const w of c.warnings) h = html`${h}<div class="note warn">${w}</div>`;
  h = html`${h}<div class="toolbar"><button type="button" class="btn primary" id="bkNow" ${busy || !c.exists ? 'disabled' : ''}>Back up now</button>\n    <span class="help">${running ? 'Saves the world first (players keep playing), then writes a backup.' : 'Writes a backup of the saved world.'}</span>\n    <span class="grow"></span><button type="button" class="btn small" id="bkImportJump" ${busy ? 'disabled' : ''}>Import a world…</button><button type="button" class="btn small" id="bkReload">Refresh</button></div>`;
  return busy ? html`${h}${busyNoteHtml()}` : h;
}
/**
 * @param {CurrentWorld} c
 * @returns {Html}
 */
function savedWorldHtml(c) {
  return c.exists
    ? html`<b>${c.file}</b><span>last saved ${formatDateTime(c.time)} <span class="help">(${formatTimeAgo(c.time)})</span></span><span class="help">${formatBackupSize(c.size)}</span>`
    : html`<b>No saved world yet</b><span class="help">${c.file} appears after the server’s first save.</span>`;
}
/** @returns {Html} */
function busyNoteHtml() {
  return html`<div class="note">The server is busy (${state.servers.find((x) => x.id === state.server)?.job?.action || 'working'}). Restore is available again when it finishes. Follow along in the Server log.</div>`;
}
/**
 * Backups, then undo points (with Delete older…), each as a table.
 * @param {BackupItem[]} items
 * @param {boolean} busy
 * @returns {Html}
 */
function backupSectionsHtml(items, busy) {
  let h = html``;
  for (const [kind, title, help] of BK_SECTIONS) {
    const n = items.filter((i) => i.kind === kind).length;
    if (!n && kind !== 'backup') continue;
    h = html`${h}<h2>${title} <span class="help">${help}</span></h2>`;
    if (kind === 'aside' && n > 1) h = html`${h}${deleteOlderHtml(items, busy)}`;
    h = html`${h}${n ? backupsTableHtml(kind) : emptyStateHtml('No backups yet.', 'archive')}`;
  }
  return h;
}
/**
 * @param {BackupItem[]} items
 * @param {boolean} busy
 * @returns {Html}
 */
function deleteOlderHtml(items, busy) {
  const tot = olderUndoPoints(items).reduce((a, i) => a + i.size, 0);
  return html`<div class="toolbar"><button type="button" class="btn small danger" id="bkDelOld" ${busy ? 'disabled' : ''}>Delete older undo points…</button><span class="help">Keeps the newest one; frees ${formatBackupSize(tot)}.</span></div>`;
}
/**
 * Every undo point but the newest.
 * @param {BackupItem[]} items
 * @returns {BackupItem[]}
 */
function olderUndoPoints(items) {
  return items.filter((i) => i.kind === 'aside').slice(1);
}
function wireBackupsPage() {
  if (!backupsState.data && !backupsState.err) {
    loadBackups();
    return;
  }
  listen('#bkReload', 'click', () => {
    backupsState.data = null;
    setHtml($must('#main'), backupsPageHtml());
    loadBackups();
  });
  if (!backupsState.data) return;
  $must('#bkNow').onclick = createBackup;
  wireBackupRows();
  listen('#bkDelOld', 'click', deleteOlderUndoPoints);
  wireImportSection();
  wireUndoCleanup();
  wireDiskMemory();
  listen('#bkImportJump', 'click', jumpToImport);
  listen('#bkRemove', 'click', () => goToPage(REMOVE_PAGE));
  listen('#bkClone', 'click', () => cloneServer(openServerId()));
}
/** Show all / fewer, Restore and Delete in the tables. */
function wireBackupRows() {
  $$('[data-more]').forEach(
    (b) =>
      (b.onclick = () => {
        const kind = b.dataset.more ?? '';
        backupsState.showAll[kind] = !backupsState.showAll[kind];
        setHtml($must('#main'), backupsPageHtml());
        wireBackupsPage();
      }),
  );
  $$('[data-restore]').forEach((b) => {
    b.disabled = isServerBusy();
    b.onclick = () => restoreBackup(loadedBackups().items[Number(b.dataset.restore)]);
  });
  $$('[data-bkdel]').forEach((b) => {
    b.disabled = isServerBusy();
    b.onclick = () => deleteUndoPoint(loadedBackups().items[Number(b.dataset.bkdel)]);
  });
}
/**
 * Delete one undo point (after asking).
 * @param {BackupItem} it
 */
function deleteUndoPoint(it) {
  deleteBackups(
    [it],
    `Delete the undo point from ${formatDateTime(it.time)} (${formatBackupSize(it.size)})?\n\nThis ` +
      `permanently deletes the world${it.scope === 'full' ? ' and player files' : ''} that a restore ` +
      `or import set aside then. It can't be undone.\n\nYour current world and your backups aren't ` +
      `touched.`,
  );
}
function deleteOlderUndoPoints() {
  const items = loadedBackups().items;
  const all = items.filter((i) => i.kind === 'aside'),
    old = olderUndoPoints(items),
    tot = old.reduce((a, i) => a + i.size, 0);
  deleteBackups(
    old,
    `Delete ${old.length} older undo point${old.length === 1 ? '' : 's'} (${formatBackupSize(tot)}` +
      `)?\n\nThe newest one, from ${formatDateTime(all[0].time)}, is kept. The others are ` +
      `permanently deleted. It can't be undone.\n\nYour current world and your backups aren't touched.`,
  );
}
/** Open the import section (if closed) and scroll to it. */
function jumpToImport() {
  if (!importState.open) openImportSection();
  const h = [...$$('#main h2')].find((x) => x.textContent.startsWith('Import a world'));
  if (h) h.scrollIntoView({ behavior: 'smooth', block: 'start' });
}
function openImportSection() {
  importState.open = true;
  importState.src = '';
  importState.mods = false;
  rerenderBackupsPage();
  if (!worldsListedFor(state.server)) loadWorlds(state.server, rerenderBackupsPage);
}
/**
 * Delete undo points after asking MSG, then read the list again.
 * @param {BackupItem[]} items
 * @param {string} msg
 */
async function deleteBackups(items, msg) {
  if (!(await askToConfirm(msg))) return;
  try {
    const j = await apiPost(apiPath('servers', openServerId(), 'backups', 'delete'), { ids: items.map((i) => i.id) });
    toast(
      `Deleted ${j.deleted.length} undo point${j.deleted.length === 1 ? '' : 's'}, freed ${formatBackupSize(j.freed)}.`,
    );
  } catch (err) {
    toast(errorMessage(err), true);
  }
  backupsState.data = null;
  setHtml($must('#main'), backupsPageHtml());
  loadBackups();
}
async function createBackup() {
  try {
    const sid = openServerId();
    const j = await apiPost(apiPath('servers', sid, 'backups', 'create'));
    watchJob(sid, j.job);
    toast(loadedBackups().state === 'running' ? 'Saving the world, then backing up…' : 'Backing up…');
    refreshServerStatus();
    setHtml($must('#main'), backupsPageHtml());
    wireBackupsPage();
  } catch (err) {
    toast(errorMessage(err), true);
  }
}
/**
 * Restore a backup or undo point (after the save-format check and asking), or a settings backup.
 * @param {BackupItem} it
 */
async function restoreBackup(it) {
  const running = loadedBackups().state === 'running';
  if (it.scope === 'settings') {
    await restoreSettings(it, running);
    return;
  }
  const format = await checkSaveFormat(it);
  if (!format) return;
  if (!(await askToConfirm(restoreQuestion(it, format, running)))) return;
  const options = await askRestoreOptions(running);
  if (!options) return;
  try {
    const body = { id: it.id, ...options, matchFormat: format.matchFormat };
    const sid = openServerId();
    const j = await apiPost(apiPath('servers', sid, 'backups', 'restore'), body);
    watchJob(sid, j.job);
    if ($must('#logPanel').hidden) openServerLog();
    toast(
      running
        ? 'Restoring: the server warns players, saves and stops first. Follow along in the Server log.'
        : 'Restoring… follow along in the Server log.',
    );
    refreshServerStatus();
    setHtml($must('#main'), backupsPageHtml());
    wireBackupsPage();
  } catch (err) {
    toast(errorMessage(err), true);
  }
}
/**
 * Put back the settings files of a settings backup (the server keeps running).
 * @param {BackupItem} it
 * @param {boolean} running
 */
async function restoreSettings(it, running) {
  if (
    changedFiles().length &&
    !(await askToConfirm('You have unsaved changes in the editor. They will be lost. Continue?'))
  )
    return;
  if (
    !(await askToConfirm(
      `Restore settings from ${formatDateTime(it.time)}?\n\nReplaces: ${it.note}\nThe current files are kept in ` +
        `config-backups/ first.\n\n` +
        (running
          ? 'The server keeps running; the restored settings apply the next time it starts (use Restart).'
          : 'They apply the next time the server starts.'),
    ))
  )
    return;
  try {
    const j = await apiPost(apiPath('servers', openServerId(), 'backups', 'restore'), { id: it.id });
    toast(`Restored ${j.settings.restored.join(', ')}. Previous versions: ${j.settings.previous}.`);
    await loadServer(openServerId());
    loadBackups();
  } catch (err) {
    toast(errorMessage(err), true);
  }
}
/**
 * Does the backup's world fit the launch options? (-newsaveformat worlds only load with -newsaveformat.)
 * Returns {fc, matchFormat}, or null when the user doesn't restore after a mismatch.
 * @param {BackupItem} it
 * @returns {Promise<{ fc: FormatCheck | null, matchFormat: boolean } | null>}
 */
async function checkSaveFormat(it) {
  /** @type {FormatCheck | null} */
  let fc = null;
  try {
    toast('Checking the backup’s save format…');
    fc = await apiGet(apiPath('servers', openServerId(), 'backups', 'format', { id: it.id }));
  } catch {
    // no answer: restore without the save-format warning
  }
  if (!fc || fc.match !== false) return { fc, matchFormat: false };
  const fix = fc.format === 'new' ? 'add -newsaveformat to' : 'remove -newsaveformat from';
  const ok = await askToConfirm(
    `⚠ Save format doesn’t match\n\n${fc.text}\n\nRestore it and ${fix} the launch options so ` +
      `they fit this world? (The current server.env is kept in config-backups/.)`,
    { ok: 'Restore and change the launch options', cancel: 'Don’t restore' },
  );
  return ok ? { fc, matchFormat: true } : null;
}
/**
 * The question before a restore: what it puts back, the save format, and where the current world goes.
 * @param {BackupItem} it
 * @param {{ fc: FormatCheck | null, matchFormat: boolean }} format
 * @param {boolean} running
 * @returns {string}
 */
function restoreQuestion(it, { fc, matchFormat }, running) {
  const what =
    it.scope === 'full'
      ? 'the world, player profiles, tribes and mod data'
      : 'the world only (players and tribes stay as they are now)';
  let msg = `Restore the ${formatDateTime(it.time)} backup?\n\nThis puts back ${what}.\n`;
  if (matchFormat)
    msg +=
      `The launch options will be changed to ${fc?.format === 'new' ? 'include' : 'leave out'} ` +
      `-newsaveformat to fit this world.\n`;
  else if (fc && fc.text) msg += `\n${fc.text}\n`;
  msg += running ? '\nThe server will warn players, save, and stop first. ' : '\n';
  return (
    msg +
    `Your current world is moved to saves-set-aside/ (nothing is deleted) and listed under “Undo ` +
    `points”, so you can go back.`
  );
}
/**
 * {warnMinutes, startAfter} for a restore, or null when cancelled.
 * @param {boolean} running
 * @returns {Promise<{ warnMinutes: number, startAfter: boolean } | null>}
 */
async function askRestoreOptions(running) {
  if (!running)
    return {
      warnMinutes: 0,
      startAfter: await askToConfirm('Start the server after restoring?', {
        ok: 'Start it',
        cancel: 'Leave it stopped',
      }),
    };
  const warnMinutes = await askWarnMinutes();
  if (warnMinutes === null) return null;
  const startAfter = await askToConfirm('Start the server again after restoring?', {
    ok: 'Start it again',
    cancel: 'Leave it stopped',
  });
  return { warnMinutes, startAfter };
}
/* ---------- import a world into this server (Backups page) ---------- */
const importState = { open: false, src: '', mods: false };
/** @returns {Html} */
function importSectionHtml() {
  const busy = isServerBusy(),
    mp = loadedBackups().current.map;
  const h = html`<h2>Import a world <span class="help">Bring in a world from another server, any server’s backup, or an old install in Archive/.</span></h2>`;
  if (!importState.open)
    return html`${h}<div class="toolbar"><button type="button" class="btn" id="imOpen" ${busy ? 'disabled' : ''}>Import a world…</button><span class="help">Only worlds for ${mp} can go into this server.</span></div>`;
  if (worldsError())
    return html`${h}<div class="note warn">Couldn’t look for worlds: ${worldsError()}</div><div class="toolbar"><button type="button" class="btn" id="imRetry">Try again</button></div>`;
  if (!worldsListedFor(state.server)) return html`${h}<div class="empty py-16">Looking for worlds…</div>`;
  return html`${h}${importFormHtml(mp, busy)}`;
}
/**
 * Pick a world for map MP, see what it holds, choose its mods, and Import.
 * @param {string} mp
 * @param {boolean} busy
 * @returns {Html}
 */
function importFormHtml(mp, busy) {
  const running = loadedBackups().state === 'running';
  const n = worldsList().filter((s) => s.map === mp).length,
    src = findWorld(importState.src);
  const found = n ? `${n} world${n == 1 ? '' : 's'} for ${mp} found.` : `No other worlds for ${mp} found.`;
  let h = html`<div class="row"><div><div class="lab">World</div><div class="help">${found}</div></div><div class="ctl nwctl">${worldSelectHtml('imSrc', importState.src, mp)}</div><div></div></div>`;
  if (src) h = html`${h}<div class="note">${worldInfoHtml(src)}</div>${importModsRowHtml(src)}`;
  return html`${h}<div class="toolbar"><button type="button" class="btn primary" id="imGo" ${!src || busy ? 'disabled' : ''}>Import</button><button type="button" class="btn" id="imClose">Cancel</button>\n    <span class="help">${running ? 'The server warns players, saves and stops first. ' : ''}Your current world is moved to <code>saves-set-aside/</code> first (an undo point), never deleted.</span></div>`;
}
/**
 * @param {World} src
 * @returns {Html}
 */
function importModsRowHtml(src) {
  if (!src.mods?.length) return html``;
  return html`<div class="row"><div><div class="lab">Mods</div><div class="help">The mods this world was played with: ${src.mods.join(', ')}. Items, dinos and structures from mods this server doesn’t load disappear when the world loads.</div></div><div class="ctl"><label class="sw"><input type="checkbox" id="imMods" ${importState.mods ? 'checked' : ''}><span></span></label><span class="help">Use this mod list</span></div><div></div></div>`;
}
function wireImportSection() {
  listen('#imOpen', 'click', openImportSection);
  listen('#imRetry', 'click', () => {
    rerenderBackupsPage();
    loadWorlds(state.server, rerenderBackupsPage);
  });
  listen('#imClose', 'click', () => {
    importState.open = false;
    rerenderBackupsPage();
  });
  listen('#imSrc', 'change', (s) => {
    importState.src = s.value;
    importState.mods = false;
    rerenderBackupsPage();
  });
  listen('#imMods', 'change', (m) => {
    importState.mods = m.checked;
  });
  listen('#imGo', 'click', () => importWorld());
}
function rerenderBackupsPage() {
  if (state.cat === BACKUPS_PAGE) {
    const y = $must('#main').scrollTop;
    setHtml($must('#main'), backupsPageHtml());
    wireBackupsPage();
    $must('#main').scrollTop = y;
  }
}
async function importWorld() {
  const src = findWorld(importState.src);
  if (!src) return;
  const running = loadedBackups().state === 'running';
  if (
    changedFiles().length &&
    !(await askToConfirm(
      'You have unsaved changes in the editor. The import may change server.env (launch options, mods). Save or discard your changes first.\n\nContinue anyway (your unsaved changes will be lost)?',
    ))
  )
    return;
  if (!(await askToConfirm(importQuestion(src, running)))) return;
  const body = { source: src.id, warnMinutes: 0, startAfter: false, copyMods: importState.mods };
  if (running) {
    const warnMinutes = await askWarnMinutes();
    if (warnMinutes === null) return;
    body.warnMinutes = warnMinutes;
  }
  body.startAfter = await askToConfirm('Start the server after importing?', {
    ok: 'Start it',
    cancel: 'Leave it stopped',
  });
  try {
    const sid = openServerId();
    const j = await apiPost(apiPath('servers', sid, 'import'), body);
    watchJob(sid, j.job);
    importState.open = false;
    forgetWorlds();
    if ($must('#logPanel').hidden) openServerLog();
    toast('Importing… follow along in the Server log.');
    refreshServerStatus();
    rerenderBackupsPage();
  } catch (err) {
    toast(errorMessage(err), true);
  }
}
/**
 * @param {World} src
 * @param {boolean} running
 * @returns {string}
 */
function importQuestion(src, running) {
  const name = state.servers.find((x) => x.id === state.server)?.name || state.server;
  let msg =
    `Import “${src.label}” into ${name}?\n\nThis world replaces the current ` +
    `one: ${src.full ? 'the world, player profiles, tribes and mod data' : 'the world only (players and tribes stay as they are now)'}` +
    `.\n`;
  msg += running ? '\nThe server will warn players, save, and stop first. ' : '\n';
  msg +=
    'Your current world is moved to saves-set-aside/ (nothing is deleted) and listed under “Undo points”, so you can go back.';
  if (src.format === 'new' || src.format === 'classic')
    msg += `\n\nThis world uses the ${saveFormatLabel(src.format)}; the launch options are set to match.`;
  return msg;
}

/**
 * Another server was opened: drop what this page showed for the last one.
 * @param {string} id
 */
function forgetBackupsOfOtherServer(id) {
  if (backupsState.srv !== id) {
    backupsState.srv = id;
    backupsState.data = null;
    backupsState.showAll = {};
  }
}

/** Register this module's page. Called once by startup.js. */
export function initBackups() {
  registerPage({
    name: BACKUPS_PAGE,
    icon: 'archive',
    serverOpened: forgetBackupsOfOtherServer,
    group: 'server',
    order: 4,
    available: () => state.mode === 'api' && state.server,
    html: backupsPageHtml,
    wire: wireBackupsPage,
    badge: () =>
      html`<span class="n">${backupsState.data ? backupsState.data.items.filter((i) => i.kind === 'backup').length : ''}</span>`,
    headerButton: ['#btnBackups', 'Backups'],
  });
}
