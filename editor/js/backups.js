/* ---------- backups ---------- */

import { html, joinHtml, setHtml } from './html.js';
import { $, BACKUPS_PAGE, REMOVE_PAGE, state } from './state.js';
import { goToPage } from './components.js';
import { registerPage, renderNav } from './pages.js';
import { apiGet, apiPath, apiPost } from './api.js';
import { changedFiles, toast } from './settings-pages.js';
import { loadServer, refreshServerStatus } from './server-api.js';
import { openServerLog } from './server-log.js';
export const backupsState = { srv: null, data: null, err: null, showAll: {}, busy: false };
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
function formatBackupSize(n) {
  return n >= 1e9
    ? (n / 1e9).toFixed(1) + ' GB'
    : n >= 1e6
      ? (n / 1e6).toFixed(1) + ' MB'
      : Math.max(1, Math.round(n / 1e3)) + ' KB';
}
function formatBackupTime(t) {
  return new Date(t * 1000).toLocaleString([], {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}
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
function isServerBusy() {
  const s = state.servers.find((x) => x.id === state.server);
  return !!s?.job?.running;
}
export async function loadBackups() {
  const srv = state.server;
  try {
    const j = await apiGet(apiPath('servers', srv, 'backups'));
    if (srv !== state.server) return;
    backupsState.data = j;
    backupsState.err = null;
  } catch (err) {
    if (srv !== state.server) return;
    backupsState.err = err.message;
  }
  if (state.cat === BACKUPS_PAGE) {
    setHtml($('#main'), backupsPageHtml());
    wireBackupsPage();
  }
  renderNav();
}
function backupsTableHtml(kind) {
  const all = backupsState.data.items.filter((i) => i.kind === kind),
    LIM = 8;
  const rows = backupsState.showAll[kind] ? all : all.slice(0, LIM);
  let h = html`<table class="bk"><thead><tr><th>When</th><th class="w">What</th><th>Size</th><th></th></tr></thead><tbody>`;
  for (const it of rows) {
    const i = backupsState.data.items.indexOf(it);
    h = html`${h}<tr class="${it.restorable ? '' : 'no'}"><td><div class="when">${formatBackupTime(it.time)}</div><div class="ago">${formatTimeAgo(it.time)}</div></td>\n      <td class="w">${it.note}<div class="nm">${it.name}</div></td><td class="sz">${formatBackupSize(it.size)}</td>\n      <td class="a"><a class="btn small" href="${apiPath('servers', state.server, 'backups', 'download', { id: it.id })}" download title="Download a copy to this device">Download</a>\n      ${it.restorable ? html`<button class="btn small" data-restore="${i}">Restore</button>` : ''}${kind === 'aside' ? html` <button class="btn small danger" data-bkdel="${i}" title="Permanently delete this undo point">Delete</button>` : ''}</td></tr>`;
  }
  h = html`${h}</tbody></table>`;
  if (all.length > LIM)
    h = html`${h}<div class="toolbar"><button class="btn small" data-more="${kind}">${backupsState.showAll[kind] ? 'Show fewer' : `Show all ${all.length}`}</button></div>`;
  return h;
}
function backupsPageHtml() {
  if (backupsState.err && !backupsState.data)
    return html`<div class="note warn">Couldn’t load backups: ${backupsState.err}</div><div class="toolbar"><button class="btn" id="bkReload">Try again</button></div>`;
  if (!backupsState.data) return html`<div class="empty">Loading backups…</div>`;
  const d = backupsState.data,
    c = d.current,
    running = d.state === 'running',
    busy = isServerBusy();
  let h = html`<h2 style="margin-top:4px">Current world</h2><div class="cur">`;
  h = html`${h}${
    c.exists
      ? html`<b>${c.file}</b><span>last saved ${formatBackupTime(c.time)} <span class="help">(${formatTimeAgo(c.time)})</span></span><span class="help">${formatBackupSize(c.size)}</span>`
      : html`<b>No saved world yet</b><span class="help">${c.file} appears after the server’s first save.</span>`
  }`;
  h = html`${h}<span style="flex:1"></span><span class="chip ${running ? 'run' : 'off'}">${running ? 'Running' : 'Stopped'}</span></div>`;
  for (const w of c.warnings) h = html`${h}<div class="note warn">${w}</div>`;
  h = html`${h}<div class="toolbar"><button class="btn primary" id="bkNow" ${busy || !c.exists ? 'disabled' : ''}>Back up now</button>\n    <span class="help">${running ? 'Saves the world first (players keep playing), then writes a backup.' : 'Writes a backup of the saved world.'}</span>\n    <span style="flex:1"></span><button class="btn small" id="bkImportJump" ${busy ? 'disabled' : ''}>Import a world…</button><button class="btn small" id="bkReload">Refresh</button></div>`;
  if (busy)
    h = html`${h}<div class="note">The server is busy (${state.servers.find((x) => x.id === state.server)?.job?.action || 'working'}). Restore is available again when it finishes. Follow along in the Server log.</div>`;
  for (const [kind, title, help] of BK_SECTIONS) {
    const n = d.items.filter((i) => i.kind === kind).length;
    if (!n && kind !== 'backup') continue;
    h = html`${h}<h2>${title} <span class="help">${help}</span></h2>`;
    if (kind === 'aside' && n > 1) {
      const old = d.items.filter((i) => i.kind === 'aside').slice(1),
        tot = old.reduce((a, i) => a + i.size, 0);
      h = html`${h}<div class="toolbar"><button class="btn small danger" id="bkDelOld" ${busy ? 'disabled' : ''}>Delete older undo points…</button><span class="help">Keeps the newest one; frees ${formatBackupSize(tot)}.</span></div>`;
    }
    h = html`${h}${n ? backupsTableHtml(kind) : html`<div class="empty" style="padding:16px 0">No backups yet.</div>`}`;
  }
  h = html`${h}${importSectionHtml()}`;
  h = html`${h}<div class="note" style="margin-top:18px">A restore never deletes anything: the current world is moved to <code>saves-set-aside/</code> in the server folder and shows up above under <b>Undo points</b>, where it stays until you delete it. Backups live in <code>data/backup/</code>; arkmanager removes the oldest ones when they pass <code>MAX_BACKUP_SIZE_MB</code> in compose.yaml.</div>`;
  h = html`${h}<div class="toolbar" style="margin-top:22px"><button class="btn small danger" id="bkRemove">Remove this server…</button><span class="help">Takes it out of the manager and moves its folder to Archive/. Nothing is deleted.</span></div>`;
  return h;
}
function wireBackupsPage() {
  if (!backupsState.data && !backupsState.err) {
    loadBackups();
    return;
  }
  const r = $('#bkReload');
  if (r)
    r.onclick = () => {
      backupsState.data = null;
      setHtml($('#main'), backupsPageHtml());
      loadBackups();
    };
  if (!backupsState.data) return;
  $('#bkNow').onclick = createBackup;
  document.querySelectorAll('[data-more]').forEach(
    (b) =>
      (b.onclick = () => {
        backupsState.showAll[b.dataset.more] = !backupsState.showAll[b.dataset.more];
        setHtml($('#main'), backupsPageHtml());
        wireBackupsPage();
      }),
  );
  document.querySelectorAll('[data-restore]').forEach((b) => {
    b.disabled = isServerBusy();
    b.onclick = () => restoreBackup(backupsState.data.items[b.dataset.restore]);
  });
  document.querySelectorAll('[data-bkdel]').forEach((b) => {
    b.disabled = isServerBusy();
    b.onclick = () => {
      const it = backupsState.data.items[b.dataset.bkdel];
      deleteBackups(
        [it],
        `Delete the undo point from ${formatBackupTime(it.time)} (${formatBackupSize(it.size)})?\n\nThis ` +
          `permanently deletes the world${it.scope === 'full' ? ' and player files' : ''} that a restore ` +
          `or import set aside then. It can't be undone.\n\nYour current world and your backups aren't ` +
          `touched.`,
      );
    };
  });
  const dob = $('#bkDelOld');
  if (dob)
    dob.onclick = () => {
      const all = backupsState.data.items.filter((i) => i.kind === 'aside'),
        old = all.slice(1),
        tot = old.reduce((a, i) => a + i.size, 0);
      deleteBackups(
        old,
        `Delete ${old.length} older undo point${old.length === 1 ? '' : 's'} (${formatBackupSize(tot)}` +
          `)?\n\nThe newest one, from ${formatBackupTime(all[0].time)}, is kept. The others are ` +
          `permanently deleted. It can't be undone.\n\nYour current world and your backups aren't touched.`,
      );
    };
  wireImportSection();
  const ij = $('#bkImportJump');
  if (ij)
    ij.onclick = () => {
      if (!importState.open) {
        importState.open = true;
        importState.src = '';
        importState.mods = false;
        rerenderBackupsPage();
        if (!worldsState.list || worldsState.exclude !== state.server) loadWorlds(state.server, rerenderBackupsPage);
      }
      const h = [...document.querySelectorAll('#main h2')].find((x) => x.textContent.startsWith('Import a world'));
      if (h) h.scrollIntoView({ behavior: 'smooth', block: 'start' });
    };
  const rm = $('#bkRemove');
  if (rm) rm.onclick = () => goToPage(REMOVE_PAGE);
}
async function deleteBackups(items, msg) {
  if (!confirm(msg)) return;
  try {
    const j = await apiPost(apiPath('servers', state.server, 'backups', 'delete'), { ids: items.map((i) => i.id) });
    toast(
      `Deleted ${j.deleted.length} undo point${j.deleted.length === 1 ? '' : 's'}, freed ${formatBackupSize(j.freed)}.`,
    );
  } catch (err) {
    toast(err.message, true);
  }
  backupsState.data = null;
  setHtml($('#main'), backupsPageHtml());
  loadBackups();
}
async function createBackup() {
  try {
    const j = await apiPost(apiPath('servers', state.server, 'backups', 'create'));
    state._watch = state.server + j.job.started;
    toast(backupsState.data.state === 'running' ? 'Saving the world, then backing up…' : 'Backing up…');
    refreshServerStatus();
    setHtml($('#main'), backupsPageHtml());
    wireBackupsPage();
  } catch (err) {
    toast(err.message, true);
  }
}
async function restoreBackup(it) {
  const when = formatBackupTime(it.time),
    running = backupsState.data.state === 'running';
  if (it.scope === 'settings') {
    if (changedFiles().length && !confirm('You have unsaved changes in the editor. They will be lost. Continue?'))
      return;
    if (
      !confirm(
        `Restore settings from ${when}?\n\nReplaces: ${it.note}\nThe current files are kept in ` +
          `config-backups/ first.\n\n` +
          (running
            ? 'The server keeps running; the restored settings apply the next time it starts (use Restart).'
            : 'They apply the next time the server starts.'),
      )
    )
      return;
    try {
      const j = await apiPost(apiPath('servers', state.server, 'backups', 'restore'), { id: it.id });
      toast(`Restored ${j.settings.restored.join(', ')}. Previous versions: ${j.settings.previous}.`);
      await loadServer(state.server);
      loadBackups();
    } catch (err) {
      toast(err.message, true);
    }
    return;
  }
  // Does the backup's world fit the launch options? (-newsaveformat worlds only load with -newsaveformat)
  let fc = null,
    matchFormat = false;
  try {
    toast('Checking the backup’s save format…');
    fc = await apiGet(apiPath('servers', state.server, 'backups', 'format', { id: it.id }));
  } catch {
    // no answer: restore without the save-format warning
  }
  if (fc && fc.match === false) {
    const fix = fc.format === 'new' ? 'add -newsaveformat to' : 'remove -newsaveformat from';
    if (
      !confirm(
        `⚠ Save format doesn’t match\n\n${fc.text}\n\nOK = restore it and ${fix} the launch options so ` +
          `they fit this world (the current server.env is kept in config-backups/)\nCancel = don’t restore`,
      )
    )
      return;
    matchFormat = true;
  }
  const what =
    it.scope === 'full'
      ? 'the world, player profiles, tribes and mod data'
      : 'the world only (players and tribes stay as they are now)';
  let msg = `Restore the ${when} backup?\n\nThis puts back ${what}.\n`;
  if (matchFormat)
    msg +=
      `The launch options will be changed to ${fc.format === 'new' ? 'include' : 'leave out'} ` +
      `-newsaveformat to fit this world.\n`;
  else if (fc && fc.text) msg += `\n${fc.text}\n`;
  msg += running ? '\nThe server will warn players, save, and stop first. ' : '\n';
  msg +=
    `Your current world is moved to saves-set-aside/ (nothing is deleted) and listed under “Undo ` +
    `points”, so you can go back.`;
  if (!confirm(msg)) return;
  const body = { id: it.id, warnMinutes: 0, startAfter: false, matchFormat };
  if (running) {
    const w = prompt('Warn players how many minutes before shutting down? (0 = no warning)', '5');
    if (w === null) return;
    body.warnMinutes = Math.max(0, parseInt(w, 10) || 0);
    body.startAfter = confirm(
      'Start the server again after restoring?\n\nOK = start it again\nCancel = leave it stopped',
    );
  } else body.startAfter = confirm('Start the server after restoring?\n\nOK = start it\nCancel = leave it stopped');
  try {
    const j = await apiPost(apiPath('servers', state.server, 'backups', 'restore'), body);
    state._watch = state.server + j.job.started;
    if ($('#logPanel').hidden) openServerLog();
    toast(
      running
        ? 'Restoring: the server warns players, saves and stops first. Follow along in the Server log.'
        : 'Restoring… follow along in the Server log.',
    );
    refreshServerStatus();
    setHtml($('#main'), backupsPageHtml());
    wireBackupsPage();
  } catch (err) {
    toast(err.message, true);
  }
}
/* ---------- worlds to import (shared by the wizard and the Backups page) ---------- */
export const worldsState = { list: null, err: null, loading: null, exclude: undefined, waiters: [] };
export async function loadWorlds(exclude, then) {
  if (then) worldsState.waiters.push(then);
  if (worldsState.loading !== null && worldsState.loading === (exclude || '')) return; // the same list is already on its way
  const key = exclude || '';
  worldsState.loading = key;
  worldsState.err = null;
  let list = null,
    err = null;
  try {
    list = (await apiGet(apiPath('worlds', { exclude: exclude || null }))).sources;
  } catch (e) {
    err = e.message;
  }
  if (worldsState.loading !== key) return; // a newer request replaced this one
  worldsState.list = list;
  worldsState.err = err;
  worldsState.exclude = exclude;
  worldsState.loading = null;
  const w = worldsState.waiters;
  worldsState.waiters = [];
  w.forEach((f) => f());
}
function saveFormatLabel(f) {
  return f === 'new' ? 'new save format (-newsaveformat)' : f === 'classic' ? 'classic save format' : '';
}
export function worldInfoHtml(src) {
  if (!src) return html``;
  const bits = [html`Map <b>${src.map}</b>`];
  if (src.time) bits.push('saved ' + formatBackupTime(src.time));
  if (src.size) bits.push(formatBackupSize(src.size));
  if (src.players != null)
    bits.push(`${src.players} player${src.players == 1 ? '' : 's'}, ${src.tribes} tribe${src.tribes == 1 ? '' : 's'}`);
  if (!src.full) bits.push(html`<b>world only</b>: no players or tribes in it`);
  if (saveFormatLabel(src.format)) bits.push(saveFormatLabel(src.format));
  bits.push(src.mods?.length ? `${src.mods.length} mod${src.mods.length == 1 ? '' : 's'}` : 'no mods');
  return joinHtml(bits, ' · ');
}
export function worldSelectHtml(id, value, map) {
  // map: only worlds for this map can be picked (others shown, disabled)
  if (!worldsState.list) return html``;
  const groups = {};
  for (const s of worldsState.list) (groups[s.group] = groups[s.group] || []).push(s);
  let h = html`<select class="btn" id="${id}"><option value="">Choose a world…</option>`;
  for (const [g, items] of Object.entries(groups)) {
    h = html`${h}<optgroup label="${g}">`;
    for (const s of items) {
      const off = map && s.map !== map;
      h = html`${h}<option value="${s.id}" ${s.id === value ? 'selected' : ''} ${off ? 'disabled' : ''}>${s.label}${map && !off ? '' : ` (${s.map})`}</option>`;
    }
    h = html`${h}</optgroup>`;
  }
  return html`${h}</select>`;
}
export const findWorld = (id) => (worldsState.list || []).find((s) => s.id === id);

/* ---------- import a world into this server (Backups page) ---------- */
const importState = { open: false, src: '', mods: false };
function importSectionHtml() {
  const running = backupsState.data.state === 'running',
    busy = isServerBusy(),
    mp = backupsState.data.current.map;
  let h = html`<h2>Import a world <span class="help">Bring in a world from another server, any server’s backup, or an old install in Archive/.</span></h2>`;
  if (!importState.open)
    return html`${h}<div class="toolbar"><button class="btn" id="imOpen" ${busy ? 'disabled' : ''}>Import a world…</button><span class="help">Only worlds for ${mp} can go into this server.</span></div>`;
  if (worldsState.err)
    return html`${h}<div class="note warn">Couldn’t look for worlds: ${worldsState.err}</div><div class="toolbar"><button class="btn" id="imRetry">Try again</button></div>`;
  if (!worldsState.list || worldsState.exclude !== state.server)
    return html`${h}<div class="empty" style="padding:16px 0">Looking for worlds…</div>`;
  const n = worldsState.list.filter((s) => s.map === mp).length,
    src = findWorld(importState.src);
  const found = n ? `${n} world${n == 1 ? '' : 's'} for ${mp} found.` : `No other worlds for ${mp} found.`;
  h = html`${h}<div class="row"><div><div class="lab">World</div><div class="help">${found}</div></div><div class="ctl nwctl">${worldSelectHtml('imSrc', importState.src, mp)}</div><div></div></div>`;
  if (src) {
    h = html`${h}<div class="note">${worldInfoHtml(src)}</div>`;
    if (src.mods?.length)
      h = html`${h}<div class="row"><div><div class="lab">Mods</div><div class="help">The mods this world was played with: ${src.mods.join(', ')}. Items, dinos and structures from mods this server doesn’t load disappear when the world loads.</div></div><div class="ctl"><label class="sw"><input type="checkbox" id="imMods" ${importState.mods ? 'checked' : ''}><span></span></label><span class="help">Use this mod list</span></div><div></div></div>`;
  }
  h = html`${h}<div class="toolbar"><button class="btn primary" id="imGo" ${!src || busy ? 'disabled' : ''}>Import</button><button class="btn" id="imClose">Cancel</button>\n    <span class="help">${running ? 'The server warns players, saves and stops first. ' : ''}Your current world is moved to <code>saves-set-aside/</code> first (an undo point), never deleted.</span></div>`;
  return h;
}
function wireImportSection() {
  const o = $('#imOpen');
  if (o)
    o.onclick = () => {
      importState.open = true;
      importState.src = '';
      importState.mods = false;
      rerenderBackupsPage();
      if (!worldsState.list || worldsState.exclude !== state.server) loadWorlds(state.server, rerenderBackupsPage);
    };
  const r = $('#imRetry');
  if (r)
    r.onclick = () => {
      rerenderBackupsPage();
      loadWorlds(state.server, rerenderBackupsPage);
    };
  const c = $('#imClose');
  if (c)
    c.onclick = () => {
      importState.open = false;
      rerenderBackupsPage();
    };
  const s = $('#imSrc');
  if (s)
    s.onchange = () => {
      importState.src = s.value;
      importState.mods = false;
      rerenderBackupsPage();
    };
  const m = $('#imMods');
  if (m)
    m.onchange = () => {
      importState.mods = m.checked;
    };
  const g = $('#imGo');
  if (g) g.onclick = importWorld;
}
function rerenderBackupsPage() {
  if (state.cat === BACKUPS_PAGE) {
    const y = $('#main').scrollTop;
    setHtml($('#main'), backupsPageHtml());
    wireBackupsPage();
    $('#main').scrollTop = y;
  }
}
async function importWorld() {
  const src = findWorld(importState.src);
  if (!src) return;
  const running = backupsState.data.state === 'running',
    name = state.servers.find((x) => x.id === state.server)?.name || state.server;
  if (
    changedFiles().length &&
    !confirm(
      'You have unsaved changes in the editor. The import may change server.env (launch options, mods). Save or discard your changes first.\n\nContinue anyway (your unsaved changes will be lost)?',
    )
  )
    return;
  let msg =
    `Import “${src.label}” into ${name}?\n\nThis world replaces the current ` +
    `one: ${src.full ? 'the world, player profiles, tribes and mod data' : 'the world only (players and tribes stay as they are now)'}` +
    `.\n`;
  msg += running ? '\nThe server will warn players, save, and stop first. ' : '\n';
  msg +=
    'Your current world is moved to saves-set-aside/ (nothing is deleted) and listed under “Undo points”, so you can go back.';
  if (src.format === 'new' || src.format === 'classic')
    msg += `\n\nThis world uses the ${saveFormatLabel(src.format)}; the launch options are set to match.`;
  if (!confirm(msg)) return;
  const body = { source: src.id, warnMinutes: 0, startAfter: false, copyMods: importState.mods };
  if (running) {
    const w = prompt('Warn players how many minutes before shutting down? (0 = no warning)', '5');
    if (w === null) return;
    body.warnMinutes = Math.max(0, parseInt(w, 10) || 0);
  }
  body.startAfter = confirm('Start the server after importing?\n\nOK = start it\nCancel = leave it stopped');
  try {
    const j = await apiPost(apiPath('servers', state.server, 'import'), body);
    state._watch = state.server + j.job.started;
    importState.open = false;
    worldsState.list = null;
    if ($('#logPanel').hidden) openServerLog();
    toast('Importing… follow along in the Server log.');
    refreshServerStatus();
    rerenderBackupsPage();
  } catch (err) {
    toast(err.message, true);
  }
}

/** Register this module's page. Called once by startup.js. */
export function initBackups() {
  registerPage({
    name: BACKUPS_PAGE,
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
