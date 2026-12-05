/* ---------- Crafting costs page (ConfigOverrideItemCraftingCosts in Game.ini) ---------- */
const CRAFTING_COSTS_KEY = 'ConfigOverrideItemCraftingCosts';
// Common resources (class names are the game's own identifiers). Anything else (mod resources) is typed in.
const RESOURCES = [
  ['PrimalItemResource_Wood_C', 'Wood'],
  ['PrimalItemResource_Stone_C', 'Stone'],
  ['PrimalItemResource_Thatch_C', 'Thatch'],
  ['PrimalItemResource_Fibers_C', 'Fiber'],
  ['PrimalItemResource_Flint_C', 'Flint'],
  ['PrimalItemResource_Hide_C', 'Hide'],
  ['PrimalItemResource_Metal_C', 'Metal (ore)'],
  ['PrimalItemResource_MetalIngot_C', 'Metal Ingot'],
  ['PrimalItemResource_Crystal_C', 'Crystal'],
  ['PrimalItemResource_Obsidian_C', 'Obsidian'],
  ['PrimalItemResource_Gunpowder_C', 'Gunpowder'],
  ['PrimalItemResource_Sparkpowder_C', 'Sparkpowder'],
  ['PrimalItemResource_Charcoal_C', 'Charcoal'],
  ['PrimalItemResource_ChitinPaste_C', 'Cementing Paste'],
  ['PrimalItemResource_Chitin_C', 'Chitin'],
  ['PrimalItemResource_Keratin_C', 'Keratin'],
  ['PrimalItemResource_Polymer_C', 'Polymer'],
  ['PrimalItemResource_Polymer_Organic_C', 'Organic Polymer'],
  ['PrimalItemResource_Oil_C', 'Oil'],
  ['PrimalItemResource_Silicon_C', 'Silica Pearls'],
  ['PrimalItemResource_BlackPearl_C', 'Black Pearl'],
  ['PrimalItemResource_Electronics_C', 'Electronics'],
  ['PrimalItemResource_Element_C', 'Element'],
  ['PrimalItemResource_ElementShard_C', 'Element Shard'],
  ['PrimalItemResource_ElementDust_C', 'Element Dust'],
  ['PrimalItemResource_Pelt_C', 'Pelt'],
  ['PrimalItemResource_Silk_C', 'Silk'],
  ['PrimalItemResource_Sap_C', 'Sap'],
  ['PrimalItemResource_AnglerGel_C', 'Angler Gel'],
  ['PrimalItemResource_Clay_C', 'Clay'],
  ['PrimalItemResource_Sand_C', 'Sand'],
  ['PrimalItemConsumable_Narcotic_C', 'Narcotic'],
  ['PrimalItemConsumable_Stimulant_C', 'Stimulant'],
].sort((a, b) => a[1].localeCompare(b[1]));
const RESOURCE_NAMES = Object.fromEntries(RESOURCES);
const craftingState = { q: '', open: new Set(), adding: false, pick: '' };
const gameData = { sid: null, data: null, timer: null, loading: false }; // item names + normal recipes from the server's game files
function loadGameData(rescan) {
  if (state.mode !== 'api' || !state.server) return;
  if (gameData.sid !== state.server) {
    gameData.sid = state.server;
    gameData.data = null;
  }
  if (gameData.loading) return;
  gameData.loading = true;
  apiRequest(`api/servers/${encodeURIComponent(state.server)}/gamedata${rescan ? '?rescan=1' : ''}`)
    .then((j) => {
      if (gameData.sid !== state.server) return;
      gameData.data = j;
      clearTimeout(gameData.timer);
      if (j.scanning) gameData.timer = setTimeout(() => loadGameData(), 1500);
      else {
        gameData.byCls = Object.fromEntries((j.items || []).map((i) => [i.cls, i]));
        gameData.stackBy = Object.fromEntries((j.stacks || []).map((i) => [i.cls, i]));
        gameData.engramBy = Object.fromEntries((j.engrams || []).map((i) => [i.cls, i]));
        gameData.crateBy = Object.fromEntries((j.crates || []).map((i) => [i.cls, i]));
      }
      rerenderGameDataPage();
    })
    .catch((err) => {
      gameData.data = { error: err.message, items: [], names: {} };
      rerenderGameDataPage();
    })
    .finally(() => {
      gameData.loading = false;
    });
}
function rerenderGameDataPage() {
  if (state.cat === CRAFTING_PAGE) rerenderCraftingPage();
  else if (state.cat === STACK_SIZES_PAGE) rerenderStackSizesPage();
  else if (state.cat === ENGRAMS_PAGE) rerenderEngramsPage();
  else if (state.cat === LOOT_PAGE) rerenderLootPage();
  else if (state.cat === DINO_PAGE) rerenderDinoPage();
}
function isGameDataReady() {
  return gameData.sid === state.server && gameData.data && !gameData.data.scanning && gameData.data.items?.length;
}
function gameDataItemName(cls) {
  return (gameData.sid === state.server && gameData.data?.names?.[cls]) || null;
}
function normalRecipe(cls) {
  return isGameDataReady() ? gameData.byCls?.[cls] || null : null;
}
function itemKind(cls) {
  const m = cls.match(/^PrimalItem(Structure|Ammo|Resource|Consumable|Armor|Weapon|Costume|Skin)_/);
  return (
    {
      Structure: 'Structure',
      Ammo: 'Ammo',
      Resource: 'Resource',
      Consumable: 'Consumable',
      Armor: 'Armor',
      Weapon: 'Weapon',
      Costume: 'Skin',
      Skin: 'Skin',
    }[m?.[1]] || 'Item'
  );
}
function itemName(cls) {
  const g = gameDataItemName(cls);
  if (g) return g;
  if (RESOURCE_NAMES[cls]) return RESOURCE_NAMES[cls];
  const s = cls
    .replace(/_C$/, '')
    .replace(/^PrimalItem(Structure|Ammo|Resource|Consumable|Armor|Weapon|Costume|Skin)?_/, '');
  return (
    s
      .split('_')
      .filter(Boolean)
      .map((w) => w.replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2'))
      .join(' ') || cls
  );
}
function parseCraftingOverride(v) {
  const m = String(v).match(
    /^\(\s*ItemClassString\s*=\s*"([^"]+)"\s*,\s*BaseCraftingResourceRequirements\s*=\s*\((.*)\)\s*\)\s*$/i,
  );
  if (!m) return null;
  const body = m[2].trim(),
    res = [];
  const re =
    /\(\s*ResourceItemTypeString\s*=\s*"([^"]+)"\s*,\s*BaseResourceRequirement\s*=\s*([-0-9.eE+]+)\s*(?:,\s*bCraftingRequireExactResourceType\s*=\s*(\w+)\s*)?\)/gi;
  let r;
  while ((r = re.exec(body))) res.push({ cls: r[1], amt: Number(r[2]), exact: /^true$/i.test(r[3] || '') });
  if ((body.match(/\(/g) || []).length !== res.length || res.some((x) => !isFinite(x.amt))) return null; // something we don't understand: leave the line alone
  return { cls: m[1], res };
}
function formatCraftingOverride(it) {
  const res = it.res
    .map(
      (r) =>
        `(ResourceItemTypeString="${r.cls}",BaseResourceRequirement=${formatArkFloat(r.amt)},` +
        `bCraftingRequireExactResourceType=${r.exact ? 'True' : 'False'})`,
    )
    .join(',');
  return `(ItemClassString="${it.cls}",BaseCraftingResourceRequirements=(${res}))`;
}
function craftingOverrides() {
  return (state.M?.getAll(GAME_SECTION, CRAFTING_COSTS_KEY) || []).map((raw, i) => ({
    i,
    raw,
    it: parseCraftingOverride(raw),
  }));
}
function writeCraftingOverrides(raws) {
  state.M.setAll(GAME_SECTION, CRAFTING_COSTS_KEY, raws);
  updateSaveButton();
}
function editCraftingOverride(i, fn) {
  // change one entry; every other line stays exactly as it is
  const list = craftingOverrides(),
    e = list[i];
  if (!e?.it) return;
  fn(e.it);
  const raws = list.map((x) => x.raw);
  raws[i] = formatCraftingOverride(e.it);
  writeCraftingOverrides(raws);
  rerenderCraftingPage();
}
function rerenderCraftingPage() {
  const m = $('#main'),
    y = m.scrollTop;
  m.innerHTML = craftingPageHtml();
  wireSettingsPage();
  wireCraftingPage();
  m.scrollTop = y;
}
function craftingCostHtml(it) {
  return it.res.length
    ? it.res.map((r) => `${formatNumber(r.amt)} ${escapeHtml(itemName(r.cls))}`).join(' + ')
    : '<span class="mdwhy">Free: no resources</span>';
}
function isSameAsNormalRecipe(it, n) {
  if (!n) return false;
  const a = it.res
      .map((r) => `${r.cls}|${+r.amt}|${!!r.exact}`)
      .sort()
      .join(),
    b = n.recipe
      .map(([c, a2, e]) => `${c}|${+a2}|${!!e}`)
      .sort()
      .join();
  return a === b;
}
function gameDataStatusHtml() {
  if (state.mode !== 'api') return '';
  const d = gameData.sid === state.server ? gameData.data : null;
  if (!d)
    return `<div class="help" style="margin-bottom:10px">Reading the item list from this server’s game files…</div>`;
  if (d.scanning)
    return (
      `<div class="note">Reading the item list from this server’s game ` +
      `files… ${d.total ? `${d.done} of ${d.total} files` : ''} The first time takes a minute; after ` +
      `that it’s quick.</div>`
    );
  if (d.error && !d.items?.length)
    return (
      `<div class="note warn">Couldn’t read the item list from the game files: ${escapeHtml(d.error)} ` +
      `You can still add items by class name.</div>`
    );
  return (
    `<div class="help" style="margin-bottom:10px">Item names, normal recipes and stack sizes come ` +
    `from this server’s game files (${(d.stacks || []).length} items, ${(d.items || []).length} ` +
    `craftable${d.errors ? `, ${d.errors} files unreadable` : ''}). <a href="#" id="gdRescan">Read ` +
    `them again</a> after a game update.</div>`
  );
}
function craftingItemPickerHtml(list) {
  const have = new Set(list.filter((e) => e.it).map((e) => e.it.cls.toLowerCase()));
  let h = `<div class="mssec"><b>Add an item</b>`;
  if (isGameDataReady()) {
    const q = craftingState.pick.trim().toLowerCase();
    const hits = q
      ? gameData.data.items
          .filter((i) => (i.name + ' ' + i.cls + ' ' + (i.dlc || '')).toLowerCase().includes(q))
          .slice(0, 40)
      : [];
    h +=
      `<div class="toolbar" style="margin:6px 0 8px"><input type="search" id="crPick" ` +
      `placeholder="Search the game’s items, e.g. stone wall, tranq, generator…" ` +
      `value="${escapeHtml(craftingState.pick)}" spellcheck="false"><button class="btn" ` +
      `id="crNewCancel">Close</button></div>`;
    if (q && !hits.length)
      h += `<div class="help">No craftable item matches “${escapeHtml(craftingState.pick)}”.</div>`;
    const pickRow = (i) => {
      const dlc = i.dlc ? `<span class="chip">${escapeHtml(i.dlc)}</span>` : '';
      const normal = craftingCostHtml({ res: i.recipe.map(([c, a, e]) => ({ cls: c, amt: a, exact: e })) });
      const add = have.has(i.cls.toLowerCase())
        ? '<span class="help">Already listed</span>'
        : `<button class="btn small primary" data-crpickadd="${escapeHtml(i.cls)}">Add</button>`;
      return (
        `<div class="crprow"><div class="crmain"><div class="crname"><b>${escapeHtml(i.name)}</b>${dlc}` +
        `</div><div class="help">Normal: ${normal}</div><div class="key">${escapeHtml(i.cls)}</div>` +
        `</div>\n` +
        `        <div class="crbtns">${add}</div></div>`
      );
    };
    if (hits.length)
      h +=
        `<div class="crpick">${hits.map(pickRow).join('')}` +
        `</div>` +
        (hits.length === 40 ? '<div class="help">Showing the first 40. Type more to narrow it down.</div>' : '');
    if (!q)
      h += `<div class="help">Type part of the item’s name. It’s added with its normal recipe, ready to change.</div>`;
    h +=
      `<details style="margin-top:10px"><summary class="help" style="cursor:pointer">Mod item, or not ` +
      `in this list? Add it by class name</summary>`;
  } else
    h += `<div class="help" style="margin:6px 0 8px">${
      state.mode === 'api'
        ? 'The item list isn’t ready yet, but you can add an item by its class name:'
        : 'Add an item by its class name:'
    }</div><div>`;
  h +=
    `<div class="help" style="margin:6px 0 8px">The class name looks like ` +
    `<code>PrimalItemStructure_StoneWall_C</code>. A mod’s page or description usually lists them. A ` +
    `pasted blueprint path works too.</div>\n` +
    `    <div class="toolbar" style="margin:0"><input type="text" id="crNew" ` +
    `placeholder="PrimalItem…_C" spellcheck="false"><button class="btn primary" ` +
    `id="crNewOk">Add</button>${isGameDataReady() ? '' : '<button class="btn" id="crNewCancel">Cancel</button>'}` +
    `</div>`;
  return h + (isGameDataReady() ? '</details>' : '</div>') + `</div>`;
}
function resourceOptionsHtml(cur, extra) {
  const otherOption = (c) =>
    `<option value="${escapeHtml(c)}" ${c === cur ? 'selected' : ''}>${escapeHtml(itemName(c))}</option>`;
  const known = new Set(RESOURCES.map((r) => r[0])),
    others = [...new Set(extra)].filter((c) => !known.has(c)).sort();
  return (
    RESOURCES.map(
      ([c, n]) =>
        `<option value="${c}" ${c === cur ? 'selected' : ''}>${escapeHtml(gameDataItemName(c) || n)}</option>`,
    ).join('') +
    (others.length ? `<optgroup label="Also used in this file">${others.map(otherOption).join('')}</optgroup>` : '') +
    `<option value="__other">Other (type the class name)…</option>`
  );
}
function craftingPageHtml() {
  if (!state.M) return '<div class="empty">Open a server (or its Game.ini) first.</div>';
  const list = craftingOverrides(),
    q = craftingState.q.toLowerCase();
  const count = {};
  list.forEach((e) => {
    if (e.it) count[e.it.cls.toLowerCase()] = (count[e.it.cls.toLowerCase()] || 0) + 1;
  });
  const usedRes = list.flatMap((e) => (e.it ? e.it.res.map((r) => r.cls) : []));
  const shown = list.filter(
    (e) =>
      !q ||
      (e.it
        ? (itemName(e.it.cls) + ' ' + e.it.cls + ' ' + e.it.res.map((r) => RESOURCE_NAMES[r.cls] || r.cls).join(' '))
            .toLowerCase()
            .includes(q)
        : e.raw.toLowerCase().includes(q)),
  );
  const dups = Object.values(count).filter((n) => n > 1).length;
  let h =
    `<h2 style="margin-top:4px">Crafting costs</h2>\n` +
    `  <div class="note">Change what an item costs to craft. Each entry replaces the item’s whole ` +
    `recipe, so list every resource it should need. Works for mod items too.\n` +
    `  Changes take effect after <b>Save</b> and ${state.mode === 'api' ? 'a <b>Restart</b>' : 'a restart'}` +
    `. Stored in Game.ini as <code>${CRAFTING_COSTS_KEY}</code>.</div>`;
  const seen = new Set(),
    copies = list.filter((e) => {
      const k = e.raw.trim();
      if (seen.has(k)) return true;
      seen.add(k);
      return false;
    }).length;
  if (dups)
    h +=
      `<div class="note warn">${dups} item${dups > 1 ? 's are' : ' is'} listed more than once. ARK ` +
      `uses only one recipe per item, so keep one entry and remove the others to be sure which one ` +
      `counts. They’re marked in red below.` +
      (copies
        ? `<div style="margin-top:8px"><button class="btn small" id="crDedupe">Remove the ${copies} exact ` +
          `cop${copies === 1 ? 'y' : 'ies'}</button> <span class="help">Identical lines: one of each is ` +
          `kept, so nothing changes in game.</span></div>`
        : '') +
      `</div>`;
  h +=
    `<div class="toolbar"><input type="search" id="crQ" placeholder="Search items or resources…" ` +
    `value="${escapeHtml(craftingState.q)}"><button class="btn primary" id="crAdd">＋ Add an ` +
    `item</button></div>`;
  h += gameDataStatusHtml();
  if (craftingState.adding) h += craftingItemPickerHtml(list);
  h +=
    `<div class="help" style="margin-bottom:8px">${list.length} item${list.length === 1 ? '' : 's'}` +
    `${q ? ` · ${shown.length} shown` : ''}</div>`;
  if (!list.length) h += `<div class="empty">No crafting cost overrides yet. Click <b>Add an item</b>.</div>`;
  h += '<div class="crl">';
  for (const e of shown) {
    if (!e.it) {
      h +=
        `<div class="crrow bad"><div class="crmain"><div><b>Couldn’t read this entry</b> <span ` +
        `class="help">It is kept exactly as it is. Edit it on the Lists &amp; overrides page.</span>` +
        `</div><div class="key" style="word-break:break-all">${escapeHtml(e.raw)}</div></div><div ` +
        `class="crbtns"><button class="btn small" data-crdel="${e.i}">Remove</button></div></div>`;
      continue;
    }
    const it = e.it,
      open = craftingState.open.has(e.i),
      dup = count[it.cls.toLowerCase()] > 1;
    h +=
      `<div class="crrow ${open ? 'open' : ''}"><div class="crmain"><div class="crname">` +
      `<b>${escapeHtml(itemName(it.cls))}</b><span class="chip">${itemKind(it.cls)}` +
      `</span>${dup ? `<span class="chip bad">Listed ${count[it.cls.toLowerCase()] === 2 ? 'twice' : count[it.cls.toLowerCase()] + ' times'}</span>` : ''}` +
      `</div>\n` +
      `      <div class="crcost">${craftingCostHtml(it)}</div><div class="key">${escapeHtml(it.cls)}` +
      `</div></div>\n` +
      `      <div class="crbtns"><button class="btn small ${open ? 'primary' : ''}" ` +
      `data-cropen="${e.i}">${open ? 'Done' : 'Edit'}</button><button class="btn small" ` +
      `data-crdel="${e.i}">Remove</button></div>`;
    if (open) {
      h += `<div class="cred">`;
      it.res.forEach((r, ri) => {
        h +=
          `<div class="crres"><select class="btn" data-crres="${e.i}:${ri}">${resourceOptionsHtml(r.cls, usedRes)}` +
          `</select>\n` +
          `          <input type="number" min="0" step="1" value="${escapeHtml(formatNumber(r.amt))}" ` +
          `data-cramt="${e.i}:${ri}" title="How many">\n` +
          `          <label class="help" title="On: only this exact resource counts. Off: ARK also accepts resources it treats as the same kind.">` +
          `<input type="checkbox" data-crex="${e.i}:${ri}" ${r.exact ? 'checked' : ''}> Exact type ` +
          `only</label>\n` +
          `          <button class="btn small" data-crrdel="${e.i}:${ri}" ` +
          `title="Remove this resource">✕</button></div>`;
      });
      const nr = normalRecipe(it.cls);
      if (nr) {
        const normal = craftingCostHtml({ res: nr.recipe.map(([c, a, x]) => ({ cls: c, amt: a, exact: x })) });
        const same = isSameAsNormalRecipe(it, nr)
          ? ' <span class="chip">Same as yours</span>'
          : ` <button class="btn small" data-crnormal="${e.i}">Use the normal recipe</button>`;
        h += `<div class="help">Normal recipe: ${normal}${same}</div>`;
      } else if (isGameDataReady())
        h += `<div class="help">Normal recipe: not found in the game files (mod item, or not craftable).</div>`;
      const wiki = nr
        ? ''
        : `<a class="btn small" href="https://ark.wiki.gg/index.php?search=${encodeURIComponent(itemName(it.cls))}" ` +
          `target="_blank" rel="noopener" title="Look up the item on the ARK wiki">Look it up on the wiki ` +
          `↗</a>`;
      h += `<div><button class="btn small" data-crradd="${e.i}">＋ Add a resource</button>\n        ${wiki}</div></div>`;
    }
    h += `</div>`;
  }
  h += '</div>';
  if (shown.some((e) => e.it))
    h +=
      `<h2>Change many at once</h2><div class="mssec"><div class="toolbar" ` +
      `style="margin:0;flex-wrap:wrap">Multiply the costs of the ${shown.filter((e) => e.it).length} ` +
      `item${shown.filter((e) => e.it).length === 1 ? '' : 's'} shown${q ? ' (matching your search)' : ''}` +
      ` by\n` +
      `    <input type="number" id="crMul" value="0.5" min="0" step="0.1" ` +
      `style="width:90px;background:var(--panel);border:1px solid var(--line);border-radius:7px;padding:7px 9px">` +
      `<button class="btn" id="crMulGo">Apply</button></div>\n` +
      `    <div class="help" style="margin-top:6px">Amounts are rounded to whole numbers and never ` +
      `drop below 1. Nothing is saved until you click <b>Save</b>.</div></div>`;
  return h;
}
function wireCraftingPage() {
  const q = $('#crQ');
  if (q)
    q.oninput = () => {
      craftingState.q = q.value;
      const pos = q.selectionStart;
      rerenderCraftingPage();
      const n = $('#crQ');
      n.focus();
      n.setSelectionRange(pos, pos);
    };
  const dd = $('#crDedupe');
  if (dd)
    dd.onclick = () => {
      const seen = new Set(),
        keep = [];
      let gone = 0;
      for (const e of craftingOverrides()) {
        const k = e.raw.trim();
        if (seen.has(k)) {
          gone++;
          continue;
        }
        seen.add(k);
        keep.push(e.raw);
      }
      writeCraftingOverrides(keep);
      craftingState.open = new Set();
      rerenderCraftingPage();
      toast(`Removed ${gone} exact cop${gone === 1 ? 'y' : 'ies'}. Click Save to keep it.`);
    };
  const add = $('#crAdd');
  if (add)
    add.onclick = () => {
      craftingState.adding = true;
      rerenderCraftingPage();
      ($('#crPick') || $('#crNew'))?.focus();
    };
  const nc = $('#crNewCancel');
  if (nc)
    nc.onclick = () => {
      craftingState.adding = false;
      craftingState.pick = '';
      rerenderCraftingPage();
    };
  const rs = $('#gdRescan');
  if (rs)
    rs.onclick = (e) => {
      e.preventDefault();
      loadGameData(true);
    };
  const pk = $('#crPick');
  if (pk) {
    pk.oninput = () => {
      craftingState.pick = pk.value;
      const pos = pk.selectionStart;
      rerenderCraftingPage();
      const n = $('#crPick');
      n.focus();
      n.setSelectionRange(pos, pos);
    };
    pk.onkeydown = (e) => {
      if (e.key === 'Escape') {
        craftingState.adding = false;
        craftingState.pick = '';
        rerenderCraftingPage();
      }
    };
  }
  document.querySelectorAll('[data-crpickadd]').forEach(
    (b) =>
      (b.onclick = () => {
        const n = normalRecipe(b.dataset.crpickadd);
        if (!n) return;
        const list = craftingOverrides(),
          raws = list.map((x) => x.raw);
        raws.push(
          formatCraftingOverride({ cls: n.cls, res: n.recipe.map(([c, a, x]) => ({ cls: c, amt: a, exact: x })) }),
        );
        writeCraftingOverrides(raws);
        craftingState.adding = false;
        craftingState.pick = '';
        craftingState.q = '';
        craftingState.open = new Set([raws.length - 1]);
        rerenderCraftingPage();
        toast(`Added ${n.name} with its normal recipe. Change it, then click Save.`);
      }),
  );
  document.querySelectorAll('[data-crnormal]').forEach(
    (b) =>
      (b.onclick = () => {
        const i = Number(b.dataset.crnormal),
          e = craftingOverrides()[i],
          n = e?.it && normalRecipe(e.it.cls);
        if (!n) return;
        editCraftingOverride(i, (it) => {
          it.res = n.recipe.map(([c, a, x]) => ({ cls: c, amt: a, exact: x }));
        });
        toast('Normal recipe filled in. Click Save to keep it.');
      }),
  );
  const addNew = () => {
    let v = $('#crNew')
      .value.trim()
      .replace(/^["']|["']$/g, '');
    const bp = v.match(/([A-Za-z0-9_]+)\.\1(?:_C)?'?$/);
    if (bp) v = bp[1]; // Blueprint'/Game/.../X.X'
    v = v.replace(/^.*[\/.]/, '');
    if (v && !/_C$/.test(v)) v += '_C';
    if (!/^[A-Za-z0-9_]+_C$/.test(v)) {
      toast('That doesn’t look like an item class name (letters, numbers and _ ending in _C).', true);
      return;
    }
    const list = craftingOverrides();
    if (list.some((e) => e.it && e.it.cls.toLowerCase() === v.toLowerCase())) {
      toast(`${itemName(v)} already has an entry: edit that one.`, true);
      craftingState.q = itemName(v);
      craftingState.adding = false;
      rerenderCraftingPage();
      return;
    }
    const raws = list.map((x) => x.raw);
    raws.push(formatCraftingOverride({ cls: v, res: [{ cls: 'PrimalItemResource_Stone_C', amt: 1, exact: false }] }));
    writeCraftingOverrides(raws);
    craftingState.adding = false;
    craftingState.q = '';
    craftingState.open = new Set([raws.length - 1]);
    rerenderCraftingPage();
    toast(`Added ${itemName(v)}. Set its resources, then click Save.`);
  };
  const ok = $('#crNewOk');
  if (ok) ok.onclick = addNew;
  const nw = $('#crNew');
  if (nw)
    nw.onkeydown = (e) => {
      if (e.key === 'Enter') addNew();
      if (e.key === 'Escape') {
        craftingState.adding = false;
        rerenderCraftingPage();
      }
    };
  const ix = (s) => s.split(':').map(Number);
  document.querySelectorAll('[data-cropen]').forEach(
    (b) =>
      (b.onclick = () => {
        const i = Number(b.dataset.cropen);
        craftingState.open.has(i) ? craftingState.open.delete(i) : craftingState.open.add(i);
        rerenderCraftingPage();
      }),
  );
  document.querySelectorAll('[data-crdel]').forEach(
    (b) =>
      (b.onclick = () => {
        const i = Number(b.dataset.crdel),
          list = craftingOverrides(),
          e = list[i];
        if (
          !confirm(
            `Remove the crafting cost override for ${e.it ? itemName(e.it.cls) : 'this entry'}?\n\nThe item ` +
              `goes back to its normal recipe (after Save and a restart).`,
          )
        )
          return;
        writeCraftingOverrides(list.filter((x) => x.i !== i).map((x) => x.raw));
        craftingState.open = new Set();
        rerenderCraftingPage();
      }),
  );
  document.querySelectorAll('[data-crres]').forEach(
    (s) =>
      (s.onchange = () => {
        const [i, ri] = ix(s.dataset.crres);
        let v = s.value;
        if (v === '__other') {
          v = (prompt('Class name of the resource (e.g. a mod resource):', 'PrimalItemResource_') || '')
            .trim()
            .replace(/^.*[\/.]/, '');
          if (v && !/_C$/.test(v)) v += '_C';
          if (!/^[A-Za-z0-9_]+_C$/.test(v)) {
            if (v) toast('That doesn’t look like a class name.', true);
            rerenderCraftingPage();
            return;
          }
        }
        editCraftingOverride(i, (it) => {
          it.res[ri].cls = v;
        });
      }),
  );
  document.querySelectorAll('[data-cramt]').forEach(
    (n) =>
      (n.onchange = () => {
        const [i, ri] = ix(n.dataset.cramt),
          v = Number(n.value);
        if (!isFinite(v) || v < 0 || n.value === '') {
          toast('The amount must be 0 or more.', true);
          rerenderCraftingPage();
          return;
        }
        editCraftingOverride(i, (it) => {
          it.res[ri].amt = v;
        });
      }),
  );
  document.querySelectorAll('[data-crex]').forEach(
    (c) =>
      (c.onchange = () => {
        const [i, ri] = ix(c.dataset.crex);
        editCraftingOverride(i, (it) => {
          it.res[ri].exact = c.checked;
        });
      }),
  );
  document.querySelectorAll('[data-crrdel]').forEach(
    (b) =>
      (b.onclick = () => {
        const [i, ri] = ix(b.dataset.crrdel);
        editCraftingOverride(i, (it) => {
          it.res.splice(ri, 1);
        });
      }),
  );
  document.querySelectorAll('[data-crradd]').forEach(
    (b) =>
      (b.onclick = () => {
        const i = Number(b.dataset.crradd);
        editCraftingOverride(i, (it) => {
          const have = new Set(it.res.map((r) => r.cls));
          it.res.push({ cls: (RESOURCES.find((r) => !have.has(r[0])) || RESOURCES[0])[0], amt: 1, exact: false });
        });
      }),
  );
  const mg = $('#crMulGo');
  if (mg)
    mg.onclick = () => {
      const f = Number($('#crMul').value);
      if (!isFinite(f) || f < 0) {
        toast('Give a number like 0.5 or 2.', true);
        return;
      }
      const list = craftingOverrides(),
        q = craftingState.q.toLowerCase();
      const hit = list.filter(
        (e) =>
          e.it &&
          (!q ||
            (itemName(e.it.cls) + ' ' + e.it.cls + ' ' + e.it.res.map((r) => RESOURCE_NAMES[r.cls] || r.cls).join(' '))
              .toLowerCase()
              .includes(q)),
      );
      if (!hit.length) return;
      if (!confirm(`Multiply the costs of ${hit.length} item${hit.length === 1 ? '' : 's'} by ${f}?`)) return;
      const raws = list.map((x) => x.raw);
      for (const e of hit) {
        e.it.res.forEach((r) => {
          if (r.amt > 0) r.amt = Math.max(1, Math.round(r.amt * f));
        });
        raws[e.i] = formatCraftingOverride(e.it);
      }
      writeCraftingOverrides(raws);
      rerenderCraftingPage();
      toast(`Changed ${hit.length} item${hit.length === 1 ? '' : 's'}. Click Save to keep it.`);
    };
}
