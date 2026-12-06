/* ---------- the open server's game data: item names, normal recipes, stack sizes, engrams, crates and creatures
   read from its game files by the manager. This module owns it; pages read it through the functions below ---------- */

import { html } from './html.js';
import { $, state } from './state.js';
import { rerenderGameDataPage } from './pages.js';
import { apiGet, apiPath } from './api.js';

const gameData = { sid: null, data: null, timer: null, loading: false };

/** Ask the manager for the open server's game data (read again from the files if rescan); redraws when it comes. */
export function loadGameData(rescan) {
  if (state.mode !== 'api' || !state.server) return;
  if (gameData.sid !== state.server) {
    gameData.sid = state.server;
    gameData.data = null;
  }
  if (gameData.loading) return;
  gameData.loading = true;
  apiGet(apiPath('servers', state.server, 'gamedata', { rescan: rescan ? 1 : null }))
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
/** Whether the open server's game data hasn't been asked for yet. */
export function needsGameData() {
  return gameData.sid !== state.server || !gameData.data;
}
/** The open server's game data once it has been read (null while it is being read, or for another server). */
export function currentGameData() {
  return gameData.sid === state.server && !gameData.data?.scanning ? gameData.data : null;
}
/** Whether game data (for any server) has arrived and isn't being read any more. */
export function gameDataArrived() {
  return Boolean(gameData.data && !gameData.data.scanning);
}
/** One list from the open server's game data (items, stacks, engrams…), empty while it is being read. */
export function gameDataList(key) {
  return currentGameData()?.[key] || [];
}
/** Whether the open server's item list has been read and has items. */
export function isGameDataReady() {
  return gameData.sid === state.server && gameData.data && !gameData.data.scanning && gameData.data.items?.length;
}
/** The game's name for an item class, or null. */
export function gameDataItemName(cls) {
  return (gameData.sid === state.server && gameData.data?.names?.[cls]) || null;
}
/** An item's normal recipe from the game files, or null. */
export function normalRecipe(cls) {
  return isGameDataReady() ? gameData.byCls?.[cls] || null : null;
}
/** An item's normal stack size entry from the game files, or null. */
export function normalStackSize(cls) {
  return gameData.sid === state.server && gameData.stackBy ? gameData.stackBy[cls] || null : null;
}
/** An engram's entry from the game files, or null. */
export function normalEngram(cls) {
  return gameData.sid === state.server && gameData.engramBy ? gameData.engramBy[cls] || null : null;
}
/** A supply crate's normal loot from the game files, or null. */
export function normalCrate(cls) {
  return gameData.sid === state.server && gameData.crateBy ? gameData.crateBy[cls] || null : null;
}
/** A creature's entry from the game files (class name in any case), or null. */
export function dinoInfo(cls) {
  const d = currentGameData();
  if (!d) return null;
  if (!gameData.dinoBy || gameData.dinoByOf !== d) {
    gameData.dinoBy = Object.fromEntries((d.dinos || []).map((x) => [x.cls.toLowerCase(), x]));
    gameData.dinoByOf = d;
  }
  return gameData.dinoBy[String(cls).toLowerCase()] || null;
}
/** The line above the game-data pages: still reading, couldn't read, or what was read (with a rescan link). */
export function gameDataStatusHtml() {
  if (state.mode !== 'api') return html``;
  const d = gameData.sid === state.server ? gameData.data : null;
  if (!d)
    return html`<div class="help" style="margin-bottom:10px">Reading the item list from this server’s game files…</div>`;
  if (d.scanning)
    return html`<div class="note">Reading the item list from this server’s game files… ${d.total ? `${d.done} of ${d.total} files` : ''} The first time takes a minute; after that it’s quick.</div>`;
  if (d.error && !d.items?.length)
    return html`<div class="note warn">Couldn’t read the item list from the game files: ${d.error} You can still add items by class name.</div>`;
  return html`<div class="help" style="margin-bottom:10px">Item names, normal recipes and stack sizes come from this server’s game files (${(d.stacks || []).length} items, ${(d.items || []).length} craftable${d.errors ? `, ${d.errors} files unreadable` : ''}). <a href="#" id="gdRescan">Read them again</a> after a game update.</div>`;
}
/** The "Read them again" link of gameDataStatusHtml. */
export function wireRescanLink() {
  const rs = $('#gdRescan');
  if (rs)
    rs.onclick = (e) => {
      e.preventDefault();
      loadGameData(true);
    };
}
