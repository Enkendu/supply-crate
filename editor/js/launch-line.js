/* ---------- launch line ---------- */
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
async function loadLaunchLine() {
  if (state.mode !== 'api' || !state.server || launchLineState.busy) return;
  launchLineState.busy = true;
  const srv = state.server;
  try {
    const j = await apiRequest(`api/servers/${encodeURIComponent(srv)}/launch`);
    if (srv !== state.server) return;
    launchLineState.data = j;
    launchLineState.err = null;
  } catch (err) {
    if (srv !== state.server) return;
    launchLineState.err = err.message;
  } finally {
    launchLineState.busy = false;
  }
  const sig = JSON.stringify([launchLineState.data, launchLineState.err]);
  if (sig === launchLineState.sig) return;
  launchLineState.sig = sig;
  if (state.cat === LAUNCH_PAGE) {
    const y = $('#main').scrollTop;
    $('#main').innerHTML = launchPageHtml();
    wireLaunchPage();
    $('#main').scrollTop = y;
  } else if (state.cat === 'Administration' && !state.q && $('#llAdmin')) {
    $('#llAdmin').outerHTML = launchLineAdminNotes();
    const n = $('#llLive');
    if (n) n.innerHTML = launchLineLiveNote();
  }
  renderNav();
}
function launchLineDangers() {
  return (launchLineState.data?.checks || []).filter((c) => c.level === 'danger');
}
function launchLineNavBadge() {
  if (!launchLineState.data) return '';
  if (launchLineDangers().length) return '<span class="n bad" title="Problem: open Launch line">⚠ check</span>';
  if (launchLineState.data.pending?.length)
    return '<span class="n" title="Saved launch settings differ from what is running">restart to apply</span>';
  return '';
}
function launchLineAdminNotes() {
  const hasNow = launchOptionTokens().some((t) => t.split('=')[0].toLowerCase() === '-newsaveformat');
  const bad = launchLineDangers().filter((c) => !(c.id === 'newsave-missing' && hasNow)); // already fixed in the editor, not saved yet
  return (
    `<div id="llAdmin">${bad.map((c) => `<div class="note bad">${escapeHtml(c.text)} <a href="#" data-golaunch>Open Launch line</a></div>`).join('')}` +
    `</div>`
  );
}
// Warns while you edit, before saving: the world needs -newsaveformat but the switch is gone (or was just added to a classic world).
function launchLineLiveNote() {
  const w = launchLineState.data?.world;
  if (!w?.exists || !state.env) return '';
  const has = launchOptionTokens().some((t) => t.split('=')[0].toLowerCase() === '-newsaveformat');
  if (w.format === 'new' && !has)
    return (
      `<div class="note bad"><b>${escapeHtml(w.file)} needs -newsaveformat.</b> It was saved in the ` +
      `new save format (version ${w.version}). Without the switch the server can’t load it and ` +
      `crash-loops. Keep <code>-newsaveformat</code> in Other launch options.</div>`
    );
  if (w.format === 'classic' && has)
    return (
      `<div class="note warn"><b>-newsaveformat converts this world.</b> ${escapeHtml(w.file)} is in ` +
      `the classic format (version ${w.version}). ARK switches it to the new format at its next save, ` +
      `and after that it only loads with -newsaveformat. Back up first.</div>`
    );
  return '';
}
function commandLineHtml(v) {
  if (!v) return '';
  const part = (a) =>
    a.startsWith('-')
      ? `<span class="o">${escapeHtml(a)}</span>`
      : `<span class="u">${escapeHtml(/\s/.test(a) ? `"${a}"` : a)}</span>`;
  return `<div class="ll">${v.args.map(part).join(' ')}</div>`;
}
function formatCheckTime(t) {
  return new Date(t * 1000).toLocaleString([], {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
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
  let h = `<table class="lt parts"><thead><tr><th>Part</th><th>Value</th><th>Meaning</th></tr></thead><tbody>`;
  h +=
    `<tr><td class="k">Map</td><td class="v">${escapeHtml(p.map)}</td><td class="help">SERVER_MAP in ` +
    `compose.yaml</td></tr>`;
  for (const [k, val] of p.query) {
    const shown =
      val === null
        ? '<span class="help">(on)</span>'
        : val === ''
          ? '<span class="help">(empty)</span>'
          : escapeHtml(val);
    h +=
      `<tr><td class="k">?${escapeHtml(k)}</td><td class="v">${shown}` +
      `</td><td class="help">${escapeHtml(QUERY_OPTION_LABELS[k.toLowerCase()] || '')}</td></tr>`;
  }
  for (const o of p.opts) {
    const [k, ...r] = o.split('=');
    h +=
      `<tr><td class="k">${escapeHtml(k)}</td><td class="v">${r.length ? escapeHtml(r.join('=')) : '<span class="help">(on)</span>'}` +
      `</td><td class="help">${escapeHtml(launchOptionMeaning(o))}</td></tr>`;
  }
  return h + '</tbody></table>';
}
function launchPageHtml() {
  if (launchLineState.err && !launchLineState.data)
    return (
      `<div class="note warn">Couldn’t load the launch line: ${escapeHtml(launchLineState.err)}</div>` +
      `<div class="toolbar"><button class="btn" id="llReload">Try again</button></div>`
    );
  if (!launchLineState.data) return '<div class="empty">Reading the launch line…</div>';
  const d = launchLineState.data,
    w = d.world,
    running = d.state === 'running';
  let h = `<h2 style="margin-top:4px">Save format</h2><div class="cur">`;
  if (w.exists) {
    const fmt =
      w.format === 'new'
        ? `<span class="chip new">New save format · v${w.version}</span>`
        : w.format === 'classic'
          ? `<span class="chip">Classic save format · v${w.version}</span>`
          : `<span class="chip">Unknown format · v${w.version}</span>`;
    h +=
      `<b>${escapeHtml(w.file)}</b>${fmt}<span class="help">last ` +
      `saved ${escapeHtml(formatCheckTime(w.time))}</span>`;
  } else h += `<b>No saved world yet</b><span class="help">${escapeHtml(w.file)} appears after the first save.</span>`;
  h +=
    `<span style="flex:1"></span><span class="chip ${running ? 'run' : 'off'}">${running ? 'Running' : 'Stopped'}` +
    `</span></div>`;
  for (const c of d.checks) h += `<div class="note ${CHECK_LEVEL_CLASS[c.level] ?? ''}">${escapeHtml(c.text)}</div>`;
  h +=
    `<div class="toolbar"><span class="help">The save version is the first number in the world file: ` +
    `9 or lower = classic, 11 = written with <code>-newsaveformat</code>.</span><span style="flex:1">` +
    `</span><button class="btn small" id="llReload">Refresh</button></div>`;

  if (d.running) {
    h +=
      `<div class="llh"><h2>Running now</h2><span class="help">read from the live server process</span>` +
      `<span style="flex:1"></span><button class="btn small" data-llcopy="running">Copy</button>` +
      `</div>${commandLineHtml(d.running)}`;
  } else if (d.logged) {
    const gap = d.logged.newer
      ? ` ${d.logged.newer} newer log${d.logged.newer > 1 ? 's don’t' : ' doesn’t'} have it (ARK writes ` +
        `its log in 4 KB blocks, so a run that was stopped early may never record its command line).`
      : '';
    h +=
      `<div class="llh"><h2>Last logged</h2><span class="help">server ` +
      `started ${escapeHtml(formatCheckTime(d.logged.time))} · ${escapeHtml(d.logged.file)}</span>` +
      `<span style="flex:1"></span><button class="btn small" data-llcopy="logged">Copy</button></div>\n` +
      `      <div class="help" style="margin-bottom:6px">${running ? 'The game process isn’t up yet, so this is' : 'The server is stopped. This is'}` +
      ` the newest command line ARK wrote to its own log.${escapeHtml(gap)}` +
      `</div>${commandLineHtml(d.logged)}`;
  }
  h +=
    `<div class="llh"><h2>Next start</h2><span class="help">built from server.env and compose.yaml, ` +
    `the way the container builds it</span><span style="flex:1"></span><button class="btn small" ` +
    `data-llcopy="next">Copy</button></div>${commandLineHtml(d.next)}`;
  if (d.pending.length) {
    h +=
      `<h2>Changes at the next restart</h2><table class="lt"><thead><tr><th>Part</th><th>Running ` +
      `now</th><th>Next start</th></tr></thead><tbody>`;
    for (const x of d.pending) {
      const from = x.from == null ? '<span class="help">—</span>' : `<span class="del">${escapeHtml(x.from)}</span>`;
      const to = x.to == null ? '<span class="help">removed</span>' : `<span class="add">${escapeHtml(x.to)}</span>`;
      h += `<tr><td class="k">${escapeHtml(x.what)}</td><td class="v">${from}</td><td class="v">${to}</td></tr>`;
    }
    h += '</tbody></table>';
  }
  h += `<h2>What’s in the ${d.running ? 'running' : 'next'} line</h2>` + launchLinePartsHtml(d.running || d.next);
  h +=
    `<div class="note" style="margin-top:18px">Passwords are hidden here and in copied text. Change ` +
    `these in <a href="#" data-goadmin>Administration</a>: server name, passwords, max players and ` +
    `mods at the top, switches under <b>Launch options</b>; ports and map are in compose.yaml. ` +
    `Values on this line win over the same settings in GameUserSettings.ini.</div>`;
  return h;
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
  document.querySelectorAll('[data-llcopy]').forEach(
    (b) =>
      (b.onclick = async () => {
        const t = launchLineState.data[b.dataset.llcopy]?.text || '';
        try {
          await navigator.clipboard.writeText(t);
          toast('Copied (passwords hidden).');
        } catch {
          prompt('Launch line (passwords hidden):', t);
        }
      }),
  );
  document.querySelectorAll('[data-goadmin]').forEach(
    (a) =>
      (a.onclick = (e) => {
        e.preventDefault();
        state.cat = 'Administration';
        render();
        $('#main').scrollTop = 0;
      }),
  );
}
document.addEventListener('click', (e) => {
  const a = e.target.closest('[data-golaunch]');
  if (a) {
    e.preventDefault();
    if (state.cat !== LAUNCH_PAGE) togglePage(LAUNCH_PAGE);
  }
});
