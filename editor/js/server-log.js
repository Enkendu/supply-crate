/* ---------- live server log ---------- */

import { html, setHtml } from './html.js';
import { $must, openServerName, state, openServerId } from './state.js';
import { apiPath, apiPost, errorMessage } from './api.js';
import { toast } from './settings-pages.js';

/**
 * A line of the live log: k says whose it is (server, manager or info), t is its text.
 * @typedef {{ k: string, t: string }} LogLine
 */
/**
 * The log stream, whether it is paused (and the lines held meanwhile), and the server it follows.
 * @type {{ es: EventSource | null, paused: boolean, held: LogLine[], srv: string | null }}
 */
const serverLogState = { es: null, paused: false, held: [], srv: null };
/** @type {Record<string, string>} the line class for each kind of line */
const LOG_LINE_CLASS = { server: 's', manager: 'm', info: 'i' };
/**
 * The text and look of the status next to the log's title.
 * @param {string} text
 * @param {string} [cls]  paused or off
 */
function setLogStatus(text, cls) {
  const l = $must('#logLive');
  l.textContent = text;
  l.className = 'live' + (cls ? ' ' + cls : '');
}
/**
 * Add lines at the end of the log (keeping the last 5000), following them if the log was scrolled to its end.
 * @param {LogLine[]} items
 */
function appendLogLines(items) {
  const body = $must('#logBody'),
    atBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 40;
  const frag = document.createDocumentFragment();
  for (const { k, t } of items) {
    const d = document.createElement('div');
    d.className =
      'ln ' +
      (LOG_LINE_CLASS[k] || 's') +
      (/\b(error|failed|fatal|crash|refused|denied|not reachable)\b/i.test(t) ? ' e' : '');
    d.textContent = (k === 'manager' ? '▶ ' : '') + t;
    frag.appendChild(d);
  }
  body.appendChild(frag);
  while (body.childElementCount > 5000) body.firstElementChild?.remove();
  if (atBottom) body.scrollTop = body.scrollHeight;
}
/**
 * Follow the server id in the log panel, if the panel is open and shows another server.
 * @param {string} id
 */
export function followServerLog(id) {
  if (!$must('#logPanel').hidden && serverLogState.srv !== id) connectServerLog();
}
function connectServerLog() {
  if (serverLogState.es) serverLogState.es.close();
  serverLogState.srv = state.server;
  $must('#logSrv').textContent = openServerName();
  setHtml($must('#logBody'), html``);
  serverLogState.held = [];
  setLogStatus('connecting…');
  const es = new EventSource(apiPath('servers', openServerId(), 'logs'));
  serverLogState.es = es;
  es.onopen = () => setLogStatus(serverLogState.paused ? 'paused' : 'live', serverLogState.paused ? 'paused' : '');
  es.onmessage = (e) => {
    /** @type {LogLine[]} */
    const items = JSON.parse(e.data);
    if (serverLogState.paused) {
      serverLogState.held.push(...items);
      setLogStatus(`paused · ${serverLogState.held.length} new`, 'paused');
    } else appendLogLines(items);
  };
  es.onerror = () => setLogStatus('reconnecting…', 'off');
}
/** Open the server log panel and follow the open server's log. */
export function openServerLog() {
  $must('#logPanel').hidden = false;
  $must('#main').style.paddingBottom = '47vh';
  connectServerLog();
  const b = $must('#logBody');
  setTimeout(() => (b.scrollTop = b.scrollHeight), 300);
}
function closeServerLog() {
  $must('#logPanel').hidden = true;
  $must('#main').style.paddingBottom = '';
  if (serverLogState.es) {
    serverLogState.es.close();
    serverLogState.es = null;
  }
}

/** Wire the server log panel and its keyboard shortcut. Called once by startup.js. */
export function initServerLog() {
  $must('#btnLog').onclick = () => ($must('#logPanel').hidden ? openServerLog() : closeServerLog());
  $must('#logClose').onclick = closeServerLog;
  $must('#logClear').onclick = () => {
    setHtml($must('#logBody'), html``);
  };
  $must('#logPause').onclick = () => {
    serverLogState.paused = !serverLogState.paused;
    $must('#logPause').textContent = serverLogState.paused ? 'Resume' : 'Pause';
    if (!serverLogState.paused) {
      appendLogLines(serverLogState.held);
      serverLogState.held = [];
      const b = $must('#logBody');
      b.scrollTop = b.scrollHeight;
      setLogStatus('live');
    } else setLogStatus('paused', 'paused');
  };
  $must('#logBig').onclick = () => {
    const p = $must('#logPanel');
    p.classList.toggle('big');
    $must('#logBig').textContent = p.classList.contains('big') ? 'Shrink' : 'Expand';
  };
  $must('#logShowS').onchange = (e) =>
    $must('#logBody').classList.toggle('hide-s', !(/** @type {HTMLInputElement} */ (e.target).checked));
  $must('#logShowM').onchange = (e) =>
    $must('#logBody').classList.toggle('hide-m', !(/** @type {HTMLInputElement} */ (e.target).checked));
  $must('#logTerm').onclick = async () => {
    try {
      const j = await apiPost(apiPath('servers', openServerId(), 'terminal'));
      toast(`Opened ${j.terminal} on the server PC.`);
    } catch (err) {
      toast(errorMessage(err), true);
    }
  };
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !$must('#logPanel').hidden) closeServerLog();
  });
}
