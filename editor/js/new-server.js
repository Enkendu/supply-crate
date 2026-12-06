/* ---------- new server wizard ---------- */
const newServerState = {
  def: null,
  err: null,
  f: null,
  problems: [],
  plan: null,
  touched: {},
  busy: false,
  timer: null,
  seq: 0,
};
function blankNewServerForm(d) {
  return {
    name: '',
    folder: '',
    worldMode: '',
    world: '',
    map: 'TheIsland',
    modMap: false,
    mapName: '',
    mapModId: '',
    copyFrom: '',
    mods: '',
    adminPassword: d.adminPassword,
    joinPassword: '',
    game: d.ports.game,
    query: d.ports.query,
    rcon: d.ports.rcon,
    start: false,
  };
}
async function loadNewServerDefaults() {
  newServerState.err = null;
  try {
    newServerState.def = await apiRequest('api/new-server');
    if (!newServerState.f) newServerState.f = blankNewServerForm(newServerState.def);
  } catch (err) {
    newServerState.err = err.message;
  }
  if (state.cat === NEW_PAGE) {
    $('#main').innerHTML = newServerPageHtml();
    wireNewServerPage();
    if (newServerState.f) checkNewServer();
  }
}
function openNewServerPage() {
  if (state.cat !== NEW_PAGE) {
    if (!SERVER_PAGES.includes(state.cat)) state.prevCat = state.cat;
    state.cat = NEW_PAGE;
  }
  fillServerDropdown();
  render();
  $('#main').scrollTop = 0;
  if (!newServerState.def) loadNewServerDefaults();
}
function newServerRequest(dry) {
  const f = newServerState.f;
  return {
    dryRun: !!dry,
    name: f.name,
    folder: f.folder.trim(),
    world: f.worldMode === 'import' ? f.world : '',
    map: f.modMap ? f.mapName.trim() : f.map,
    mapModId: f.modMap ? f.mapModId.trim() : '',
    copyFrom: f.copyFrom,
    mods: f.mods,
    adminPassword: f.adminPassword,
    joinPassword: f.joinPassword,
    ports: { game: Number(f.game) || null, query: Number(f.query) || null, rcon: Number(f.rcon) || null },
    start: f.start,
  };
}
function preflightChecksHtml() {
  const p = newServerState.def?.preflight;
  if (!p) return '';
  const cls = { ok: 'ok', warn: 'warn', bad: 'bad' };
  return p.checks
    .map(
      (c) =>
        `<div class="nwchk ${cls[c.level] || ''}">${c.level === 'ok' ? '✓' : c.level === 'bad' ? '✕' : '!'}` +
        ` ${escapeHtml(c.text)}</div>`,
    )
    .join('');
}
function newServerProblemsHtml() {
  if (!newServerState.f) return '';
  const pr = newServerState.problems.filter((p) => newServerState.f.name || !/^Give the server a name/.test(p));
  if (!pr.length)
    return newServerState.plan
      ? `<div class="note ok nwnote">Ready. Creates <code>${escapeHtml(newServerState.def.root)}` +
          `/${escapeHtml(newServerState.plan.folder)}</code> with container ` +
          `<code>${escapeHtml(newServerState.plan.container)}</code>.</div>`
      : '';
  return `<div class="note bad">${pr.map(escapeHtml).join('<br>')}</div>`;
}
function newServerPageHtml() {
  if (newServerState.err && !newServerState.def)
    return (
      `<div class="note warn">Couldn’t prepare a new server: ${escapeHtml(newServerState.err)}</div>` +
      `<div class="toolbar"><button class="btn" id="nwReload">Try again</button></div>`
    );
  if (!newServerState.def || !newServerState.f) return '<div class="empty">Checking ports and free space…</div>';
  const f = newServerState.f,
    d = newServerState.def;
  const row = (lab, help, ctl) =>
    `<div class="row"><div><div class="lab">${lab}</div>${help ? `<div class="help">${help}</div>` : ''}` +
    `</div><div class="ctl nwctl">${ctl}</div><div></div></div>`;
  const src = d.servers.find((s) => s.id === f.copyFrom);
  let h =
    `<h2 style="margin-top:4px">New server</h2>\n` +
    `  <div class="note nwnote">Creates a normal server folder in <code>${escapeHtml(d.root)}` +
    `</code>: <code>compose.yaml</code>, <code>server.env</code>, <code>config/</code>, ` +
    `<code>start.sh</code>, <code>stop.sh</code> and a README. It works on its own with ` +
    `<code>./start.sh</code> and <code>./stop.sh</code>, with or without the manager.</div>\n` +
    `  <h2>Name and map</h2>`;
  h += row(
    'Server name',
    'Shown in the in-game server list.',
    `<input type="text" id="nwName" maxlength="80" value="${escapeHtml(f.name)}" ` +
      `placeholder="e.g. Ragnarok Server" autocomplete="off">`,
  );
  h += row(
    'Folder name',
    `Folder in the servers folder. The container is called <code ` +
      `id="nwCtr">${escapeHtml(newServerState.plan?.container || 'ark-…')}</code>.`,
    `<input type="text" id="nwFolder" maxlength="64" value="${escapeHtml(f.folder)}" ` +
      `placeholder="${escapeHtml(newServerState.plan?.folder || 'made from the server name')}" ` +
      `spellcheck="false" autocomplete="off">`,
  );
  const wsrc = f.worldMode === 'import' ? findWorld(f.world) : null,
    lock = !!wsrc;
  const imp = f.worldMode === 'import';
  let wctl =
    `<button class="btn ${imp ? '' : 'primary'}" data-wm="">New world</button><button ` +
    `class="btn ${imp ? 'primary' : ''}" data-wm="import">Import a world</button>`;
  if (imp) wctl += '<div style="flex-basis:100%;height:0"></div>';
  if (f.worldMode === 'import')
    wctl += worldsState.err
      ? `<span class="help">Couldn’t look for worlds: ${escapeHtml(worldsState.err)}</span>`
      : worldsState.list && worldsState.exclude === undefined
        ? worldSelectHtml('nwWorld', f.world)
        : '<span class="help">Looking for worlds…</span>';
  h += row(
    'World',
    f.worldMode === 'import'
      ? 'Copies a world in before the first start: from one of your servers, a backup, or an old install in Archive/. The original is left untouched. Sets the map and suggests the mods it was played with; the save format’s launch option is set for you.'
      : 'A fresh world, or bring one in from another server, a backup or an old install.',
    wctl,
  );
  if (wsrc) h += `<div class="note">${worldInfoHtml(wsrc)}</div>`;
  const mapOption = (m) =>
    `<option value="${escapeHtml(m.id)}" ${!f.modMap && f.map === m.id ? 'selected' : ''}` +
    `>${escapeHtml(m.name)}</option>`;
  h += row(
    'Map',
    lock
      ? `Set by the world you’re importing.`
      : 'Mod maps: choose “Mod map” and give the map’s name and its Workshop ID.',
    `<select class="btn" id="nwMap" ${lock ? 'disabled' : ''}>${d.maps.map(mapOption).join('')}` +
      `<option value="__mod" ${f.modMap ? 'selected' : ''}>Mod map…</option></select>`,
  );
  if (f.modMap)
    h += row(
      'Mod map',
      'The map name the mod’s page gives for the server (e.g. <code>Caballus_P</code>), and the mod’s Workshop ID or link. The map mod is put first in the mod list.',
      `<input type="text" id="nwMapName" value="${escapeHtml(f.mapName)}" placeholder="Map name" ` +
        `spellcheck="false" style="max-width:200px" ${lock ? 'disabled' : ''}><input type="text" ` +
        `id="nwMapMod" value="${escapeHtml(f.mapModId)}" placeholder="Workshop ID or link" ` +
        `spellcheck="false">`,
    );
  h += `<h2>Starting settings</h2>`;
  const copyOption = (s) =>
    `<option value="${escapeHtml(s.id)}" ${f.copyFrom === s.id ? 'selected' : ''}>` +
    `Copy from ${escapeHtml(s.name)}${s.map ? ` (${escapeHtml(s.map)})` : ''}</option>`;
  h += row(
    'Settings',
    src
      ? `Copies ${escapeHtml(src.name)}’s GameUserSettings.ini, Game.ini, max players, launch options ` +
          `and Docker settings. Never copied: passwords, ports, the world, players or tribes.`
      : 'Fresh settings: the game’s defaults. Change anything afterwards in the editor.',
    `<select class="btn" id="nwCopy"><option value="">Game defaults</option>${d.servers.map(copyOption).join('')}` +
      `</select>`,
  );
  h += row(
    'Mods',
    'Steam Workshop IDs or links, in load order (one per line or separated by commas). Leave empty for none.',
    `<textarea id="nwMods" rows="3" spellcheck="false" placeholder="e.g. 731604991">${escapeHtml(f.mods)}` +
      `</textarea><div id="nwModNames" class="help" style="flex-basis:100%">${newServerState.modNames || ''}` +
      `</div>`,
  );
  h += `<h2>Passwords</h2>`;
  h += row(
    'Admin password',
    'For admin commands in game and RCON (the manager uses it). Generated for you; it’s saved in <code>server.env</code>.',
    `<input type="text" id="nwAdmin" value="${escapeHtml(f.adminPassword)}" spellcheck="false" ` +
      `autocomplete="off"><button class="btn small" id="nwAdminGen">New</button>`,
  );
  h += row(
    'Join password',
    'Players need this to join. Empty = anyone can join.',
    `<input type="text" id="nwJoin" value="${escapeHtml(f.joinPassword)}" placeholder="(none)" ` +
      `spellcheck="false" autocomplete="off"><button class="btn small" id="nwJoinGen">Generate</button>`,
  );
  h += `<h2>Ports</h2>`;
  h += row(
    'Ports',
    'Picked so they don’t clash with your other servers or anything running on this PC. To play from the internet, forward the game, raw and query ports (UDP) on your router. Never forward RCON.',
    `<label class="nwp">Game<input type="number" id="nwGame" value="${escapeHtml(f.game)}" ` +
      `min="1024" max="65534"></label><label class="nwp">Raw (game+1)<input type="number" id="nwRaw" ` +
      `value="${escapeHtml((Number(f.game) || 0) + 1 || '')}" disabled></label><label ` +
      `class="nwp">Query<input type="number" id="nwQuery" value="${escapeHtml(f.query)}" min="1024" ` +
      `max="65534"></label><label class="nwp">RCON<input type="number" id="nwRcon" ` +
      `value="${escapeHtml(f.rcon)}" min="1024" max="65534"></label><button class="btn small" ` +
      `id="nwPorts">Pick free ports</button>`,
  );
  h += `<h2>Start</h2>`;
  h += row(
    'Start it now',
    'The first start downloads the game files and mods (about 20 GB or more) and can take a long time. You can also start it later with Start or <code>./start.sh</code>.',
    `<label class="sw"><input type="checkbox" id="nwStart" ${f.start ? 'checked' : ''}><span></span>` +
      `</label><div class="nwpre">${preflightChecksHtml()}</div>`,
  );
  h +=
    `<div id="nwProblems" style="margin-top:16px">${newServerProblemsHtml()}</div>\n` +
    `  <div class="toolbar"><button class="btn primary" id="nwCreate" ${newServerState.busy ? 'disabled' : ''}` +
    `>${newServerState.busy ? 'Creating…' : createButtonText()}</button><button class="btn" ` +
    `id="nwReset">Start over</button><span style="flex:1"></span><button class="btn small" ` +
    `id="nwCancel">Cancel</button></div>`;
  return h;
}
function setNewServerField(k, v, rerender) {
  newServerState.f[k] = v;
  if (rerender) {
    const y = $('#main').scrollTop;
    $('#main').innerHTML = newServerPageHtml();
    wireNewServerPage();
    $('#main').scrollTop = y;
  }
  checkNewServer();
}
function checkNewServer() {
  clearTimeout(newServerState.timer);
  newServerState.timer = setTimeout(async () => {
    if (!newServerState.f || state.cat !== NEW_PAGE) return;
    const seq = ++newServerState.seq;
    try {
      const j = await apiRequest('api/new-server', { method: 'POST', body: JSON.stringify(newServerRequest(true)) });
      if (seq !== newServerState.seq) return;
      newServerState.problems = j.problems;
      newServerState.plan = j.plan;
    } catch (err) {
      if (seq !== newServerState.seq) return;
      newServerState.problems = [err.message];
      newServerState.plan = null;
    }
    const b = $('#nwProblems');
    if (b) b.innerHTML = newServerProblemsHtml();
    const c = $('#nwCtr');
    if (c) c.textContent = newServerState.plan?.container || 'ark-…';
    const fo = $('#nwFolder');
    if (fo) fo.placeholder = newServerState.plan?.folder || 'made from the server name';
    const cr = $('#nwCreate');
    if (cr) cr.disabled = newServerState.busy || !!newServerState.problems.length;
  }, 300);
}
function wireNewServerPage() {
  const r = $('#nwReload');
  if (r)
    r.onclick = () => {
      newServerState.def = null;
      $('#main').innerHTML = newServerPageHtml();
      loadNewServerDefaults();
    };
  if (!newServerState.f) return;
  const inp = (id, k) => {
    const el = $(id);
    if (el) el.oninput = () => setNewServerField(k, el.value);
  };
  inp('#nwName', 'name');
  inp('#nwFolder', 'folder');
  inp('#nwMapName', 'mapName');
  inp('#nwMapMod', 'mapModId');
  inp('#nwAdmin', 'adminPassword');
  inp('#nwJoin', 'joinPassword');
  inp('#nwQuery', 'query');
  inp('#nwRcon', 'rcon');
  const g = $('#nwGame');
  g.oninput = () => {
    $('#nwRaw').value = g.value ? Number(g.value) + 1 : '';
    setNewServerField('game', g.value);
  };
  const mods = $('#nwMods');
  mods.oninput = () => {
    newServerState.touched.mods = true;
    setNewServerField('mods', mods.value);
    lookUpNewServerModNames();
  };
  if (newServerState.modNamesFor !== newServerState.f.mods) lookUpNewServerModNames();
  $('#nwMap').onchange = (e) => {
    const v = e.target.value;
    if (v === '__mod') newServerState.f.modMap = true;
    else {
      newServerState.f.modMap = false;
      newServerState.f.map = v;
    }
    setNewServerField('map', newServerState.f.map, true);
  };
  $('#nwCopy').onchange = (e) => {
    const v = e.target.value,
      src = newServerState.def.servers.find((s) => s.id === v);
    if (
      !newServerState.touched.mods ||
      !newServerState.f.mods.trim() ||
      confirm('Replace the mod list with ' + (src ? src.name + '’s mods' : 'no mods') + '?')
    ) {
      newServerState.f.mods = (src?.mods || '').split(',').filter(Boolean).join('\n');
      newServerState.touched.mods = false;
    }
    setNewServerField('copyFrom', v, true);
  };
  $('#nwAdminGen').onclick = () => {
    setNewServerField('adminPassword', generatePassword(), true);
  };
  $('#nwJoinGen').onclick = () => {
    setNewServerField('joinPassword', generatePassword(10), true);
  };
  $('#nwPorts').onclick = async () => {
    try {
      const d = await apiRequest('api/new-server');
      newServerState.def.ports = d.ports;
      newServerState.def.preflight = d.preflight;
      Object.assign(newServerState.f, { game: d.ports.game, query: d.ports.query, rcon: d.ports.rcon });
      setNewServerField('game', newServerState.f.game, true);
      toast('Picked free ports.');
    } catch (err) {
      toast(err.message, true);
    }
  };
  $('#nwStart').onchange = (e) => {
    newServerState.f.start = e.target.checked;
    $('#nwCreate').textContent = createButtonText();
  };
  document.querySelectorAll('[data-wm]').forEach(
    (b) =>
      (b.onclick = () => {
        const v = b.dataset.wm;
        if (v === newServerState.f.worldMode) return;
        newServerState.f.worldMode = v;
        if (!v) newServerState.f.world = '';
        if (v === 'import' && (!worldsState.list || worldsState.exclude !== undefined))
          loadWorlds(undefined, () => {
            if (state.cat === NEW_PAGE) setNewServerField('world', newServerState.f.world, true);
          });
        setNewServerField('worldMode', v, true);
      }),
  );
  const ww = $('#nwWorld');
  if (ww)
    ww.onchange = () => {
      const src = findWorld(ww.value);
      newServerState.f.world = ww.value;
      if (src) {
        if (newServerState.def.maps.some((m) => m.id === src.map)) {
          newServerState.f.modMap = false;
          newServerState.f.map = src.map;
        } else {
          newServerState.f.modMap = true;
          newServerState.f.mapName = src.map;
        }
        if (
          !newServerState.touched.mods ||
          !newServerState.f.mods.trim() ||
          confirm('Replace the mod list with the mods this world was played with?')
        ) {
          newServerState.f.mods = (src.mods || []).join('\n');
          newServerState.touched.mods = false;
        }
      }
      setNewServerField('world', ww.value, true);
    };
  $('#nwReset').onclick = () => {
    if (!confirm('Clear the form and start over?')) return;
    newServerState.f = null;
    newServerState.touched = {};
    newServerState.def = null;
    $('#main').innerHTML = newServerPageHtml();
    loadNewServerDefaults();
  };
  $('#nwCancel').onclick = () => {
    state.cat =
      state.prevCat && !SERVER_PAGES.includes(state.prevCat) && state.prevCat !== NEW_PAGE
        ? state.prevCat
        : 'Administration';
    fillServerDropdown();
    render();
  };
  $('#nwCreate').onclick = () => createServer(false);
  $('#nwCreate').disabled = newServerState.busy || !!newServerState.problems.length;
}
function lookUpNewServerModNames() {
  clearTimeout(newServerState.mnTimer);
  newServerState.mnTimer = setTimeout(async () => {
    const text = newServerState.f?.mods || '';
    newServerState.modNamesFor = text;
    const ids = [];
    for (const p of text.split(/[\s,;]+/).filter(Boolean)) {
      const m = p.match(/[?&]id=(\d+)/);
      const v = m ? m[1] : p;
      if (/^\d{4,12}$/.test(v) && !ids.includes(v)) ids.push(v);
    }
    let html = '';
    if (ids.length) {
      try {
        const j = await apiRequest('api/workshop?ids=' + ids.join(','));
        html = ids
          .map((id, i) => {
            const d = j.items[id];
            return (
              `${i + 1}. ${d?.found ? escapeHtml(d.title) : d ? `<span style="color:var(--bad)">${id}: not on the Workshop</span>` : id}` +
              `${d?.found && d.app && d.app !== 346110 ? ' <span style="color:var(--bad)">(not an ARK: Survival Evolved mod)</span>' : ''}`
            );
          })
          .join(' · ');
        if (j.error) html += ` <span style="color:var(--warn)">(${escapeHtml(j.error)})</span>`;
      } catch (e) {
        html = '';
      }
    }
    if (newServerState.modNamesFor !== text) return;
    newServerState.modNames = html;
    const el = $('#nwModNames');
    if (el) el.innerHTML = html;
  }, 500);
}
function createButtonText() {
  const f = newServerState.f,
    imp = f.worldMode === 'import' && f.world;
  return imp
    ? f.start
      ? 'Create, import and start'
      : 'Create and import world'
    : f.start
      ? 'Create and start'
      : 'Create server';
}
function generatePassword(n = 16) {
  const a = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789',
    r = crypto.getRandomValues(new Uint32Array(n));
  return [...r].map((x) => a[x % a.length]).join('');
}
async function createServer(startAnyway) {
  if (newServerState.busy) return;
  if (
    changedFiles().length &&
    !confirm(
      `You have unsaved settings changes for ${state.servers.find((s) => s.id === state.server)?.name || state.server}` +
        `. Creating the new server switches to it and drops those changes.\n\nContinue?`,
    )
  )
    return;
  const body = newServerRequest(false);
  if (startAnyway) body.startAnyway = true;
  newServerState.busy = true;
  const b = $('#nwCreate');
  if (b) {
    b.disabled = true;
    b.textContent = 'Creating…';
  }
  let j;
  try {
    j = await apiRequest('api/new-server', { method: 'POST', body: JSON.stringify(body) });
  } catch (err) {
    newServerState.busy = false;
    if (err.code === 'preflight') {
      const why = (err.data?.checks || [])
        .filter((c) => c.level !== 'ok')
        .map((c) => '• ' + c.text)
        .join('\n');
      const choice = confirm(
        `Starting a new server now may not be safe:\n\n${why}\n\nOK = create it and start it ` +
          `anyway\nCancel = go back (you can untick “Start it now” to only create it)`,
      );
      if (choice) return createServer(true);
    } else toast('Not created: ' + err.message, true);
    if (state.cat === NEW_PAGE) {
      $('#main').innerHTML = newServerPageHtml();
      wireNewServerPage();
      checkNewServer();
    }
    return;
  }
  newServerState.busy = false;
  const name = j.plan.name;
  newServerState.f = null;
  newServerState.def = null;
  newServerState.touched = {};
  newServerState.plan = null;
  newServerState.problems = [];
  try {
    const s = await apiRequest('api/servers');
    state.servers = s.servers;
  } catch {
    // keep the old list; the next refresh fills it in
  }
  state.cat = 'Administration';
  state.server = null;
  fillServerDropdown(j.server);
  await loadServer(j.server);
  if (j.job) {
    state._watch = j.server + j.job.started;
    openServerLog();
    refreshServerStatus();
  }
  const imp = j.plan.world,
    started = !!body.start;
  toast(
    `Created ${name} in ${j.path}.` +
      (imp
        ? ` Importing the world${started ? ', then starting (the first start downloads the game and mods and can take a long time)' : ''}` +
          `. Follow along in the Server log.`
        : j.job
          ? ' Starting: the first start downloads the game and mods and can take a long time.'
          : ' Start it with Start or ./start.sh when you’re ready.') +
      (j.notes?.length ? '\n' + j.notes.join('\n') : ''),
  );
}
