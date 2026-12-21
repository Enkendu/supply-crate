/* ---------- server mode (when opened through ark-manager.py) ---------- */

import { html, setHtml } from './html.js';
import { EnvFile, IniFile } from './ini-files.js';
import {
  $,
  $must,
  BACKUPS_PAGE,
  DISCORD_PAGE,
  NEW_PAGE,
  state,
  openFile,
  openServerId,
  openServerName,
} from './state.js';
import { findPage, isPageIn, rememberedPage, render, tellPagesServerOpened } from './pages.js';
import { apiGet, apiPath, apiPost, apiPut, errorMessage, ApiError } from './api.js';
import { loadBackups } from './backups.js';
import { askToConfirm, askWarnMinutes } from './dialog.js';
import { leaveManagerPage, openDiscordPage } from './discord.js';
import { loadLaunchLine } from './launch-line.js';
import { openNewServerPage } from './new-server.js';
import { followServerLog, openServerLog } from './server-log.js';
import { setButtonText } from './icons.js';
import { alertJobFinished, getJobAlertReady } from './job-alert.js';
import { showLowDisk } from './disk-memory.js';
import { changedFiles, toast, updateSaveButton, updateTabTitle } from './settings-pages.js';

/** @import { CrashSigns, FileId, Job, ServerSummary } from './state.js' */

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
  showLowDisk(j.lowDisk);
  ['openDir', 'openFiles'].forEach((id) => ($must('#' + id).hidden = true));
  [
    'serverSel',
    'srvState',
    'btnPlayers',
    'btnPreset',
    'btnBackups',
    'btnLaunch',
    'btnLog',
    'btnSaveWorld',
    'btnStart',
    'btnStop',
    'btnRestart',
    'btnDiscord',
  ].forEach((id) => ($must('#' + id).hidden = false));
  $must('#btnDiscord').onclick = () => (state.cat === DISCORD_PAGE ? leaveManagerPage() : openDiscordPage());
  fillServerDropdown();
  $must('#serverSel').onchange = async (e) => {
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
  /** @type {string | null | undefined} */
  let pick = null;
  try {
    pick = localStorage.getItem('arkServer');
  } catch {
    // storage blocked (private window): start with the first server
  }
  if (!state.servers.some((s) => s.id === pick)) pick = state.servers[0]?.id;
  if (pick) {
    state.cat = rememberedPage() ?? state.cat; // loadServer keeps it if it is a page of a server
    $must('#serverSel').value = pick;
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
/** @type {{ base: Partial<Record<FileId, string>> }} */
const serverFiles = { base: {} };
/**
 * The job this page started last (server id + start time): its end is announced by refreshServerStatus.
 * @type {{ key: string | null }}
 */
const watchedJob = { key: null };
/**
 * Announce the end of job (just started on server sid) when the status shows it has finished.
 * @param {string} sid
 * @param {Job} job
 */
export function watchJob(sid, job) {
  watchedJob.key = sid + job.started;
  getJobAlertReady();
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
    $must('#where').textContent = id;
    if (!isPageIn(['advanced', 'settings', 'server'], state.cat) || findPage(state.cat)?.closesOnServer?.(id))
      state.cat = 'Administration';
    tellPagesServerOpened(id);
    render();
    refreshServerStatus();
    loadLaunchLine();
    followServerLog(id);
  } catch (err) {
    toast('Could not load server: ' + errorMessage(err), true);
  }
}
/**
 * Open this server again next time the page loads.
 * @param {string} id
 */
function rememberServer(id) {
  try {
    localStorage.setItem('arkServer', id);
  } catch {
    // storage blocked (private window): the choice just isn't remembered
  }
}
/**
 * The files and their bases as PUT servers/<id>/files takes them.
 * @typedef {{ files: Partial<Record<FileId, string>>, base: Partial<Record<FileId, string>>, allowSaveFormat?: boolean }} FilesBody
 */
/**
 * Send the files to the open server. When the manager refuses because the world needs -newsaveformat, ask, then
 * send them again allowing it.
 * @param {FilesBody} body
 * @returns {Promise<{ saved: string[], backup: string } | null>}  the manager's answer, or null when not saved
 */
async function putServerFiles(body) {
  const path = apiPath('servers', openServerId(), 'files');
  try {
    return await apiPut(path, body);
  } catch (err) {
    if (!(err instanceof ApiError) || err.code !== 'newsaveformat') throw err;
    const saveAnyway = await askToConfirm(
      `Warning: ${errorMessage(err)}\n\nIf you start the server like this it will fail to load the world and ` +
        `crash-loop (start.sh refuses to start it).\n\nSave anyway?`,
    );
    if (!saveAnyway) return null;
    body.allowSaveFormat = true;
    return apiPut(path, body);
  }
}
/**
 * Save the changed files to the open server (the manager backs up the old ones first).
 * @param {FileId[]} files
 * @returns {Promise<boolean>} whether they were saved
 */
export async function saveFilesToServer(files) {
  /** @type {[FileId, string][]} the files and the text sent */
  const sent = files.map((f) => [f, openFile(f).text()]);
  /** @type {FilesBody} */
  const body = { files: {}, base: {} };
  for (const [f, text] of sent) {
    body.files[f] = text;
    body.base[f] = serverFiles.base[f];
  }
  try {
    const j = await putServerFiles(body);
    if (!j) return false;
    for (const [f, text] of sent) {
      serverFiles.base[f] = text;
      openFile(f).orig = text;
    }
    updateSaveButton();
    render();
    if (files.includes('env')) loadLaunchLine();
    const running = state.servers.find((s) => s.id === state.server)?.state === 'running';
    toast(
      `Saved ${j.saved.join(', ')}. Previous versions: ${j.backup}.` +
        (running ? ' Click Restart to apply them.' : ' They apply next time the server starts.'),
    );
    return true;
  } catch (err) {
    toast('Save failed: ' + errorMessage(err), true);
    return false;
  }
}
/** @type {Record<string, string>} the status chip while each kind of job runs */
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
/** @type {Record<string, string>} each kind of job, as messages name it */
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
    showLowDisk(j.lowDisk);
  } catch {
    return;
  }
  const s = state.servers.find((x) => x.id === state.server),
    chip = $must('#srvState');
  if (!s) {
    chip.textContent = '—';
    chip.className = 'chip';
    return;
  }
  const look = s.job?.running ? busyChip(s.job) : idleChip(s);
  chip.textContent = look.text;
  chip.className = look.cls;
  if (look.title !== undefined) chip.title = look.title;
  updateTabTitle();
  updateActionButtons(s);
  updateRescueButtons(s);
  if (s.job && !s.job.running && watchedJob.key === s.id + s.job.started) {
    watchedJob.key = null;
    reportFinishedJob(s.job);
  }
}
/**
 * The look of the status chip: its text, class and (unless it keeps the old one) tooltip.
 * @typedef {{ text: string, cls: string, title?: string }} ChipLook
 */
/**
 * The status chip while a job runs (a plain job keeps the chip's tooltip).
 * @param {Job} job
 * @returns {ChipLook}
 */
function busyChip(job) {
  if (job.scheduled) return { text: 'Scheduled restart…', cls: 'chip busy', title: job.note || '' };
  if (job.guard) return { text: 'Crash guard stopping…', cls: 'chip bad', title: job.note || '' };
  return { text: JOB_CHIP_TEXT[job.action] || 'Working…', cls: 'chip busy' };
}
/**
 * The status chip when no job runs.
 * @param {ServerSummary} s
 * @returns {ChipLook}
 */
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
/**
 * Start, Stop and Restart: off while a job runs, when the server is already up (or down), or can't be.
 * @param {ServerSummary} s
 */
function updateActionButtons(s) {
  const busy = Boolean(s.job?.running),
    unk = s.state === 'unknown';
  const startBlocked = busy || (!unk && s.state === 'running') || !s.canStart;
  const stopBlocked = busy || (!unk && s.state !== 'running') || !s.canStop;
  $must('#btnStart').disabled = startBlocked;
  $must('#btnStop').disabled = stopBlocked;
  $must('#btnRestart').disabled = stopBlocked || !s.canStart;
}
/**
 * Force stop (shown only for a crash loop) and Save world (with its cool-down).
 * @param {ServerSummary} s
 */
function updateRescueButtons(s) {
  const busy = Boolean(s.job?.running);
  const fb = $must('#btnForce');
  fb.hidden = !s.canStop || !inCrashLoop(s);
  fb.disabled = busy;
  const sw = $must('#btnSaveWorld');
  sw.disabled = busy || (s.state !== 'unknown' && s.state !== 'running') || s.saveCooldown > 0;
  setButtonText(sw, s.saveCooldown > 0 && !busy ? `Save world (${s.saveCooldown}s)` : 'Save world');
}
/**
 * Whether Docker keeps restarting the server or the game keeps crashing.
 * @param {ServerSummary} s
 * @returns {boolean}
 */
function inCrashLoop(s) {
  return s.state === 'restarting' || (s.state === 'running' && Boolean(s.crash?.loop));
}
/**
 * A job this page started has ended: reload what it changed and say how it went.
 * @param {Job} job
 */
function reportFinishedJob(job) {
  const label = JOB_LABEL[job.action] || job.action;
  reloadAfterJob(job);
  loadLaunchLine();
  const tail = job.log.trim().split('\n').slice(-4).join('\n');
  alertJobFinished(`${openServerName()}: ${label} ${job.exitCode === 0 ? 'finished' : 'failed'}.`, job.exitCode === 0);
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
/**
 * Reload the backups list and the server's files where the ended job changed them.
 * @param {Job} job
 */
function reloadAfterJob(job) {
  if (['restore', 'backup', 'import'].includes(job.action) && state.cat === BACKUPS_PAGE) loadBackups();
  if (
    job.action === 'restore' &&
    /launch options matched/.test(job.note || '') &&
    job.exitCode === 0 &&
    !changedFiles().length
  )
    loadServer(openServerId()); // server.env changed
  if (job.action === 'import') reloadAfterImport(); // server.env may have changed
}
function reloadAfterImport() {
  const c = state.cat;
  loadServer(openServerId()).then(() => {
    if (c === NEW_PAGE && state.cat !== NEW_PAGE) {
      state.cat = NEW_PAGE;
      render();
    }
  });
}
/**
 * Why the server looks stuck in a crash loop, in a sentence or two.
 * @param {ServerSummary} s
 * @returns {string}
 */
function describeCrashLoop(s) {
  /** @type {Partial<CrashSigns>} */
  const c = s.crash || {},
    r = [];
  if (s.state === 'restarting') r.push('Docker keeps restarting the container.');
  if (c.crashes) r.push(`The game crashed ${c.crashes} time${c.crashes > 1 ? 's' : ''} in the last 20 minutes.`);
  else if ((c.runs ?? 0) >= 3 && !c.since) r.push(`The game has started ${c.runs} times in the last 20 minutes.`);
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
  const ls = s.crash?.lastSave;
  let last = 'No saved world found.';
  if (ls) {
    const ago = Math.round((Date.now() / 1000 - ls) / 60);
    last =
      `Last save: ${new Date(ls * 1000).toLocaleString()} (${ago < 120 ? ago + ' min' : Math.round(ago / 60) + ' h'}` +
      ` ago). Anything since then is lost.`;
  }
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
/** @type {Record<string, string>} what the page says when a job starts (other jobs: a stop's message) */
const ACTION_STARTED = {
  start: 'Starting. First boot after an update can take 5–15 minutes.',
  save: 'Saving the world… players can keep playing.',
  forcestop: 'Force stopping (no save)…',
};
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
    const sid = openServerId();
    const j = await apiPost(apiPath('servers', sid, action), body);
    watchJob(sid, j.job);
    if ($must('#logPanel').hidden && action !== 'save') openServerLog();
    toast(ACTION_STARTED[action] || 'Working… the server warns players, saves, then shuts down cleanly.');
    refreshServerStatus();
  } catch (err) {
    toast(errorMessage(err), true);
  }
}
/**
 * Before a start or restart, offer to save unsaved changes so the server uses them.
 * @param {string} action
 */
async function offerToSaveFirst(action) {
  if (!changedFiles().length || ['save', 'forcestop', 'stop'].includes(action)) return;
  if (await askToConfirm('You have unsaved changes. Save them first so the server uses them?'))
    await saveFilesToServer(changedFiles());
}
/**
 * The request body for ACTION: a stop or restart asks how many minutes to warn players (null: cancelled).
 * @param {string} action
 * @returns {Promise<{ warnMinutes?: number } | null>}
 */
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
