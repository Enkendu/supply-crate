/* ---------- players & admin console ---------- */

import { html, setHtml } from './html.js';
import { $, $$, $must, PLAYERS_PAGE, openServerName, state, openServerId } from './state.js';
import { pageToReturnTo, registerPage, rememberPageToReturnTo, render } from './pages.js';
import { apiGet, apiPath, apiPost, errorMessage } from './api.js';
import { askToConfirm, showTextToCopy } from './dialog.js';
import { consoleButtonsHtml, wireConsoleButtons } from './console-buttons.js';
import { playerListsHtml, reloadPlayerLists, wirePlayerLists } from './player-lists.js';
import { playerHistoryHtml, wirePlayerHistory } from './player-history.js';
import { toast } from './settings-pages.js';
import { emptyStateHtml } from './components.js';

/** @import { Html } from './html.js' */

/**
 * A player online, as ListPlayers names them: its number in the list, name and player ID.
 * @typedef {{ n: number, name: string, id: string }} OnlinePlayer
 */
/**
 * Who is online (GET servers/<id>/players), or why that isn't known; checked is when (Unix seconds).
 * @typedef {{ online: boolean, players: OnlinePlayer[], message?: string, checked: number }} PlayersOnline
 */
/**
 * A line of the console's output: its class (c for a command, e for an error), text and time.
 * @typedef {{ cls: string, text: string, t: Date }} ConsoleLine
 */
/**
 * The server shown, who is online there, the console's output and command history (hi: the place in it while
 * going through it with ↑/↓, -1 when not), the refresh timer, and whether a refresh runs.
 * @type {{
 *   srv: string | null, data: PlayersOnline | null, out: ConsoleLine[], hist: string[], hi: number,
 *   timer: ReturnType<typeof setInterval> | null, busy: boolean
 * }}
 */
const playersState = { srv: null, data: null, out: [], hist: [], hi: -1, timer: null, busy: false };
const RISKY_COMMAND = /^\s*(destroy|kill|ban|kick|clear|wipe|forcetame|settimeofday|slomo|giveexp)/i;
/**
 * Refresh who is online every 15 s while the page is open.
 * @param {boolean} on
 */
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
/**
 * @param {number} t  a time (Unix seconds)
 * @returns {string}  e.g. "just now" or "3 min ago"
 */
function formatSecondsAgo(t) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - t));
  return s < 5 ? 'just now' : s < 60 ? `${s} s ago` : `${Math.round(s / 60)} min ago`;
}
/** @returns {Html} */
function playersTableHtml() {
  const d = playersState.data;
  if (!d) return html`<div class="empty">Checking who’s online…</div>`;
  if (!d.online) return html`<div class="note warn">${d.message || 'The server isn’t answering RCON.'}</div>`;
  if (!d.players.length) return emptyStateHtml('Nobody is online right now.', 'users');
  return html`<table class="pl"><thead><tr><th>#</th><th>Name</th><th>Player ID</th><th></th></tr></thead><tbody>${d.players.map(
    (p, i) =>
      html`<tr><td>${p.n}</td><td>${p.name}</td><td><span class="key">${p.id}</span> <button type="button" class="btn small" data-copy="${i}" title="Copy ID">Copy</button></td>\n      <td class="a"><button type="button" class="btn small" data-kick="${i}">Kick</button> <button type="button" class="btn small danger" data-ban="${i}">Ban</button></td></tr>`,
  )}</tbody></table>`;
}
/** @returns {string} */
function playersCountText() {
  const d = playersState.data;
  return !d ? '' : !d.online ? '(offline)' : `(${d.players.length})`;
}
function paintPlayers() {
  if (state.cat !== PLAYERS_PAGE) return;
  const l = $('#plist');
  if (!l) return;
  setHtml(l, playersTableHtml());
  $must('#plCount').textContent = playersCountText();
  $must('#plChecked').textContent = playersState.data?.checked
    ? `Updated ${formatSecondsAgo(playersState.data.checked)} · refreshes every 15 s`
    : '';
  const players = playersState.data?.players ?? [];
  $$('[data-copy]', l).forEach(
    (b) =>
      (b.onclick = async () => {
        const id = players[Number(b.dataset.copy)].id;
        try {
          await navigator.clipboard.writeText(id);
          toast('Copied ' + id);
        } catch {
          await showTextToCopy('Player ID:', id);
        }
      }),
  );
  $$('[data-kick]', l).forEach((b) => (b.onclick = () => kickOrBanPlayer('kick', players[Number(b.dataset.kick)])));
  $$('[data-ban]', l).forEach((b) => (b.onclick = () => kickOrBanPlayer('ban', players[Number(b.dataset.ban)])));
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
      playersState.data = { online: false, players: [], message: errorMessage(err), checked: Date.now() / 1000 };
      paintPlayers();
    }
  } finally {
    playersState.busy = false;
  }
}
/**
 * Kick or ban player P (after asking).
 * @param {'kick' | 'ban'} kind
 * @param {OnlinePlayer} p
 */
async function kickOrBanPlayer(kind, p) {
  const msg =
    kind === 'ban'
      ? `Ban ${p.name}?\n\nID: ${p.id}\n\nThey are kicked now and can’t rejoin until unbanned (under Banned ` +
        `players on this page).`
      : `Kick ${p.name}?\n\nID: ${p.id}\n\nThey are removed from the server but can rejoin.`;
  if (!(await askToConfirm(msg))) return;
  try {
    const j = await apiPost(apiPath('servers', openServerId(), kind), { id: p.id, name: p.name });
    appendConsoleOutput('c', '> ' + j.command);
    appendConsoleOutput('', j.reply || '(no reply)');
    toast(`${kind === 'ban' ? 'Banned' : 'Kicked'} ${p.name}.`);
    if (kind === 'ban') reloadPlayerLists(() => playersState.data?.players ?? []);
    setTimeout(refreshPlayers, 1500);
  } catch (err) {
    toast(errorMessage(err), true);
    appendConsoleOutput('e', errorMessage(err));
  }
}
/**
 * Add a line to the console's output (keeping the last 500).
 * @param {string} cls  c for a command, e for an error, '' for a reply
 * @param {string} text
 */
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
/**
 * Run an admin command over RCON (risky ones after asking) and show the reply.
 * @param {string | undefined} cmd
 */
async function runConsoleCommand(cmd) {
  cmd = (cmd || '').trim();
  if (!cmd || !(await mayRunCommand(cmd))) return;
  if (playersState.hist.at(-1) !== cmd) playersState.hist.push(cmd);
  playersState.hi = -1;
  appendConsoleOutput('c', '> ' + cmd);
  const btn = $('#conRun');
  if (btn) btn.disabled = true;
  try {
    const j = await apiPost(apiPath('servers', openServerId(), 'rcon'), { command: cmd });
    appendConsoleOutput('', j.reply || '(no reply)');
    if (/^\s*(kick|ban)/i.test(cmd)) setTimeout(refreshPlayers, 1500);
  } catch (err) {
    appendConsoleOutput('e', errorMessage(err));
  } finally {
    if (btn) btn.disabled = false;
  }
}
/**
 * Whether to run CMD: commands that change or remove things ask first.
 * @param {string} cmd
 * @returns {Promise<boolean>}
 */
async function mayRunCommand(cmd) {
  return (
    !RISKY_COMMAND.test(cmd) ||
    askToConfirm(`Run this command on ${openServerName()}?\n\n${cmd}\n\nThis can change or remove things in the game.`)
  );
}
/** @returns {Html} */
function playersPageHtml() {
  const name = openServerName();
  const quick = ['ListPlayers', 'GetChat', 'GetGameLog'].map(
    (c) => html`<button type="button" class="btn small" data-quick="${c}">${c}</button>`,
  );
  return html`<h2 class="mt-4">Players online <span id="plCount">${playersCountText()}</span></h2>\n  <div class="toolbar"><span class="help" id="plChecked"></span><span class="grow"></span><button type="button" class="btn small" id="plRefresh">Refresh now</button></div>\n  <div id="plist">${playersTableHtml()}</div>\n  <h2>Message everyone</h2>\n  <div class="toolbar"><input class="tin" id="bcMsg" maxlength="400" placeholder="Shows in game chat for everyone on ${name}"><button type="button" class="btn primary" id="bcSend">Send</button></div>\n  <h2>Admin console</h2>\n  <div class="note">Runs any ARK admin command over RCON and shows the reply, for example <code>GetChat</code>, <code>SetMessageOfTheDay Welcome!</code> or <code>UnbanPlayer &lt;ID&gt;</code>. Commands that change or remove things ask first. Shutdown commands are blocked: use Stop or Restart so the world is saved safely. Actions are recorded in <code>manager-admin.log</code> in the server folder.</div>\n  <div class="con" id="conOut"></div>\n  <div class="toolbar"><input class="tin" id="conCmd" placeholder="Type a command, then Enter (↑/↓ for history)" autocomplete="off" autocapitalize="off" spellcheck="false"><button type="button" class="btn primary" id="conRun">Run</button></div>\n  <div class="toolbar"><span class="help">Quick:</span>${quick}<button type="button" class="btn small" id="conClear">Clear output</button></div>\n  <div id="myButtons">${consoleButtonsHtml()}</div>${playerListsHtml()}${playerHistoryHtml()}`;
}
function wirePlayersPage() {
  const c = $must('#conOut');
  for (const o of playersState.out) {
    const d = document.createElement('div');
    d.className = o.cls;
    d.textContent = o.text;
    c.appendChild(d);
  }
  c.scrollTop = c.scrollHeight;
  paintPlayers();
  refreshPlayers();
  $must('#plRefresh').onclick = () => {
    refreshPlayers();
  };
  $must('#bcSend').onclick = sendBroadcast;
  $must('#bcMsg').onkeydown = (e) => {
    if (e.key === 'Enter') sendBroadcast();
  };
  const ci = $must('#conCmd');
  $must('#conRun').onclick = () => {
    const v = ci.value;
    ci.value = '';
    runConsoleCommand(v);
    ci.focus();
  };
  ci.onkeydown = (e) => consoleKey(e, ci);
  $$('[data-quick]').forEach((b) => (b.onclick = () => runConsoleCommand(b.dataset.quick)));
  wireConsoleButtons(runConsoleCommand);
  wirePlayerLists(() => playersState.data?.players ?? []);
  wirePlayerHistory();
  $must('#conClear').onclick = () => {
    playersState.out = [];
    setHtml($must('#conOut'), html``);
  };
}
/** Send the "Message everyone" text to the game chat, after asking. */
async function sendBroadcast() {
  const i = $must('#bcMsg'),
    m = i.value.trim();
  if (!m) return;
  if (!(await askToConfirm(`Send this to everyone on the server?\n\n${m}`))) return;
  $must('#bcSend').disabled = true;
  try {
    await apiPost(apiPath('servers', openServerId(), 'broadcast'), { message: m });
    toast('Message sent.');
    appendConsoleOutput('c', '> ServerChat ' + m);
    i.value = '';
  } catch (err) {
    toast(errorMessage(err), true);
  } finally {
    $must('#bcSend').disabled = false;
  }
}
/**
 * Keys in the console box CI: Enter runs the command, ↑/↓ go through the earlier ones.
 * @param {KeyboardEvent} e
 * @param {HTMLInputElement} ci
 */
function consoleKey(e, ci) {
  if (e.key === 'Enter') {
    e.preventDefault();
    $must('#conRun').click();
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
  $must('#main').scrollTop = 0;
}

/**
 * Another server was opened: drop what this page showed for the last one.
 * @param {string} id
 */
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
    icon: 'users',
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
