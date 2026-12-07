/* ---------- launch line ---------- */

import { LAUNCH_FLAGS } from './constants.js';
import { html, joinHtml, setHtml } from './html.js';
import { $, $$, LAUNCH_PAGE, formatDateTime, state } from './state.js';
import { wirePageLinks } from './components.js';
import { registerPage, renderNav } from './pages.js';
import { apiGet, apiPath } from './api.js';
import { showTextToCopy } from './dialog.js';
import { togglePage } from './players.js';
import { launchOptionTokens, toast } from './settings-pages.js';

/** @import { Html } from './html.js' */

const launchLineState = { srv: null, data: null, err: null, busy: false, timer: null, sig: '' };
const CHECK_LEVEL_CLASS = { danger: 'bad', warn: 'warn', ok: 'ok', info: '' };
function setLaunchLineAutoRefresh(on) {
  if (on && !launchLineState.timer) {
    launchLineState.timer = setInterval(() => {
      if (!document.hidden) loadLaunchLine();
    }, 20000);
  }
  if (!on && launchLineState.timer) {
    clearInterval(launchLineState.timer);
    launchLineState.timer = null;
  }
}
/**
 * Ask the manager for the open server's launch line and save-format check, and redraw what shows it
 * (the Launch line page, the notes on Administration, the menu badge) when it changed.
 * @returns {Promise<void>}
 */
export async function loadLaunchLine() {
  if (state.mode !== 'api' || !state.server || launchLineState.busy) return;
  if (!(await fetchLaunchLine(state.server))) return;
  const sig = JSON.stringify([launchLineState.data, launchLineState.err]);
  if (sig === launchLineState.sig) return;
  launchLineState.sig = sig;
  showLaunchLine();
  renderNav();
}
/** Fetch server SRV's launch line into the page state; false if another server was opened meanwhile. */
async function fetchLaunchLine(srv) {
  launchLineState.busy = true;
  try {
    const j = await apiGet(apiPath('servers', srv, 'launch'));
    if (srv !== state.server) return false;
    launchLineState.data = j;
    launchLineState.err = null;
  } catch (err) {
    if (srv !== state.server) return false;
    launchLineState.err = err.message;
  } finally {
    launchLineState.busy = false;
  }
  return true;
}
/** Redraw what shows the launch line: its page, or the notes on Administration. */
function showLaunchLine() {
  if (state.cat === LAUNCH_PAGE) {
    const y = $('#main').scrollTop;
    setHtml($('#main'), launchPageHtml());
    wireLaunchPage();
    $('#main').scrollTop = y;
  } else if (state.cat === 'Administration' && !state.q && $('#llAdmin')) {
    setHtml($('#llAdmin'), launchLineAdminNotes(), 'outerHTML');
    const n = $('#llLive');
    if (n) setHtml(n, launchLineLiveNote());
  }
}
function launchLineDangers() {
  return (launchLineState.data?.checks || []).filter((c) => c.level === 'danger');
}
function launchLineNavBadge() {
  if (!launchLineState.data) return html``;
  if (launchLineDangers().length) return html`<span class="n bad" title="Problem: open Launch line">⚠ check</span>`;
  if (launchLineState.data.pending?.length)
    return html`<span class="n" title="Saved launch settings differ from what is running">restart to apply</span>`;
  return html``;
}
/**
 * The launch line's problems, for the top of Administration (with a link to the Launch line page).
 * @returns {Html}
 */
export function launchLineAdminNotes() {
  const hasNow = launchOptionTokens().some((t) => t.split('=')[0].toLowerCase() === '-newsaveformat');
  const bad = launchLineDangers().filter((c) => !(c.id === 'newsave-missing' && hasNow)); // already fixed in the editor, not saved yet
  return html`<div id="llAdmin">${bad.map((c) => html`<div class="note bad">${c.text} <a href="#" data-golaunch>Open Launch line</a></div>`)}</div>`;
}
/**
 * A warning while you edit, before saving: the world needs -newsaveformat but the switch is gone (or it was just
 * added to a classic world).
 * @returns {Html}
 */
export function launchLineLiveNote() {
  const w = launchLineState.data?.world;
  if (!w?.exists || !state.env) return html``;
  const has = launchOptionTokens().some((t) => t.split('=')[0].toLowerCase() === '-newsaveformat');
  if (w.format === 'new' && !has)
    return html`<div class="note bad"><b>${w.file} needs -newsaveformat.</b> It was saved in the new save format (version ${w.version}). Without the switch the server can’t load it and crash-loops. Keep <code>-newsaveformat</code> in Other launch options.</div>`;
  if (w.format === 'classic' && has)
    return html`<div class="note warn"><b>-newsaveformat converts this world.</b> ${w.file} is in the classic format (version ${w.version}). ARK switches it to the new format at its next save, and after that it only loads with -newsaveformat. Back up first.</div>`;
  return html``;
}
function commandLineHtml(v) {
  if (!v) return html``;
  const part = (a) =>
    a.startsWith('-') ? html`<span class="o">${a}</span>` : html`<span class="u">${/\s/.test(a) ? `"${a}"` : a}</span>`;
  return html`<div class="ll">${joinHtml(v.args.map(part), ' ')}</div>`;
}
function launchOptionMeaning(tok) {
  const k = tok.split('=')[0].toLowerCase(),
    f = launchLineState.data.flags || {};
  const l = LAUNCH_FLAGS.find(([fl]) => fl.toLowerCase() === k);
  return f[k] || (l ? l[1] : '');
}
const QUERY_OPTION_LABELS = {
  sessionname: 'Server name',
  port: 'Game port',
  queryport: 'Query (server list) port',
  rconport: 'RCON port',
  rconenabled: 'RCON on',
  serverpassword: 'Join password',
  serveradminpassword: 'Admin password',
  maxplayers: 'Max players',
  gamemodids: 'Mods (load order)',
  listen: 'Accept players',
  mapmodid: 'Map mod',
};
function launchLinePartsHtml(v) {
  const p = v.parsed;
  let h = html`<table class="lt parts"><thead><tr><th>Part</th><th>Value</th><th>Meaning</th></tr></thead><tbody>`;
  h = html`${h}<tr><td class="k">Map</td><td class="v">${p.map}</td><td class="help">SERVER_MAP in compose.yaml</td></tr>`;
  for (const [k, val] of p.query) {
    const shown =
      val === null ? html`<span class="help">(on)</span>` : val === '' ? html`<span class="help">(empty)</span>` : val;
    h = html`${h}<tr><td class="k">?${k}</td><td class="v">${shown}</td><td class="help">${QUERY_OPTION_LABELS[k.toLowerCase()] || ''}</td></tr>`;
  }
  for (const o of p.opts) {
    const [k, ...r] = o.split('=');
    h = html`${h}<tr><td class="k">${k}</td><td class="v">${r.length ? r.join('=') : html`<span class="help">(on)</span>`}</td><td class="help">${launchOptionMeaning(o)}</td></tr>`;
  }
  return html`${h}</tbody></table>`;
}
function launchPageHtml() {
  if (launchLineState.err && !launchLineState.data)
    return html`<div class="note warn">Couldn’t load the launch line: ${launchLineState.err}</div><div class="toolbar"><button type="button" class="btn" id="llReload">Try again</button></div>`;
  if (!launchLineState.data) return html`<div class="empty">Reading the launch line…</div>`;
  const d = launchLineState.data;
  return html`${saveFormatHtml(d)}${currentLineHtml(d)}<div class="llh"><h2>Next start</h2><span class="help">built from server.env and compose.yaml, the way the container builds it</span><span class="grow"></span><button type="button" class="btn small" data-llcopy="next">Copy</button></div>${commandLineHtml(d.next)}${pendingLaunchChangesHtml(d.pending)}<h2>What’s in the ${d.running ? 'running' : 'next'} line</h2>${launchLinePartsHtml(d.running || d.next)}<div class="note mt-18">Passwords are hidden here and in copied text. Change these in <a href="#" data-goadmin>Administration</a>: server name, passwords, max players and mods at the top, switches under <b>Launch options</b>; ports and map are in compose.yaml. Values on this line win over the same settings in GameUserSettings.ini.</div>`;
}
/** The Save format section: the world file, its format, running or stopped, and the checks. */
function saveFormatHtml(d) {
  const w = d.world,
    running = d.state === 'running';
  let h = html`<h2 class="mt-4">Save format</h2><div class="cur">`;
  h = w.exists
    ? html`${h}<b>${w.file}</b>${saveFormatChipHtml(w)}<span class="help">last saved ${formatDateTime(w.time)}</span>`
    : html`${h}<b>No saved world yet</b><span class="help">${w.file} appears after the first save.</span>`;
  h = html`${h}<span class="grow"></span><span class="chip ${running ? 'run' : 'off'}">${running ? 'Running' : 'Stopped'}</span></div>`;
  for (const c of d.checks) h = html`${h}<div class="note ${CHECK_LEVEL_CLASS[c.level] ?? ''}">${c.text}</div>`;
  return html`${h}<div class="toolbar"><span class="help">The save version is the first number in the world file: 9 or lower = classic, 11 = written with <code>-newsaveformat</code>.</span><span class="grow"></span><button type="button" class="btn small" id="llReload">Refresh</button></div>`;
}
function saveFormatChipHtml(w) {
  if (w.format === 'new') return html`<span class="chip new">New save format · v${w.version}</span>`;
  if (w.format === 'classic') return html`<span class="chip">Classic save format · v${w.version}</span>`;
  return html`<span class="chip">Unknown format · v${w.version}</span>`;
}
/** The line the server runs now (from its process), or else the last one it logged. */
function currentLineHtml(d) {
  if (d.running)
    return html`<div class="llh"><h2>Running now</h2><span class="help">read from the live server process</span><span class="grow"></span><button type="button" class="btn small" data-llcopy="running">Copy</button></div>${commandLineHtml(d.running)}`;
  return d.logged ? loggedLineHtml(d.logged, d.state === 'running') : html``;
}
function loggedLineHtml(logged, running) {
  const gap = logged.newer
    ? ` ${logged.newer} newer log${logged.newer > 1 ? 's don’t' : ' doesn’t'} have it (ARK writes ` +
      `its log in 4 KB blocks, so a run that was stopped early may never record its command line).`
    : '';
  return html`<div class="llh"><h2>Last logged</h2><span class="help">server started ${formatDateTime(logged.time)} · ${logged.file}</span><span class="grow"></span><button type="button" class="btn small" data-llcopy="logged">Copy</button></div>\n      <div class="help mb-6">${running ? 'The game process isn’t up yet, so this is' : 'The server is stopped. This is'} the newest command line ARK wrote to its own log.${gap}</div>${commandLineHtml(logged)}`;
}
/** The table of what changes at the next restart (nothing when nothing does). */
function pendingLaunchChangesHtml(pending) {
  if (!pending.length) return html``;
  let h = html`<h2>Changes at the next restart</h2><table class="lt"><thead><tr><th>Part</th><th>Running now</th><th>Next start</th></tr></thead><tbody>`;
  for (const x of pending) {
    const from = x.from == null ? html`<span class="help">—</span>` : html`<span class="del">${x.from}</span>`;
    const to = x.to == null ? html`<span class="help">removed</span>` : html`<span class="add">${x.to}</span>`;
    h = html`${h}<tr><td class="k">${x.what}</td><td class="v">${from}</td><td class="v">${to}</td></tr>`;
  }
  return html`${h}</tbody></table>`;
}
function wireLaunchPage() {
  if (!launchLineState.data && !launchLineState.err) {
    loadLaunchLine();
    return;
  }
  const r = $('#llReload');
  if (r)
    r.onclick = () => {
      launchLineState.sig = '';
      loadLaunchLine();
      toast('Refreshing…');
    };
  $$('[data-llcopy]').forEach(
    (b) =>
      (b.onclick = async () => {
        const t = launchLineState.data[b.dataset.llcopy]?.text || '';
        try {
          await navigator.clipboard.writeText(t);
          toast('Copied (passwords hidden).');
        } catch {
          await showTextToCopy('Launch line (passwords hidden):', t);
        }
      }),
  );
  wirePageLinks('[data-goadmin]', 'Administration');
}
/** Another server was opened: drop what this page showed for the last one. */
function forgetLaunchLineOfOtherServer(id) {
  if (launchLineState.srv !== id) {
    launchLineState.srv = id;
    launchLineState.data = null;
    launchLineState.err = null;
  }
}

/** Register the Launch line page and close its copy menus on a click elsewhere. Called once by startup.js. */
export function initLaunchLine() {
  document.addEventListener('click', (e) => {
    const a = /** @type {Element} */ (e.target).closest('[data-golaunch]');
    if (a) {
      e.preventDefault();
      if (state.cat !== LAUNCH_PAGE) togglePage(LAUNCH_PAGE);
    }
  });

  registerPage({
    name: LAUNCH_PAGE,
    serverOpened: forgetLaunchLineOfOtherServer,
    group: 'server',
    order: 5,
    available: () => state.mode === 'api' && state.server,
    html: launchPageHtml,
    wire: wireLaunchPage,
    badge: launchLineNavBadge,
    autoRefresh: (isOpen) => setLaunchLineAutoRefresh(isOpen && state.mode === 'api'),
    headerButton: ['#btnLaunch', 'Launch line'],
  });
}
