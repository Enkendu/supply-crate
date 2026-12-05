/* ---------- live server log ---------- */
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
function connectServerLog() {
  if (serverLogState.es) serverLogState.es.close();
  serverLogState.srv = state.server;
  $('#logSrv').textContent = state.servers.find((s) => s.id === state.server)?.name || state.server;
  $('#logBody').innerHTML = '';
  serverLogState.held = [];
  setLogStatus('connecting…');
  const es = new EventSource(`api/servers/${encodeURIComponent(state.server)}/logs`);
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
function openServerLog() {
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
$('#btnLog').onclick = () => ($('#logPanel').hidden ? openServerLog() : closeServerLog());
$('#logClose').onclick = closeServerLog;
$('#logClear').onclick = () => {
  $('#logBody').innerHTML = '';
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
$('#logShowS').onchange = (e) => $('#logBody').classList.toggle('hide-s', !e.target.checked);
$('#logShowM').onchange = (e) => $('#logBody').classList.toggle('hide-m', !e.target.checked);
$('#logTerm').onclick = async () => {
  try {
    const j = await apiRequest(`api/servers/${encodeURIComponent(state.server)}/terminal`, {
      method: 'POST',
      body: '{}',
    });
    toast(`Opened ${j.terminal} on the server PC.`);
  } catch (err) {
    toast(err.message, true);
  }
};
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !$('#logPanel').hidden) closeServerLog();
});
