/* ---------- the open server's game data: item names, normal recipes, stack sizes, engrams, crates and creatures
   read from its game files by the manager. This module owns it; pages read it through the functions below ---------- */

import { html } from './html.js';
/** @import { Html } from './html.js' */
import { $, state, openServerId } from './state.js';
import { rerenderGameDataPage } from './pages.js';
import { apiGet, apiPath, errorMessage } from './api.js';

/**
 * An item that can be crafted, with its normal recipe.
 * @typedef {object} GameItem
 * @property {string} cls  its class name
 * @property {string} name
 * @property {string} dlc  the map or DLC it comes from ('' for the base game)
 * @property {string} folder  its folder in the game files
 * @property {[string, number, boolean][]} recipe  [resource class, amount, exact resource only]
 * @property {boolean} own  whether its own file sets the recipe (not a parent class)
 */
/**
 * An item's normal stack size.
 * @typedef {{ cls: string, name: string, dlc: string, stack: number, set: boolean }} StackEntry
 */
/**
 * An engram, with its normal level and cost. manual is false for engrams unlocked by beating a boss.
 * @typedef {{ cls: string, name: string, item: string, dlc: string, level: number, points: number, manual: boolean }} EngramEntry
 */
/**
 * One entry of a loot set: its items (with their weights), quantity, quality and blueprint chance (0 to 1).
 * @typedef {object} LootEntry
 * @property {string} [name]
 * @property {number} weight
 * @property {string[]} items
 * @property {number[]} weights
 * @property {number} minQty
 * @property {number} maxQty
 * @property {number} minQ
 * @property {number} maxQ
 * @property {boolean} bp
 * @property {number} bpChance
 */
/**
 * A loot set: how many entries it gives, its weight, and its entries (missing: its file wasn't found).
 * @typedef {object} LootSet
 * @property {string} name
 * @property {number} min
 * @property {number} max
 * @property {number} power
 * @property {number} weight
 * @property {boolean} noRepeat
 * @property {LootEntry[]} entries
 * @property {string} [missing]
 */
/**
 * A supply crate's normal loot: level, number of sets and their items (see gamedata.py).
 * @typedef {object} CrateEntry
 * @property {string} cls
 * @property {string} dlc
 * @property {string} [name]
 * @property {number} level
 * @property {number} minSets
 * @property {number} maxSets
 * @property {number} setsPower
 * @property {boolean} noRepeat
 * @property {number} minQ
 * @property {number} maxQ
 * @property {LootSet[]} sets
 * @property {string} [missing]  its loot-set file, when it wasn't found
 */
/**
 * A creature: tag is its DinoNameTag ('' when it has none).
 * @typedef {{ cls: string, name: string, tag: string, dlc: string }} DinoEntry
 */
/**
 * A spawn area: what spawns there and the limits.
 * @typedef {{ cls: string, dlc: string, entries: SpawnEntry[], limits: { dino: string, max: number }[] }} SpawnArea
 */
/**
 * One entry of a spawn area: its creatures (a group when there are several) and its weight.
 * @typedef {{ name: string, weight: number, dinos: string[], chances: number[] }} SpawnEntry
 */
/**
 * One of the server's Workshop mods, as the manager read it.
 * @typedef {object} GameDataMod
 * @property {string} id  its Workshop ID
 * @property {string} name  its name from its own files
 * @property {boolean} found  whether its files are on the server (false until the server has downloaded it)
 */
/**
 * The game data of a server, read from its game files by the manager (GET api/servers/<id>/gamedata). While the
 * manager reads the files, only scanning, done and total are set.
 * @typedef {object} GameData
 * @property {GameItem[]} items
 * @property {Record<string, string>} names  item names by class
 * @property {StackEntry[]} stacks
 * @property {EngramEntry[]} engrams
 * @property {CrateEntry[]} crates
 * @property {DinoEntry[]} dinos
 * @property {SpawnArea[]} spawns
 * @property {number} [scanned]  when the files were read (Unix seconds)
 * @property {number} [errors]  files that couldn't be read
 * @property {number} [files]  files read
 * @property {GameDataMod[]} [mods]  the server's Workshop mods, whose items are in the lists too
 * @property {boolean} [scanning]  whether the manager is still reading the files
 * @property {number} [done]  files read so far, while scanning
 * @property {number} [total]  files to read, while scanning
 * @property {string} [error]  why the files couldn't be read
 */

/**
 * The game data and lookups by class name, for server sid.
 * @type {{
 *   sid: string | null, data: GameData | null, timer: ReturnType<typeof setTimeout> | null, loading: boolean,
 *   byCls?: Record<string, GameItem>, stackBy?: Record<string, StackEntry>, engramBy?: Record<string, EngramEntry>,
 *   crateBy?: Record<string, CrateEntry>, dinoBy?: Record<string, DinoEntry>, dinoByOf?: GameData
 * }}
 */
const gameData = { sid: null, data: null, timer: null, loading: false };

/**
 * Ask the manager for the open server's game data (read again from the files if rescan); redraws when it comes.
 * @param {boolean} [rescan]
 */
export function loadGameData(rescan) {
  if (state.mode !== 'api' || !state.server) return;
  if (gameData.sid !== state.server) {
    gameData.sid = state.server;
    gameData.data = null;
  }
  if (gameData.loading) return;
  gameData.loading = true;
  apiGet(apiPath('servers', openServerId(), 'gamedata', { rescan: rescan ? 1 : null }))
    .then((/** @type {GameData} */ j) => {
      if (gameData.sid !== state.server) return;
      gameData.data = j;
      if (gameData.timer) clearTimeout(gameData.timer);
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
      gameData.data = {
        error: errorMessage(err),
        items: [],
        names: {},
        stacks: [],
        engrams: [],
        crates: [],
        dinos: [],
        spawns: [],
      };
      rerenderGameDataPage();
    })
    .finally(() => {
      gameData.loading = false;
    });
}
/**
 * Whether the open server's game data hasn't been asked for yet.
 * @returns {boolean}
 */
export function needsGameData() {
  return gameData.sid !== state.server || !gameData.data;
}
/**
 * The open server's game data once it has been read (null while it is being read, or for another server).
 * @returns {GameData | null}
 */
export function currentGameData() {
  return gameData.sid === state.server && !gameData.data?.scanning ? gameData.data : null;
}
/**
 * Whether game data (for any server) has arrived and isn't being read any more.
 * @returns {boolean}
 */
export function gameDataArrived() {
  return Boolean(gameData.data && !gameData.data.scanning);
}
/**
 * One list from the open server's game data (items, stacks, engrams…), empty while it is being read.
 * @template {'items' | 'stacks' | 'engrams' | 'crates' | 'dinos' | 'spawns'} K
 * @param {K} key
 * @returns {GameData[K]}
 */
export function gameDataList(key) {
  return currentGameData()?.[key] || [];
}
/**
 * Whether the open server's item list has been read and has items.
 * @returns {boolean}
 */
export function isGameDataReady() {
  return Boolean(
    gameData.sid === state.server && gameData.data && !gameData.data.scanning && gameData.data.items?.length,
  );
}
/**
 * The game's name for an item class, or null.
 * @param {string} cls
 * @returns {string | null}
 */
export function gameDataItemName(cls) {
  return (gameData.sid === state.server && gameData.data?.names?.[cls]) || null;
}
/**
 * An item's normal recipe from the game files, or null.
 * @param {string} cls
 * @returns {GameItem | null}
 */
export function normalRecipe(cls) {
  return isGameDataReady() ? gameData.byCls?.[cls] || null : null;
}
/**
 * An item's normal stack size entry from the game files, or null.
 * @param {string} cls
 * @returns {StackEntry | null}
 */
export function normalStackSize(cls) {
  return gameData.sid === state.server && gameData.stackBy ? gameData.stackBy[cls] || null : null;
}
/**
 * An engram's entry from the game files, or null.
 * @param {string} cls
 * @returns {EngramEntry | null}
 */
export function normalEngram(cls) {
  return gameData.sid === state.server && gameData.engramBy ? gameData.engramBy[cls] || null : null;
}
/**
 * A supply crate's normal loot from the game files, or null.
 * @param {string} cls
 * @returns {CrateEntry | null}
 */
export function normalCrate(cls) {
  return gameData.sid === state.server && gameData.crateBy ? gameData.crateBy[cls] || null : null;
}
/**
 * A creature's entry from the game files (class name in any case), or null.
 * @param {string} cls
 * @returns {DinoEntry | null}
 */
export function dinoInfo(cls) {
  const d = currentGameData();
  if (!d) return null;
  if (!gameData.dinoBy || gameData.dinoByOf !== d) {
    gameData.dinoBy = Object.fromEntries((d.dinos || []).map((x) => [x.cls.toLowerCase(), x]));
    gameData.dinoByOf = d;
  }
  return gameData.dinoBy[String(cls).toLowerCase()] || null;
}
/**
 * The line above the game-data pages: still reading, couldn't read, or what was read (with a rescan link).
 * @returns {Html}
 */
export function gameDataStatusHtml() {
  if (state.mode !== 'api') return html``;
  const d = gameData.sid === state.server ? gameData.data : null;
  if (!d) return html`<div class="help mb-10">Reading the item list from this server’s game files…</div>`;
  if (d.scanning)
    return html`<div class="note">Reading the item list from this server’s game files… ${d.total ? `${d.done} of ${d.total} files` : ''} The first time takes a minute; after that it’s quick.</div>`;
  if (d.error && !d.items?.length)
    return html`<div class="note warn">Couldn’t read the item list from the game files: ${d.error} You can still add items by class name.</div>`;
  return gameDataReadHtml(d);
}
/**
 * What was read: from the game files and which mods, how many items, and the mods not downloaded yet.
 * @param {GameData} d
 * @returns {Html}
 */
function gameDataReadHtml(d) {
  const mods = d.mods || [];
  const read = mods.filter((m) => m.found).map((m) => m.name);
  const missing = mods.filter((m) => !m.found).map((m) => m.name);
  const from = read.length ? `game files and its ${read.length === 1 ? 'mod' : `${read.length} mods`}` : 'game files';
  const modsRead = read.length ? ` Mods read: ${read.join(', ')}.` : '';
  const later = missing.length
    ? html` Not read yet, because the server hasn’t downloaded them: ${missing.join(', ')}. They are read once it has.`
    : '';
  return html`<div class="help mb-10">Item names, normal recipes and stack sizes come from this server’s ${from} (${(d.stacks || []).length} items, ${(d.items || []).length} craftable${d.errors ? `, ${d.errors} files unreadable` : ''}). <a href="#" id="gdRescan">Read them again</a> after a game or mod update.${modsRead}${later}</div>`;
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
