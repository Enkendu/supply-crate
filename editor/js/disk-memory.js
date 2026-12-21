/* ---------- disk and memory: the Backups page's "Disk and memory" section (free space on the servers' drive,
   the PC's free memory, each running server's memory use) and the header's low disk space warning ---------- */

import { html, setHtml } from './html.js';
import { $ } from './state.js';
import { apiGet, apiPath, errorMessage } from './api.js';
/** @import { Html } from './html.js' */

/** @typedef {{ free: number, total: number }} Space */
/** @typedef {{ free: number, total: number, level: number }} LowDisk */
/**
 * GET /api/resources.
 * @typedef {{ disk: Space | null, diskGb: number, memory: Space | null,
 *   servers: { id: string, name: string, memory: number }[], docker: boolean }} Resources
 */

const GIB = 1024 ** 3;
const RELOAD_AFTER_MS = 60000;
const NEED_PER_SERVER_GB = 12;

const resourcesState = {
  /** @type {Resources | null} */ data: null,
  error: '',
  loadedAt: 0,
};

/**
 * A size in bytes as GB with one decimal (binary GB, as the manager's alerts count them).
 * @param {number} n
 * @returns {string}
 */
export function formatGb(n) {
  return (n / GIB).toFixed(1) + ' GB';
}

/**
 * The drive and memory rows of the table.
 * @param {Resources} d
 * @returns {Html[]}
 */
function machineRowsHtml(d) {
  const low = d.disk && d.disk.free < d.diskGb * GIB;
  const free = d.disk ? `${formatGb(d.disk.free)} free of ${formatGb(d.disk.total)}` : 'Couldn’t read the drive';
  const disk = low ? html`<td class="text-bad">${free}</td>` : html`<td>${free}</td>`;
  const mem = d.memory
    ? html`<td>${formatGb(d.memory.free)} available of ${formatGb(d.memory.total)}</td>`
    : html`<td>Couldn’t read the memory</td>`;
  return [html`<tr><td>Servers’ drive</td>${disk}</tr>`, html`<tr><td>Memory</td>${mem}</tr>`];
}

/**
 * The section's content for the loaded answer.
 * @param {Resources} d
 * @returns {Html}
 */
function resourcesTableHtml(d) {
  const servers = d.servers.map((s) => html`<tr><td>${s.name}</td><td>${formatGb(s.memory)} in use</td></tr>`);
  const none = d.docker ? 'No server is running.' : 'Docker didn’t answer, so the servers’ memory use is unknown.';
  const rows = [...machineRowsHtml(d), ...servers];
  if (!d.servers.length) rows.push(html`<tr><td colspan="2" class="help">${none}</td></tr>`);
  const lowMem = d.memory && d.memory.free < NEED_PER_SERVER_GB * GIB;
  const notes = [
    d.disk && d.disk.free < d.diskGb * GIB
      ? html`<div class="note bad">Less than ${d.diskGb} GB free on the servers’ drive. Saves, backups and updates need room: delete old backups or undo points, or free space elsewhere on the drive.</div>`
      : '',
    lowMem
      ? html`<div class="note warn">Less than ${NEED_PER_SERVER_GB} GB of memory available: starting another server could run the PC out of memory.</div>`
      : '',
  ];
  return html`<table class="bk"><tbody>${rows}</tbody></table>${notes}<div class="help">The warning level (now ${d.diskGb} GB) and its Discord alert are set on the Discord bot page.</div>`;
}

/** @returns {Html} the section's content as it stands */
function resourcesBodyHtml() {
  if (resourcesState.error) return html`<div class="note bad">${resourcesState.error}</div>`;
  if (!resourcesState.data) return html`<span class="help">Loading…</span>`;
  return resourcesTableHtml(resourcesState.data);
}

/** @returns {Html} the "Disk and memory" section (filled in once loaded) */
export function diskMemoryHtml() {
  return html`<h2>Disk and memory <span class="help">for all servers</span> <button type="button" class="btn small" id="dmReload">Refresh</button></h2><div id="dmBody">${resourcesBodyHtml()}</div>`;
}

/** Show the section's content again. */
function showResources() {
  const box = $('#dmBody');
  if (box) setHtml(box, resourcesBodyHtml());
}

/** Ask the manager for the disk and memory figures, then show them. */
async function loadResources() {
  resourcesState.loadedAt = Date.now();
  resourcesState.error = '';
  try {
    resourcesState.data = await apiGet(apiPath('resources'));
  } catch (err) {
    resourcesState.data = null;
    resourcesState.error = 'Couldn’t read the disk and memory figures: ' + errorMessage(err);
  }
  showResources();
}

/** Wire the section: load the figures when they are missing or more than a minute old. */
export function wireDiskMemory() {
  const reload = $('#dmReload');
  if (!reload) return;
  reload.onclick = () => {
    resourcesState.data = null;
    showResources();
    loadResources();
  };
  if (!resourcesState.data || Date.now() - resourcesState.loadedAt > RELOAD_AFTER_MS) loadResources();
}

/**
 * Show or hide the header's low disk space warning (from GET /api/servers).
 * @param {LowDisk | null | undefined} low
 */
export function showLowDisk(low) {
  const chip = $('#diskWarn');
  if (!chip) return;
  chip.hidden = !low;
  if (!low) return;
  chip.textContent = 'Low disk: ' + formatGb(low.free) + ' free';
  chip.title = `Less than ${formatGb(low.level)} free on the servers’ drive. Saves, backups and updates need room.`;
}
