/* ---------- server mode (when opened through ark-manager.py) ---------- */

import { html, setHtml } from './html.js';
import { EnvFile, IniFile } from './ini-files.js';
import { $, BACKUPS_PAGE, DISCORD_PAGE, NEW_PAGE, REMOVE_PAGE, state } from './state.js';
import { isPageIn, render } from './pages.js';
import { apiGet, apiPath, apiPost, apiPut } from './api.js';
import { changedFiles, toast, updateSaveButton } from './settings-pages.js';
import { playersState } from './players.js';
import { backupsState, loadBackups } from './backups.js';
import { removeState } from './remove-server.js';
import { launchLineState, loadLaunchLine } from './launch-line.js';
import { openNewServerPage } from './new-server.js';
import { leaveManagerPage, openDiscordPage } from './discord.js';
import { connectServerLog, openServerLog, serverLogState } from './server-log.js';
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
    if (e.target.value === '__new') return openNewServerPage();
    if (changedFiles().length && !confirm('Discard unsaved changes?')) {
      fillServerDropdown();
      return;
    }
    await loadServer(e.target.value);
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
export async function loadServer(id) {
  try {
    const j = await apiGet(apiPath('servers', id, 'files'));
    state.server = id;
    try {
      localStorage.setItem('arkServer', id);
    } catch {
      // storage blocked (private window): the choice just isn't remembered
    }
    state.base = { ...j.files };
    state.names = j.names;
    state.warnings = j.warnings || [];
    state.G = new IniFile(j.files.G ?? '[ServerSettings]\n');
    state.M = new IniFile(j.files.M ?? '[/script/shootergame.shootergamemode]\n');
    state.env = j.files.env != null ? new EnvFile(j.files.env) : null;
    $('#where').textContent = id;
    if (state.server !== playersState.srv) {
      playersState.srv = state.server;
      playersState.data = null;
      playersState.out = [];
    }
    if (!isPageIn(['advanced', 'settings', 'server'], state.cat)) state.cat = 'Administration';
    if (state.cat === REMOVE_PAGE && removeState.sid !== id) state.cat = 'Administration';
    if (state.server !== backupsState.srv) {
      backupsState.srv = state.server;
      backupsState.data = null;
      backupsState.showAll = {};
    }
    if (state.server !== launchLineState.srv) {
      launchLineState.srv = state.server;
      launchLineState.data = null;
      launchLineState.err = null;
    }
    render();
    refreshServerStatus();
    loadLaunchLine();
    if (!$('#logPanel').hidden && serverLogState.srv !== id) connectServerLog();
  } catch (err) {
    toast('Could not load server: ' + err.message, true);
  }
}
export async function saveFilesToServer(files) {
  const body = { files: {}, base: {} };
  for (const f of files) {
    body.files[f] = state[f].text();
    body.base[f] = state.base[f];
  }
  try {
    let j;
    try {
      j = await apiPut(apiPath('servers', state.server, 'files'), body);
    } catch (err) {
      if (err.code !== 'newsaveformat') throw err;
      if (
        !confirm(
          `Warning: ${err.message}\n\nIf you start the server like this it will fail to load the world and ` +
            `crash-loop (start.sh refuses to start it).\n\nSave anyway?`,
        )
      )
        return;
      body.allowSaveFormat = true;
      j = await apiPut(apiPath('servers', state.server, 'files'), body);
    }
    for (const f of files) {
      state.base[f] = body.files[f];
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
  const busy = s.job && s.job.running;
  if (busy && s.job.scheduled) {
    chip.textContent = 'Scheduled restart…';
    chip.title = s.job.note || '';
    chip.className = 'chip busy';
  } else if (busy && s.job.guard) {
    chip.textContent = 'Crash guard stopping…';
    chip.title = s.job.note || '';
    chip.className = 'chip bad';
  } else if (busy) {
    chip.textContent =
      {
        start: 'Starting…',
        stop: 'Stopping (saving)…',
        restart: 'Restarting…',
        save: 'Saving world…',
        forcestop: 'Force stopping…',
        restore: 'Restoring…',
        backup: 'Backing up…',
        import: 'Importing world…',
        remove: 'Removing…',
      }[s.job.action] || 'Working…';
    chip.className = 'chip busy';
  } else if (s.state === 'restarting') {
    chip.textContent = 'Restarting · crash loop?';
    chip.title = 'Docker keeps restarting the container. ' + (s.status || '');
    chip.className = 'chip bad';
  } else if (s.state === 'running' && s.crash?.loop) {
    chip.textContent = 'Running · crash loop?';
    chip.title = describeCrashLoop(s);
    chip.className = 'chip bad';
  } else if (s.state === 'running') {
    chip.textContent = 'Running';
    chip.title = s.status;
    chip.className = 'chip run';
  } else {
    chip.textContent = s.state === 'unknown' ? 'Status unknown' : s.state === 'not created' ? 'Stopped' : 'Stopped';
    chip.title = s.status || s.state;
    chip.className = 'chip off';
  }
  const unk = s.state === 'unknown';
  $('#btnStart').disabled = busy || (!unk && s.state === 'running') || !s.canStart;
  $('#btnStop').disabled = busy || (!unk && s.state !== 'running') || !s.canStop;
  $('#btnRestart').disabled = busy || (!unk && s.state !== 'running') || !s.canStop || !s.canStart;
  const fb = $('#btnForce');
  fb.hidden = !s.canStop || !(s.state === 'restarting' || (s.state === 'running' && s.crash?.loop));
  fb.disabled = busy;
  const sw = $('#btnSaveWorld');
  sw.disabled = busy || (!unk && s.state !== 'running') || s.saveCooldown > 0;
  sw.textContent = s.saveCooldown > 0 && !busy ? `Save world (${s.saveCooldown}s)` : 'Save world';
  if (s.job && !s.job.running && state._watch === state.server + s.job.started) {
    state._watch = null;
    const label =
      {
        start: 'Start',
        stop: 'Stop',
        restart: 'Restart',
        save: 'World save',
        forcestop: 'Force stop',
        restore: 'Restore',
        backup: 'Backup',
        import: 'World import',
      }[s.job.action] || s.job.action;
    if (['restore', 'backup', 'import'].includes(s.job.action) && state.cat === BACKUPS_PAGE) loadBackups();
    if (
      s.job.action === 'restore' &&
      /launch options matched/.test(s.job.note || '') &&
      s.job.exitCode === 0 &&
      !changedFiles().length
    )
      loadServer(state.server); // server.env changed
    if (s.job.action === 'import') {
      const c = state.cat;
      loadServer(state.server).then(() => {
        if (c === NEW_PAGE && state.cat !== NEW_PAGE) {
          state.cat = NEW_PAGE;
          render();
        }
      });
    } // server.env may have changed
    loadLaunchLine();
    const tail = s.job.log.trim().split('\n').slice(-4).join('\n');
    if (s.job.exitCode === 0)
      toast(
        `${label} finished.` +
          (s.job.action === 'save' || s.job.action === 'backup' ? '\n' + tail.split('\n').pop() : ''),
      );
    else {
      toast(`${label} failed.\n${tail}`, true);
      if ((s.job.action === 'stop' || s.job.action === 'restart') && /RCON|--force/.test(s.job.log))
        confirmForceStop(`${label} couldn't talk to the server:\n${tail}`);
    }
  }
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
export function confirmForceStop(reason) {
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
    !confirm(
      `Force stop ${s.name}?\n\n${why ? why + '\n\n' : ''}No in-game warning and NO save. Use this ` +
        `when the server can’t answer RCON, for example when it is stuck in a crash loop. Otherwise use ` +
        `Stop.\n\n${last}`,
    )
  )
    return;
  runServerAction('forcestop');
}
export async function runServerAction(action) {
  if (changedFiles().length && action !== 'save' && action !== 'forcestop') {
    if (action !== 'stop' && confirm('You have unsaved changes. Save them first so the server uses them?'))
      await saveFilesToServer(changedFiles());
  }
  let body = {};
  if (action === 'stop' || action === 'restart') {
    const w = prompt('Warn players how many minutes before shutting down? (0 = no warning)', '5');
    if (w === null) return;
    body.warnMinutes = Math.max(0, parseInt(w, 10) || 0);
  }
  try {
    const j = await apiPost(apiPath('servers', state.server, action), body);
    state._watch = state.server + j.job.started;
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
export function fillServerDropdown(pick) {
  const sel = $('#serverSel');
  if (!sel) return;
  setHtml(
    sel,
    html`${state.servers.map((s) => html`<option value="${s.id}">${s.name}</option>`)}<option value="__new">＋ New server…</option>`,
  );
  sel.value = state.cat === NEW_PAGE ? '__new' : pick || state.server || state.servers[0]?.id || '__new';
}
