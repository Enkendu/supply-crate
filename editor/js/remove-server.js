/* ---------- remove a server ---------- */

import { html } from './html.js';
import { $, $must, NEW_PAGE, REMOVE_PAGE, openServerId, state } from './state.js';
/** @import { Html } from './html.js' */
/** @import { Job } from './state.js' */
import { registerPage, render } from './pages.js';
import { apiGet, apiPath, apiPost, errorMessage } from './api.js';
import { askToConfirm } from './dialog.js';
import { fillServerDropdown, loadServer, refreshServerStatus } from './server-api.js';
import { changedFiles, toast } from './settings-pages.js';
import { emptyStateHtml } from './components.js';

/** @import { ServerSummary } from './state.js' */

/**
 * The removal under way or just ended: of server sid, its log so far, and whether it worked once it has ended.
 * @type {{ busy: boolean, log: string, done: { ok: boolean } | null, sid: string | null }}
 */
const removeState = { busy: false, log: '', done: null, sid: null };
/** @returns {Html} */
function removePageHtml() {
  const s = state.servers.find((x) => x.id === state.server);
  forgetOtherRemoval();
  if (!s && !removeState.sid) return emptyStateHtml('No server selected.', 'trash');
  const intro = removeIntroHtml(s);
  if (removeState.sid === state.server && (removeState.busy || removeState.done))
    return html`${intro}${removeProgressHtml()}`;
  return html`${intro}${removeFormHtml(s)}`;
}
/** Another server was opened after a removal ended: forget that removal. */
function forgetOtherRemoval() {
  if (removeState.sid && removeState.sid !== state.server && !removeState.busy) {
    removeState.log = '';
    removeState.done = null;
    removeState.sid = null;
  }
}
/**
 * The name of the server to remove (its id while the list doesn't have it).
 * @param {ServerSummary | undefined} s
 * @returns {string}
 */
function removeName(s) {
  return s?.name || removeState.sid || '';
}
/**
 * @param {ServerSummary | undefined} s
 * @returns {boolean}
 */
function serverIsUp(s) {
  return s?.state === 'running' || s?.state === 'restarting';
}
/**
 * @param {ServerSummary | undefined} s
 * @returns {Html}
 */
function removeIntroHtml(s) {
  const running = serverIsUp(s);
  const intro = html`<h2 class="mt-4">Remove ${removeName(s)}</h2>\n  <div class="note">Takes this server out of the manager <b>without deleting anything</b>: ${running ? 'it warns players, saves and stops, then ' : ''}its stopped Docker container is removed and the whole folder (world, backups, settings and the ~20 GB of game files) is moved to <code>Archive/${state.server || removeState.sid}-removed-&lt;date&gt;/</code>.\n  To bring it back, move that folder back into the servers folder and run <code>./start.sh</code>. To free the disk space, delete the folder in Archive/ yourself.</div>`;
  const looping = s?.state === 'restarting' || (s?.state === 'running' && s?.crash?.loop);
  if (!looping) return intro;
  return html`${intro}<div class="note warn">This server looks stuck in a crash loop. A normal stop may fail; use <b>Force stop</b> first, then remove it.</div>`;
}
/** @returns {Html} */
function removeProgressHtml() {
  const title = removeState.busy ? 'Removing…' : removeState.done?.ok ? 'Removed' : 'Not removed';
  const h = html`<h2>${title}</h2><pre class="rmlog">${removeState.log || '…'}</pre>`;
  if (!removeState.done || removeState.done.ok) return h;
  return html`${h}<div class="toolbar"><button type="button" class="btn" id="rmAgain">Back</button></div>`;
}
/**
 * @param {ServerSummary | undefined} s
 * @returns {Html}
 */
function removeFormHtml(s) {
  const name = removeName(s),
    running = serverIsUp(s),
    busy = !!s?.job?.running && s.job.action !== 'remove';
  return html`<div class="row"><div><div class="lab">Warn players</div><div class="help">Minutes of in-game warning before the server stops. ${running ? '' : '(It’s stopped, so this isn’t used.)'}</div></div><div class="ctl"><input class="w-90" type="number" id="rmWarn" aria-label="Warn players (minutes)" min="0" max="60" value="5" ${running ? '' : 'disabled'}></div><div></div></div>\n  <div class="row"><div><div class="lab">Confirm</div><div class="help">Type the server’s name: <b>${name}</b></div></div><div class="ctl"><input type="text" id="rmName" autocomplete="off" spellcheck="false" placeholder="${name}"></div><div></div></div>\n  <div class="toolbar"><button type="button" class="btn danger" id="rmGo" disabled>Remove server</button>${busy ? html`<span class="help">Busy (${s?.job?.action}); wait for it to finish.</span>` : ''}</div>`;
}
function wireRemovePage() {
  const s = state.servers.find((x) => x.id === state.server);
  const a = $('#rmAgain');
  if (a)
    a.onclick = () => {
      removeState.done = null;
      removeState.log = '';
      removeState.sid = null;
      render();
    };
  const n = $('#rmName'),
    g = $('#rmGo');
  if (!n || !g) return;
  const name = s?.name || state.server,
    busy = !!s?.job?.running;
  n.oninput = () => {
    g.disabled = busy || (n.value.trim() !== name && n.value.trim() !== state.server);
  };
  g.onclick = removeServer;
}
async function removeServer() {
  const sid = openServerId(),
    s = state.servers.find((x) => x.id === sid),
    name = s?.name || sid;
  if (!(await confirmRemoval(name))) return;
  const body = {
    confirm: $must('#rmName').value.trim(),
    warnMinutes: Math.max(0, parseInt($must('#rmWarn').value, 10) || 0),
  };
  try {
    await apiPost(apiPath('servers', sid, 'remove'), body);
  } catch (err) {
    toast(errorMessage(err), true);
    return;
  }
  removeState.busy = true;
  removeState.sid = sid;
  removeState.log = '';
  removeState.done = null;
  render();
  refreshServerStatus();
  setTimeout(() => pollRemoval(sid, name), 1000);
}
/**
 * @param {string} name
 * @returns {Promise<boolean>}
 */
async function confirmRemoval(name) {
  if (
    changedFiles().length &&
    !(await askToConfirm('You have unsaved settings changes for this server. They will be lost. Continue?'))
  )
    return false;
  return askToConfirm(`Remove ${name} from the manager?\n\nNothing is deleted: the folder is moved to Archive/.`);
}
/**
 * Follow the remove job of server SID until it ends.
 * @param {string} sid
 * @param {string} name
 */
async function pollRemoval(sid, name) {
  /** @type {Job | null} */
  let j = null;
  try {
    j = (await apiGet(apiPath('jobs', sid))).job;
  } catch {
    // no answer this time: ask again on the next tick
  }
  if (j) removeState.log = j.log.trim();
  if (j && !j.running) {
    removeState.busy = false;
    removeState.done = { ok: j.exitCode === 0 };
    if (j.exitCode === 0) await removalDone(name);
    else removalFailed(sid);
    return;
  }
  showRemovalLog(sid);
  setTimeout(() => pollRemoval(sid, name), 1500);
}
/**
 * The server is gone: open another one (or New server) and say where its folder went.
 * @param {string} name
 */
async function removalDone(name) {
  const where =
    (removeState.log.match(/Moved the server folder to (.+?)\. Nothing was deleted/) || [])[1] || 'Archive/';
  try {
    state.servers = (await apiGet(apiPath('servers'))).servers;
  } catch {
    // keep the old list; the next refresh fills it in
  }
  removeState.sid = null;
  removeState.log = '';
  removeState.done = null;
  state.server = null;
  if (state.servers.length) {
    state.cat = 'Administration';
    fillServerDropdown(state.servers[0].id);
    await loadServer(state.servers[0].id);
  } else {
    state.cat = NEW_PAGE;
    fillServerDropdown();
    render();
  }
  toast(`Removed ${name}. The folder was moved to ${where}. Nothing was deleted.`);
}
/** @param {string} sid */
function removalFailed(sid) {
  toast('Remove stopped: ' + removeState.log.split('\n').slice(-2).join('\n'), true);
  if (state.cat === REMOVE_PAGE && state.server === sid) render();
  refreshServerStatus();
}
/** @param {string} sid */
function showRemovalLog(sid) {
  if (state.cat !== REMOVE_PAGE || state.server !== sid) return;
  const p = $('.rmlog');
  if (p) {
    p.textContent = removeState.log || '…';
    p.scrollTop = p.scrollHeight;
  }
}

/** Register this module's page. Called once by startup.js. */
export function initRemoveServer() {
  registerPage({
    name: REMOVE_PAGE,
    icon: 'trash',
    closesOnServer: (id) => removeState.sid !== id,
    group: 'server',
    order: 6,
    label: `${REMOVE_PAGE}…`,
    navClass: 'rmnav',
    available: () => state.mode === 'api' && (state.server || removeState.sid),
    html: removePageHtml,
    wire: wireRemovePage,
  });
}
