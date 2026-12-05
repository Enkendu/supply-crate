/* ---------- Engrams page (OverrideNamedEngramEntries and EngramEntryAutoUnlocks in Game.ini) ---------- */
const ENGRAM_KEY = 'OverrideNamedEngramEntries';
const AUTO_UNLOCK_KEY = 'EngramEntryAutoUnlocks';
const engramsState = { q: '', adding: false, pick: '' };

// "(A="x",B=1)" -> [['A', '"x"'], ['B', '1']] in file order, or null if it isn't a flat list like that.
function parseIniStruct(v) {
  const m = String(v)
    .trim()
    .match(/^\(([^()]*)\)$/);
  if (!m) return null;
  const out = [],
    re = /\s*([A-Za-z_]\w*)\s*=\s*("[^"]*"|[^,"]*?)\s*(,|$)/y;
  let last = '';
  while (re.lastIndex < m[1].length) {
    const p = re.exec(m[1]);
    if (!p) return null;
    out.push([p[1], p[2]]);
    last = p[3];
    if (!p[3]) break;
  }
  return re.lastIndex >= m[1].length && last === '' ? out : null;
}
function formatIniStruct(pairs) {
  return '(' + pairs.map(([k, v]) => `${k}=${v}`).join(',') + ')';
}
function structValue(pairs, k) {
  const p = pairs.find((x) => x[0].toLowerCase() === k.toLowerCase());
  return p ? p[1].replace(/^"|"$/g, '') : undefined;
}
function setStructValue(pairs, k, v) {
  const p = pairs.find((x) => x[0].toLowerCase() === k.toLowerCase());
  if (p) p[1] = v;
  else pairs.push([k, v]);
}
function engramEntryList(key) {
  return (state.M?.getAll(GAME_SECTION, key) || []).map((raw, i) => {
    const pairs = parseIniStruct(raw),
      cls = pairs && structValue(pairs, 'EngramClassName');
    return { key, i, raw, pairs: cls ? pairs : null, cls: cls || null };
  });
}
// One row per engram, joining its override and its auto-unlock entries.
function engramRows() {
  const rows = new Map(),
    bad = [];
  for (const x of [...engramEntryList(ENGRAM_KEY), ...engramEntryList(AUTO_UNLOCK_KEY)]) {
    if (!x.cls) {
      bad.push(x);
      continue;
    }
    const k = x.cls.toLowerCase();
    if (!rows.has(k)) rows.set(k, { cls: x.cls, ov: [], au: [] });
    rows.get(k)[x.key === ENGRAM_KEY ? 'ov' : 'au'].push(x);
  }
  return { rows: [...rows.values()], bad };
}
function writeEngramList(key, raws) {
  state.M.setAll(GAME_SECTION, key, raws);
  updateSaveButton();
}
function normalEngram(cls) {
  return gameData.sid === state.server && gameData.engramBy ? gameData.engramBy[cls] || null : null;
}
function engramName(cls) {
  const n = normalEngram(cls);
  if (n) return n.name;
  const s = cls.replace(/_C$/, '').replace(/^EngramEntry_?/, '');
  return (
    s
      .split('_')
      .filter(Boolean)
      .map((w) => w.replace(/([a-z0-9])([A-Z])/g, '$1 $2'))
      .join(' ') || cls
  );
}
function newEngramOverride(cls) {
  const n = normalEngram(cls);
  return [
    ['EngramClassName', `"${cls}"`],
    ['EngramHidden', 'False'],
    ['EngramPointsCost', String(n ? n.points : 0)],
    ['EngramLevelRequirement', String(n ? n.level : 0)],
    ['RemoveEngramPreReq', 'False'],
  ];
}
// Change the engram's override entry (made from its normal values if it has none yet).
function editEngramOverride(cls, fn) {
  const list = engramEntryList(ENGRAM_KEY),
    raws = list.map((x) => x.raw),
    e = list.find((x) => x.cls && x.cls.toLowerCase() === cls.toLowerCase());
  const pairs = e ? e.pairs : newEngramOverride(cls);
  fn(pairs);
  if (e) raws[e.i] = formatIniStruct(pairs);
  else raws.push(formatIniStruct(pairs));
  writeEngramList(ENGRAM_KEY, raws);
  rerenderEngramsPage();
}
// LEVEL null removes the auto-unlock.
function setEngramAutoUnlock(cls, level) {
  const list = engramEntryList(AUTO_UNLOCK_KEY),
    mine = (x) => x.cls && x.cls.toLowerCase() === cls.toLowerCase(),
    e = list.find(mine);
  let raws = list.map((x) => x.raw);
  if (level === null) raws = list.filter((x) => !mine(x)).map((x) => x.raw);
  else if (e) {
    setStructValue(e.pairs, 'LevelToAutoUnlock', String(level));
    raws[e.i] = formatIniStruct(e.pairs);
  } else raws.push(`(EngramClassName="${cls}",LevelToAutoUnlock=${level})`);
  writeEngramList(AUTO_UNLOCK_KEY, raws);
  rerenderEngramsPage();
}
function rerenderEngramsPage() {
  const m = $('#main'),
    y = m.scrollTop;
  m.innerHTML = engramsPageHtml();
  wireSettingsPage();
  wireEngramsPage();
  m.scrollTop = y;
}
function matchesEngramSearch(r, q) {
  return !q || (engramName(r.cls) + ' ' + r.cls).toLowerCase().includes(q);
}
function engramPickerHtml(rows) {
  const have = new Set(rows.map((r) => r.cls.toLowerCase()));
  let h = `<div class="mssec"><b>Add an engram</b>`;
  const list = gameData.sid === state.server && !gameData.data?.scanning ? gameData.data?.engrams || [] : [];
  if (list.length) {
    const q = engramsState.pick.trim().toLowerCase();
    const hits = q
      ? list.filter((i) => (i.name + ' ' + i.cls + ' ' + (i.dlc || '')).toLowerCase().includes(q)).slice(0, 40)
      : [];
    h +=
      `<div class="toolbar" style="margin:6px 0 8px"><input type="search" id="enPick" ` +
      `placeholder="Search the game’s engrams, e.g. campfire, saddle, metal…" ` +
      `value="${escapeHtml(engramsState.pick)}" spellcheck="false"><button class="btn" ` +
      `id="enNewCancel">Close</button></div>`;
    if (q && !hits.length) h += `<div class="help">No engram matches “${escapeHtml(engramsState.pick)}”.</div>`;
    const pickRow = (i) => {
      const dlc = i.dlc ? `<span class="chip">${escapeHtml(i.dlc)}</span>` : '';
      const add = have.has(i.cls.toLowerCase())
        ? '<span class="help">Already listed</span>'
        : `<button class="btn small primary" data-enpickadd="${escapeHtml(i.cls)}">Add</button>`;
      return (
        `<div class="crprow"><div class="crmain"><div class="crname"><b>${escapeHtml(i.name)}</b>${dlc}` +
        `</div><div class="help">${normalEngramText(i)}</div><div ` +
        `class="key">${escapeHtml(i.cls)}</div></div>\n` +
        `      <div class="crbtns">${add}</div></div>`
      );
    };
    if (hits.length)
      h +=
        `<div class="crpick">${hits.map(pickRow).join('')}</div>` +
        (hits.length === 40 ? '<div class="help">Showing the first 40. Type more to narrow it down.</div>' : '');
    if (!q)
      h +=
        `<div class="help">Type part of the engram’s name. It’s added with its normal level and cost, ` +
        `ready to change.</div>`;
    h +=
      `<details style="margin-top:10px"><summary class="help" style="cursor:pointer">Mod engram, or not ` +
      `in this list? Add it by class name</summary>`;
  } else
    h += `<div class="help" style="margin:6px 0 8px">${
      state.mode === 'api'
        ? 'The engram list isn’t ready yet, but you can add an engram by its class name:'
        : 'Add an engram by its class name:'
    }</div><div>`;
  h +=
    `<div class="help" style="margin:6px 0 8px">The class name looks like ` +
    `<code>EngramEntry_Campfire_C</code>. A pasted blueprint path works too.</div>\n` +
    `    <div class="toolbar" style="margin:0"><input type="text" id="enNew" ` +
    `placeholder="EngramEntry_…_C" spellcheck="false"><button class="btn primary" ` +
    `id="enNewOk">Add</button>${list.length ? '' : '<button class="btn" id="enNewCancel">Cancel</button>'}` +
    `</div>`;
  return h + (list.length ? '</details>' : '</div>') + `</div>`;
}
function normalEngramText(n) {
  return n.manual
    ? `Normal: level ${n.level}, ${n.points} point${n.points === 1 ? '' : 's'}`
    : 'Normally unlocked by beating a boss, not with points';
}
function engramNotesHtml() {
  const on = (k) => isTruthy(state.M.get(GAME_SECTION, k) ?? 'False');
  let h = '';
  if (on('bOnlyAllowSpecifiedEngrams'))
    h +=
      `<div class="note warn"><b>Only allow listed engrams</b> is on (<a href="#" data-engomain>Engrams ` +
      `&amp; Crafting</a>): players can learn only the engrams on this page that aren’t hidden. Every ` +
      `other engram is gone.</div>`;
  if (on('bAutoUnlockAllEngrams'))
    h +=
      `<div class="note warn"><b>Auto-unlock all engrams</b> is on (<a href="#" data-engomain>Engrams ` +
      `&amp; Crafting</a>): players get engrams without spending points, so points costs here make no ` +
      `difference.</div>`;
  const byIndex = (state.M.getAll(GAME_SECTION, 'OverrideEngramEntries') || []).filter((v) => v !== '').length;
  if (byIndex)
    h +=
      `<div class="note">This server also has ${byIndex} engram override${byIndex === 1 ? '' : 's'} by ` +
      `number (<code>OverrideEngramEntries</code>). Those are on the Lists &amp; overrides page.</div>`;
  return h;
}
function engramRowHtml(r) {
  const n = normalEngram(r.cls),
    pairs = r.ov[0]?.pairs,
    get = (k) => (pairs ? structValue(pairs, k) : undefined),
    level = get('EngramLevelRequirement'),
    points = get('EngramPointsCost'),
    hidden = isTruthy(get('EngramHidden') ?? 'False'),
    noPre = isTruthy(get('RemoveEngramPreReq') ?? 'False'),
    auto = r.au[0]?.pairs ? structValue(r.au[0].pairs, 'LevelToAutoUnlock') : undefined,
    times = r.ov.length > 1 || r.au.length > 1,
    c = escapeHtml(r.cls);
  const dup = times ? `<span class="chip bad">Listed more than once</span>` : '',
    hiddenChip = hidden ? `<span class="chip bad">Hidden</span>` : '',
    dlc = n?.dlc ? `<span class="chip">${escapeHtml(n.dlc)}</span>` : '',
    normalBtn =
      n && pairs && (Number(level) !== n.level || Number(points) !== n.points)
        ? `<button class="btn small" data-ennormal="${c}" title="Level ${n.level}, ${n.points} points">Normal</button>`
        : '';
  const num = (attr, v, normal, title) =>
    `<input type="number" min="0" step="1" style="width:90px" value="${v !== undefined ? escapeHtml(v) : ''}" ` +
    `placeholder="${normal ?? ''}" data-${attr}="${c}" title="${title}">`;
  return (
    `<div class="crrow${times ? ' bad' : ''}"><div class="crmain"><div class="crname"><b>` +
    `${escapeHtml(engramName(r.cls))}</b>${dlc}${hiddenChip}${dup}</div>\n` +
    `      <div class="crres" style="margin:6px 0 2px">Level ${num('enlevel', level, n?.level, 'Player level needed to learn it')}\n` +
    `        Points ${num('enpoints', points, n?.points, 'Engram points it costs')}\n` +
    `        <label class="help"><input type="checkbox" data-enhide="${c}" ${hidden ? 'checked' : ''}> ` +
    `Hidden</label>\n` +
    `        <label class="help" title="Players can learn it without the engrams that normally come first">` +
    `<input type="checkbox" data-enprereq="${c}" ${noPre ? 'checked' : ''}> No prerequisites</label></div>\n` +
    `      <div class="crres" style="margin:4px 0 2px"><label class="help"><input type="checkbox" ` +
    `data-enauto="${c}" ${auto !== undefined ? 'checked' : ''}> Give it for free at level</label> ` +
    `${auto !== undefined ? num('enautolevel', auto, '', 'Level at which every player gets it') : ''}</div>\n` +
    `      <div class="help">${n ? normalEngramText(n) : ''}${pairs ? '' : `${n ? ' · ' : ''}Level and cost not changed`}</div>\n` +
    `      <div class="key">${c}</div></div>\n` +
    `      <div class="crbtns">${normalBtn}<button class="btn small" data-endel="${c}">Remove</button></div></div>`
  );
}
function engramsPageHtml() {
  if (!state.M) return '<div class="empty">Open a server (or its Game.ini) first.</div>';
  const { rows, bad } = engramRows(),
    q = engramsState.q.toLowerCase(),
    shown = rows.filter((r) => matchesEngramSearch(r, q));
  let h =
    `<h2 style="margin-top:4px">Engrams</h2>\n` +
    `  <div class="note">Change the level and engram points an engram needs, hide it, or give it to every ` +
    `player for free at a level. Works for mod engrams too. Changes take effect after <b>Save</b> and ` +
    `${state.mode === 'api' ? 'a <b>Restart</b>' : 'a restart'}. Stored in Game.ini as ` +
    `<code>${ENGRAM_KEY}</code> and <code>${AUTO_UNLOCK_KEY}</code>.</div>`;
  h += gameDataStatusHtml() + engramNotesHtml();
  h +=
    `<div class="toolbar"><input type="search" id="enQ" placeholder="Search engrams…" ` +
    `value="${escapeHtml(engramsState.q)}"><button class="btn primary" id="enAdd">＋ Add an ` +
    `engram</button></div>`;
  if (engramsState.adding) h += engramPickerHtml(rows);
  h +=
    `<div class="help" style="margin-bottom:8px">${rows.length} engram${rows.length === 1 ? '' : 's'}` +
    `${q ? ` · ${shown.length} shown` : ''}</div>`;
  if (!rows.length && !bad.length) h += `<div class="empty">No engram changes yet. Click <b>Add an engram</b>.</div>`;
  h += '<div class="crl">';
  for (const x of bad)
    h +=
      `<div class="crrow bad"><div class="crmain"><div><b>Couldn’t read this entry</b> <span ` +
      `class="help">It is kept exactly as it is. Edit it on the Lists &amp; overrides page.</span>` +
      `</div><div class="key">${escapeHtml(x.raw)}</div></div></div>`;
  h += shown.map(engramRowHtml).join('') + '</div>';
  return h;
}
function wireEngramsPage() {
  const keepFocus = (id, setter) => {
    const el = $(id);
    if (!el) return;
    el.oninput = () => {
      setter(el.value);
      const pos = el.selectionStart;
      rerenderEngramsPage();
      const n = $(id);
      n.focus();
      n.setSelectionRange(pos, pos);
    };
  };
  keepFocus('#enQ', (v) => (engramsState.q = v));
  keepFocus('#enPick', (v) => (engramsState.pick = v));
  const close = () => {
    engramsState.adding = false;
    engramsState.pick = '';
    rerenderEngramsPage();
  };
  const pk = $('#enPick');
  if (pk)
    pk.onkeydown = (e) => {
      if (e.key === 'Escape') close();
    };
  document.querySelectorAll('#enNewCancel').forEach((b) => (b.onclick = close));
  document.querySelectorAll('[data-engomain]').forEach(
    (a) =>
      (a.onclick = (e) => {
        e.preventDefault();
        state.cat = 'Engrams & Crafting';
        render();
        $('#main').scrollTop = 0;
      }),
  );
  const rs = $('#gdRescan');
  if (rs)
    rs.onclick = (e) => {
      e.preventDefault();
      loadGameData(true);
    };
  const add = $('#enAdd');
  if (add)
    add.onclick = () => {
      engramsState.adding = true;
      rerenderEngramsPage();
      ($('#enPick') || $('#enNew'))?.focus();
    };
  const addCls = (cls) => {
    if (engramRows().rows.some((r) => r.cls.toLowerCase() === cls.toLowerCase())) {
      toast(`${engramName(cls)} is already listed: change that one.`, true);
      engramsState.q = engramName(cls);
      engramsState.adding = false;
      rerenderEngramsPage();
      return;
    }
    engramsState.adding = false;
    engramsState.pick = '';
    engramsState.q = '';
    editEngramOverride(cls, () => {});
    const inp = document.querySelector(`[data-enlevel="${cls}"]`);
    if (inp) {
      inp.scrollIntoView({ block: 'center' });
      inp.focus();
      inp.select();
    }
    toast(`Added ${engramName(cls)}. Change it, then click Save.`);
  };
  document.querySelectorAll('[data-enpickadd]').forEach((b) => (b.onclick = () => addCls(b.dataset.enpickadd)));
  const addNew = () => {
    let v = $('#enNew')
      .value.trim()
      .replace(/^["']|["']$/g, '');
    const bp = v.match(/([A-Za-z0-9_]+)\.\1(?:_C)?'?$/);
    if (bp) v = bp[1];
    v = v.replace(/^.*[\/.]/, '');
    if (v && !/_C$/.test(v)) v += '_C';
    if (!/^[A-Za-z0-9_]+_C$/.test(v)) {
      toast('That doesn’t look like an engram class name (letters, numbers and _ ending in _C).', true);
      return;
    }
    addCls(v);
  };
  const ok = $('#enNewOk');
  if (ok) ok.onclick = addNew;
  const nw = $('#enNew');
  if (nw)
    nw.onkeydown = (e) => {
      if (e.key === 'Enter') addNew();
    };
  const wholeNumber = (n, what) => {
    const v = Number(n.value);
    if (n.value.trim() === '' || !Number.isInteger(v) || v < 0 || v > 100000) {
      toast(`The ${what} must be a whole number of 0 or more.`, true);
      rerenderEngramsPage();
      return null;
    }
    return v;
  };
  for (const [attr, key, what] of [
    ['enlevel', 'EngramLevelRequirement', 'level'],
    ['enpoints', 'EngramPointsCost', 'points cost'],
  ])
    document.querySelectorAll(`[data-${attr}]`).forEach(
      (n) =>
        (n.onchange = () => {
          const v = wholeNumber(n, what);
          if (v !== null) editEngramOverride(n.dataset[attr], (p) => setStructValue(p, key, String(v)));
        }),
    );
  for (const [attr, key] of [
    ['enhide', 'EngramHidden'],
    ['enprereq', 'RemoveEngramPreReq'],
  ])
    document
      .querySelectorAll(`[data-${attr}]`)
      .forEach(
        (c) =>
          (c.onchange = () =>
            editEngramOverride(c.dataset[attr], (p) => setStructValue(p, key, c.checked ? 'True' : 'False'))),
      );
  document.querySelectorAll('[data-enauto]').forEach(
    (c) =>
      (c.onchange = () => {
        const n = normalEngram(c.dataset.enauto);
        setEngramAutoUnlock(c.dataset.enauto, c.checked ? (n ? n.level : 1) : null);
      }),
  );
  document.querySelectorAll('[data-enautolevel]').forEach(
    (n) =>
      (n.onchange = () => {
        const v = wholeNumber(n, 'level');
        if (v !== null) setEngramAutoUnlock(n.dataset.enautolevel, v);
      }),
  );
  document.querySelectorAll('[data-ennormal]').forEach(
    (b) =>
      (b.onclick = () => {
        const n = normalEngram(b.dataset.ennormal);
        if (n)
          editEngramOverride(b.dataset.ennormal, (p) => {
            setStructValue(p, 'EngramLevelRequirement', String(n.level));
            setStructValue(p, 'EngramPointsCost', String(n.points));
          });
      }),
  );
  document.querySelectorAll('[data-endel]').forEach(
    (b) =>
      (b.onclick = () => {
        const cls = b.dataset.endel,
          mine = (x) => !(x.cls && x.cls.toLowerCase() === cls.toLowerCase());
        if (
          !confirm(
            `Remove the changes to ${engramName(cls)}?\n\nIt goes back to its normal level and cost ` +
              `(after Save and a restart).`,
          )
        )
          return;
        writeEngramList(
          ENGRAM_KEY,
          engramEntryList(ENGRAM_KEY)
            .filter(mine)
            .map((x) => x.raw),
        );
        writeEngramList(
          AUTO_UNLOCK_KEY,
          engramEntryList(AUTO_UNLOCK_KEY)
            .filter(mine)
            .map((x) => x.raw),
        );
        rerenderEngramsPage();
      }),
  );
}
