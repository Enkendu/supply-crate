/* ---------- Stack sizes page (ConfigOverrideItemMaxQuantity in Game.ini) ---------- */
const STACK_SIZE_KEY = 'ConfigOverrideItemMaxQuantity';
const stackSizesState = { q: '', adding: false, pick: '' };
function parseStackOverride(v) {
  const m = String(v).match(
    /^\(\s*ItemClassString\s*=\s*"([^"]+)"\s*,\s*Quantity\s*=\s*\(\s*MaxItemQuantity\s*=\s*([0-9.eE+]+)\s*(?:,\s*bIgnoreMultiplier\s*=\s*(\w+)\s*)?\)\s*\)\s*$/i,
  );
  if (!m || !isFinite(Number(m[2]))) return null;
  return { cls: m[1], max: Number(m[2]), ignore: /^true$/i.test(m[3] || '') };
}
function formatStackOverride(it) {
  return (
    `(ItemClassString="${it.cls}",Quantity=(MaxItemQuantity=${Math.round(it.max)}` +
    `,bIgnoreMultiplier=${it.ignore ? 'True' : 'False'}))`
  );
}
function stackOverrides() {
  return (state.M?.getAll(GAME_SECTION, STACK_SIZE_KEY) || []).map((raw, i) => ({
    i,
    raw,
    it: parseStackOverride(raw),
  }));
}
function writeStackOverrides(raws) {
  state.M.setAll(GAME_SECTION, STACK_SIZE_KEY, raws);
  updateSaveButton();
}
function editStackOverride(i, fn) {
  const list = stackOverrides(),
    e = list[i];
  if (!e?.it) return;
  fn(e.it);
  const raws = list.map((x) => x.raw);
  raws[i] = formatStackOverride(e.it);
  writeStackOverrides(raws);
  rerenderStackSizesPage();
}
function rerenderStackSizesPage() {
  const m = $('#main'),
    y = m.scrollTop;
  m.innerHTML = stackSizesPageHtml();
  wireSettingsPage();
  wireStackSizesPage();
  m.scrollTop = y;
}
function stackSizeMultiplier() {
  const v = Number(state.G?.get(GUS_SECTION, 'ItemStackSizeMultiplier'));
  return isFinite(v) && v > 0 ? v : 1;
}
function normalStackSize(cls) {
  return gameData.sid === state.server && gameData.stackBy ? gameData.stackBy[cls] || null : null;
}
function formatInteger(n) {
  return Number(n).toLocaleString();
}
function inGameStackHtml(it) {
  const m = stackSizeMultiplier();
  return it.ignore || m === 1
    ? `${formatInteger(it.max)}`
    : `${formatInteger(it.max)} × ${formatNumber(m)} = <b>${formatInteger(Math.round(it.max * m))}</b>`;
}
function matchesStackSearch(e, q) {
  return (
    !q || (e.it ? (itemName(e.it.cls) + ' ' + e.it.cls).toLowerCase().includes(q) : e.raw.toLowerCase().includes(q))
  );
}
function stackItemPickerHtml(list) {
  const have = new Set(list.filter((e) => e.it).map((e) => e.it.cls.toLowerCase()));
  let h = `<div class="mssec"><b>Add an item</b>`;
  const items = gameData.sid === state.server && !gameData.data?.scanning ? gameData.data?.stacks || [] : [];
  if (items.length) {
    const q = stackSizesState.pick.trim().toLowerCase();
    const hits = q
      ? items.filter((i) => (i.name + ' ' + i.cls + ' ' + (i.dlc || '')).toLowerCase().includes(q)).slice(0, 40)
      : [];
    h +=
      `<div class="toolbar" style="margin:6px 0 8px"><input type="search" id="stPick" ` +
      `placeholder="Search the game’s items, e.g. stone, element, narcotic…" ` +
      `value="${escapeHtml(stackSizesState.pick)}" spellcheck="false"><button class="btn" ` +
      `id="stNewCancel">Close</button></div>`;
    if (q && !hits.length) h += `<div class="help">No item matches “${escapeHtml(stackSizesState.pick)}”.</div>`;
    const pickRow = (i) => {
      const dlc = i.dlc ? `<span class="chip">${escapeHtml(i.dlc)}</span>` : '';
      const add = have.has(i.cls.toLowerCase())
        ? '<span class="help">Already listed</span>'
        : `<button class="btn small primary" data-stpickadd="${escapeHtml(i.cls)}">Add</button>`;
      return (
        `<div class="crprow"><div class="crmain"><div class="crname"><b>${escapeHtml(i.name)}</b>${dlc}` +
        `</div><div class="help">Normal stack: ${formatInteger(i.stack)}</div><div ` +
        `class="key">${escapeHtml(i.cls)}</div></div>\n` +
        `      <div class="crbtns">${add}</div></div>`
      );
    };
    if (hits.length)
      h +=
        `<div class="crpick">${hits.map(pickRow).join('')}` +
        `</div>` +
        (hits.length === 40 ? '<div class="help">Showing the first 40. Type more to narrow it down.</div>' : '');
    if (!q)
      h +=
        `<div class="help">Type part of the item’s name. It’s added with its normal stack size, ready to ` +
        `change.</div>`;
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
    `<code>PrimalItemResource_Stone_C</code>. A pasted blueprint path works too.</div>\n` +
    `    <div class="toolbar" style="margin:0"><input type="text" id="stNew" ` +
    `placeholder="PrimalItem…_C" spellcheck="false"><button class="btn primary" ` +
    `id="stNewOk">Add</button>${items.length ? '' : '<button class="btn" id="stNewCancel">Cancel</button>'}` +
    `</div>`;
  return h + (items.length ? '</details>' : '</div>') + `</div>`;
}
function stackSizesPageHtml() {
  if (!state.M) return '<div class="empty">Open a server (or its Game.ini) first.</div>';
  const list = stackOverrides(),
    q = stackSizesState.q.toLowerCase(),
    m = stackSizeMultiplier();
  const count = {};
  list.forEach((e) => {
    if (e.it) count[e.it.cls.toLowerCase()] = (count[e.it.cls.toLowerCase()] || 0) + 1;
  });
  const shown = list.filter((e) => matchesStackSearch(e, q)),
    dups = Object.values(count).filter((n) => n > 1).length;
  let h =
    `<h2 style="margin-top:4px">Stack sizes</h2>\n` +
    `  <div class="note">Change how many of an item fit in one inventory slot. Works for mod items ` +
    `too. Changes take effect after <b>Save</b> and ${state.mode === 'api' ? 'a <b>Restart</b>' : 'a restart'}` +
    `. Stored in Game.ini as <code>${STACK_SIZE_KEY}</code>.\n` +
    `  <div style="margin-top:6px">This server’s <b>Item stack size</b> multiplier is ` +
    `<b>×${formatNumber(m)}</b> (<a href="#" data-stgomult>Engrams &amp; Crafting</a>). It ` +
    `multiplies every normal stack size, and your numbers here too unless <b>Ignore the ` +
    `multiplier</b> is on.</div></div>`;
  h += gameDataStatusHtml();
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
      `uses only one stack size per item, so keep one entry. They’re marked in red below.` +
      (copies
        ? `<div style="margin-top:8px"><button class="btn small" id="stDedupe">Remove the ${copies} exact ` +
          `cop${copies === 1 ? 'y' : 'ies'}</button></div>`
        : '') +
      `</div>`;
  h +=
    `<div class="toolbar"><input type="search" id="stQ" placeholder="Search items…" ` +
    `value="${escapeHtml(stackSizesState.q)}"><button class="btn primary" id="stAdd">＋ Add an ` +
    `item</button></div>`;
  if (stackSizesState.adding) h += stackItemPickerHtml(list);
  h +=
    `<div class="help" style="margin-bottom:8px">${list.length} item${list.length === 1 ? '' : 's'}` +
    `${q ? ` · ${shown.length} shown` : ''}</div>`;
  if (!list.length) h += `<div class="empty">No stack size overrides yet. Click <b>Add an item</b>.</div>`;
  h += '<div class="crl">';
  for (const e of shown) {
    if (!e.it) {
      h +=
        `<div class="crrow bad"><div class="crmain"><div><b>Couldn’t read this entry</b> <span ` +
        `class="help">It is kept exactly as it is. Edit it on the Lists &amp; overrides page.</span>` +
        `</div><div class="key">${escapeHtml(e.raw)}</div></div><div class="crbtns"><button ` +
        `class="btn small" data-stdel="${e.i}">Remove</button></div></div>`;
      continue;
    }
    const it = e.it,
      n = normalStackSize(it.cls),
      times = count[it.cls.toLowerCase()],
      dupChip = times > 1 ? `<span class="chip bad">Listed ${times === 2 ? 'twice' : times + ' times'}</span>` : '',
      withMul = n && m !== 1 ? ` (${formatInteger(Math.round(n.stack * m))} with ×${formatNumber(m)})` : '',
      normal = n ? ` · normal ${formatInteger(n.stack)}${withMul}` : '',
      noStack =
        n && n.stack === 1
          ? '<div class="help mdwhy">This item normally doesn’t stack. Some of these stay at 1 whatever the setting.</div>'
          : '',
      normalBtn =
        n && n.stack !== it.max
          ? `<button class="btn small" data-stnormal="${e.i}" title="Set it back to ${formatInteger(n.stack)}">Normal</button>`
          : '';
    h +=
      `<div class="crrow"><div class="crmain"><div class="crname"><b>${escapeHtml(itemName(it.cls))}` +
      `</b><span class="chip">${itemKind(it.cls)}</span>${dupChip}` +
      `</div>\n` +
      `      <div class="crres" style="margin:6px 0 2px">Stack <input type="number" min="1" step="1" ` +
      `value="${Math.round(it.max)}" data-stmax="${e.i}" title="How many fit in one slot">\n` +
      `        <label class="help" title="On: the stack is exactly this number. Off: ARK multiplies it by the server’s Item stack size multiplier.">` +
      `<input type="checkbox" data-stign="${e.i}" ${it.ignore ? 'checked' : ''}> Ignore the ` +
      `multiplier</label>\n` +
      `        <span class="help">In game: ${inGameStackHtml(it)}` +
      `${normal}` +
      `</span></div>\n` +
      `      ${noStack}` +
      `\n` +
      `      <div class="key">${escapeHtml(it.cls)}</div></div>\n` +
      `      <div class="crbtns">${normalBtn}` +
      `<button class="btn small" data-stdel="${e.i}">Remove</button></div></div>`;
  }
  h += '</div>';
  const nShown = shown.filter((e) => e.it).length;
  if (nShown)
    h +=
      `<h2>Change many at once</h2><div class="mssec"><div class="toolbar" ` +
      `style="margin:0;flex-wrap:wrap">For the ${nShown} item${nShown === 1 ? '' : 's'} ` +
      `shown${q ? ' (matching your search)' : ''}:\n` +
      `    <input type="number" id="stBulk" value="2" min="0" step="any" ` +
      `style="width:100px;background:var(--panel);border:1px solid var(--line);border-radius:7px;padding:7px 9px">\n` +
      `    <button class="btn" id="stBulkSet">Set the stack size to this</button><button class="btn" ` +
      `id="stBulkMul">Multiply the stack size by this</button></div>\n` +
      `    <div class="help" style="margin-top:6px">Results are rounded to whole numbers and never ` +
      `drop below 1. Nothing is saved until you click <b>Save</b>.</div></div>`;
  return h;
}
function wireStackSizesPage() {
  const q = $('#stQ');
  if (q)
    q.oninput = () => {
      stackSizesState.q = q.value;
      const pos = q.selectionStart;
      rerenderStackSizesPage();
      const n = $('#stQ');
      n.focus();
      n.setSelectionRange(pos, pos);
    };
  const gm = document.querySelector('[data-stgomult]');
  if (gm)
    gm.onclick = (e) => {
      e.preventDefault();
      state.cat = 'Engrams & Crafting';
      render();
      $('#main').scrollTop = 0;
    };
  const rs = $('#gdRescan');
  if (rs)
    rs.onclick = (e) => {
      e.preventDefault();
      loadGameData(true);
    };
  const add = $('#stAdd');
  if (add)
    add.onclick = () => {
      stackSizesState.adding = true;
      rerenderStackSizesPage();
      ($('#stPick') || $('#stNew'))?.focus();
    };
  document.querySelectorAll('#stNewCancel').forEach(
    (b) =>
      (b.onclick = () => {
        stackSizesState.adding = false;
        stackSizesState.pick = '';
        rerenderStackSizesPage();
      }),
  );
  const pk = $('#stPick');
  if (pk) {
    pk.oninput = () => {
      stackSizesState.pick = pk.value;
      const pos = pk.selectionStart;
      rerenderStackSizesPage();
      const n = $('#stPick');
      n.focus();
      n.setSelectionRange(pos, pos);
    };
    pk.onkeydown = (e) => {
      if (e.key === 'Escape') {
        stackSizesState.adding = false;
        stackSizesState.pick = '';
        rerenderStackSizesPage();
      }
    };
  }
  const addCls = (cls, max) => {
    const list = stackOverrides();
    if (list.some((e) => e.it && e.it.cls.toLowerCase() === cls.toLowerCase())) {
      toast(`${itemName(cls)} already has an entry: change that one.`, true);
      stackSizesState.q = itemName(cls);
      stackSizesState.adding = false;
      rerenderStackSizesPage();
      return;
    }
    const raws = list.map((x) => x.raw);
    raws.push(formatStackOverride({ cls, max, ignore: true }));
    writeStackOverrides(raws);
    stackSizesState.adding = false;
    stackSizesState.pick = '';
    stackSizesState.q = '';
    rerenderStackSizesPage();
    const inp = document.querySelector(`[data-stmax="${raws.length - 1}"]`);
    if (inp) {
      inp.scrollIntoView({ block: 'center' });
      inp.focus();
      inp.select();
    }
    toast(`Added ${itemName(cls)}. Set its stack size, then click Save.`);
  };
  document.querySelectorAll('[data-stpickadd]').forEach(
    (b) =>
      (b.onclick = () => {
        const n = normalStackSize(b.dataset.stpickadd);
        addCls(b.dataset.stpickadd, n ? n.stack : 100);
      }),
  );
  const addNew = () => {
    let v = $('#stNew')
      .value.trim()
      .replace(/^["']|["']$/g, '');
    const bp = v.match(/([A-Za-z0-9_]+)\.\1(?:_C)?'?$/);
    if (bp) v = bp[1];
    v = v.replace(/^.*[\/.]/, '');
    if (v && !/_C$/.test(v)) v += '_C';
    if (!/^[A-Za-z0-9_]+_C$/.test(v)) {
      toast('That doesn’t look like an item class name (letters, numbers and _ ending in _C).', true);
      return;
    }
    const n = normalStackSize(v);
    addCls(v, n ? n.stack : 100);
  };
  const ok = $('#stNewOk');
  if (ok) ok.onclick = addNew;
  const nw = $('#stNew');
  if (nw)
    nw.onkeydown = (e) => {
      if (e.key === 'Enter') addNew();
    };
  document.querySelectorAll('[data-stmax]').forEach(
    (n) =>
      (n.onchange = () => {
        const i = Number(n.dataset.stmax),
          v = Math.round(Number(n.value));
        if (!isFinite(v) || v < 1 || v > 2147483647) {
          toast('The stack size must be a whole number of 1 or more.', true);
          rerenderStackSizesPage();
          return;
        }
        editStackOverride(i, (it) => {
          it.max = v;
        });
      }),
  );
  document.querySelectorAll('[data-stign]').forEach(
    (c) =>
      (c.onchange = () => {
        editStackOverride(Number(c.dataset.stign), (it) => {
          it.ignore = c.checked;
        });
      }),
  );
  document.querySelectorAll('[data-stnormal]').forEach(
    (b) =>
      (b.onclick = () => {
        const i = Number(b.dataset.stnormal),
          e = stackOverrides()[i],
          n = e?.it && normalStackSize(e.it.cls);
        if (n)
          editStackOverride(i, (it) => {
            it.max = n.stack;
          });
      }),
  );
  document.querySelectorAll('[data-stdel]').forEach(
    (b) =>
      (b.onclick = () => {
        const i = Number(b.dataset.stdel),
          list = stackOverrides(),
          e = list[i];
        if (
          !confirm(
            `Remove the stack size override for ${e.it ? itemName(e.it.cls) : 'this entry'}?\n\nThe item ` +
              `goes back to its normal stack size (after Save and a restart).`,
          )
        )
          return;
        writeStackOverrides(list.filter((x) => x.i !== i).map((x) => x.raw));
        rerenderStackSizesPage();
      }),
  );
  const dd = $('#stDedupe');
  if (dd)
    dd.onclick = () => {
      const seen = new Set(),
        keep = [];
      let gone = 0;
      for (const e of stackOverrides()) {
        const k = e.raw.trim();
        if (seen.has(k)) {
          gone++;
          continue;
        }
        seen.add(k);
        keep.push(e.raw);
      }
      writeStackOverrides(keep);
      rerenderStackSizesPage();
      toast(`Removed ${gone} exact cop${gone === 1 ? 'y' : 'ies'}. Click Save to keep it.`);
    };
  const bulk = (how) => {
    const f = Number($('#stBulk').value);
    if (!isFinite(f) || f <= 0) {
      toast('Give a number greater than 0.', true);
      return;
    }
    const list = stackOverrides(),
      q = stackSizesState.q.toLowerCase(),
      hit = list.filter((e) => e.it && matchesStackSearch(e, q));
    if (!hit.length) return;
    if (
      !confirm(
        how === 'set'
          ? `Set the stack size of ${hit.length} item${hit.length === 1 ? '' : 's'} ` +
              `to ${formatInteger(Math.max(1, Math.round(f)))}?`
          : `Multiply the stack size of ${hit.length} item${hit.length === 1 ? '' : 's'} by ${f}?`,
      )
    )
      return;
    const raws = list.map((x) => x.raw);
    for (const e of hit) {
      e.it.max = Math.max(1, Math.round(how === 'set' ? f : e.it.max * f));
      raws[e.i] = formatStackOverride(e.it);
    }
    writeStackOverrides(raws);
    rerenderStackSizesPage();
    toast(`Changed ${hit.length} item${hit.length === 1 ? '' : 's'}. Click Save to keep it.`);
  };
  const bs = $('#stBulkSet');
  if (bs) bs.onclick = () => bulk('set');
  const bm = $('#stBulkMul');
  if (bm) bm.onclick = () => bulk('mul');
}
