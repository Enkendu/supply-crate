/* ---------- player history, on Players & console: the players seen on the server (last seen, playtime), a chart
   of the most players online each day, and the recent joins and leaves. The manager records them from its player
   polling (once a minute while a server runs). ---------- */

import { html, setHtml } from './html.js';
import { $, formatDateTime, openServerId } from './state.js';
import { apiGet, apiPath, errorMessage } from './api.js';
/** @import { Html } from './html.js' */

/** @typedef {{ id: string, name: string, first: number, last: number, playtime: number, online: boolean }} SeenPlayer */
/** @typedef {{ t: number, kind: 'join' | 'leave', id: string, name: string }} JoinOrLeave */
/** @typedef {{ players: SeenPlayer[], events: JoinOrLeave[], peaks: [number, number][] }} PlayerHistoryData */

const CHART_DAYS = 14;
const ROWS_SHOWN = 20;
const CHART_HEIGHT = 60;
const BAR_WIDTH = 16;
const BAR_GAP = 4;

const historyState = {
  /** @type {string | null} */ server: null,
  /** @type {PlayerHistoryData | null} */ data: null,
  error: '',
  showAll: false,
};

/**
 * Playtime in words: 3 h 5 min, 12 min, under a minute.
 * @param {number} seconds
 * @returns {string}
 */
export function formatPlaytime(seconds) {
  const h = Math.floor(seconds / 3600),
    m = Math.floor((seconds % 3600) / 60);
  if (h) return `${h} h ${m} min`;
  return m ? `${m} min` : 'under a minute';
}

/**
 * The most players online on each of the last DAYS days (local days, oldest first), from the hourly peaks.
 * @param {[number, number][]} peaks  [hour start (Unix seconds), most players online that hour]
 * @param {number} now  milliseconds since 1970
 * @param {number} days
 * @returns {{ day: string, peak: number }[]}
 */
export function dailyPeaks(peaks, now, days) {
  const out = [];
  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(now);
    d.setHours(0, 0, 0, 0);
    d.setDate(d.getDate() - i);
    const start = d.getTime() / 1000,
      end = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1).getTime() / 1000;
    const inDay = peaks.filter(([t]) => t >= start && t < end).map(([, n]) => n);
    out.push({ day: d.toLocaleDateString([], { month: 'short', day: 'numeric' }), peak: Math.max(0, ...inDay) });
  }
  return out;
}

/**
 * The chart of daily peaks: one bar a day, with the highest number.
 * @param {[number, number][]} peaks
 * @returns {Html}
 */
function peakChartHtml(peaks) {
  const days = dailyPeaks(peaks, Date.now(), CHART_DAYS);
  const top = Math.max(1, ...days.map((d) => d.peak));
  const bars = days.map((d, i) => {
    const h = Math.round((d.peak / top) * CHART_HEIGHT);
    return html`<rect class="peak-bar" x="${i * (BAR_WIDTH + BAR_GAP)}" y="${CHART_HEIGHT - h}" width="${BAR_WIDTH}" height="${h}"><title>${d.day}: ${d.peak}</title></rect>`;
  });
  const label = days.map((d) => `${d.day}: ${d.peak}`).join(', ');
  const width = CHART_DAYS * (BAR_WIDTH + BAR_GAP);
  return html`<div class="hstack"><svg class="peak-chart" viewBox="0 0 ${width} ${CHART_HEIGHT}" width="${width}" height="${CHART_HEIGHT}" role="img" aria-label="Most players online each day, last ${CHART_DAYS} days: ${label}">${bars}</svg><span class="help">Most players online each day, last ${CHART_DAYS} days (highest: ${top}). ${days[0].day} to today.</span></div>`;
}

/**
 * The players seen on the server, newest first.
 * @param {SeenPlayer[]} players
 * @returns {Html}
 */
function seenPlayersHtml(players) {
  const shown = historyState.showAll ? players : players.slice(0, ROWS_SHOWN);
  const rows = shown.map(
    (p) =>
      html`<tr><td>${p.name} ${p.online ? html`<span class="chip run">online</span>` : ''}</td><td>${formatDateTime(p.last)}</td><td>${formatPlaytime(p.playtime)}</td></tr>`,
  );
  const more =
    players.length > shown.length
      ? html`<button type="button" class="btn small" id="phAll">Show all ${players.length}</button>`
      : '';
  return html`<table class="bk"><thead><tr><th class="w">Player</th><th>Last seen</th><th>Playtime</th></tr></thead><tbody>${rows}</tbody></table>${more}`;
}

/**
 * The recent joins and leaves, folded.
 * @param {JoinOrLeave[]} events
 * @returns {Html}
 */
function joinsAndLeavesHtml(events) {
  if (!events.length) return html``;
  const lines = events.map((e) => `${formatDateTime(e.t)}  ${e.kind === 'join' ? 'joined' : 'left  '}  ${e.name}`);
  return html`<details class="mt-8"><summary class="help">Recent joins and leaves (${events.length})</summary><pre class="rmlog mt-6">${lines.join('\n')}</pre></details>`;
}

/** @returns {Html} the section's content as it stands */
function historyBodyHtml() {
  if (historyState.error) return html`<div class="note warn">${historyState.error}</div>`;
  const d = historyState.data;
  if (!d) return html`<div class="help">Loading…</div>`;
  if (!d.players.length)
    return html`<div class="help">No players seen yet. The manager looks once a minute while the server runs.</div>`;
  return html`${peakChartHtml(d.peaks)}${seenPlayersHtml(d.players)}${joinsAndLeavesHtml(d.events)}`;
}

/** @returns {Html} the section, filled in once loaded */
export function playerHistoryHtml() {
  return html`<h2>Player history <button type="button" class="btn small" id="phReload">Refresh</button></h2><div id="phBody">${historyBodyHtml()}</div>`;
}

/** Show the section's content again and wire it. */
function showHistory() {
  const box = $('#phBody');
  if (!box) return;
  setHtml(box, historyBodyHtml());
  const all = $('#phAll');
  if (all)
    all.onclick = () => {
      historyState.showAll = true;
      showHistory();
    };
}

/** Ask the manager for the open server's player history, then show it. */
async function loadHistory() {
  historyState.server = openServerId();
  historyState.data = null;
  historyState.error = '';
  historyState.showAll = false;
  showHistory();
  try {
    historyState.data = await apiGet(apiPath('servers', openServerId(), 'player-history'));
  } catch (err) {
    historyState.error = 'Couldn’t read the player history: ' + errorMessage(err);
  }
  showHistory();
}

/** Wire the section: load it when the server changed (or it was never loaded), Refresh loads it again. */
export function wirePlayerHistory() {
  const reload = $('#phReload');
  if (!reload) return;
  reload.onclick = loadHistory;
  if (historyState.server !== openServerId() || (!historyState.data && !historyState.error)) loadHistory();
  else showHistory();
}
