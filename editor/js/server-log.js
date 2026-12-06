/* ---------- live server log ---------- */

import { html, setHtml } from './html.js';
import { $, state } from './state.js';
import { apiPath, apiPost } from './api.js';
import { toast } from './settings-pages.js';

const serverLogState = { es: null, paused: false, held: [], srv: null };
function setLogStatus(text, cls) {
  const l = $('#logLive');
  l.textContent = text;
  l.className = 'live' + (cls ? ' ' + cls : '');
}
function appendLogLines(items) {
  const body = $('#logBody'),
    atBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 40;
  const frag = document.createDocumentFragment();
  for (const { k, t } of items) {
    const d = document.createElement('div');
    d.className =
      'ln ' +
      ({ server: 's', manager: 'm', info: 'i' }[k] || 's') +
      (/\b(error|failed|fatal|crash|refused|denied|not reachable)\b/i.test(t) ? ' e' : '');
    d.textContent = (k === 'manager' ? '▶ ' : '') + t;
    frag.appendChild(d);
  }
  body.appendChild(frag);
  while (body.childElementCount > 5000) body.firstElementChild.remove();
  if (atBottom) body.scrollTop = body.scrollHeight;
}
/**
 * Follow the server id in the log panel, if the panel is open and shows another server.
 * @param {string} id
 */
export function followServerLog(id) {
  if (!$('#logPanel').hidden && serverLogState.srv !== id) connectServerLog();
}
function connectServerLog() {
  if (serverLogState.es) serverLogState.es.close();
  serverLogState.srv = state.server;
  $('#logSrv').textContent = state.servers.find((s) => s.id === state.server)?.name || state.server;
  setHtml($('#logBody'), html``);
  serverLogState.held = [];
  setLogStatus('connecting…');
  const es = new EventSource(apiPath('servers', state.server, 'logs'));
  serverLogState.es = es;
  es.onopen = () => setLogStatus(serverLogState.paused ? 'paused' : 'live', serverLogState.paused ? 'paused' : '');
  es.onmessage = (e) => {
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
  $('#logPanel').hidden = false;
  $('#main').style.paddingBottom = '47vh';
  connectServerLog();
  const b = $('#logBody');
  setTimeout(() => (b.scrollTop = b.scrollHeight), 300);
}
function closeServerLog() {
  $('#logPanel').hidden = true;
  $('#main').style.paddingBottom = '';
  if (serverLogState.es) {
    serverLogState.es.close();
    serverLogState.es = null;
  }
}

/** Wire the server log panel and its keyboard shortcut. Called once by startup.js. */
export function initServerLog() {
  $('#btnLog').onclick = () => ($('#logPanel').hidden ? openServerLog() : closeServerLog());
  $('#logClose').onclick = closeServerLog;
  $('#logClear').onclick = () => {
    setHtml($('#logBody'), html``);
  };
  $('#logPause').onclick = () => {
    serverLogState.paused = !serverLogState.paused;
    $('#logPause').textContent = serverLogState.paused ? 'Resume' : 'Pause';
    if (!serverLogState.paused) {
      appendLogLines(serverLogState.held);
      serverLogState.held = [];
      const b = $('#logBody');
      b.scrollTop = b.scrollHeight;
      setLogStatus('live');
    } else setLogStatus('paused', 'paused');
  };
  $('#logBig').onclick = () => {
    const p = $('#logPanel');
    p.classList.toggle('big');
    $('#logBig').textContent = p.classList.contains('big') ? 'Shrink' : 'Expand';
  };
  $('#logShowS').onchange = (e) =>
    $('#logBody').classList.toggle('hide-s', !(/** @type {HTMLInputElement} */ (e.target).checked));
  $('#logShowM').onchange = (e) =>
    $('#logBody').classList.toggle('hide-m', !(/** @type {HTMLInputElement} */ (e.target).checked));
  $('#logTerm').onclick = async () => {
    try {
      const j = await apiPost(apiPath('servers', state.server, 'terminal'));
      toast(`Opened ${j.terminal} on the server PC.`);
    } catch (err) {
      toast(err.message, true);
    }
  };
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !$('#logPanel').hidden) closeServerLog();
  });
}
