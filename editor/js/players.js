/* ---------- players & admin console ---------- */

import { html, setHtml } from './html.js';
import { $, $$, PLAYERS_PAGE, openServerName, state } from './state.js';
import { pageToReturnTo, registerPage, rememberPageToReturnTo, render } from './pages.js';
import { apiGet, apiPath, apiPost } from './api.js';
import { askToConfirm, showTextToCopy } from './dialog.js';
import { toast } from './settings-pages.js';

const playersState = { srv: null, data: null, out: [], hist: [], hi: -1, timer: null, busy: false };
const RISKY_COMMAND = /^\s*(destroy|kill|ban|kick|clear|wipe|forcetame|settimeofday|slomo|giveexp)/i;
function setPlayersAutoRefresh(on) {
  if (on && !playersState.timer) {
    playersState.timer = setInterval(() => {
      if (!document.hidden) refreshPlayers();
    }, 15000);
  }
  if (!on && playersState.timer) {
    clearInterval(playersState.timer);
    playersState.timer = null;
  }
}
function formatSecondsAgo(t) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - t));
  return s < 5 ? 'just now' : s < 60 ? `${s} s ago` : `${Math.round(s / 60)} min ago`;
}
function playersTableHtml() {
  const d = playersState.data;
  if (!d) return html`<div class="empty">Checking who’s online…</div>`;
  if (!d.online) return html`<div class="note warn">${d.message || 'The server isn’t answering RCON.'}</div>`;
  if (!d.players.length) return html`<div class="empty">Nobody is online right now.</div>`;
  return html`<table class="pl"><thead><tr><th>#</th><th>Name</th><th>Player ID</th><th></th></tr></thead><tbody>${d.players.map(
    (p, i) =>
      html`<tr><td>${p.n}</td><td>${p.name}</td><td><span class="key">${p.id}</span> <button type="button" class="btn small" data-copy="${i}" title="Copy ID">Copy</button></td>\n      <td class="a"><button type="button" class="btn small" data-kick="${i}">Kick</button> <button type="button" class="btn small danger" data-ban="${i}">Ban</button></td></tr>`,
  )}</tbody></table>`;
}
function playersCountText() {
  const d = playersState.data;
  return !d ? '' : !d.online ? '(offline)' : `(${d.players.length})`;
}
function paintPlayers() {
  if (state.cat !== PLAYERS_PAGE) return;
  const l = $('#plist');
  if (!l) return;
  setHtml(l, playersTableHtml());
  $('#plCount').textContent = playersCountText();
  $('#plChecked').textContent = playersState.data?.checked
    ? `Updated ${formatSecondsAgo(playersState.data.checked)} · refreshes every 15 s`
    : '';
  $$('[data-copy]', l).forEach(
    (b) =>
      (b.onclick = async () => {
        const id = playersState.data.players[b.dataset.copy].id;
        try {
          await navigator.clipboard.writeText(id);
          toast('Copied ' + id);
        } catch {
          await showTextToCopy('Player ID:', id);
        }
      }),
  );
  $$('[data-kick]', l).forEach(
    (b) => (b.onclick = () => kickOrBanPlayer('kick', playersState.data.players[b.dataset.kick])),
  );
  $$('[data-ban]', l).forEach(
    (b) => (b.onclick = () => kickOrBanPlayer('ban', playersState.data.players[b.dataset.ban])),
  );
  const a = $('#nav a[data-cat="' + PLAYERS_PAGE + '"] .n');
  if (a) a.textContent = playersState.data?.online ? playersState.data.players.length + ' online' : '';
}
async function refreshPlayers() {
  if (state.mode !== 'api' || !state.server || playersState.busy) return;
  playersState.busy = true;
  const srv = state.server;
  try {
    const j = await apiGet(apiPath('servers', srv, 'players'));
    if (srv === state.server) {
      playersState.data = j;
      paintPlayers();
    }
  } catch (err) {
    if (srv === state.server) {
      playersState.data = { online: false, players: [], message: err.message, checked: Date.now() / 1000 };
      paintPlayers();
    }
  } finally {
    playersState.busy = false;
  }
}
async function kickOrBanPlayer(kind, p) {
  const msg =
    kind === 'ban'
      ? `Ban ${p.name}?\n\nID: ${p.id}\n\nThey are kicked now and can’t rejoin until unbanned (console: ` +
        `UnbanPlayer ${p.id}).`
      : `Kick ${p.name}?\n\nID: ${p.id}\n\nThey are removed from the server but can rejoin.`;
  if (!(await askToConfirm(msg))) return;
  try {
    const j = await apiPost(apiPath('servers', state.server, kind), { id: p.id, name: p.name });
    appendConsoleOutput('c', '> ' + j.command);
    appendConsoleOutput('', j.reply || '(no reply)');
    toast(`${kind === 'ban' ? 'Banned' : 'Kicked'} ${p.name}.`);
    setTimeout(refreshPlayers, 1500);
  } catch (err) {
    toast(err.message, true);
    appendConsoleOutput('e', err.message);
  }
}
function appendConsoleOutput(cls, text) {
  playersState.out.push({ cls, text, t: new Date() });
  if (playersState.out.length > 500) playersState.out.shift();
  const c = $('#conOut');
  if (!c) return;
  const d = document.createElement('div');
  d.className = cls;
  d.textContent = text;
  c.appendChild(d);
  c.scrollTop = c.scrollHeight;
}
async function runConsoleCommand(cmd) {
  cmd = (cmd || '').trim();
  if (!cmd || !(await mayRunCommand(cmd))) return;
  if (playersState.hist.at(-1) !== cmd) playersState.hist.push(cmd);
  playersState.hi = -1;
  appendConsoleOutput('c', '> ' + cmd);
  const btn = $('#conRun');
  if (btn) btn.disabled = true;
  try {
    const j = await apiPost(apiPath('servers', state.server, 'rcon'), { command: cmd });
    appendConsoleOutput('', j.reply || '(no reply)');
    if (/^\s*(kick|ban)/i.test(cmd)) setTimeout(refreshPlayers, 1500);
  } catch (err) {
    appendConsoleOutput('e', err.message);
  } finally {
    if (btn) btn.disabled = false;
  }
}
/** Whether to run CMD: commands that change or remove things ask first. */
async function mayRunCommand(cmd) {
  return (
    !RISKY_COMMAND.test(cmd) ||
    askToConfirm(`Run this command on ${openServerName()}?\n\n${cmd}\n\nThis can change or remove things in the game.`)
  );
}
function playersPageHtml() {
  const name = openServerName();
  const quick = ['ListPlayers', 'GetChat', 'GetGameLog'].map(
    (c) => html`<button type="button" class="btn small" data-quick="${c}">${c}</button>`,
  );
  return html`<h2 class="mt-4">Players online <span id="plCount">${playersCountText()}</span></h2>\n  <div class="toolbar"><span class="help" id="plChecked"></span><span class="grow"></span><button type="button" class="btn small" id="plRefresh">Refresh now</button></div>\n  <div id="plist">${playersTableHtml()}</div>\n  <h2>Message everyone</h2>\n  <div class="toolbar"><input class="tin" id="bcMsg" maxlength="400" placeholder="Shows in game chat for everyone on ${name}"><button type="button" class="btn primary" id="bcSend">Send</button></div>\n  <h2>Admin console</h2>\n  <div class="note">Runs any ARK admin command over RCON and shows the reply, for example <code>GetChat</code>, <code>SetMessageOfTheDay Welcome!</code> or <code>UnbanPlayer &lt;ID&gt;</code>. Commands that change or remove things ask first. Shutdown commands are blocked: use Stop or Restart so the world is saved safely. Actions are recorded in <code>manager-admin.log</code> in the server folder.</div>\n  <div class="con" id="conOut"></div>\n  <div class="toolbar"><input class="tin" id="conCmd" placeholder="Type a command, then Enter (↑/↓ for history)" autocomplete="off" autocapitalize="off" spellcheck="false"><button type="button" class="btn primary" id="conRun">Run</button></div>\n  <div class="toolbar"><span class="help">Quick:</span>${quick}<button type="button" class="btn small" id="conClear">Clear output</button></div>`;
}
function wirePlayersPage() {
  const c = $('#conOut');
  for (const o of playersState.out) {
    const d = document.createElement('div');
    d.className = o.cls;
    d.textContent = o.text;
    c.appendChild(d);
  }
  c.scrollTop = c.scrollHeight;
  paintPlayers();
  refreshPlayers();
  $('#plRefresh').onclick = () => {
    refreshPlayers();
  };
  $('#bcSend').onclick = sendBroadcast;
  $('#bcMsg').onkeydown = (e) => {
    if (e.key === 'Enter') sendBroadcast();
  };
  const ci = $('#conCmd');
  $('#conRun').onclick = () => {
    const v = ci.value;
    ci.value = '';
    runConsoleCommand(v);
    ci.focus();
  };
  ci.onkeydown = (e) => consoleKey(e, ci);
  $$('[data-quick]').forEach((b) => (b.onclick = () => runConsoleCommand(b.dataset.quick)));
  $('#conClear').onclick = () => {
    playersState.out = [];
    setHtml($('#conOut'), html``);
  };
}
/** Send the "Message everyone" text to the game chat, after asking. */
async function sendBroadcast() {
  const i = $('#bcMsg'),
    m = i.value.trim();
  if (!m) return;
  if (!(await askToConfirm(`Send this to everyone on the server?\n\n${m}`))) return;
  $('#bcSend').disabled = true;
  try {
    await apiPost(apiPath('servers', state.server, 'broadcast'), { message: m });
    toast('Message sent.');
    appendConsoleOutput('c', '> ServerChat ' + m);
    i.value = '';
  } catch (err) {
    toast(err.message, true);
  } finally {
    $('#bcSend').disabled = false;
  }
}
/** Keys in the console box CI: Enter runs the command, ↑/↓ go through the earlier ones. */
function consoleKey(e, ci) {
  if (e.key === 'Enter') {
    e.preventDefault();
    $('#conRun').click();
  } else if (e.key === 'ArrowUp' && playersState.hist.length) {
    e.preventDefault();
    playersState.hi = playersState.hi < 0 ? playersState.hist.length - 1 : Math.max(0, playersState.hi - 1);
    ci.value = playersState.hist[playersState.hi];
  } else if (e.key === 'ArrowDown' && playersState.hi >= 0) {
    e.preventDefault();
    playersState.hi++;
    if (playersState.hi >= playersState.hist.length) {
      playersState.hi = -1;
      ci.value = '';
    } else ci.value = playersState.hist[playersState.hi];
  }
}
/**
 * Open a server page from its header button, or go back to the page before when it is open already.
 * @param {string} page
 */
export function togglePage(page) {
  if (state.cat === page) state.cat = pageToReturnTo() || 'Administration';
  else {
    rememberPageToReturnTo(['server']);
    state.cat = page;
  }
  render();
  $('#main').scrollTop = 0;
}

/** Another server was opened: drop what this page showed for the last one. */
function forgetPlayersOfOtherServer(id) {
  if (playersState.srv !== id) {
    playersState.srv = id;
    playersState.data = null;
    playersState.out = [];
  }
}

/** Register this module's page. Called once by startup.js. */
export function initPlayers() {
  registerPage({
    name: PLAYERS_PAGE,
    serverOpened: forgetPlayersOfOtherServer,
    group: 'server',
    order: 1,
    available: () => state.mode === 'api' && state.server,
    html: playersPageHtml,
    wire: wirePlayersPage,
    badge: () =>
      html`<span class="n">${playersState.data?.online ? playersState.data.players.length + ' online' : ''}</span>`,
    autoRefresh: setPlayersAutoRefresh,
    headerButton: ['#btnPlayers', 'Players'],
  });
}
