/* ---------- worlds to import, shared by the new-server wizard and the Backups page. This module owns the list;
   the pages read it through the functions below ---------- */

import { html, joinHtml } from './html.js';
import { apiGet, apiPath, errorMessage } from './api.js';
import { formatBackupSize } from './backups.js';
import { formatDateTime } from './state.js';

/** @import { Html } from './html.js' */

/**
 * A world that can be imported: a server's current world, one of its backups, or a world in another folder.
 * @typedef {object} World
 * @property {string} id  e.g. server:<folder> or backup:<folder>:<backup id>
 * @property {string} kind  server, backup or folder
 * @property {string} group  the heading it is listed under
 * @property {string} label
 * @property {string} map
 * @property {number} [time]  when it was saved (Unix seconds)
 * @property {number} [size]  in bytes
 * @property {number | null} [players]
 * @property {number | null} [tribes]
 * @property {boolean} full  whether players and tribes come with it (not only the world)
 * @property {string} [format]  'new', 'classic' or 'unknown'
 * @property {string[]} [mods]
 */

/**
 * The list and who is waiting for it.
 * @type {{ list: World[] | null, err: string | null, loading: string | null, exclude: string | null | undefined,
 *   waiters: (() => void)[] }}
 */
const worldsState = { list: null, err: null, loading: null, exclude: undefined, waiters: [] };
/**
 * Ask the manager for the worlds that can be imported (leaving out the server exclude); then() runs when they come.
 * @param {string | null | undefined} exclude
 * @param {() => void} [then]
 * @returns {Promise<void>}
 */
export async function loadWorlds(exclude, then) {
  if (then) worldsState.waiters.push(then);
  if (worldsState.loading !== null && worldsState.loading === (exclude || '')) return; // the same list is already on its way
  const key = exclude || '';
  worldsState.loading = key;
  worldsState.err = null;
  let list = null,
    err = null;
  try {
    list = (await apiGet(apiPath('worlds', { exclude: exclude || null }))).sources;
  } catch (e) {
    err = errorMessage(e);
  }
  if (worldsState.loading !== key) return; // a newer request replaced this one
  worldsState.list = list;
  worldsState.err = err;
  worldsState.exclude = exclude;
  worldsState.loading = null;
  const w = worldsState.waiters;
  worldsState.waiters = [];
  w.forEach((f) => f());
}
/**
 * Whether the list has come, asked for with the same exclude.
 * @param {string | null | undefined} exclude
 * @returns {boolean}
 */
export function worldsListedFor(exclude) {
  return Boolean(worldsState.list) && worldsState.exclude === exclude;
}
/**
 * Why the last list couldn't be had, or null.
 * @returns {string | null}
 */
export function worldsError() {
  return worldsState.err;
}
/**
 * The worlds found (empty before the list has come).
 * @returns {World[]}
 */
export function worldsList() {
  return worldsState.list || [];
}
/** Drop the list, so it is asked for again (after an import changed what there is). */
export function forgetWorlds() {
  worldsState.list = null;
}
/**
 * How a save format is shown: 'new save format (-newsaveformat)', 'classic save format' or ''.
 * @param {string} [f]  'new' or 'classic'
 * @returns {string}
 */
export function saveFormatLabel(f) {
  return f === 'new' ? 'new save format (-newsaveformat)' : f === 'classic' ? 'classic save format' : '';
}
/**
 * One line about a world: map, when saved, size, players and tribes, save format and mods.
 * @param {World | null | undefined} src
 * @returns {Html}
 */
export function worldInfoHtml(src) {
  if (!src) return html``;
  /** @type {(Html | string)[]} */
  const bits = [html`Map <b>${src.map}</b>`];
  if (src.time) bits.push('saved ' + formatDateTime(src.time));
  if (src.size) bits.push(formatBackupSize(src.size));
  if (src.players != null) bits.push(playersAndTribesText(src));
  if (!src.full) bits.push(html`<b>world only</b>: no players or tribes in it`);
  if (saveFormatLabel(src.format)) bits.push(saveFormatLabel(src.format));
  bits.push(modCountText(src.mods));
  return joinHtml(bits, ' · ');
}
/**
 * "3 players, 1 tribe".
 * @param {World} src
 * @returns {string}
 */
function playersAndTribesText(src) {
  return `${src.players} player${src.players == 1 ? '' : 's'}, ${src.tribes} tribe${src.tribes == 1 ? '' : 's'}`;
}
/**
 * "2 mods" or "no mods".
 * @param {string[] | undefined} mods
 * @returns {string}
 */
function modCountText(mods) {
  return mods?.length ? `${mods.length} mod${mods.length == 1 ? '' : 's'}` : 'no mods';
}
/**
 * A select of the worlds by group, with id and value picked; with map, only that map's worlds can be
 * picked (the others are shown, turned off).
 * @param {string} id
 * @param {string} value
 * @param {string} [map]
 * @returns {Html}
 */
export function worldSelectHtml(id, value, map) {
  if (!worldsState.list) return html``;
  /** @type {Record<string, World[]>} */
  const groups = {};
  for (const s of worldsState.list) (groups[s.group] = groups[s.group] || []).push(s);
  let h = html`<select class="btn" id="${id}"><option value="">Choose a world…</option>`;
  for (const [g, items] of Object.entries(groups)) {
    h = html`${h}<optgroup label="${g}">`;
    for (const s of items) h = html`${h}${worldOptionHtml(s, value, map)}`;
    h = html`${h}</optgroup>`;
  }
  return html`${h}</select>`;
}
/**
 * One world of the select: picked if it is VALUE, turned off if MAP is given and it is another map.
 * @param {World} s
 * @param {string} value
 * @param {string} [map]
 * @returns {Html}
 */
function worldOptionHtml(s, value, map) {
  const off = map && s.map !== map;
  return html`<option value="${s.id}" ${s.id === value ? 'selected' : ''} ${off ? 'disabled' : ''}>${s.label}${map && !off ? '' : ` (${s.map})`}</option>`;
}
/**
 * The world with this id, or undefined.
 * @param {string} id
 * @returns {World | undefined}
 */
export const findWorld = (id) => (worldsState.list || []).find((s) => s.id === id);
