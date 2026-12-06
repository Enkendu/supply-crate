/* ---------- remove a server ---------- */

import { html } from './html.js';
import { $, NEW_PAGE, REMOVE_PAGE, state } from './state.js';
import { registerPage, render } from './pages.js';
import { apiGet, apiPath, apiPost } from './api.js';
import { askToConfirm } from './dialog.js';
import { fillServerDropdown, loadServer, refreshServerStatus } from './server-api.js';
import { changedFiles, toast } from './settings-pages.js';

const removeState = { busy: false, log: '', done: null, sid: null };
function removePageHtml() {
  const s = state.servers.find((x) => x.id === state.server);
  if (removeState.sid && removeState.sid !== state.server && !removeState.busy) {
    removeState.log = '';
    removeState.done = null;
    removeState.sid = null;
  }
  if (!s && !removeState.sid) return html`<div class="empty">No server selected.</div>`;
  const name = s?.name || removeState.sid,
    running = s?.state === 'running' || s?.state === 'restarting',
    busy = !!s?.job?.running && s.job.action !== 'remove';
  let h = html`<h2 style="margin-top:4px">Remove ${name}</h2>\n  <div class="note">Takes this server out of the manager <b>without deleting anything</b>: ${running ? 'it warns players, saves and stops, then ' : ''}its stopped Docker container is removed and the whole folder (world, backups, settings and the ~20 GB of game files) is moved to <code>Archive/${state.server || removeState.sid}-removed-&lt;date&gt;/</code>.\n  To bring it back, move that folder back into the servers folder and run <code>./start.sh</code>. To free the disk space, delete the folder in Archive/ yourself.</div>`;
  if (s?.state === 'restarting' || (s?.state === 'running' && s?.crash?.loop))
    h = html`${h}<div class="note warn">This server looks stuck in a crash loop. A normal stop may fail; use <b>Force stop</b> first, then remove it.</div>`;
  if (removeState.sid === state.server && (removeState.busy || removeState.done)) {
    h = html`${h}<h2>${removeState.busy ? 'Removing…' : removeState.done.ok ? 'Removed' : 'Not removed'}</h2><pre class="rmlog">${removeState.log || '…'}</pre>`;
    if (removeState.done && !removeState.done.ok)
      h = html`${h}<div class="toolbar"><button type="button" class="btn" id="rmAgain">Back</button></div>`;
    return h;
  }
  h = html`${h}<div class="row"><div><div class="lab">Warn players</div><div class="help">Minutes of in-game warning before the server stops. ${running ? '' : '(It’s stopped, so this isn’t used.)'}</div></div><div class="ctl"><input type="number" id="rmWarn" aria-label="Warn players (minutes)" min="0" max="60" value="5" style="width:90px" ${running ? '' : 'disabled'}></div><div></div></div>\n  <div class="row"><div><div class="lab">Confirm</div><div class="help">Type the server’s name: <b>${name}</b></div></div><div class="ctl"><input type="text" id="rmName" autocomplete="off" spellcheck="false" placeholder="${name}"></div><div></div></div>\n  <div class="toolbar"><button type="button" class="btn danger" id="rmGo" disabled>Remove server</button>${busy ? html`<span class="help">Busy (${s.job.action}); wait for it to finish.</span>` : ''}</div>`;
  return h;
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
  const sid = state.server,
    s = state.servers.find((x) => x.id === sid);
  if (
    changedFiles().length &&
    !(await askToConfirm('You have unsaved settings changes for this server. They will be lost. Continue?'))
  )
    return;
  if (
    !(await askToConfirm(
      `Remove ${s?.name || sid} from the manager?\n\nNothing is deleted: the folder is moved to Archive/.`,
    ))
  )
    return;
  const body = { confirm: $('#rmName').value.trim(), warnMinutes: Math.max(0, parseInt($('#rmWarn').value, 10) || 0) };
  try {
    await apiPost(apiPath('servers', sid, 'remove'), body);
  } catch (err) {
    toast(err.message, true);
    return;
  }
  removeState.busy = true;
  removeState.sid = sid;
  removeState.log = '';
  removeState.done = null;
  render();
  refreshServerStatus();
  const poll = async () => {
    let j = null;
    try {
      j = (await apiGet(apiPath('jobs', sid))).job;
    } catch {
      // no answer this time: ask again on the next tick
    }
    if (j) {
      removeState.log = j.log.trim();
    }
    if (j && !j.running) {
      removeState.busy = false;
      removeState.done = { ok: j.exitCode === 0 };
      if (j.exitCode === 0) {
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
        toast(`Removed ${s?.name || sid}. The folder was moved to ${where}. Nothing was deleted.`);
        return;
      }
      toast('Remove stopped: ' + removeState.log.split('\n').slice(-2).join('\n'), true);
      if (state.cat === REMOVE_PAGE && state.server === sid) render();
      refreshServerStatus();
      return;
    }
    if (state.cat === REMOVE_PAGE && state.server === sid) {
      const p = $('.rmlog');
      if (p) {
        p.textContent = removeState.log || '…';
        p.scrollTop = p.scrollHeight;
      }
    }
    setTimeout(poll, 1500);
  };
  setTimeout(poll, 1000);
}

/** Register this module's page. Called once by startup.js. */
export function initRemoveServer() {
  registerPage({
    name: REMOVE_PAGE,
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
