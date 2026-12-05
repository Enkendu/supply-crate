/* ---------- rendering ---------- */
function renderNav() {
  const count = (cat) => CATALOG.filter((c) => c.c === cat && matchesSearch(c)).length;
  const changed = (cat) => CATALOG.filter((c) => c.c === cat && !isDefaultValue(c, readSetting(c))).length;
  let h = '';
  if (state.mode === 'api')
    h +=
      `<h3>Servers</h3><a class="${state.cat === NEW_PAGE ? 'on' : ''}" data-cat="${NEW_PAGE}"><span>＋ ` +
      `New server</span></a><a class="${state.cat === DISCORD_PAGE ? 'on' : ''}" ` +
      `data-cat="${DISCORD_PAGE}"><span>Discord bot</span></a>`;
  if (state.mode === 'api' && state.server)
    h +=
      `<h3>Server</h3><a class="${state.cat === PLAYERS_PAGE ? 'on' : ''}" data-cat="${PLAYERS_PAGE}">` +
      `<span>${PLAYERS_PAGE}</span><span class="n">${playersState.data?.online ? playersState.data.players.length + ' online' : ''}` +
      `</span></a><a class="${state.cat === MODS_PAGE ? 'on' : ''}" data-cat="${MODS_PAGE}">` +
      `<span>${MODS_PAGE}</span><span class="n">${(() => {
        const u =
          modsState.sid === state.server && modsState.data
            ? modsState.data.mods.filter((m) => m.status === 'update').length
            : 0;
        return u ? `<span class="d">${u} update${u > 1 ? 's' : ''}</span>` : state.env ? getModIds().length : '';
      })()}` +
      `</span></a><a class="${state.cat === SCHEDULES_PAGE ? 'on' : ''}" data-cat="${SCHEDULES_PAGE}">` +
      `<span>${SCHEDULES_PAGE}</span>${schedulesNavBadge()}</a><a ` +
      `class="${state.cat === BACKUPS_PAGE ? 'on' : ''}" data-cat="${BACKUPS_PAGE}">` +
      `<span>${BACKUPS_PAGE}</span><span class="n">${backupsState.data ? backupsState.data.items.filter((i) => i.kind === 'backup').length : ''}` +
      `</span></a><a class="${state.cat === LAUNCH_PAGE ? 'on' : ''}" data-cat="${LAUNCH_PAGE}">` +
      `<span>${LAUNCH_PAGE}</span>${launchLineNavBadge()}</a><a class="rmnav ${state.cat === REMOVE_PAGE ? 'on' : ''}" ` +
      `data-cat="${REMOVE_PAGE}"><span>${REMOVE_PAGE}…</span></a>`;
  h += '<h3>Settings</h3>';
  for (const cat of CATEGORY_ORDER) {
    const ch = state.G || state.M ? changed(cat) : 0;
    h +=
      `<a class="${state.cat === cat ? 'on' : ''}" data-cat="${escapeHtml(cat)}">` +
      `<span>${escapeHtml(cat)}</span><span>${ch ? `<span class="d">${ch}✎</span> ` : ''}<span ` +
      `class="n">${count(cat)}</span></span></a>`;
  }
  h += '<h3>Advanced</h3>';
  for (const p of ADVANCED_PAGES)
    h += `<a class="${state.cat === p ? 'on' : ''}" data-cat="${escapeHtml(p)}"><span>${escapeHtml(p)}</span></a>`;
  $('#nav').innerHTML = h;
  $('#nav')
    .querySelectorAll('a')
    .forEach(
      (a) =>
        (a.onclick = () => {
          if (a.dataset.cat === NEW_PAGE) return openNewServerPage();
          if (a.dataset.cat === DISCORD_PAGE) return openDiscordPage();
          if (a.dataset.cat === SCHEDULES_PAGE) return openSchedulesPage();
          state.cat = a.dataset.cat;
          render();
          $('#main').scrollTop = 0;
        }),
    );
}
function matchesSearch(c) {
  if (!state.q) return true;
  const q = state.q.toLowerCase();
  return c.l.toLowerCase().includes(q) || c.k.toLowerCase().includes(q) || c.h?.toLowerCase().includes(q);
}

function controlHtml(id, t, v, c, disabled) {
  const dis = disabled ? 'disabled' : '';
  const unset = v === undefined,
    shown = unset ? (c?.d ?? '') : v;
  if (t === 'b')
    return (
      `<label class="sw"><input type="checkbox" data-id="${id}" data-t="b" ${isTruthy(shown) ? 'checked' : ''}` +
      ` ${dis}><span></span></label><span class="help ${unset ? 'unset' : ''}">${isTruthy(shown) ? 'On' : 'Off'}` +
      `</span>`
    );
  if (t === 'n' || t === 'i') {
    const has = c && c.mn !== '' && c.mx !== '';
    const num = shown === '' ? '' : formatNumber(shown);
    const step = t === 'i' ? c?.st || 1 : Number(c?.mx) > 100 && Number(c?.st) > 0.1 ? c.st : 0.1;
    const slider = has
      ? `<input type="range" data-id="${id}" data-t="${t}" min="${c.mn}" max="${c.mx}" step="${step}" ` +
        `value="${num === '' ? c.mn : Math.min(Math.max(Number(num), Number(c.mn)), Number(c.mx))}" ${dis}` +
        `>`
      : '';
    return (
      `${slider}<input type="number" class="${unset ? 'unset' : ''}" data-id="${id}" data-t="${t}" ` +
      `step="${t === 'i' ? 1 : 0.1}" value="${escapeHtml(num)}" ${dis}>`
    );
  }
  return (
    `<input type="${t === 'p' ? 'password' : 'text'}" class="${unset ? 'unset' : ''}" ` +
    `data-id="${id}" data-t="${t}" value="${escapeHtml(shown)}" ${dis}` +
    ` ${t === 'p' ? 'autocomplete="off"' : ''}>${t === 'p' ? `<button class="btn small" data-peek="${id}">Show</button>` : ''}`
  );
}

function settingRowHtml(c) {
  const v = readSetting(c),
    changed = !isDefaultValue(c, v);
  const envKey = ENV_OVERRIDES[c.k.toLowerCase()],
    envOn = envKey && state.env;
  const edited = v !== originalSetting(c);
  const tags =
    (edited ? '<span class="tag uns">unsaved</span>' : '') +
    (v === undefined ? '<span class="tag def">default</span>' : '') +
    (envOn ? `<span class="tag env">server.env wins</span>` : '');
  const help = c.h && !envOn ? `<div class="help">${escapeHtml(c.h)}</div>` : '';
  const envHelp = envOn
    ? `<div class="help">Set at the top of this page (server.env) — that value is what the server uses.</div>`
    : '';
  const reset =
    v !== undefined
      ? `<button class="btn small" data-reset="${escapeHtml(c.k)}" ` +
        `title="Remove from file and use the game default">Use default</button>`
      : '';
  return (
    `<div class="row ${changed ? 'changed' : ''} ${edited ? 'edited' : ''}">\n` +
    `    <div><div class="lab">${escapeHtml(c.l)}${tags}</div><div class="key">${escapeHtml(c.k)} ` +
    `· ${settingFilesLabel(c)}${c.d !== '' ? ` · default ${escapeHtml(c.d)}` : ''}` +
    `</div>${help}${envHelp}</div>\n` +
    `    <div class="ctl">${controlHtml('c:' + c.k, c.t, v, c, false)}</div>\n` +
    `    <div class="acts">${reset}</div>\n` +
    `  </div>`
  );
}

function launchOptionTokens() {
  return (state.env?.get('ARK_EXTRA_OPTS') || '').trim().split(/\s+/).filter(Boolean);
}
function parseLaunchOptions() {
  const toks = launchOptionTokens(),
    flags = new Set(),
    other = [];
  let event = '';
  for (const tk of toks) {
    const f = LAUNCH_FLAGS.find(([fl]) => fl.toLowerCase() === tk.toLowerCase());
    const ev = tk.match(/^-ActiveEvent=(.*)$/i);
    if (f) flags.add(f[0]);
    else if (ev) event = ev[1];
    else other.push(tk);
  }
  return { flags, event, other };
}
function writeLaunchOptions(p) {
  const toks = [...LAUNCH_FLAGS.map(([f]) => f).filter((f) => p.flags.has(f))];
  if (p.event) toks.push('-ActiveEvent=' + p.event);
  toks.push(...p.other);
  state.env.set('ARK_EXTRA_OPTS', toks.join(' '));
}
function launchOptionsHtml() {
  const p = parseLaunchOptions(),
    be = isTruthy(state.env.get('DISABLE_BATTLEYE') || 'false');
  const sw = (attr, on) =>
    `<label class="sw"><input type="checkbox" ${attr} ${on ? 'checked' : ''}><span></span></label>` +
    `<span class="help">${on ? 'On' : 'Off'}</span>`;
  let h =
    `<h2>Launch options (server.env)</h2><div class="note">Switches passed to the server when it ` +
    `starts. They apply after a Restart.${state.mode === 'api' ? ' See the whole command line under <a href="#" data-golaunch>Launch line</a>.' : ''}` +
    `</div>`;
  h += `<div id="llLive">${launchLineLiveNote()}</div>`;
  h +=
    `<div class="row"><div><div class="lab">Disable BattlEye anti-cheat</div><div ` +
    `class="key">DISABLE_BATTLEYE</div></div><div class="ctl">${sw('data-be', be)}</div><div></div>` +
    `</div>`;
  const evs = [...ACTIVE_EVENTS];
  if (p.event && !evs.some(([v]) => v.toLowerCase() === p.event.toLowerCase())) evs.push([p.event, p.event]);
  const eventOption = ([v, l]) =>
    `<option value="${escapeHtml(v)}" ${v.toLowerCase() === p.event.toLowerCase() ? 'selected' : ''}` +
    `>${escapeHtml(l)}</option>`;
  h +=
    `<div class="row"><div><div class="lab">Active event</div><div class="key">-ActiveEvent</div>` +
    `<div class="help">Seasonal decorations, dinos and loot</div></div><div class="ctl"><select ` +
    `class="btn" data-event>${evs.map(eventOption).join('')}` +
    `</select></div><div></div></div>`;
  for (const [f, l, hl] of LAUNCH_FLAGS) {
    h +=
      `<div class="row"><div><div class="lab">${escapeHtml(l)}</div><div class="key">${escapeHtml(f)}` +
      `</div>${hl ? `<div class="help">${escapeHtml(hl)}</div>` : ''}</div><div ` +
      `class="ctl">${sw(`data-flag="${escapeHtml(f)}"`, p.flags.has(f))}</div><div></div></div>`;
  }
  h +=
    `<div class="row"><div><div class="lab">Other launch options</div><div ` +
    `class="key">ARK_EXTRA_OPTS</div><div class="help">Anything else, separated by spaces, e.g. ` +
    `<code>-clusterid=mycluster</code></div></div><div class="ctl"><input type="text" ` +
    `data-otherlaunch value="${escapeHtml(p.other.join(' '))}" spellcheck="false"></div><div></div>` +
    `</div>`;
  return h;
}
function serverEnvHtml() {
  if (!state.env) return '';
  let h =
    `<h2>Launch settings (server.env)</h2><div class="note">These are passed on the command line and ` +
    `override the same settings in the INI files.</div>`;
  for (const [k, l, t] of ENV_FIELDS) {
    const v = state.env.get(k) ?? '';
    if (t === 'mods' && state.mode === 'api') {
      h +=
        `<div class="row"><div><div class="lab">${escapeHtml(l)}</div><div class="key">${k}</div><div ` +
        `class="help">Names, pictures and updates from the Steam Workshop are on the Mods page.</div>` +
        `</div><div class="ctl" style="flex-direction:column;align-items:flex-start;gap:8px"><div ` +
        `id="modSummary">${modsSummaryHtml()}</div><button class="btn small" data-mdgo>Manage ` +
        `mods…</button></div><div></div></div>`;
      if (modsState.sid !== state.server && !modsState.loading) setTimeout(() => loadMods(), 0);
    } else if (t === 'mods') {
      const ids = v
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      const modRow = (id, i) =>
        `<div class="m"><input type="text" value="${escapeHtml(id)}" data-mod="${i}">` +
        `<button class="btn small" data-modup="${i}" title="Move up">↑</button>` +
        `<button class="btn small" data-moddel="${i}" title="Remove">✕</button></div>`;
      h +=
        `<div class="row"><div><div class="lab">${escapeHtml(l)}</div><div class="key">${k}</div><div ` +
        `class="help">First in the list loads first. Find IDs in the Steam Workshop URL.</div></div><div ` +
        `class="ctl"><div class="modlist">${ids.map(modRow).join('')}` +
        `<div><button class="btn small" data-modadd>+ Add mod</button></div></div></div><div></div></div>`;
    } else
      h +=
        `<div class="row"><div><div class="lab">${escapeHtml(l)}</div><div class="key">${k}</div></div>` +
        `<div class="ctl">${controlHtml('e:' + k, t, v, null, false)}</div><div></div></div>`;
  }
  h += launchOptionsHtml();
  return h + '<h2>Game settings</h2>';
}

function settingsPageHtml() {
  const list = CATALOG.filter(
    (c) =>
      (state.q ? true : c.c === state.cat) &&
      matchesSearch(c) &&
      (!state.onlyChanged || !isDefaultValue(c, readSetting(c))),
  );
  let h = settingsToolbarHtml();
  if (!state.q && state.cat === 'Administration' && state.warnings?.length)
    h += state.warnings.map((w) => `<div class="note warn">${escapeHtml(w)}</div>`).join('');
  if (!state.q && state.cat === 'Administration' && state.mode === 'api')
    h += launchLineAdminNotes() + schedulesAdminRowHtml();
  if (!state.q && state.cat === 'Administration') h += serverEnvHtml();
  if (!state.q && state.cat === 'Engrams & Crafting')
    h +=
      `<div class="note">Item recipes are changed on the <a href="#" data-crgo>Crafting costs</a> ` +
      `page, single items’ stack sizes on the <a href="#" data-stgo>Stack sizes</a> page, and single ` +
      `engrams’ levels and costs on the <a href="#" data-engo>Engrams</a> page.</div>`;
  if (state.q) {
    for (const cat of CATEGORY_ORDER) {
      const l = list.filter((c) => c.c === cat);
      if (l.length) h += `<h2>${escapeHtml(cat)}</h2>` + l.map(settingRowHtml).join('');
    }
  } else h += list.map(settingRowHtml).join('');
  if (!list.length) h += '<div class="empty">No settings match.</div>';
  return h;
}
function settingsToolbarHtml() {
  return (
    `<div class="toolbar"><input type="search" id="q" placeholder="Search all settings (name or INI key)…" ` +
    `value="${escapeHtml(state.q)}"><label><input type="checkbox" ` +
    `id="onlyChanged" ${state.onlyChanged ? 'checked' : ''}> Only changed from default</label></div>` +
    `<div class="help" style="margin:-4px 0 12px">Gold rows differ from the game default. A blue ` +
    `edge marks unsaved edits. Settings take effect ` +
    `${state.mode === 'api' ? 'after you click <b>Restart</b>' : 'after <code>./stop.sh</code> then <code>./start.sh</code>'}` +
    `.</div>`
  );
}

function statsPageHtml() {
  let h =
    `<div class="note">Multipliers for each stat (Game.ini). 1 = default. Leave blank to use the ` +
    `game default.</div><div class="statwrap"><table class="stats"><tr><th>` +
    `</th>${STAT_NAMES.map((n) => `<th>${n}</th>`).join('')}</tr>`;
  for (const [key, label] of STAT_ROWS) {
    h += `<tr><td style="white-space:nowrap">${label}<div class="key">${key}</div></td>`;
    for (let i = 0; i < 12; i++) {
      const v = state.M?.get(GAME_SECTION, `${key}[${i}]`);
      h +=
        `<td><input type="number" step="0.1" class="${v !== undefined ? 'set' : ''}" data-stat="${key}" ` +
        `data-i="${i}" value="${v !== undefined ? escapeHtml(formatNumber(v)) : ''}" placeholder="1">` +
        `</td>`;
    }
    h += '</tr>';
  }
  return h + '</table></div>';
}

function listsPageHtml() {
  let h =
    `<div class="note">Settings that repeat once per entry (Game.ini). One entry per line, exactly ` +
    `as ARK expects. Blank lines are dropped. Crafting costs, stack sizes, engrams, loot and spawns are easier ` +
    `to change on the <a href="#" data-crgo>Crafting costs</a>, <a href="#" data-stgo>Stack sizes</a>, ` +
    `<a href="#" data-engo>Engrams</a>, <a href="#" data-ltgo>Loot crates</a> and <a href="#" data-dsgo>Dino ` +
    `spawns</a> pages.</div>`;
  const present = new Set((state.M?.entries(GAME_SECTION) || []).map(([k]) => k.replace(/\[\d+\]$/, '')));
  const shown = Object.keys(LIST_FAMILIES).filter((k) => present.has(k) || state.extraFams.has(k));
  for (const k of shown) {
    const vals = state.M.getAll(GAME_SECTION, k).filter((v) => v !== '');
    h +=
      `<div class="fam"><div class="h"><div><b>${escapeHtml(LIST_FAMILIES[k])}</b> <span ` +
      `class="key">${k} · ${vals.length} entr${vals.length === 1 ? 'y' : 'ies'}</span></div><button ` +
      (`class="btn small" data-famdel="${k}" title="${vals.length ? 'Delete every entry in this list' : 'Remove this empty box'}` +
        `">${vals.length ? 'Delete list' : 'Remove'}`) +
      `</button></div><textarea rows="${Math.min(14, Math.max(3, vals.length + 1))}" data-fam="${k}" ` +
      `spellcheck="false" wrap="off">${escapeHtml(vals.join('\n'))}</textarea></div>`;
  }
  const missing = Object.keys(LIST_FAMILIES).filter((k) => !present.has(k) && !state.extraFams.has(k));
  h +=
    `<div class="fam"><div class="h"><b>Add a list</b></div><div class="ctl"><select id="famAdd" ` +
    `class="btn">${missing.map((k) => `<option value="${k}">${escapeHtml(LIST_FAMILIES[k])} (${k})</option>`).join('')}` +
    `</select><button class="btn" id="famAddBtn">Add</button></div></div>`;
  return h;
}

function otherFileEntries() {
  const out = [];
  const fam = new Set(Object.keys(LIST_FAMILIES).map((k) => k.toLowerCase()));
  const stat = new Set(STAT_ROWS.map((r) => r[0].toLowerCase()));
  for (const f of ['G', 'M']) {
    if (!state[f]) continue;
    for (const sec of state[f].sections()) {
      const sl = sec.toLowerCase();
      if (CLIENT_SECTIONS.includes(sl)) continue;
      const seen = new Set();
      for (const [k, v] of state[f].entries(sec)) {
        const base = k.replace(/\[\d+\]$/, '').toLowerCase();
        if (fam.has(base) || stat.has(base)) continue;
        const known =
          KNOWN_KEYS.has(k.toLowerCase()) &&
          (sl === GUS_SECTION.toLowerCase() ||
            sl === GAME_SECTION ||
            sl === 'sessionsettings' ||
            sl === 'messageoftheday' ||
            sl === '/script/engine.gamesession');
        if (known || seen.has(k.toLowerCase())) continue;
        seen.add(k.toLowerCase());
        out.push({ f, sec, k, v });
      }
    }
  }
  return out;
}
function otherSettingsPageHtml() {
  const list = otherFileEntries();
  let h =
    `<div class="note">Settings found in your files that this editor doesn't have a friendly name ` +
    `for yet (mod settings, map sections, rare keys). They're kept exactly as they are unless you ` +
    `change them here. Player-only sections (graphics, audio, key binds) are hidden; ARK ignores ` +
    `them on a server.</div>`;
  let lastSec = '';
  list.forEach((e, i) => {
    const head = `${e.f === 'G' ? 'GameUserSettings.ini' : 'Game.ini'} — [${e.sec}]`;
    if (head !== lastSec) {
      h += `<h2>${escapeHtml(head)}</h2>`;
      lastSec = head;
    }
    const t = guessSettingType(e.v);
    h +=
      `<div class="row"><div><div class="lab">${escapeHtml(labelFromKey(e.k))}</div><div ` +
      `class="key">${escapeHtml(e.k)}</div></div><div class="ctl">${controlHtml('o:' + i, t, e.v, null, false)}` +
      `</div><div class="acts"><button class="btn small" data-odel="${i}" ` +
      `title="Remove this line">Remove</button></div></div>`;
  });
  if (!list.length) h += '<div class="empty">Nothing extra found.</div>';
  h +=
    `<h2>Add a custom setting</h2><div class="fam"><div class="help" style="margin-bottom:8px">For ` +
    `anything not listed in the editor, such as a mod’s settings or a rare ARK option. Check the ` +
    `exact spelling in the mod’s or ARK’s documentation.</div>\n` +
    `    <div class="ctl" style="flex-wrap:wrap">\n` +
    `      <select class="btn" id="cfWhere">\n` +
    `        <option value="G|ServerSettings">GameUserSettings.ini — [ServerSettings]</option>\n` +
    `        <option value="M|${GAME_SECTION}">Game.ini — [${GAME_SECTION}]</option>\n` +
    `        <option value="G|">GameUserSettings.ini — other section…</option>\n` +
    `        <option value="M|">Game.ini — other section…</option>\n` +
    `      </select>\n` +
    `      <input type="text" id="cfSec" placeholder="Section name, e.g. StructuresPlus" ` +
    `style="width:220px" hidden>\n` +
    `      <input type="text" id="cfKey" placeholder="Setting name" style="width:240px" ` +
    `spellcheck="false">\n` +
    `      <input type="text" id="cfVal" placeholder="Value" style="width:160px" ` +
    `spellcheck="false">\n` +
    `      <button class="btn" id="cfAdd">Add</button>\n` +
    `    </div></div>`;
  return h;
}
function rawFilesPageHtml() {
  let h =
    `<div class="note warn">Direct text editing. Click “Apply text” to load your edits back into the ` +
    `editor.</div>`;
  for (const f of ['G', 'M', 'env'])
    if (state[f]) {
      h +=
        `<div class="fam"><div class="h"><b>${escapeHtml(state.names[f])}</b><button class="btn small" ` +
        `data-rawapply="${f}">Apply text</button></div><textarea rows="18" data-raw="${f}" ` +
        `spellcheck="false">${escapeHtml(state[f].text())}</textarea></div>`;
    }
  return h;
}

function welcomeHtml() {
  if (state.mode === 'api')
    return (
      `<div class="welcome"><h2>No servers found</h2><p>Supply Crate looks for folders next to it that ` +
      `contain <code>compose.yaml</code> and a <code>config/</code> folder.</p></div>`
    );
  return (
    `<div class="welcome"><h2>Edit your ARK server's settings</h2>\n` +
    `  <ol>\n` +
    `    <li>Click <b>Open server folder</b> and choose a server's folder, e.g. ` +
    `<code>ArkServers/Island-Server</code>. (Chrome or Edge; allow edit access when asked.)</li>\n` +
    `    <li>Change settings. Changed rows turn gold. Use the search box to find anything.</li>\n` +
    `    <li>Click <b>Save</b>. The previous files are kept in <code>config-backups/</code>.</li>\n` +
    `    <li>Restart the server so it picks them up: <code>./stop.sh</code> then ` +
    `<code>./start.sh</code>.</li>\n` +
    `  </ol>\n` +
    `  <p class="help">Using Firefox? Use <b>Open files…</b> to pick ` +
    `<code>GameUserSettings.ini</code>, <code>Game.ini</code> and optionally ` +
    `<code>server.env</code>. Save will download the edited files for you to copy back.</p></div>`
  );
}

let navRefreshTimer;
function render() {
  renderNav();
  const has = state.G || state.M;
  const main = $('#main');
  setPlayersAutoRefresh(state.cat === PLAYERS_PAGE);
  $('#btnPlayers').textContent = state.cat === PLAYERS_PAGE ? 'Settings' : 'Players';
  $('#btnBackups').textContent = state.cat === BACKUPS_PAGE ? 'Settings' : 'Backups';
  $('#btnLaunch').textContent = state.cat === LAUNCH_PAGE ? 'Settings' : 'Launch line';
  setLaunchLineAutoRefresh(state.cat === LAUNCH_PAGE && state.mode === 'api');
  setDiscordAutoRefresh(state.cat === DISCORD_PAGE && state.mode === 'api');
  setSchedulesAutoRefresh(state.cat === SCHEDULES_PAGE && state.mode === 'api');
  if (state.mode === 'api') {
    const sel = $('#serverSel');
    const v = state.cat === NEW_PAGE ? '__new' : state.server || '__new';
    if (sel.value !== v) sel.value = v;
  }
  if (state.cat === SCHEDULES_PAGE && state.mode === 'api' && state.server) {
    main.innerHTML = schedulesPageHtml();
    wireSchedulesPage();
    if (!schedulesState.data) loadSchedules();
    updateSaveButton();
    return;
  }
  if (state.cat === DISCORD_PAGE && state.mode === 'api') {
    main.innerHTML = discordPageHtml();
    wireDiscordPage();
    if (!discordState.data) loadDiscordStatus();
    updateSaveButton();
    return;
  }
  if (state.cat === NEW_PAGE && state.mode === 'api') {
    main.innerHTML = newServerPageHtml();
    wireNewServerPage();
    if (!newServerState.def && !newServerState.err) loadNewServerDefaults();
    else if (newServerState.f) checkNewServer();
    updateSaveButton();
    return;
  }
  if (state.cat === PLAYERS_PAGE && state.mode === 'api' && state.server) {
    main.innerHTML = playersPageHtml();
    wirePlayersPage();
    updateSaveButton();
    return;
  }
  if (state.cat === BACKUPS_PAGE && state.mode === 'api' && state.server) {
    main.innerHTML = backupsPageHtml();
    wireBackupsPage();
    updateSaveButton();
    return;
  }
  if (state.cat === MODS_PAGE && state.mode === 'api' && state.server) {
    main.innerHTML = modsPageHtml();
    wireModsPage();
    if (
      modsState.sid !== state.server ||
      (!modsState.data && !modsState.loading) ||
      modsState.forIds !== getModIds().join(',')
    )
      loadMods();
    updateSaveButton();
    return;
  }
  if (state.cat === REMOVE_PAGE && state.mode === 'api' && (state.server || removeState.sid)) {
    main.innerHTML = removePageHtml();
    wireRemovePage();
    updateSaveButton();
    return;
  }
  if (state.cat === LAUNCH_PAGE && state.mode === 'api' && state.server) {
    main.innerHTML = launchPageHtml();
    wireLaunchPage();
    updateSaveButton();
    return;
  }
  if (!has) {
    main.innerHTML = welcomeHtml();
    updateSaveButton();
    return;
  }
  if (state.cat === CRAFTING_PAGE) {
    if (state.mode === 'api' && (gameData.sid !== state.server || !gameData.data)) loadGameData();
    main.innerHTML = craftingPageHtml();
    wireSettingsPage();
    wireCraftingPage();
    updateSaveButton();
    return;
  }
  if (state.cat === STACK_SIZES_PAGE) {
    if (state.mode === 'api' && (gameData.sid !== state.server || !gameData.data)) loadGameData();
    main.innerHTML = stackSizesPageHtml();
    wireSettingsPage();
    wireStackSizesPage();
    updateSaveButton();
    return;
  }
  if (state.cat === ENGRAMS_PAGE) {
    if (state.mode === 'api' && (gameData.sid !== state.server || !gameData.data)) loadGameData();
    main.innerHTML = engramsPageHtml();
    wireSettingsPage();
    wireEngramsPage();
    updateSaveButton();
    return;
  }
  if (state.cat === LOOT_PAGE) {
    if (state.mode === 'api' && (gameData.sid !== state.server || !gameData.data)) loadGameData();
    main.innerHTML = lootPageHtml();
    wireSettingsPage();
    wireLootPage();
    updateSaveButton();
    return;
  }
  if (state.cat === DINO_PAGE) {
    if (state.mode === 'api' && (gameData.sid !== state.server || !gameData.data)) loadGameData();
    main.innerHTML = dinoPageHtml();
    wireSettingsPage();
    wireDinoPage();
    updateSaveButton();
    return;
  }
  if (state.cat === 'Stats multipliers') main.innerHTML = statsPageHtml();
  else if (state.cat === 'Lists & overrides') main.innerHTML = listsPageHtml();
  else if (state.cat === 'Other settings in your files') main.innerHTML = otherSettingsPageHtml();
  else if (state.cat === 'Raw files') main.innerHTML = rawFilesPageHtml();
  else main.innerHTML = settingsPageHtml();
  wireSettingsPage();
  updateSaveButton();
}

function applyControlValue(id, t, raw) {
  let v = raw;
  if (t === 'b') v = raw ? 'True' : 'False';
  else if (t === 'n' || t === 'i') {
    if (raw === '' || raw == null) return;
    v = t === 'i' ? String(Math.round(Number(raw))) : formatArkFloat(raw);
  }
  const [kind, key] = [id.slice(0, 1), id.slice(2)];
  if (kind === 'c')
    writeSetting(
      CATALOG.find((c) => c.k === key),
      v,
    );
  else if (kind === 'e') state.env.set(key, v);
  else if (kind === 'o') {
    const e = otherFileEntries()[Number(key)];
    setKeepingOriginalText(e.f, e.sec, e.k, v);
  }
}

function wireSettingsPage() {
  document.querySelectorAll('[data-crgo]').forEach(
    (a) =>
      (a.onclick = (e) => {
        e.preventDefault();
        state.cat = CRAFTING_PAGE;
        render();
        $('#main').scrollTop = 0;
      }),
  );
  document.querySelectorAll('[data-stgo]').forEach(
    (a) =>
      (a.onclick = (e) => {
        e.preventDefault();
        state.cat = STACK_SIZES_PAGE;
        render();
        $('#main').scrollTop = 0;
      }),
  );
  document.querySelectorAll('[data-engo]').forEach(
    (a) =>
      (a.onclick = (e) => {
        e.preventDefault();
        state.cat = ENGRAMS_PAGE;
        render();
        $('#main').scrollTop = 0;
      }),
  );
  document.querySelectorAll('[data-ltgo]').forEach(
    (a) =>
      (a.onclick = (e) => {
        e.preventDefault();
        state.cat = LOOT_PAGE;
        render();
        $('#main').scrollTop = 0;
      }),
  );
  document.querySelectorAll('[data-dsgo]').forEach(
    (a) =>
      (a.onclick = (e) => {
        e.preventDefault();
        state.cat = DINO_PAGE;
        render();
        $('#main').scrollTop = 0;
      }),
  );
  const main = $('#main');
  const q = $('#q');
  if (q) {
    q.oninput = () => {
      state.q = q.value;
      const pos = q.selectionStart;
      render();
      const n = $('#q');
      n.focus();
      n.setSelectionRange(pos, pos);
    };
  }
  const oc = $('#onlyChanged');
  if (oc)
    oc.onchange = () => {
      state.onlyChanged = oc.checked;
      render();
    };
  main.querySelectorAll('[data-id]').forEach((el) => {
    const id = el.dataset.id,
      t = el.dataset.t;
    const ev =
      el.type === 'range' || el.type === 'number' || el.type === 'text' || el.type === 'password' ? 'input' : 'change';
    el.addEventListener(ev, () => {
      const val = el.type === 'checkbox' ? el.checked : el.value;
      if (el.type === 'range') {
        const n = el.parentElement.querySelector('input[type=number]');
        if (n) {
          n.value = formatNumber(val);
          n.classList.remove('unset');
        }
      }
      if (el.type === 'number') {
        const r = el.parentElement.querySelector('input[type=range]');
        if (r && el.value !== '') r.value = el.value;
        el.classList.remove('unset');
      }
      if (el.type === 'checkbox') {
        const lbl = el.closest('.ctl').querySelector('.help');
        if (lbl) {
          lbl.textContent = el.checked ? 'On' : 'Off';
          lbl.classList.remove('unset');
        }
      }
      applyControlValue(id, t, val);
      const row = el.closest('.row');
      if (row && id.startsWith('c:')) {
        const c = CATALOG.find((x) => x.k === id.slice(2));
        row.classList.toggle('changed', !isDefaultValue(c, readSetting(c)));
        row.classList.toggle('edited', readSetting(c) !== originalSetting(c));
      }
      updateSaveButton();
      clearTimeout(navRefreshTimer);
      navRefreshTimer = setTimeout(renderNav, 250);
    });
  });
  main.querySelectorAll('[data-peek]').forEach(
    (b) =>
      (b.onclick = () => {
        const i = b.previousElementSibling;
        i.type = i.type === 'password' ? 'text' : 'password';
        b.textContent = i.type === 'password' ? 'Show' : 'Hide';
      }),
  );
  main.querySelectorAll('[data-reset]').forEach(
    (b) =>
      (b.onclick = () => {
        clearSetting(CATALOG.find((c) => c.k === b.dataset.reset));
        render();
      }),
  );
  main.querySelectorAll('[data-odel]').forEach(
    (b) =>
      (b.onclick = () => {
        const e = otherFileEntries()[Number(b.dataset.odel)];
        state[e.f].remove(e.sec, e.k);
        render();
      }),
  );
  main.querySelectorAll('[data-stat]').forEach(
    (el) =>
      (el.oninput = () => {
        const k = `${el.dataset.stat}[${el.dataset.i}]`;
        if (el.value === '') state.M.remove(GAME_SECTION, k);
        else setKeepingOriginalText('M', GAME_SECTION, k, formatArkFloat(el.value));
        el.classList.toggle('set', el.value !== '');
        updateSaveButton();
      }),
  );
  main.querySelectorAll('[data-fam]').forEach(
    (el) =>
      (el.oninput = () => {
        state.M.setAll(
          GAME_SECTION,
          el.dataset.fam,
          el.value
            .split('\n')
            .map((s) => s.trim())
            .filter(Boolean),
        );
        updateSaveButton();
      }),
  );
  main.querySelectorAll('[data-famdel]').forEach(
    (b) =>
      (b.onclick = () => {
        const k = b.dataset.famdel,
          n = state.M.getAll(GAME_SECTION, k).length;
        if (n && !confirm(`Delete all ${n} entries in “${LIST_FAMILIES[k]}”? (You can still undo by not saving.)`))
          return;
        state.M.setAll(GAME_SECTION, k, []);
        state.extraFams.delete(k);
        render();
      }),
  );
  const fa = $('#famAddBtn');
  if (fa)
    fa.onclick = () => {
      const k = $('#famAdd').value;
      if (k) {
        state.extraFams.add(k);
        render();
      }
    };
  main.querySelectorAll('[data-rawapply]').forEach(
    (b) =>
      (b.onclick = () => {
        const f = b.dataset.rawapply,
          ta = main.querySelector(`[data-raw="${f}"]`);
        const orig = state[f].orig;
        state[f] = f === 'env' ? new EnvFile(ta.value) : new IniFile(ta.value);
        state[f].orig = orig;
        toast('Text applied.');
        render();
      }),
  );
  // launch options
  const be = main.querySelector('[data-be]');
  if (be)
    be.onchange = () => {
      state.env.set('DISABLE_BATTLEYE', be.checked ? 'true' : 'false');
      render();
    };
  const evSel = main.querySelector('[data-event]');
  if (evSel)
    evSel.onchange = () => {
      const p = parseLaunchOptions();
      p.event = evSel.value;
      writeLaunchOptions(p);
      updateSaveButton();
    };
  main.querySelectorAll('[data-flag]').forEach(
    (el) =>
      (el.onchange = () => {
        const p = parseLaunchOptions();
        if (el.checked) p.flags.add(el.dataset.flag);
        else p.flags.delete(el.dataset.flag);
        writeLaunchOptions(p);
        render();
      }),
  );
  const ol = main.querySelector('[data-otherlaunch]');
  if (ol)
    ol.oninput = () => {
      const p = parseLaunchOptions();
      p.other = ol.value
        .trim()
        .split(/\s+/)
        .filter(Boolean)
        .filter(
          (tk) => !/^-ActiveEvent=/i.test(tk) && !LAUNCH_FLAGS.some(([f]) => f.toLowerCase() === tk.toLowerCase()),
        );
      writeLaunchOptions(p);
      updateSaveButton();
      const n = $('#llLive');
      if (n) n.innerHTML = launchLineLiveNote();
    };
  // custom setting
  const cw = $('#cfWhere');
  if (cw) {
    cw.onchange = () => {
      $('#cfSec').hidden = !cw.value.endsWith('|');
    };
    $('#cfAdd').onclick = () => {
      const [f, secFixed] = cw.value.split('|');
      const sec = secFixed || $('#cfSec').value.trim();
      const key = $('#cfKey').value.trim();
      const val = $('#cfVal').value.trim();
      if (!sec) {
        toast('Enter a section name.', true);
        return;
      }
      if (!/^[A-Za-z0-9_]+(\[\d+\])?$/.test(key)) {
        toast('Setting names use letters, numbers and _ only (e.g. MySettingName).', true);
        return;
      }
      const known = CATALOG.find((c) => c.k.toLowerCase() === key.toLowerCase());
      if (state[f].get(sec, key) !== undefined && !confirm(`${key} already exists there. Replace its value?`)) return;
      state[f].set(sec, key, val);
      updateSaveButton();
      toast(
        known
          ? `Added. “${known.l}” is a built-in setting, so it shows under ${known.c}.`
          : `Added ${key}=${val}. Remember to Save.`,
      );
      render();
    };
  }
  // mods
  const mg = main.querySelector('[data-mdgo]');
  if (mg)
    mg.onclick = () => {
      state.cat = MODS_PAGE;
      render();
      $('#main').scrollTop = 0;
    };
  const sg = main.querySelector('[data-scgo]');
  if (sg) sg.onclick = openSchedulesPage;
  const modsGet = () =>
    (state.env.get('GAME_MOD_IDS') || '')
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
  const modsSet = (a) => {
    state.env.set('GAME_MOD_IDS', a.filter(Boolean).join(','));
  };
  main.querySelectorAll('[data-mod]').forEach(
    (el) =>
      (el.oninput = () => {
        const a = modsGet();
        a[Number(el.dataset.mod)] = el.value.trim();
        modsSet(a);
        updateSaveButton();
      }),
  );
  main.querySelectorAll('[data-moddel]').forEach(
    (b) =>
      (b.onclick = () => {
        const a = modsGet();
        a.splice(Number(b.dataset.moddel), 1);
        modsSet(a);
        render();
      }),
  );
  main.querySelectorAll('[data-modup]').forEach(
    (b) =>
      (b.onclick = () => {
        const a = modsGet(),
          i = Number(b.dataset.modup);
        if (i > 0) {
          [a[i - 1], a[i]] = [a[i], a[i - 1]];
          modsSet(a);
          render();
        }
      }),
  );
  const ma = main.querySelector('[data-modadd]');
  if (ma)
    ma.onclick = () => {
      const id = prompt('Steam Workshop mod ID');
      if (id && /^\d+$/.test(id.trim())) {
        const a = modsGet();
        a.push(id.trim());
        modsSet(a);
        render();
      }
    };
}

function changedFiles() {
  return ['G', 'M', 'env'].filter((f) => state[f] && state[f].dirty());
}
function updateSaveButton() {
  const n = changedFiles().length;
  const b = $('#save');
  b.disabled = !n;
  b.textContent = n ? `Save (${n} file${n > 1 ? 's' : ''})` : 'Save';
  document.title = (n ? '● ' : '') + 'ARK Server Settings';
}
function toast(msg, err) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'toast' + (err ? ' err' : '');
  t.style.display = 'block';
  clearTimeout(t._h);
  t._h = setTimeout(() => (t.style.display = 'none'), err ? 9000 : 4000);
}
