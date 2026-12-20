/* ---------- Imprint interval kept in step with the baby mature speed ---------- */

// How many imprints a baby gets is its time to grow up (shorter with a faster mature speed) divided by the imprint
// interval. Writing the interval as 1 ÷ mature speed keeps that number the same as in an unchanged game, so faster
// growing babies still get every imprint (the game sizes each imprint so 100% stays reachable).

import { CATALOG } from './constants.js';
import { html } from './html.js';
import { $, $$, formatArkFloat, formatNumber, readSetting, state, writeSetting } from './state.js';

/** @import { Html } from './html.js' */
/** @import { Setting } from './constants.js' */

export const CUDDLE_KEY = 'BabyCuddleIntervalMultiplier';
export const MATURE_KEY = 'BabyMatureSpeedMultiplier';

/**
 * The catalog setting with INI key KEY.
 * @param {string} key
 * @returns {Setting}
 */
function setting(key) {
  const c = CATALOG.find((x) => x.k === key);
  if (!c) throw new Error(`No setting ${key} in the catalog.`);
  return c;
}
/** @returns {string}  where the switch is remembered: one per server (or for files opened from disk) */
function storageKey() {
  return `arkImprintLink:${state.server || 'files'}`;
}
/** @returns {boolean}  whether the imprint interval follows the mature speed */
export function isImprintLinked() {
  try {
    return localStorage.getItem(storageKey()) === '1';
  } catch {
    return false;
  }
}
/**
 * Turn the link on or off (on also writes the interval).
 * @param {boolean} on
 */
export function setImprintLinked(on) {
  try {
    if (on) localStorage.setItem(storageKey(), '1');
    else localStorage.removeItem(storageKey());
  } catch {
    // storage blocked (private window): the switch lasts until the page is reloaded
  }
  syncImprintInterval();
}
/** @returns {number | null}  1 ÷ the mature speed, or null when the mature speed isn't above 0 */
export function linkedImprintInterval() {
  const c = setting(MATURE_KEY);
  const m = Number(readSetting(c) ?? c.d);
  return m > 0 && isFinite(m) ? 1 / m : null;
}
/**
 * When linked, write 1 ÷ mature speed as the imprint interval.
 * @returns {string | null}  the value written (as shown in a number box), or null when nothing was written
 */
export function syncImprintInterval() {
  const v = linkedImprintInterval();
  if (!isImprintLinked() || v === null) return null;
  writeSetting(setting(CUDDLE_KEY), formatArkFloat(v));
  return formatNumber(v);
}
/** @returns {Html}  the switch under the imprint interval's help */
export function imprintLinkHtml() {
  const on = isImprintLinked();
  return html`<label class="help hstack mt-4"><input type="checkbox" id="imprintLink" ${on ? 'checked' : ''}> Keep in step with Baby mature speed (1 ÷ mature speed: the same number of imprints as an unchanged game).</label>`;
}
/**
 * Wire the switch, and grey out the interval's own controls while it is on.
 * @param {() => void} changed  called after the switch is turned on or off
 */
export function wireImprintLink(changed) {
  const box = /** @type {HTMLInputElement | null} */ ($('#imprintLink'));
  if (!box) return;
  for (const el of $$(`[data-id="c:${CUDDLE_KEY}"]`)) el.disabled = isImprintLinked();
  box.onchange = () => {
    setImprintLinked(box.checked);
    changed();
  };
}
