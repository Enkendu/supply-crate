/* ---------- Dino spawns page (Game.ini: DinoSpawnWeightMultipliers, NPCReplacements, ConfigAdd- and
   ConfigSubtractNPCSpawnEntriesContainer) ---------- */
const MULT_KEY = 'DinoSpawnWeightMultipliers';
const REPL_KEY = 'NPCReplacements';
const ADD_KEY = 'ConfigAddNPCSpawnEntriesContainer';
const SUB_KEY = 'ConfigSubtractNPCSpawnEntriesContainer';
const OVR_KEY = 'ConfigOverrideNPCSpawnEntriesContainer';
const AREA_ID = 'NPCSpawnEntriesContainerClassString';
const dsState = { q: '', open: null, pick: null, pickQ: '' };

/* ---------- lines in Game.ini (parsed with parseUeValue from loot-crates.js) ---------- */
function dsLines(key, idKey) {
  return (state.M?.getAll(GAME_SECTION, key) || []).map((raw, i) => {
    let node = null;
    try {
      node = parseUeValue(raw);
    } catch {
      node = null;
    }
    const id = node && ueText(node, idKey);
    return { i, raw, node: id !== undefined ? node : null, id: id ?? null };
  });
}
function dsWrite(key, raws) {
  state.M.setAll(GAME_SECTION, key, raws);
  updateSaveButton();
}
// Change line I of KEY (FN gets its node); FN returning false removes the line.
function dsEditLine(key, idKey, i, fn) {
  const list = dsLines(key, idKey),
    e = list[i];
  if (!e?.node) return;
  const keep = fn(e.node) !== false;
  dsWrite(
    key,
    list.flatMap((x) => (x.i === i ? (keep ? [formatUe(e.node)] : []) : [x.raw])),
  );
  rerenderDinoPage();
}
function dsAddLine(key, node) {
  dsWrite(key, [...(state.M.getAll(GAME_SECTION, key) || []), formatUe(node)]);
  rerenderDinoPage();
}
// The first line of KEY for spawn area CLS, or null.
function dsAreaLine(key, cls) {
  return dsLines(key, AREA_ID).find((x) => sameCls(x.id, cls)) || null;
}

/* ---------- names ---------- */
function dsData() {
  return gameData.sid === state.server && !gameData.data?.scanning ? gameData.data : null;
}
function dinoInfo(cls) {
  const d = dsData();
  if (!d) return null;
  if (!gameData.dinoBy || gameData.dinoByOf !== d) {
    gameData.dinoBy = Object.fromEntries((d.dinos || []).map((x) => [x.cls.toLowerCase(), x]));
    gameData.dinoByOf = d;
  }
  return gameData.dinoBy[String(cls).toLowerCase()] || null;
}
function dinoName(cls) {
  if (!cls) return 'Nothing';
  const d = dinoInfo(cls);
  if (d) return d.name;
  const m = String(cls)
    .replace(/_C$/i, '')
    .match(/^(.*?)_Character_BP_?(.*)$/i);
  if (!m) return cls;
  const nice = (s) => s.replace(/_/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2');
  return nice(m[1]) + (m[2] ? ` (${nice(m[2])})` : '');
}
function tagNames(tag) {
  const names = [
    ...new Set(
      (dsData()?.dinos || []).filter((x) => x.tag.toLowerCase() === String(tag).toLowerCase()).map((x) => x.name),
    ),
  ];
  return names;
}
function areaLabel(cls) {
  const s = cls
    .replace(/_C$/, '')
    .replace(/DinoSpawnEntries_?/i, '')
    .replace(/^_+|_+$/g, '');
  return (
    s
      .split('_')
      .filter(Boolean)
      .map((w) => w.replace(/([a-z])([A-Z])/g, '$1 $2'))
      .join(' ') || cls
  );
}
function normalArea(cls) {
  return (dsData()?.spawns || []).find((x) => sameCls(x.cls, cls)) || null;
}
const pct = (v) => (v >= 10 ? Math.round(v) : Math.round(v * 10) / 10) + '%';

/* ---------- a spawn area: normal creatures, what was removed or added, and the shares that result ---------- */
function areaState(cls) {
  const n = normalArea(cls),
    sub = dsAreaLine(SUB_KEY, cls),
    add = dsAreaLine(ADD_KEY, cls);
  const removed = sub?.node
    ? ueValues(ueList(sub.node, 'NPCSpawnEntries')).flatMap((e) =>
        ueValues(ueList(e, 'NPCsToSpawnStrings')).map((v) => v.s),
      )
    : [];
  const isRemoved = (c) => removed.some((r) => sameCls(r, c));
  const entries = n ? n.entries : [];
  const kept = entries.filter((e) => !e.dinos.some(isRemoved));
  const added = add?.node
    ? ueValues(ueList(add.node, 'NPCSpawnEntries')).map((e, j) => ({
        j,
        dinos: ueValues(ueList(e, 'NPCsToSpawnStrings')).map((v) => v.s),
        weight: ueNum(e, 'EntryWeight', 1),
      }))
    : [];
  const normalTotal = entries.reduce((a, e) => a + e.weight, 0) || 1;
  const total = kept.reduce((a, e) => a + e.weight, 0) + added.reduce((a, e) => a + e.weight, 0) || 1;
  // per creature in the normal spawns: share before and after, group sizes, limit
  const per = new Map();
  for (const e of entries)
    for (const c of new Set(e.dinos)) {
      const k = c.toLowerCase();
      if (!per.has(k)) per.set(k, { cls: c, before: 0, now: 0, sizes: [] });
      const p = per.get(k);
      p.before += (e.weight / normalTotal) * 100;
      if (!e.dinos.some(isRemoved)) p.now += (e.weight / total) * 100;
      p.sizes.push(e.dinos.filter((x) => sameCls(x, c)).length);
    }
  const limitOf = (c) => n?.limits.find((l) => sameCls(l.dino, c))?.max;
  return { n, sub, add, removed, isRemoved, added, total, per: [...per.values()], limitOf };
}

/* ---------- creature picker ---------- */
function dsPickerHtml(target, extra = '') {
  const all = dsData()?.dinos || [],
    q = dsState.pickQ.trim().toLowerCase();
  const hits = q
    ? all
        .filter((d) => (d.name + ' ' + d.cls + ' ' + d.tag + ' ' + (d.dlc || '')).toLowerCase().includes(q))
        .slice(0, 30)
    : [];
  let h =
    `<div class="mssec" style="margin:6px 0 10px">${extra}<div class="toolbar" style="margin:0 0 6px"><input type="search" ` +
    `id="dsPickQ" placeholder="${all.length ? 'Search creatures, e.g. rex, raptor, wyvern…' : 'Creature class name, e.g. Rex_Character_BP_C'}" ` +
    `value="${escapeHtml(dsState.pickQ)}" spellcheck="false"><button class="btn" data-dspicknew="${target}" ` +
    `title="Use what you typed as a class name">Add by class name</button><button class="btn" id="dsPickClose">Close</button></div>`;
  if (hits.length)
    h +=
      `<div class="crpick">` +
      hits
        .map(
          (d) =>
            `<div class="crprow"><div class="crmain"><b>${escapeHtml(d.name)}</b>${d.dlc ? ` <span class="chip">${escapeHtml(d.dlc)}</span>` : ''}` +
            `<div class="key">${escapeHtml(d.cls)}</div></div><div class="crbtns"><button class="btn small primary" ` +
            `data-dspick="${target}" data-cls="${escapeHtml(d.cls)}">Pick</button></div></div>`,
        )
        .join('') +
      `</div>`;
  else if (q)
    h += `<div class="help">No creature matches. Mod creature? Type its class name and click <b>Add by class name</b>.</div>`;
  return h + '</div>';
}

/* ---------- main page ---------- */
function multRowsHtml() {
  const lines = dsLines(MULT_KEY, 'DinoNameTag');
  let h = '';
  for (const l of lines) {
    if (!l.node) {
      h += `<div class="crrow bad"><div class="crmain"><b>Couldn’t read this entry</b> <span class="help">Kept as it is.</span><div class="key">${escapeHtml(l.raw)}</div></div></div>`;
      continue;
    }
    const names = tagNames(l.id),
      lim = ueBool(l.node, 'OverrideSpawnLimitPercentage', false),
      m = ueNum(l.node, 'SpawnWeightMultiplier', 1);
    h +=
      `<div class="crrow"><div class="crmain"><div class="crname"><b>${escapeHtml(names[0] || l.id)}</b>` +
      (names.length > 1
        ? `<span class="help">and ${names.length - 1} other kind${names.length > 2 ? 's' : ''} (${escapeHtml(names.slice(1, 4).join(', '))}${names.length > 4 ? '…' : ''})</span>`
        : '') +
      `</div><div class="crres" style="margin-top:6px">Spawns ×<input type="number" min="0" step="any" data-dsm="${l.i}" data-k="SpawnWeightMultiplier" ` +
      `value="${formatNumber(m)}" title="1 = normal, 2 = twice as often, 0.5 = half as often">` +
      `<span class="help">${m > 1 ? 'more often' : m < 1 ? 'less often' : 'normal'}</span>` +
      `<label class="help"><input type="checkbox" data-dsm="${l.i}" data-k="OverrideSpawnLimitPercentage" ${lim ? 'checked' : ''}> At most</label>` +
      (lim
        ? `<input type="number" min="0" max="100" step="any" data-dsm="${l.i}" data-k="SpawnLimitPercentage" value="${formatNumber(Math.round(ueNum(l.node, 'SpawnLimitPercentage', 0.1) * 1000) / 10)}"><span class="help">% of a spawn area</span>`
        : '<span class="help">… of a spawn area</span>') +
      `</div><div class="key">Tag ${escapeHtml(l.id)}</div></div><div class="crbtns"><button class="btn small" data-dsmdel="${l.i}">Remove</button></div></div>`;
  }
  return h;
}
function replRowsHtml() {
  const lines = dsLines(REPL_KEY, 'FromClassName');
  let h = '';
  for (const l of lines) {
    if (!l.node) {
      h += `<div class="crrow bad"><div class="crmain"><b>Couldn’t read this entry</b> <span class="help">Kept as it is.</span><div class="key">${escapeHtml(l.raw)}</div></div></div>`;
      continue;
    }
    const to = (ueText(l.node, 'ToClassName') || '').trim();
    h +=
      `<div class="crrow"><div class="crmain"><div class="crname"><b>${escapeHtml(dinoName(l.id))}</b><span class="help">→</span>` +
      (to ? `<b>${escapeHtml(dinoName(to))}</b>` : `<span class="chip bad">Doesn’t spawn</span>`) +
      `</div><div class="key">${escapeHtml(l.id)}${to ? ' → ' + escapeHtml(to) : ''}</div></div>` +
      `<div class="crbtns"><button class="btn small" data-dsreplto="${l.i}">${to ? 'Change' : 'Replace with…'}</button>` +
      (to ? `<button class="btn small" data-dsreplnone="${l.i}">Remove instead</button>` : '') +
      `<button class="btn small" data-dsrepldel="${l.i}">Undo</button></div></div>` +
      (dsState.pick === `to:${l.i}` ? dsPickerHtml(`to:${l.i}`) : '');
  }
  return h;
}
function areaListHtml() {
  const d = dsData(),
    areas = new Map();
  for (const s of d?.spawns || []) areas.set(s.cls.toLowerCase(), { cls: s.cls, n: s });
  for (const key of [ADD_KEY, SUB_KEY, OVR_KEY])
    for (const l of dsLines(key, AREA_ID))
      if (l.id && !areas.has(l.id.toLowerCase())) areas.set(l.id.toLowerCase(), { cls: l.id, n: null });
  const q = dsState.q.trim().toLowerCase();
  const rows = [...areas.values()].map((a) => {
    const names = a.n ? [...new Set(a.n.entries.flatMap((e) => e.dinos.map(dinoName)))] : [];
    return { ...a, names };
  });
  const shown = rows.filter(
    (r) =>
      !q ||
      (areaLabel(r.cls) + ' ' + r.cls + ' ' + (r.n?.dlc || '') + ' ' + r.names.join(' ')).toLowerCase().includes(q),
  );
  shown.sort(
    (a, b) =>
      (a.n?.dlc || '').localeCompare(b.n?.dlc || '') ||
      areaLabel(a.cls).localeCompare(areaLabel(b.cls), undefined, { numeric: true }),
  );
  let h =
    `<div class="toolbar"><input type="search" id="dsQ" placeholder="Search areas or creatures, e.g. beach, rex, cave…" ` +
    `value="${escapeHtml(dsState.q)}"></div><div class="help" style="margin-bottom:8px">${rows.length} spawn area${rows.length === 1 ? '' : 's'}${q ? ` · ${shown.length} shown` : ''}</div>`;
  if (!rows.length)
    h += `<div class="empty">${state.mode === 'api' ? 'No spawn areas found yet.' : 'Spawn areas come from the server’s game files: open a server in the manager.'}</div>`;
  let group = null;
  h += '<div class="crl">';
  for (const r of shown) {
    const g = r.n ? r.n.dlc || 'Base game' : 'Other areas';
    if (g !== group) {
      group = g;
      h += `</div><h2>${escapeHtml(g)}</h2><div class="crl">`;
    }
    const chips =
      (dsAreaLine(ADD_KEY, r.cls) ? '<span class="chip new">Creatures added</span>' : '') +
      (dsAreaLine(SUB_KEY, r.cls) ? '<span class="chip new">Creatures removed</span>' : '') +
      (dsAreaLine(OVR_KEY, r.cls) ? '<span class="chip bad">Replaced by an override</span>' : '') +
      (!r.n && d ? '<span class="chip">Not in the game files</span>' : '');
    h +=
      `<div class="crrow"><div class="crmain"><div class="crname"><b>${escapeHtml(areaLabel(r.cls))}</b>${chips}</div>` +
      `<div class="help">${escapeHtml(r.names.slice(0, 8).join(', '))}${r.names.length > 8 ? ` and ${r.names.length - 8} more` : ''}</div>` +
      `<div class="key">${escapeHtml(r.cls)}</div></div><div class="crbtns"><button class="btn small" data-dsopen="${escapeHtml(r.cls)}">Open</button></div></div>`;
  }
  return h + '</div>';
}
function dinoMainHtml() {
  let h =
    `<h2 style="margin-top:4px">Dino spawns</h2>\n` +
    `  <div class="note">Change which creatures spawn and how often. Changes take effect after <b>Save</b> and ` +
    `${state.mode === 'api' ? 'a <b>Restart</b>' : 'a restart'}. Creatures already in the world stay until they die ` +
    `or the wild creatures are wiped (the console command <code>DestroyWildDinos</code>).</div>`;
  h += gameDataStatusHtml();
  h +=
    `<h2>Spawn more or less</h2><div class="help" style="margin-bottom:8px">Everywhere on the map. A creature and its ` +
    `kinds (Aberrant, Tek…) change together. Stored as <code>${MULT_KEY}</code>.</div>` +
    `<div class="crl">${multRowsHtml()}</div><div style="margin:8px 0"><button class="btn" data-dsadd="mult">＋ Add a creature</button></div>` +
    (dsState.pick === 'mult' ? dsPickerHtml('mult') : '');
  h +=
    `<h2>Replace or remove everywhere</h2><div class="help" style="margin-bottom:8px">Wherever this creature would ` +
    `spawn, another one spawns instead, or nothing. Stored as <code>${REPL_KEY}</code>.</div>` +
    `<div class="crl">${replRowsHtml()}</div><div style="margin:8px 0"><button class="btn" data-dsadd="repl">＋ Add a creature</button></div>` +
    (dsState.pick === 'repl' ? dsPickerHtml('repl') : '');
  h +=
    `<h2>Spawn areas</h2><div class="help" style="margin-bottom:8px">Each part of a map draws its creatures from a ` +
    `spawn area. Open one to see what spawns there, then remove creatures from it or add new ones.</div>` +
    areaListHtml();
  return h;
}

/* ---------- one spawn area ---------- */
function areaViewHtml(cls) {
  const a = areaState(cls),
    ovr = dsAreaLine(OVR_KEY, cls);
  let h =
    `<div style="margin:4px 0 8px"><a href="#" data-dsback>← Dino spawns</a></div>` +
    `<h2 style="margin-top:4px">${escapeHtml(areaLabel(cls))}</h2><div class="crname" style="margin-bottom:8px">` +
    `${a.n?.dlc ? `<span class="chip">${escapeHtml(a.n.dlc)}</span>` : ''}<span class="key">${escapeHtml(cls)}</span></div>`;
  if (ovr)
    h +=
      `<div class="note warn">An override line replaces this area’s normal spawns (<code>${OVR_KEY}</code>). ` +
      `What’s shown as normal below may not apply. It is kept as it is; edit it on the Lists &amp; overrides page.</div>`;
  if (!a.n)
    h += `<div class="note">This area isn’t in the game files${dsData() ? '' : ' (they haven’t been read yet)'}, so its normal creatures can’t be shown. You can still add creatures.</div>`;
  else {
    h +=
      `<h2>Normal creatures</h2><div class="help" style="margin-bottom:8px">Share = how often a spawn here is this creature ` +
      `(or a group with it). “Now” includes your changes.</div><div class="crl">`;
    for (const p of a.per.sort((x, y) => y.before - x.before)) {
      const rm = a.isRemoved(p.cls),
        lim = a.limitOf(p.cls),
        sizes = [...new Set(p.sizes)].sort((x, y) => x - y),
        size =
          sizes.length > 1
            ? `groups of ${sizes[0]}–${sizes[sizes.length - 1]}`
            : sizes[0] > 1
              ? `groups of up to ${sizes[0]}`
              : '';
      h +=
        `<div class="crrow${rm ? ' bad' : ''}"><div class="crmain"><div class="crname"><b>${rm ? `<s>${escapeHtml(dinoName(p.cls))}</s>` : escapeHtml(dinoName(p.cls))}</b>` +
        (rm ? '<span class="chip bad">Removed here</span>' : '') +
        `</div><div class="help">Share ${pct(p.before)}${Math.abs(p.now - p.before) > 0.05 ? ` · now ${pct(p.now)}` : ''}` +
        `${size ? ' · ' + size : ''}${lim !== undefined ? ` · at most ${pct(lim * 100)} of the area` : ''}</div>` +
        `<div class="key">${escapeHtml(p.cls)}</div></div><div class="crbtns">` +
        (rm
          ? `<button class="btn small" data-dsunrm="${escapeHtml(p.cls)}">Undo</button>`
          : `<button class="btn small" data-dsrm="${escapeHtml(p.cls)}">Remove here</button>`) +
        `</div></div>`;
    }
    h += '</div>';
    const odd = a.removed.filter((r) => !a.per.some((p) => sameCls(p.cls, r)));
    if (odd.length)
      h +=
        `<div class="help mdwhy">Also listed as removed (not a normal creature here): ` +
        odd
          .map(
            (c) =>
              `${escapeHtml(dinoName(c))} <button class="ltx" data-dsunrm="${escapeHtml(c)}" title="Undo">×</button>`,
          )
          .join(', ') +
        `</div>`;
  }
  h +=
    `<h2>Added creatures</h2><div class="help" style="margin-bottom:8px">Share = how often a spawn here is this ` +
    `creature. Max = the most of this area it may fill (empty = no limit). Stored as <code>${ADD_KEY}</code>.</div><div class="crl">`;
  const limits = a.add?.node ? ueValues(ueList(a.add.node, 'NPCSpawnLimits')) : [];
  for (const e of a.added) {
    const c = e.dinos[0] || '',
      lim = limits.find((l) => sameCls(ueText(l, 'NPCClassString'), c)),
      limV = lim ? ueNum(lim, 'MaxPercentageOfDesiredNumToAllow', 1) : null;
    h +=
      `<div class="crrow"><div class="crmain"><div class="crname"><b>${escapeHtml(e.dinos.map(dinoName).join(' + ') || 'No creature')}</b></div>` +
      `<div class="crres" style="margin-top:6px">Share <input type="number" min="0.01" max="99" step="any" data-dsshare="${e.j}" ` +
      `value="${formatNumber(Math.round((e.weight / a.total) * 1000) / 10)}">%` +
      ` Max <input type="number" min="0" max="100" step="any" data-dslimit="${e.j}" data-cls="${escapeHtml(c)}" ` +
      `value="${limV === null ? '' : formatNumber(Math.round(limV * 1000) / 10)}" placeholder="no limit">%</div>` +
      `<div class="key">${escapeHtml(e.dinos.join(', '))} · weight ${formatNumber(Math.round(e.weight * 10000) / 10000)}</div></div>` +
      `<div class="crbtns"><button class="btn small" data-dsadddel="${e.j}">Remove</button></div></div>`;
  }
  if (!a.added.length) h += `<div class="help">None yet.</div>`;
  h +=
    `</div><div style="margin:8px 0"><button class="btn" data-dsadd="area">＋ Add a creature here</button></div>` +
    (dsState.pick === 'area' ? dsPickerHtml('area') : '');
  return h;
}
function dinoPageHtml() {
  if (!state.M) return '<div class="empty">Open a server (or its Game.ini) first.</div>';
  return dsState.open ? areaViewHtml(dsState.open) : dinoMainHtml();
}
function rerenderDinoPage() {
  const m = $('#main'),
    y = m.scrollTop;
  m.innerHTML = dinoPageHtml();
  wireSettingsPage();
  wireDinoPage();
  m.scrollTop = y;
}

/* ---------- changes ---------- */
// The weight that gives an added entry SHARE % of the area, given the other entries' weights.
function weightForShare(cls, j, share) {
  const a = areaState(cls),
    others = a.total - (a.added.find((e) => e.j === j)?.weight || 0);
  return (share / (100 - share)) * others;
}
function addToArea(cls, dino) {
  const a = areaState(cls);
  if (a.added.some((e) => e.dinos.some((d) => sameCls(d, dino))))
    return toast(`${dinoName(dino)} is already added here.`, true);
  const w = Math.round((0.05 / 0.95) * a.total * 10000) / 10000 || 0.05; // about 5% of the area
  const entry = {
    t: 'list',
    items: [
      { k: 'AnEntryName', v: ueStr(dinoName(dino)) },
      { k: 'EntryWeight', v: ueNumNode(w) },
      { k: 'NPCsToSpawnStrings', v: { t: 'list', items: [{ k: null, v: ueStr(dino) }] } },
    ],
  };
  if (a.add)
    dsEditLine(ADD_KEY, AREA_ID, a.add.i, (n) => void ueList(n, 'NPCSpawnEntries').items.push({ k: null, v: entry }));
  else
    dsAddLine(ADD_KEY, {
      t: 'list',
      items: [
        { k: AREA_ID, v: ueStr(cls) },
        { k: 'NPCSpawnEntries', v: { t: 'list', items: [{ k: null, v: entry }] } },
      ],
    });
}
function removeFromArea(cls, dino) {
  const entry = {
      t: 'list',
      items: [{ k: 'NPCsToSpawnStrings', v: { t: 'list', items: [{ k: null, v: ueStr(dino) }] } }],
    },
    limit = { t: 'list', items: [{ k: 'NPCClassString', v: ueStr(dino) }] },
    sub = dsAreaLine(SUB_KEY, cls);
  if (sub)
    dsEditLine(SUB_KEY, AREA_ID, sub.i, (n) => {
      ueList(n, 'NPCSpawnEntries').items.push({ k: null, v: entry });
      ueList(n, 'NPCSpawnLimits').items.push({ k: null, v: limit });
    });
  else
    dsAddLine(SUB_KEY, {
      t: 'list',
      items: [
        { k: AREA_ID, v: ueStr(cls) },
        { k: 'NPCSpawnEntries', v: { t: 'list', items: [{ k: null, v: entry }] } },
        { k: 'NPCSpawnLimits', v: { t: 'list', items: [{ k: null, v: limit }] } },
      ],
    });
}
function undoRemove(cls, dino) {
  const sub = dsAreaLine(SUB_KEY, cls);
  if (!sub) return;
  dsEditLine(SUB_KEY, AREA_ID, sub.i, (n) => {
    const en = ueList(n, 'NPCSpawnEntries'),
      li = ueList(n, 'NPCSpawnLimits');
    en.items = en.items.filter((it) => !ueValues(ueList(it.v, 'NPCsToSpawnStrings')).some((v) => sameCls(v.s, dino)));
    li.items = li.items.filter((it) => !sameCls(ueText(it.v, 'NPCClassString'), dino));
    return en.items.length > 0;
  });
}
function pickDino(target, cls) {
  dsState.pick = null;
  dsState.pickQ = '';
  if (target === 'mult') {
    const tag = dinoInfo(cls)?.tag;
    if (!tag) return toast(`No tag is known for ${cls}. Spawn changes everywhere need the creature’s tag.`, true);
    if (dsLines(MULT_KEY, 'DinoNameTag').some((l) => l.id && l.id.toLowerCase() === tag.toLowerCase()))
      return (toast(`${dinoName(cls)} is already listed.`, true), rerenderDinoPage());
    return dsAddLine(MULT_KEY, {
      t: 'list',
      items: [
        { k: 'DinoNameTag', v: ueRaw(tag) },
        { k: 'SpawnWeightMultiplier', v: ueNumNode(1) },
        { k: 'OverrideSpawnLimitPercentage', v: ueBoolNode(false) },
        { k: 'SpawnLimitPercentage', v: ueNumNode(0.1) },
      ],
    });
  }
  if (target === 'repl') {
    if (dsLines(REPL_KEY, 'FromClassName').some((l) => sameCls(l.id, cls)))
      return (toast(`${dinoName(cls)} is already listed.`, true), rerenderDinoPage());
    return dsAddLine(REPL_KEY, {
      t: 'list',
      items: [
        { k: 'FromClassName', v: ueStr(cls) },
        { k: 'ToClassName', v: ueStr('') },
      ],
    });
  }
  if (target.startsWith('to:'))
    return dsEditLine(
      REPL_KEY,
      'FromClassName',
      Number(target.slice(3)),
      (n) => void ueSet(n, 'ToClassName', ueStr(cls)),
    );
  if (target === 'area') return addToArea(dsState.open, cls);
}
function wireDinoPage() {
  const keepFocus = (id, set) => {
    const el = $(id);
    if (el)
      el.oninput = () => {
        set(el.value);
        const pos = el.selectionStart;
        rerenderDinoPage();
        const n = $(id);
        n.focus();
        n.setSelectionRange(pos, pos);
      };
  };
  keepFocus('#dsQ', (v) => (dsState.q = v));
  keepFocus('#dsPickQ', (v) => (dsState.pickQ = v));
  const rs = $('#gdRescan');
  if (rs)
    rs.onclick = (e) => {
      e.preventDefault();
      loadGameData(true);
    };
  const on = (sel, fn) => document.querySelectorAll(sel).forEach((el) => (el.onclick = (e) => fn(el, e)));
  const open = (cls) => {
    dsState.open = cls;
    dsState.pick = null;
    dsState.pickQ = '';
    rerenderDinoPage();
    $('#main').scrollTop = 0;
  };
  on('[data-dsopen]', (el) => open(el.dataset.dsopen));
  on('[data-dsback]', (el, e) => {
    e.preventDefault();
    open(null);
  });
  on('[data-dsadd]', (el) => {
    dsState.pick = dsState.pick === el.dataset.dsadd ? null : el.dataset.dsadd;
    dsState.pickQ = '';
    rerenderDinoPage();
    $('#dsPickQ')?.focus();
  });
  on('[data-dsreplto]', (el) => {
    const t = `to:${el.dataset.dsreplto}`;
    dsState.pick = dsState.pick === t ? null : t;
    dsState.pickQ = '';
    rerenderDinoPage();
    $('#dsPickQ')?.focus();
  });
  on('#dsPickClose', () => {
    dsState.pick = null;
    rerenderDinoPage();
  });
  on('[data-dspick]', (el) => pickDino(el.dataset.dspick, el.dataset.cls));
  on('[data-dspicknew]', (el) => {
    const raw = dsState.pickQ.trim();
    if (el.dataset.dspicknew === 'mult') {
      if (!/^[A-Za-z0-9_]+$/.test(raw))
        return toast('Type the creature’s tag (letters, numbers and _), e.g. Rex.', true);
      dsState.pick = null;
      dsState.pickQ = '';
      return dsAddLine(MULT_KEY, {
        t: 'list',
        items: [
          { k: 'DinoNameTag', v: ueRaw(raw) },
          { k: 'SpawnWeightMultiplier', v: ueNumNode(1) },
          { k: 'OverrideSpawnLimitPercentage', v: ueBoolNode(false) },
          { k: 'SpawnLimitPercentage', v: ueNumNode(0.1) },
        ],
      });
    }
    let v = raw.replace(/^.*[\/.]/, '');
    if (v && !/_C$/i.test(v)) v += '_C';
    if (!/^[A-Za-z0-9_]+_C$/i.test(v)) return toast('Type a creature class name first, like Rex_Character_BP_C.', true);
    pickDino(el.dataset.dspicknew, v);
  });
  document.querySelectorAll('[data-dsm]').forEach(
    (el) =>
      (el.onchange = () => {
        const k = el.dataset.k;
        if (k === 'OverrideSpawnLimitPercentage')
          return dsEditLine(
            MULT_KEY,
            'DinoNameTag',
            Number(el.dataset.dsm),
            (n) => void ueSet(n, k, ueBoolNode(el.checked)),
          );
        const v = Number(el.value);
        if (k === 'SpawnWeightMultiplier' && (!(v > 0) || !isFinite(v))) {
          toast(
            'Give a number above 0 (ARK ignores 0). To stop a creature spawning, use Replace or remove everywhere.',
            true,
          );
          return rerenderDinoPage();
        }
        if (k === 'SpawnLimitPercentage' && !(v >= 0 && v <= 100)) {
          toast('Give a percentage from 0 to 100.', true);
          return rerenderDinoPage();
        }
        dsEditLine(
          MULT_KEY,
          'DinoNameTag',
          Number(el.dataset.dsm),
          (n) => void ueSet(n, k, ueNumNode(k === 'SpawnLimitPercentage' ? v / 100 : v)),
        );
      }),
  );
  on('[data-dsmdel]', (el) => dsEditLine(MULT_KEY, 'DinoNameTag', Number(el.dataset.dsmdel), () => false));
  on('[data-dsrepldel]', (el) => dsEditLine(REPL_KEY, 'FromClassName', Number(el.dataset.dsrepldel), () => false));
  on('[data-dsreplnone]', (el) =>
    dsEditLine(
      REPL_KEY,
      'FromClassName',
      Number(el.dataset.dsreplnone),
      (n) => void ueSet(n, 'ToClassName', ueStr('')),
    ),
  );
  const cls = dsState.open;
  if (!cls) return;
  on('[data-dsrm]', (el) => removeFromArea(cls, el.dataset.dsrm));
  on('[data-dsunrm]', (el) => undoRemove(cls, el.dataset.dsunrm));
  on('[data-dsadddel]', (el) => {
    const a = areaState(cls),
      j = Number(el.dataset.dsadddel),
      dinos = a.added.find((e) => e.j === j)?.dinos || [];
    dsEditLine(ADD_KEY, AREA_ID, a.add.i, (n) => {
      const en = ueList(n, 'NPCSpawnEntries'),
        li = ueList(n, 'NPCSpawnLimits');
      en.items.splice(j, 1);
      li.items = li.items.filter((it) => !dinos.some((d) => sameCls(d, ueText(it.v, 'NPCClassString'))));
      return en.items.length > 0;
    });
  });
  document.querySelectorAll('[data-dsshare]').forEach(
    (el) =>
      (el.onchange = () => {
        const s = Number(el.value),
          j = Number(el.dataset.dsshare);
        if (!(s > 0 && s < 100)) {
          toast('Give a share above 0 and below 100 %.', true);
          return rerenderDinoPage();
        }
        const w = Math.round(weightForShare(cls, j, s) * 10000) / 10000;
        dsEditLine(
          ADD_KEY,
          AREA_ID,
          areaState(cls).add.i,
          (n) => void ueSet(ueValues(ueList(n, 'NPCSpawnEntries'))[j], 'EntryWeight', ueNumNode(w)),
        );
      }),
  );
  document.querySelectorAll('[data-dslimit]').forEach(
    (el) =>
      (el.onchange = () => {
        const raw = el.value.trim(),
          v = Number(raw),
          dino = el.dataset.cls;
        if (raw !== '' && !(v >= 0 && v <= 100)) {
          toast('Give a percentage from 0 to 100, or leave it empty for no limit.', true);
          return rerenderDinoPage();
        }
        dsEditLine(ADD_KEY, AREA_ID, areaState(cls).add.i, (n) => {
          const li = ueList(n, 'NPCSpawnLimits');
          li.items = li.items.filter((it) => !sameCls(ueText(it.v, 'NPCClassString'), dino));
          if (raw !== '')
            li.items.push({
              k: null,
              v: {
                t: 'list',
                items: [
                  { k: 'NPCClassString', v: ueStr(dino) },
                  { k: 'MaxPercentageOfDesiredNumToAllow', v: ueNumNode(v / 100) },
                ],
              },
            });
          if (!li.items.length) n.items = n.items.filter((it) => it.v !== li);
        });
      }),
  );
}
