/* ---------- Loot crates page (ConfigOverrideSupplyCrateItems in Game.ini) ---------- */
const LOOT_KEY = 'ConfigOverrideSupplyCrateItems';
const lootState = { q: '', open: null, pick: null, pickQ: '', adding: false, chances: new Set() };

/* ARK's nested values, e.g. (A=1,B="x",C=((D=2),(D=3))). A node is {t:'list', items:[{k, v}]}, {t:'str', s}
   or {t:'raw', s}. Fields this page doesn't know stay in the node, in their place, and are written back as they were. */
function parseUeValue(text) {
  const s = String(text);
  let i = 0;
  const ws = () => {
    while (i < s.length && /\s/.test(s[i])) i++;
  };
  const value = () => {
    ws();
    if (s[i] === '(') {
      i++;
      const items = [];
      ws();
      if (s[i] === ')') {
        i++;
        return { t: 'list', items };
      }
      for (;;) {
        ws();
        const m = /^([A-Za-z_]\w*(?:\[\d+\])?)\s*=/.exec(s.slice(i));
        if (m) i += m[0].length;
        items.push({ k: m ? m[1] : null, v: value() });
        ws();
        if (s[i] === ',') i++;
        else if (s[i] === ')') {
          i++;
          return { t: 'list', items };
        } else throw new Error('expected , or )');
      }
    }
    if (s[i] === '"') {
      const j = s.indexOf('"', i + 1);
      if (j < 0) throw new Error('unclosed quote');
      const v = { t: 'str', s: s.slice(i + 1, j) };
      i = j + 1;
      return v;
    }
    const m = /^[^,()"]*/.exec(s.slice(i));
    i += m[0].length;
    return { t: 'raw', s: m[0].trim() };
  };
  const v = value();
  ws();
  if (i !== s.length) throw new Error('extra text after the value');
  return v;
}
function formatUe(n) {
  if (n.t === 'list') return '(' + n.items.map((it) => (it.k ? it.k + '=' : '') + formatUe(it.v)).join(',') + ')';
  return n.t === 'str' ? `"${n.s}"` : n.s;
}
const ueRaw = (s) => ({ t: 'raw', s: String(s) });
const ueStr = (s) => ({ t: 'str', s: String(s).replace(/"/g, "'") });
const ueBoolNode = (b) => ueRaw(b ? 'True' : 'False');
const ueNumNode = (v) => ueRaw(formatNumber(v));
function ueField(node, k) {
  return node?.t === 'list' ? node.items.find((it) => it.k && it.k.toLowerCase() === k.toLowerCase())?.v : undefined;
}
function ueText(node, k) {
  const v = ueField(node, k);
  return v && v.t !== 'list' ? v.s : undefined;
}
function ueNum(node, k, d) {
  const t = ueText(node, k),
    v = Number(t);
  return t !== undefined && t !== '' && isFinite(v) ? v : d;
}
function ueBool(node, k, d) {
  const t = ueText(node, k);
  return t === undefined ? d : isTruthy(t);
}
function ueSet(node, k, v) {
  const it = node.items.find((x) => x.k && x.k.toLowerCase() === k.toLowerCase());
  if (it) it.v = v;
  else node.items.push({ k, v });
}
function ueList(node, k) {
  let v = ueField(node, k);
  if (!v || v.t !== 'list') {
    v = { t: 'list', items: [] };
    ueSet(node, k, v);
  }
  return v;
}
const ueValues = (list) => list.items.map((it) => it.v);

/* ---------- overrides in Game.ini ---------- */
function lootOverrides() {
  return (state.M?.getAll(GAME_SECTION, LOOT_KEY) || []).map((raw, i) => {
    let node = null;
    try {
      node = parseUeValue(raw);
    } catch {
      node = null;
    }
    const cls = node && ueText(node, 'SupplyCrateClassString');
    return { i, raw, node: cls ? node : null, cls: cls || null };
  });
}
function writeLootOverrides(raws) {
  state.M.setAll(GAME_SECTION, LOOT_KEY, raws);
  updateSaveButton();
}
const sameCls = (a, b) => !!a && !!b && a.toLowerCase() === b.toLowerCase();
function editLootOverride(cls, fn) {
  const list = lootOverrides(),
    e = list.find((x) => sameCls(x.cls, cls));
  if (!e) return;
  fn(e.node);
  const raws = list.map((x) => x.raw);
  raws[e.i] = formatUe(e.node);
  writeLootOverrides(raws);
  rerenderLootPage();
}
function normalCrate(cls) {
  return gameData.sid === state.server && gameData.crateBy ? gameData.crateBy[cls] || null : null;
}
function crateLabel(cls) {
  const s = cls
    .replace(/_C$/, '')
    .replace(/^Supply(Crate|Create)_?/, '')
    .replace(/Level0*(\d+)/g, 'Level $1')
    .replace(/Tier(\d+)/g, 'Tier $1');
  return (
    s
      .split('_')
      .filter(Boolean)
      .map((w) => w.replace(/([a-z])([A-Z])/g, '$1 $2'))
      .join(' ') || cls
  );
}
function lootRange(a, b) {
  return a === b ? formatNumber(a) : `${formatNumber(a)}–${formatNumber(b)}`;
}

/* ---------- a new override, from the crate's normal loot or empty ---------- */
function lootEntryNode(e) {
  const items = e?.items || [],
    w = e?.weights || [];
  const n = {
    t: 'list',
    items: [
      { k: 'EntryWeight', v: ueNumNode(e ? e.weight : 1) },
      { k: 'ItemClassStrings', v: { t: 'list', items: items.map((c) => ({ k: null, v: ueStr(c) })) } },
      { k: 'ItemsWeights', v: { t: 'list', items: items.map((_, j) => ({ k: null, v: ueNumNode(w[j] ?? 1) })) } },
      { k: 'MinQuantity', v: ueNumNode(e ? e.minQty : 1) },
      { k: 'MaxQuantity', v: ueNumNode(e ? e.maxQty : 1) },
      { k: 'MinQuality', v: ueNumNode(e ? e.minQ : 0) },
      { k: 'MaxQuality', v: ueNumNode(e ? e.maxQ : 0) },
      { k: 'bForceBlueprint', v: ueBoolNode(e ? e.bp : false) },
      { k: 'ChanceToBeBlueprintOverride', v: ueNumNode(e ? e.bpChance : 0) },
    ],
  };
  if (e?.name) n.items.unshift({ k: 'ItemEntryName', v: ueStr(e.name) });
  return n;
}
function lootSetNode(st) {
  return {
    t: 'list',
    items: [
      { k: 'SetName', v: ueStr(st ? st.name : 'New set') },
      { k: 'MinNumItems', v: ueNumNode(st ? st.min : 1) },
      { k: 'MaxNumItems', v: ueNumNode(st ? st.max : 1) },
      { k: 'NumItemsPower', v: ueNumNode(st ? st.power : 1) },
      { k: 'SetWeight', v: ueNumNode(st ? st.weight : 1) },
      { k: 'bItemsRandomWithoutReplacement', v: ueBoolNode(st ? st.noRepeat : true) },
      {
        k: 'ItemEntries',
        v: { t: 'list', items: (st ? st.entries : [null]).map((e) => ({ k: null, v: lootEntryNode(e) })) },
      },
    ],
  };
}
function lootCrateNode(cls, c, append) {
  return {
    t: 'list',
    items: [
      { k: 'SupplyCrateClassString', v: ueStr(cls) },
      { k: 'MinItemSets', v: ueNumNode(c && !append ? c.minSets : 1) },
      { k: 'MaxItemSets', v: ueNumNode(c && !append ? c.maxSets : 1) },
      { k: 'NumItemSetsPower', v: ueNumNode(c && !append ? c.setsPower : 1) },
      { k: 'bSetsRandomWithoutReplacement', v: ueBoolNode(c && !append ? c.noRepeat : true) },
      { k: 'bAppendItemSets', v: ueBoolNode(append) },
      {
        k: 'ItemSets',
        v: { t: 'list', items: (c && !append ? c.sets : [null]).map((st) => ({ k: null, v: lootSetNode(st) })) },
      },
    ],
  };
}
function addLootOverride(cls, append) {
  const raws = lootOverrides().map((x) => x.raw);
  raws.push(formatUe(lootCrateNode(cls, normalCrate(cls), append)));
  writeLootOverrides(raws);
  lootState.open = cls;
  rerenderLootPage();
}

/* ---------- where a page control points in an override: c, s2, s2.e1, s2.e1.w3 ---------- */
function lootNodeAt(root, path) {
  let n = root;
  for (const p of path.split('.')) {
    if (p === 'c') continue;
    const m = /^([se])(\d+)$/.exec(p);
    if (!m) break;
    n = ueValues(ueList(n, m[1] === 's' ? 'ItemSets' : 'ItemEntries'))[Number(m[2])];
    if (!n) return null;
  }
  return n;
}
// The items an entry can drop: by path (Items) first, then by class name, as ARK counts them for ItemsWeights.
function lootEntryItems(e) {
  const out = [];
  ueValues(ueList(e, 'Items')).forEach((v, idx) =>
    out.push({ src: 'Items', idx, cls: (v.s || '').replace(/^.*[./]|'$/g, '') }),
  );
  ueValues(ueList(e, 'ItemClassStrings')).forEach((v, idx) => out.push({ src: 'ItemClassStrings', idx, cls: v.s }));
  return out;
}
function lootWeights(e, n) {
  const w = ueValues(ueList(e, 'ItemsWeights')).map((v) => Number(v.s));
  return Array.from({ length: n }, (_, j) => (isFinite(w[j]) ? w[j] : 1));
}
function itemsDropText(items, weights) {
  const total = weights.reduce((a, b) => a + b, 0) || 1,
    even = weights.every((w) => w === weights[0]);
  return items
    .map(
      (c, j) =>
        escapeHtml(itemName(c)) +
        (items.length > 1 && !even ? ` <span class="help">${Math.round((weights[j] / total) * 100)}%</span>` : ''),
    )
    .join(', ');
}

/* ---------- normal loot (read from the game files) ---------- */
function normalLootHtml(c) {
  let h = `<div class="help" style="margin:4px 0 8px">Gives ${lootRange(c.minSets, c.maxSets)} of these ${c.sets.length} set${c.sets.length === 1 ? '' : 's'}${c.noRepeat ? ', never the same set twice' : ''}. Item quality ×${lootRange(c.minQ, c.maxQ)}.</div>`;
  if (c.missing)
    h += `<div class="note warn">This crate’s loot file (<code>${escapeHtml(c.missing)}</code>) wasn’t found, so its normal loot can’t be shown.</div>`;
  for (const st of c.sets) {
    h +=
      `<div class="ltset"><div class="crname"><b>${escapeHtml(st.name || 'Set')}</b><span class="help">` +
      `${lootRange(st.min, st.max)} item${st.max === 1 ? '' : 's'} · weight ${formatNumber(st.weight)}</span></div>`;
    if (st.missing)
      h += `<div class="help mdwhy">Its loot file (<code>${escapeHtml(st.missing)}</code>) wasn’t found.</div>`;
    for (const e of st.entries)
      h +=
        `<div class="ltent"><div>${
          itemsDropText(
            e.items,
            e.items.map((_, j) => e.weights[j] ?? 1),
          ) || '<span class="help">No items</span>'
        }</div>` +
        `<div class="help">Quantity ${lootRange(e.minQty, e.maxQty)} · quality ${lootRange(e.minQ, e.maxQ)}` +
        `${e.bp ? ' · always a blueprint' : e.bpChance ? ` · ${Math.round(e.bpChance * 100)}% blueprint` : ''}` +
        ` · weight ${formatNumber(e.weight)}</div></div>`;
    h += '</div>';
  }
  return h;
}

/* ---------- the override editor ---------- */
function lootNum(path, k, v, title, pct) {
  return (
    `<input type="number" min="0" step="any" data-lf="${path}" data-lk="${k}" data-lt="${pct ? 'pct' : 'n'}" ` +
    `value="${escapeHtml(formatNumber(pct ? Math.round(v * 1000) / 10 : v))}" title="${title}">`
  );
}
function lootCheck(path, k, on, label, title) {
  return (
    `<label class="help" title="${title}"><input type="checkbox" data-lf="${path}" data-lk="${k}" data-lt="b" ` +
    `${on ? 'checked' : ''}> ${label}</label>`
  );
}
function lootPickerHtml(path) {
  const items = gameData.sid === state.server && !gameData.data?.scanning ? gameData.data?.stacks || [] : [];
  const q = lootState.pickQ.trim().toLowerCase();
  const hits = q ? items.filter((i) => (i.name + ' ' + i.cls).toLowerCase().includes(q)).slice(0, 30) : [];
  let h =
    `<div class="mssec" style="margin:6px 0"><div class="toolbar" style="margin:0 0 6px"><input type="search" ` +
    `id="ltPickQ" placeholder="${items.length ? 'Search the game’s items…' : 'Item class name, e.g. PrimalItemResource_Stone_C'}" ` +
    `value="${escapeHtml(lootState.pickQ)}" spellcheck="false">` +
    `<button class="btn" data-ltpicknew="${path}" title="Add what you typed as a class name">Add by class name</button>` +
    `<button class="btn" id="ltPickClose">Close</button></div>`;
  if (hits.length)
    h +=
      `<div class="crpick">` +
      hits
        .map(
          (i) =>
            `<div class="crprow"><div class="crmain"><b>${escapeHtml(i.name)}</b>${i.dlc ? ` <span class="chip">${escapeHtml(i.dlc)}</span>` : ''}` +
            `<div class="key">${escapeHtml(i.cls)}</div></div><div class="crbtns"><button class="btn small primary" ` +
            `data-ltpickadd="${path}" data-cls="${escapeHtml(i.cls)}">Add</button></div></div>`,
        )
        .join('') +
      `</div>`;
  else if (q)
    h += `<div class="help">No item matches. Mod item? Type its class name and click <b>Add by class name</b>.</div>`;
  return h + '</div>';
}
function lootEntryHtml(e, path) {
  const items = lootEntryItems(e),
    w = lootWeights(e, items.length),
    total = w.reduce((a, b) => a + b, 0) || 1,
    edit = lootState.chances.has(path),
    even = w.every((x) => x === w[0]);
  const chips = items
    .map(
      (it, j) =>
        `<span class="ltitem"><b>${escapeHtml(itemName(it.cls))}</b>` +
        (items.length > 1 && edit
          ? ` <input type="number" min="0" step="any" data-lf="${path}" data-lk="w${j}" data-lt="n" value="${formatNumber(w[j])}" ` +
            `title="Weight: how often this item is picked (${Math.round((w[j] / total) * 100)}%)">`
          : items.length > 1 && !even
            ? ` <span class="help">${Math.round((w[j] / total) * 100)}%</span>`
            : '') +
        `<button class="ltx" data-ltdelitem="${path}" data-j="${j}" title="Remove ${escapeHtml(itemName(it.cls))}">×</button></span>`,
    )
    .join('');
  return (
    `<div class="ltent"><div class="crres">${chips || '<span class="chip bad">No items yet</span>'}` +
    `<button class="btn small" data-ltpick="${path}">＋ Item</button>` +
    (items.length > 1
      ? `<button class="btn small" data-ltchances="${path}" title="How often each item is picked, when the entry gives one">` +
        `${edit ? 'Done' : 'Chances'}</button>`
      : '') +
    `</div>` +
    (lootState.pick === path ? lootPickerHtml(path) : '') +
    `<div class="crres" style="margin-top:6px">Quantity ${lootNum(path, 'MinQuantity', ueNum(e, 'MinQuantity', 1), 'Smallest amount')}–` +
    `${lootNum(path, 'MaxQuantity', ueNum(e, 'MaxQuantity', 1), 'Largest amount')}` +
    ` Quality ${lootNum(path, 'MinQuality', ueNum(e, 'MinQuality', 0), 'Lowest quality (0 = primitive)')}–` +
    `${lootNum(path, 'MaxQuality', ueNum(e, 'MaxQuality', 0), 'Highest quality')}` +
    ` Blueprint ${lootNum(path, 'ChanceToBeBlueprintOverride', ueNum(e, 'ChanceToBeBlueprintOverride', 0), 'Chance it is a blueprint instead of the item, in %', true)}%` +
    ` ${lootCheck(path, 'bForceBlueprint', ueBool(e, 'bForceBlueprint', false), 'Always a blueprint', 'Always give a blueprint, never the item itself')}` +
    ` Weight ${lootNum(path, 'EntryWeight', ueNum(e, 'EntryWeight', 1), 'How often this entry is picked compared with the others in the set')}` +
    `<button class="btn small" data-ltdelent="${path}">Remove</button></div></div>`
  );
}
function lootSetHtml(st, si) {
  const p = `s${si}`,
    entries = ueValues(ueList(st, 'ItemEntries'));
  return (
    `<div class="ltset"><div class="crres"><input type="text" data-lf="${p}" data-lk="SetName" data-lt="s" ` +
    `value="${escapeHtml(ueText(st, 'SetName') || '')}" placeholder="Set name" style="flex:1;min-width:160px">` +
    ` Gives ${lootNum(p, 'MinNumItems', ueNum(st, 'MinNumItems', 1), 'Fewest entries it gives')}–` +
    `${lootNum(p, 'MaxNumItems', ueNum(st, 'MaxNumItems', 1), 'Most entries it gives')} items` +
    ` Weight ${lootNum(p, 'SetWeight', ueNum(st, 'SetWeight', 1), 'How often this set is picked compared with the other sets')}` +
    ` ${lootCheck(p, 'bItemsRandomWithoutReplacement', ueBool(st, 'bItemsRandomWithoutReplacement', true), 'Never the same entry twice', 'Each entry can be picked only once per crate')}` +
    `<button class="btn small" data-ltdelset="${si}">Remove set</button></div>` +
    (entries.length ? '' : '<div class="help mdwhy">This set has no entries.</div>') +
    entries.map((e, ei) => lootEntryHtml(e, `${p}.e${ei}`)).join('') +
    `<div style="margin-top:8px"><button class="btn small" data-ltaddent="${si}">＋ Add an entry</button></div></div>`
  );
}
function lootEditorHtml(o) {
  const n = o.node,
    append = ueBool(n, 'bAppendItemSets', false),
    sets = ueValues(ueList(n, 'ItemSets'));
  return (
    `<div class="crres" style="margin:4px 0 10px"><button class="btn ${append ? '' : 'primary'}" data-ltmode="replace">` +
    `Replace the normal loot</button><button class="btn ${append ? 'primary' : ''}" data-ltmode="append">Add to the normal loot</button></div>` +
    `<div class="help" style="margin-bottom:8px">${
      append
        ? 'The sets below are added to the crate’s normal sets.'
        : 'The crate gives only the sets below, instead of its normal loot.'
    }</div>` +
    `<div class="crres" style="margin-bottom:10px">Gives ${lootNum('c', 'MinItemSets', ueNum(n, 'MinItemSets', 1), 'Fewest sets per crate')}–` +
    `${lootNum('c', 'MaxItemSets', ueNum(n, 'MaxItemSets', 1), 'Most sets per crate')} sets per crate ` +
    `${lootCheck('c', 'bSetsRandomWithoutReplacement', ueBool(n, 'bSetsRandomWithoutReplacement', true), 'Never the same set twice', 'Each set can be picked only once per crate')}</div>` +
    (sets.length ? '' : '<div class="note warn">No sets: this crate will be empty.</div>') +
    sets.map(lootSetHtml).join('') +
    `<div style="margin:10px 0"><button class="btn" data-ltaddset>＋ Add a set</button></div>`
  );
}

/* ---------- the pages ---------- */
function crateListRows() {
  const overrides = lootOverrides(),
    rows = new Map();
  for (const c of gameData.sid === state.server && !gameData.data?.scanning ? gameData.data?.crates || [] : [])
    rows.set(c.cls.toLowerCase(), { cls: c.cls, normal: c, ov: [] });
  for (const o of overrides) {
    if (!o.cls) continue;
    const k = o.cls.toLowerCase();
    if (!rows.has(k)) rows.set(k, { cls: o.cls, normal: null, ov: [] });
    rows.get(k).ov.push(o);
  }
  return { rows: [...rows.values()], bad: overrides.filter((o) => !o.cls) };
}
function crateChipsHtml(r) {
  const c = r.normal,
    o = r.ov[0];
  let h = '';
  if (c?.level) h += `<span class="chip">Needs level ${c.level}</span>`;
  if (c?.dlc) h += `<span class="chip">${escapeHtml(c.dlc)}</span>`;
  if (o)
    h += `<span class="chip new">${ueBool(o.node, 'bAppendItemSets', false) ? 'Extra loot added' : 'Loot changed'}</span>`;
  if (r.ov.length > 1) h += `<span class="chip bad">Listed ${r.ov.length} times</span>`;
  if (!c && state.mode === 'api' && gameData.data && !gameData.data.scanning)
    h += `<span class="chip">Not in the game files</span>`;
  return h;
}
function crateListHtml() {
  const { rows, bad } = crateListRows(),
    q = lootState.q.toLowerCase(),
    shown = rows.filter(
      (r) => !q || (crateLabel(r.cls) + ' ' + r.cls + ' ' + (r.normal?.dlc || '')).toLowerCase().includes(q),
    );
  const changed = rows.filter((r) => r.ov.length).length;
  let h =
    `<h2 style="margin-top:4px">Loot crates</h2>\n` +
    `  <div class="note">Change what supply drops (beacons), cave crates and ocean crates give. Open a crate to see ` +
    `its normal loot, read from this server’s game files, then change it or add to it. Changes take effect after ` +
    `<b>Save</b> and ${state.mode === 'api' ? 'a <b>Restart</b>' : 'a restart'}. Stored in Game.ini as ` +
    `<code>${LOOT_KEY}</code>.</div>`;
  h += gameDataStatusHtml();
  h +=
    `<div class="toolbar"><input type="search" id="ltQ" placeholder="Search crates, e.g. level 45, cave, ocean…" ` +
    `value="${escapeHtml(lootState.q)}"><button class="btn" id="ltAdd">＋ Crate by class name</button></div>`;
  if (lootState.adding)
    h +=
      `<div class="mssec"><b>Add a crate by its class name</b><div class="help" style="margin:6px 0 8px">For mod ` +
      `crates, or crates of maps whose files aren’t installed. It looks like <code>SupplyCrate_Level03_C</code>.</div>` +
      `<div class="toolbar" style="margin:0"><input type="text" id="ltNew" placeholder="SupplyCrate_…_C" spellcheck="false">` +
      `<button class="btn primary" id="ltNewOk">Add</button><button class="btn" id="ltNewCancel">Cancel</button></div></div>`;
  h +=
    `<div class="help" style="margin-bottom:8px">${rows.length} crate${rows.length === 1 ? '' : 's'}` +
    `${changed ? ` · ${changed} changed` : ''}${q ? ` · ${shown.length} shown` : ''}</div>`;
  for (const o of bad)
    h +=
      `<div class="crrow bad"><div class="crmain"><div><b>Couldn’t read this entry</b> <span class="help">It is kept ` +
      `exactly as it is. Edit it on the Lists &amp; overrides page.</span></div><div class="key">${escapeHtml(o.raw.slice(0, 300))}` +
      `${o.raw.length > 300 ? '…' : ''}</div></div></div>`;
  if (!rows.length && !bad.length)
    h += `<div class="empty">${state.mode === 'api' ? 'No crates yet.' : 'No crate changes in this Game.ini. Add a crate by its class name.'}</div>`;
  let group = null;
  h += '<div class="crl">';
  for (const r of shown.sort(
    (a, b) =>
      (a.normal?.dlc || '').localeCompare(b.normal?.dlc || '') ||
      crateLabel(a.cls).localeCompare(crateLabel(b.cls), undefined, { numeric: true }),
  )) {
    const g = r.normal ? r.normal.dlc || 'Base game' : 'Other crates';
    if (g !== group) {
      group = g;
      h += `</div><h2>${escapeHtml(g)}</h2><div class="crl">`;
    }
    const c = r.normal,
      sum = c ? `${c.sets.length} set${c.sets.length === 1 ? '' : 's'} · gives ${lootRange(c.minSets, c.maxSets)}` : '';
    h +=
      `<div class="crrow"><div class="crmain"><div class="crname"><b>${escapeHtml(crateLabel(r.cls))}</b>${crateChipsHtml(r)}</div>` +
      `<div class="help">${sum}</div><div class="key">${escapeHtml(r.cls)}</div></div>` +
      `<div class="crbtns"><button class="btn small" data-ltopen="${escapeHtml(r.cls)}">Open</button></div></div>`;
  }
  return h + '</div>';
}
function crateViewHtml(cls) {
  const c = normalCrate(cls),
    ovs = lootOverrides().filter((o) => sameCls(o.cls, cls)),
    o = ovs[0];
  let h =
    `<div style="margin:4px 0 8px"><a href="#" data-ltback>← All crates</a></div>` +
    `<h2 style="margin-top:4px">${escapeHtml(crateLabel(cls))}</h2>` +
    `<div class="crname" style="margin-bottom:8px">${crateChipsHtml({ cls, normal: c, ov: ovs })}<span class="key">${escapeHtml(cls)}</span></div>`;
  if (ovs.length > 1)
    h += `<div class="note warn">This crate is listed ${ovs.length} times in Game.ini. ARK uses only one; this page edits the first. Remove the others on the Lists &amp; overrides page.</div>`;
  if (!o) {
    if (!c) return h + '<div class="empty">This crate has no changes, and it isn’t in the game files.</div>';
    return (
      h +
      `<div class="crres" style="margin-bottom:10px"><button class="btn primary" data-ltcopy>Change this crate’s loot</button>` +
      `<button class="btn" data-ltappend>Add extra loot</button></div>` +
      `<div class="help" style="margin-bottom:8px"><b>Change</b> starts from the normal loot below. <b>Add</b> keeps ` +
      `the normal loot and adds sets of your own.</div><h2>Normal loot</h2>` +
      normalLootHtml(c)
    );
  }
  h += lootEditorHtml(o);
  if (c)
    h += `<details style="margin-top:10px"><summary class="help" style="cursor:pointer">Normal loot (for comparison)</summary>${normalLootHtml(c)}</details>`;
  return (
    h + `<div style="margin-top:14px"><button class="btn" data-ltreset>Undo all changes to this crate</button></div>`
  );
}
function lootPageHtml() {
  if (!state.M) return '<div class="empty">Open a server (or its Game.ini) first.</div>';
  return lootState.open ? crateViewHtml(lootState.open) : crateListHtml();
}
function rerenderLootPage() {
  const m = $('#main'),
    y = m.scrollTop;
  m.innerHTML = lootPageHtml();
  wireSettingsPage();
  wireLootPage();
  m.scrollTop = y;
}
function openLootView(cls) {
  lootState.open = cls;
  lootState.pick = null;
  lootState.pickQ = '';
  lootState.chances.clear();
  rerenderLootPage();
  $('#main').scrollTop = 0;
}

/* ---------- events ---------- */
function setLootValue(node, k, t, el) {
  if (t === 'b') return ueSet(node, k, ueBoolNode(el.checked));
  if (t === 's') return ueSet(node, k, ueStr(el.value.trim()));
  const v = Number(el.value);
  if (el.value.trim() === '' || !isFinite(v) || v < 0) {
    toast('Give a number of 0 or more.', true);
    return false;
  }
  if (/^w\d+$/.test(k)) {
    const j = Number(k.slice(1)),
      w = lootWeights(node, lootEntryItems(node).length);
    w[j] = v;
    ueSet(node, 'ItemsWeights', { t: 'list', items: w.map((x) => ({ k: null, v: ueNumNode(x) })) });
    return;
  }
  ueSet(node, k, ueNumNode(t === 'pct' ? Math.min(v, 100) / 100 : v));
}
function wireLootPage() {
  const cls = lootState.open;
  const keepFocus = (id, set) => {
    const el = $(id);
    if (el)
      el.oninput = () => {
        set(el.value);
        const pos = el.selectionStart;
        rerenderLootPage();
        const n = $(id);
        n.focus();
        n.setSelectionRange(pos, pos);
      };
  };
  keepFocus('#ltQ', (v) => (lootState.q = v));
  keepFocus('#ltPickQ', (v) => (lootState.pickQ = v));
  const rs = $('#gdRescan');
  if (rs)
    rs.onclick = (e) => {
      e.preventDefault();
      loadGameData(true);
    };
  const on = (sel, fn) => document.querySelectorAll(sel).forEach((el) => (el.onclick = (e) => fn(el, e)));
  on('[data-ltopen]', (el) => openLootView(el.dataset.ltopen));
  on('[data-ltback]', (el, e) => {
    e.preventDefault();
    openLootView(null);
  });
  on('#ltAdd', () => {
    lootState.adding = true;
    rerenderLootPage();
    $('#ltNew')?.focus();
  });
  on('#ltNewCancel', () => {
    lootState.adding = false;
    rerenderLootPage();
  });
  const addNew = () => {
    let v = $('#ltNew')
      .value.trim()
      .replace(/^["']|["']$/g, '');
    const bp = v.match(/([A-Za-z0-9_]+)\.\1(?:_C)?'?$/);
    if (bp) v = bp[1];
    v = v.replace(/^.*[\/.]/, '');
    if (v && !/_C$/.test(v)) v += '_C';
    if (!/^[A-Za-z0-9_]+_C$/.test(v)) {
      toast('That doesn’t look like a crate class name (letters, numbers and _ ending in _C).', true);
      return;
    }
    lootState.adding = false;
    if (!lootOverrides().some((o) => sameCls(o.cls, v)) && !normalCrate(v)) addLootOverride(v, false);
    else openLootView(v);
  };
  on('#ltNewOk', addNew);
  const nw = $('#ltNew');
  if (nw)
    nw.onkeydown = (e) => {
      if (e.key === 'Enter') addNew();
    };
  if (!cls) return;
  on('[data-ltcopy]', () => addLootOverride(cls, false));
  on('[data-ltappend]', () => addLootOverride(cls, true));
  on('[data-ltreset]', () => {
    if (
      !confirm(`Undo all changes to ${crateLabel(cls)}?\n\nIt goes back to its normal loot (after Save and a restart).`)
    )
      return;
    writeLootOverrides(
      lootOverrides()
        .filter((o) => !sameCls(o.cls, cls))
        .map((o) => o.raw),
    );
    rerenderLootPage();
  });
  on('[data-ltmode]', (el) =>
    editLootOverride(cls, (n) => ueSet(n, 'bAppendItemSets', ueBoolNode(el.dataset.ltmode === 'append'))),
  );
  on('[data-ltaddset]', () =>
    editLootOverride(cls, (n) => ueList(n, 'ItemSets').items.push({ k: null, v: lootSetNode(null) })),
  );
  on('[data-ltdelset]', (el) => {
    if (!confirm('Remove this set and all its entries?')) return;
    editLootOverride(cls, (n) => ueList(n, 'ItemSets').items.splice(Number(el.dataset.ltdelset), 1));
  });
  on('[data-ltaddent]', (el) =>
    editLootOverride(cls, (n) =>
      ueList(lootNodeAt(n, `s${el.dataset.ltaddent}`), 'ItemEntries').items.push({ k: null, v: lootEntryNode(null) }),
    ),
  );
  on('[data-ltdelent]', (el) => {
    const [s, e] = el.dataset.ltdelent.split('.');
    editLootOverride(cls, (n) => ueList(lootNodeAt(n, s), 'ItemEntries').items.splice(Number(e.slice(1)), 1));
  });
  on('[data-ltdelitem]', (el) =>
    editLootOverride(cls, (n) => {
      const e = lootNodeAt(n, el.dataset.ltdelitem),
        items = lootEntryItems(e),
        j = Number(el.dataset.j),
        w = lootWeights(e, items.length);
      const from = ueList(e, items[j].src);
      from.items.splice(items[j].idx, 1);
      if (items[j].src === 'Items' && !from.items.length) e.items = e.items.filter((x) => x.v !== from);
      w.splice(j, 1);
      ueSet(e, 'ItemsWeights', { t: 'list', items: w.map((x) => ({ k: null, v: ueNumNode(x) })) });
    }),
  );
  on('[data-ltchances]', (el) => {
    const p = el.dataset.ltchances;
    if (!lootState.chances.delete(p)) lootState.chances.add(p);
    rerenderLootPage();
  });
  on('[data-ltpick]', (el) => {
    lootState.pick = lootState.pick === el.dataset.ltpick ? null : el.dataset.ltpick;
    lootState.pickQ = '';
    rerenderLootPage();
    $('#ltPickQ')?.focus();
  });
  on('#ltPickClose', () => {
    lootState.pick = null;
    rerenderLootPage();
  });
  const addItem = (path, itemCls) =>
    editLootOverride(cls, (n) => {
      const e = lootNodeAt(n, path),
        w = lootWeights(e, lootEntryItems(e).length);
      ueList(e, 'ItemClassStrings').items.push({ k: null, v: ueStr(itemCls) });
      w.push(1);
      ueSet(e, 'ItemsWeights', { t: 'list', items: w.map((x) => ({ k: null, v: ueNumNode(x) })) });
      lootState.pickQ = '';
    });
  on('[data-ltpickadd]', (el) => addItem(el.dataset.ltpickadd, el.dataset.cls));
  on('[data-ltpicknew]', (el) => {
    let v = lootState.pickQ.trim().replace(/^.*[\/.]/, '');
    if (v && !/_C$/.test(v)) v += '_C';
    if (!/^[A-Za-z0-9_]+_C$/.test(v)) {
      toast('Type an item class name first, like PrimalItemResource_Stone_C.', true);
      return;
    }
    addItem(el.dataset.ltpicknew, v);
  });
  document.querySelectorAll('[data-lf]').forEach(
    (el) =>
      (el.onchange = () => {
        let ok = true;
        const list = lootOverrides(),
          o = list.find((x) => sameCls(x.cls, cls));
        if (!o) return;
        const node = lootNodeAt(o.node, el.dataset.lf);
        if (node) ok = setLootValue(node, el.dataset.lk, el.dataset.lt, el) !== false;
        if (!ok) return rerenderLootPage();
        const raws = list.map((x) => x.raw);
        raws[o.i] = formatUe(o.node);
        writeLootOverrides(raws);
        rerenderLootPage();
      }),
  );
}
