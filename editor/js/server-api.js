/* ---------- server mode (when opened through ark-manager.py) ---------- */

import { html, setHtml } from './html.js';
import { EnvFile, IniFile } from './ini-files.js';
import { $, BACKUPS_PAGE, DISCORD_PAGE, NEW_PAGE, state } from './state.js';
import { findPage, isPageIn, render, tellPagesServerOpened } from './pages.js';
import { apiGet, apiPath, apiPost, apiPut } from './api.js';
import { loadBackups } from './backups.js';
import { askToConfirm, askWarnMinutes } from './dialog.js';
import { leaveManagerPage, openDiscordPage } from './discord.js';
import { loadLaunchLine } from './launch-line.js';
import { openNewServerPage } from './new-server.js';
import { followServerLog, openServerLog } from './server-log.js';
import { changedFiles, toast, updateSaveButton } from './settings-pages.js';

/** @import { FileId, Job } from './state.js' */

/**
 * Opened through the manager: list the servers, show the server buttons and open the last server
 * (or the New server page when there is none). Called once by startup.js.
 * @returns {Promise<boolean>}  false when the manager doesn't answer (the page was opened as a file)
 */
export async function initServerMode() {
  let j;
  try {
    j = await apiGet(apiPath('servers'));
  } catch {
    return false;
  }
  state.mode = 'api';
  state.servers = j.servers;
  ['openDir', 'openFiles'].forEach((id) => ($('#' + id).hidden = true));
  [
    'serverSel',
    'srvState',
    'btnPlayers',
    'btnBackups',
    'btnLaunch',
    'btnLog',
    'btnSaveWorld',
    'btnStart',
    'btnStop',
    'btnRestart',
    'btnDiscord',
  ].forEach((id) => ($('#' + id).hidden = false));
  $('#btnDiscord').onclick = () => (state.cat === DISCORD_PAGE ? leaveManagerPage() : openDiscordPage());
  fillServerDropdown();
  $('#serverSel').onchange = async (e) => {
    const sel = /** @type {HTMLSelectElement} */ (e.target);
    if (sel.value === '__new') return openNewServerPage();
    if (changedFiles().length && !(await askToConfirm('Discard unsaved changes?'))) {
      fillServerDropdown();
      return;
    }
    await loadServer(sel.value);
  };
  if (!j.docker)
    toast(
      'Docker isn’t reachable by the manager, so server status is unknown. Run it as a user in the docker group.',
      true,
    );
  let pick = null;
  try {
    pick = localStorage.getItem('arkServer');
  } catch {
    // storage blocked (private window): start with the first server
  }
  if (!state.servers.some((s) => s.id === pick)) pick = state.servers[0]?.id;
  if (pick) {
    $('#serverSel').value = pick;
    await loadServer(pick);
  } else {
    state.cat = NEW_PAGE;
    render();
  }
  setInterval(refreshServerStatus, 5000);
  refreshServerStatus();
  return true;
}
/** The open server's files as the manager last sent or saved them: saving sends them along, so the manager can
    tell when a file was changed somewhere else in the meantime. */
const serverFiles = { base: {} };
/** The job this page started last (server id + start time): its end is announced by refreshServerStatus. */
const watchedJob = { key: null };
/**
 * Announce the end of job (just started on server sid) when the status shows it has finished.
 * @param {string} sid
 * @param {Job} job
 */
export function watchJob(sid, job) {
  watchedJob.key = sid + job.started;
}
/**
 * Open server id: read its INI files and server.env from the manager and show them.
 * @param {string} id
 * @returns {Promise<void>}
 */
export async function loadServer(id) {
  try {
    const j = await apiGet(apiPath('servers', id, 'files'));
    state.server = id;
    rememberServer(id);
    serverFiles.base = { ...j.files };
    state.names = j.names;
    state.warnings = j.warnings || [];
    state.G = new IniFile(j.files.G ?? '[ServerSettings]\n');
    state.M = new IniFile(j.files.M ?? '[/script/shootergame.shootergamemode]\n');
    state.env = j.files.env != null ? new EnvFile(j.files.env) : null;
    $('#where').textContent = id;
    if (!isPageIn(['advanced', 'settings', 'server'], state.cat) || findPage(state.cat)?.closesOnServer?.(id))
      state.cat = 'Administration';
    tellPagesServerOpened(id);
    render();
    refreshServerStatus();
    loadLaunchLine();
    followServerLog(id);
  } catch (err) {
    toast('Could not load server: ' + err.message, true);
  }
}
/** Open this server again next time the page loads. */
function rememberServer(id) {
  try {
    localStorage.setItem('arkServer', id);
  } catch {
    // storage blocked (private window): the choice just isn't remembered
  }
}
/**
 * Save the changed files to the open server (the manager backs up the old ones first).
 * @param {FileId[]} files
 * @returns {Promise<void>}
 */
export async function saveFilesToServer(files) {
  const body = { files: {}, base: {} };
  for (const f of files) {
    body.files[f] = state[f].text();
    body.base[f] = serverFiles.base[f];
  }
  try {
    let j;
    try {
      j = await apiPut(apiPath('servers', state.server, 'files'), body);
    } catch (err) {
      if (err.code !== 'newsaveformat') throw err;
      if (
        !(await askToConfirm(
          `Warning: ${err.message}\n\nIf you start the server like this it will fail to load the world and ` +
            `crash-loop (start.sh refuses to start it).\n\nSave anyway?`,
        ))
      )
        return;
      body.allowSaveFormat = true;
      j = await apiPut(apiPath('servers', state.server, 'files'), body);
    }
    for (const f of files) {
      serverFiles.base[f] = body.files[f];
      state[f].orig = body.files[f];
    }
    updateSaveButton();
    render();
    if (files.includes('env')) loadLaunchLine();
    const running = state.servers.find((s) => s.id === state.server)?.state === 'running';
    toast(
      `Saved ${j.saved.join(', ')}. Previous versions: ${j.backup}.` +
        (running ? ' Click Restart to apply them.' : ' They apply next time the server starts.'),
    );
  } catch (err) {
    toast('Save failed: ' + err.message, true);
  }
}
const JOB_CHIP_TEXT = {
  start: 'Starting…',
  stop: 'Stopping (saving)…',
  restart: 'Restarting…',
  save: 'Saving world…',
  forcestop: 'Force stopping…',
  restore: 'Restoring…',
  backup: 'Backing up…',
  import: 'Importing world…',
  remove: 'Removing…',
};
const JOB_LABEL = {
  start: 'Start',
  stop: 'Stop',
  restart: 'Restart',
  save: 'World save',
  forcestop: 'Force stop',
  restore: 'Restore',
  backup: 'Backup',
  import: 'World import',
};
/**
 * Ask the manager for every server's state and update the header (status, buttons, job messages).
 * @returns {Promise<void>}
 */
export async function refreshServerStatus() {
  if (state.mode !== 'api') return;
  try {
    const j = await apiGet(apiPath('servers'));
    state.servers = j.servers;
  } catch {
    return;
  }
  const s = state.servers.find((x) => x.id === state.server),
    chip = $('#srvState');
  if (!s) {
    chip.textContent = '—';
    chip.className = 'chip';
    return;
  }
  const look = s.job?.running ? busyChip(s.job) : idleChip(s);
  chip.textContent = look.text;
  chip.className = look.cls;
  if ('title' in look) chip.title = look.title;
  updateActionButtons(s);
  updateRescueButtons(s);
  if (s.job && !s.job.running && watchedJob.key === state.server + s.job.started) {
    watchedJob.key = null;
    reportFinishedJob(s.job);
  }
}
/** The status chip while a job runs (a plain job keeps the chip's tooltip). */
function busyChip(job) {
  if (job.scheduled) return { text: 'Scheduled restart…', cls: 'chip busy', title: job.note || '' };
  if (job.guard) return { text: 'Crash guard stopping…', cls: 'chip bad', title: job.note || '' };
  return { text: JOB_CHIP_TEXT[job.action] || 'Working…', cls: 'chip busy' };
}
/** The status chip when no job runs. */
function idleChip(s) {
  if (s.state === 'restarting')
    return {
      text: 'Restarting · crash loop?',
      cls: 'chip bad',
      title: 'Docker keeps restarting the container. ' + (s.status || ''),
    };
  if (s.state === 'running' && s.crash?.loop)
    return { text: 'Running · crash loop?', cls: 'chip bad', title: describeCrashLoop(s) };
  if (s.state === 'running') return { text: 'Running', cls: 'chip run', title: s.status };
  return { text: s.state === 'unknown' ? 'Status unknown' : 'Stopped', cls: 'chip off', title: s.status || s.state };
}
/** Start, Stop and Restart: off while a job runs, when the server is already up (or down), or can't be. */
function updateActionButtons(s) {
  const busy = Boolean(s.job?.running),
    unk = s.state === 'unknown';
  const startBlocked = busy || (!unk && s.state === 'running') || !s.canStart;
  const stopBlocked = busy || (!unk && s.state !== 'running') || !s.canStop;
  $('#btnStart').disabled = startBlocked;
  $('#btnStop').disabled = stopBlocked;
  $('#btnRestart').disabled = stopBlocked || !s.canStart;
}
/** Force stop (shown only for a crash loop) and Save world (with its cool-down). */
function updateRescueButtons(s) {
  const busy = Boolean(s.job?.running);
  const fb = $('#btnForce');
  fb.hidden = !s.canStop || !inCrashLoop(s);
  fb.disabled = busy;
  const sw = $('#btnSaveWorld');
  sw.disabled = busy || (s.state !== 'unknown' && s.state !== 'running') || s.saveCooldown > 0;
  sw.textContent = s.saveCooldown > 0 && !busy ? `Save world (${s.saveCooldown}s)` : 'Save world';
}
/** Whether Docker keeps restarting the server or the game keeps crashing. */
function inCrashLoop(s) {
  return s.state === 'restarting' || (s.state === 'running' && Boolean(s.crash?.loop));
}
/** A job this page started has ended: reload what it changed and say how it went. */
function reportFinishedJob(job) {
  const label = JOB_LABEL[job.action] || job.action;
  reloadAfterJob(job);
  loadLaunchLine();
  const tail = job.log.trim().split('\n').slice(-4).join('\n');
  if (job.exitCode === 0) {
    toast(
      `${label} finished.` + (job.action === 'save' || job.action === 'backup' ? '\n' + tail.split('\n').pop() : ''),
    );
    return;
  }
  toast(`${label} failed.\n${tail}`, true);
  if ((job.action === 'stop' || job.action === 'restart') && /RCON|--force/.test(job.log))
    confirmForceStop(`${label} couldn't talk to the server:\n${tail}`);
}
/** Reload the backups list and the server's files where the ended job changed them. */
function reloadAfterJob(job) {
  if (['restore', 'backup', 'import'].includes(job.action) && state.cat === BACKUPS_PAGE) loadBackups();
  if (
    job.action === 'restore' &&
    /launch options matched/.test(job.note || '') &&
    job.exitCode === 0 &&
    !changedFiles().length
  )
    loadServer(state.server); // server.env changed
  if (job.action === 'import') reloadAfterImport(); // server.env may have changed
}
function reloadAfterImport() {
  const c = state.cat;
  loadServer(state.server).then(() => {
    if (c === NEW_PAGE && state.cat !== NEW_PAGE) {
      state.cat = NEW_PAGE;
      render();
    }
  });
}
function describeCrashLoop(s) {
  const c = s.crash || {},
    r = [];
  if (s.state === 'restarting') r.push('Docker keeps restarting the container.');
  if (c.crashes) r.push(`The game crashed ${c.crashes} time${c.crashes > 1 ? 's' : ''} in the last 20 minutes.`);
  else if (c.runs >= 3 && !c.since) r.push(`The game has started ${c.runs} times in the last 20 minutes.`);
  if (c.failedLoad) r.push('ARK couldn’t load the world in the last 20 minutes (it wrote a FailedAndRestored.bak).');
  return r.join(' ');
}
/**
 * Ask before a force stop (no warning, no save), then run it.
 * @param {string} [reason]  why it is suggested (a crash loop when not given)
 */
export async function confirmForceStop(reason) {
  const s = state.servers.find((x) => x.id === state.server);
  if (!s) return;
  const ls = s.crash?.lastSave,
    ago = ls ? Math.round((Date.now() / 1000 - ls) / 60) : null;
  const last = ls
    ? `Last save: ${new Date(ls * 1000).toLocaleString()} (${ago < 120 ? ago + ' min' : Math.round(ago / 60) + ' h'}` +
      ` ago). Anything since then is lost.`
    : 'No saved world found.';
  const why = reason || describeCrashLoop(s) || '';
  if (
    !(await askToConfirm(
      `Force stop ${s.name}?\n\n${why ? why + '\n\n' : ''}No in-game warning and NO save. Use this ` +
        `when the server can’t answer RCON, for example when it is stuck in a crash loop. Otherwise use ` +
        `Stop.\n\n${last}`,
    ))
  )
    return;
  runServerAction('forcestop');
}
/**
 * Run start, stop, restart, save or forcestop on the open server (asking first where needed).
 * @param {string} action
 * @returns {Promise<void>}
 */
export async function runServerAction(action) {
  await offerToSaveFirst(action);
  const body = await actionBody(action);
  if (!body) return;
  try {
    const j = await apiPost(apiPath('servers', state.server, action), body);
    watchJob(state.server, j.job);
    if ($('#logPanel').hidden && action !== 'save') openServerLog();
    toast(
      {
        start: 'Starting. First boot after an update can take 5–15 minutes.',
        save: 'Saving the world… players can keep playing.',
        forcestop: 'Force stopping (no save)…',
      }[action] || 'Working… the server warns players, saves, then shuts down cleanly.',
    );
    refreshServerStatus();
  } catch (err) {
    toast(err.message, true);
  }
}
/** Before a start or restart, offer to save unsaved changes so the server uses them. */
async function offerToSaveFirst(action) {
  if (!changedFiles().length || ['save', 'forcestop', 'stop'].includes(action)) return;
  if (await askToConfirm('You have unsaved changes. Save them first so the server uses them?'))
    await saveFilesToServer(changedFiles());
}
/** The request body for ACTION: a stop or restart asks how many minutes to warn players (null: cancelled). */
async function actionBody(action) {
  if (action !== 'stop' && action !== 'restart') return {};
  const warnMinutes = await askWarnMinutes();
  return warnMinutes === null ? null : { warnMinutes };
}
/**
 * Fill the server dropdown and pick a server (the open one unless pick is given).
 * @param {string} [pick]
 */
export function fillServerDropdown(pick) {
  const sel = $('#serverSel');
  if (!sel) return;
  setHtml(
    sel,
    html`${state.servers.map((s) => html`<option value="${s.id}">${s.name}</option>`)}<option value="__new">＋ New server…</option>`,
  );
  sel.value = state.cat === NEW_PAGE ? '__new' : pick || state.server || state.servers[0]?.id || '__new';
}
