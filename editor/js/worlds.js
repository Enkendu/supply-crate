/* ---------- worlds to import, shared by the new-server wizard and the Backups page. This module owns the list;
   the pages read it through the functions below ---------- */

import { html, joinHtml } from './html.js';
import { apiGet, apiPath } from './api.js';
import { formatBackupSize, formatBackupTime } from './backups.js';

const worldsState = { list: null, err: null, loading: null, exclude: undefined, waiters: [] };
/** Ask the manager for the worlds that can be imported (leaving out the server exclude); then() runs when they come. */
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
    err = e.message;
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
/** Whether the list has come, asked for with the same exclude. */
export function worldsListedFor(exclude) {
  return Boolean(worldsState.list) && worldsState.exclude === exclude;
}
/** Why the last list couldn't be had, or null. */
export function worldsError() {
  return worldsState.err;
}
/** The worlds found (empty before the list has come). */
export function worldsList() {
  return worldsState.list || [];
}
/** Drop the list, so it is asked for again (after an import changed what there is). */
export function forgetWorlds() {
  worldsState.list = null;
}
export function saveFormatLabel(f) {
  return f === 'new' ? 'new save format (-newsaveformat)' : f === 'classic' ? 'classic save format' : '';
}
export function worldInfoHtml(src) {
  if (!src) return html``;
  const bits = [html`Map <b>${src.map}</b>`];
  if (src.time) bits.push('saved ' + formatBackupTime(src.time));
  if (src.size) bits.push(formatBackupSize(src.size));
  if (src.players != null)
    bits.push(`${src.players} player${src.players == 1 ? '' : 's'}, ${src.tribes} tribe${src.tribes == 1 ? '' : 's'}`);
  if (!src.full) bits.push(html`<b>world only</b>: no players or tribes in it`);
  if (saveFormatLabel(src.format)) bits.push(saveFormatLabel(src.format));
  bits.push(src.mods?.length ? `${src.mods.length} mod${src.mods.length == 1 ? '' : 's'}` : 'no mods');
  return joinHtml(bits, ' · ');
}
export function worldSelectHtml(id, value, map) {
  // map: only worlds for this map can be picked (others shown, disabled)
  if (!worldsState.list) return html``;
  const groups = {};
  for (const s of worldsState.list) (groups[s.group] = groups[s.group] || []).push(s);
  let h = html`<select class="btn" id="${id}"><option value="">Choose a world…</option>`;
  for (const [g, items] of Object.entries(groups)) {
    h = html`${h}<optgroup label="${g}">`;
    for (const s of items) {
      const off = map && s.map !== map;
      h = html`${h}<option value="${s.id}" ${s.id === value ? 'selected' : ''} ${off ? 'disabled' : ''}>${s.label}${map && !off ? '' : ` (${s.map})`}</option>`;
    }
    h = html`${h}</optgroup>`;
  }
  return html`${h}</select>`;
}
export const findWorld = (id) => (worldsState.list || []).find((s) => s.id === id);
