/* ---------- Schedules page (daily restart, restart for updates, crash guard, alerts) ---------- */

import { html, joinHtml, setHtml } from './html.js';
import { $, $$, DISCORD_PAGE, SCHEDULES_PAGE, state } from './state.js';
import { registerPage, rememberPageToReturnTo, render, renderNav } from './pages.js';
import { apiGet, apiPath, apiPost, apiPut } from './api.js';
import { askToConfirm } from './dialog.js';
import { listen, onEachClick } from './components.js';
import { openDiscordPage } from './discord.js';
import { toast } from './settings-pages.js';

/** @import { Html } from './html.js' */

const schedulesState = { data: null, err: null, timer: null };
const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
/** Open the Schedules page (remembering the page to come back to) and load the schedules. */
export function openSchedulesPage() {
  if (state.cat !== SCHEDULES_PAGE) {
    rememberPageToReturnTo(['server', 'manager']);
    state.cat = SCHEDULES_PAGE;
  }
  render();
  $('#main').scrollTop = 0;
  loadSchedules(true);
}
function currentServerSchedule() {
  return schedulesState.data?.servers.find((v) => v.id === state.server);
}
/** Whether server X is restarting now on a schedule (or for an update). */
function restartingNow(x) {
  return Boolean(x.job?.running && x.job.scheduled);
}
/** Whether the crash guard stopped server X within the last day and it hasn't been started since. */
function crashStoppedRecently(x) {
  return Boolean(
    x.crashStop && schedulesState.data.now - x.crashStop.at < 86400 && x.state !== 'running' && !x.job?.running,
  );
}
/** The Schedules menu badge, for the open server: stopped by the crash guard, restarting, waiting or its time. */
function schedulesNavBadge() {
  const x = currentServerSchedule();
  if (!x) return html``;
  if (crashStoppedRecently(x)) return html`<span class="n bad">stopped</span>`;
  if (restartingNow(x)) return html`<span class="d">restarting</span>`;
  if (x.pending) return html`<span class="d">waiting</span>`;
  return x.settings.restart.on ? html`<span class="n">${x.settings.restart.time}</span>` : html``;
}
function setSchedulesAutoRefresh(on) {
  if (on && !schedulesState.timer)
    schedulesState.timer = setInterval(() => {
      if (!document.hidden) loadSchedules(true);
    }, 5000);
  if (!on && schedulesState.timer) {
    clearInterval(schedulesState.timer);
    schedulesState.timer = null;
  }
}
/** Load the schedules once, if they haven't been loaded (or failed) yet; quietly, in the background. */
export function loadSchedulesIfNeeded() {
  if (!schedulesState.data && !schedulesState.err) setTimeout(() => loadSchedules(true), 0);
}
async function loadSchedules(quiet) {
  try {
    schedulesState.data = await apiGet(apiPath('schedules'));
    schedulesState.err = null;
  } catch (err) {
    schedulesState.err = err.message;
  }
  if (state.cat === SCHEDULES_PAGE) {
    if (quiet && schedulesState.data && typingInPage()) return refreshScheduleStatusOnly();
    rerenderSchedulesPage();
  } else refreshSchedulesElsewhere();
  renderNav();
}
/** Whether the cursor is in a text, number or list box of the page (then the page isn't redrawn under it). */
function typingInPage() {
  const a = /** @type {HTMLInputElement | null} */ (document.activeElement);
  return Boolean(a && $('#main').contains(a) && /^(INPUT|SELECT)$/.test(a.tagName) && a.type !== 'checkbox');
}
/** Refresh the schedules summary (Administration) and the alert switches (Discord page, unless in use). */
function refreshSchedulesElsewhere() {
  const b = $('#scSummary');
  if (b) setHtml(b, scheduleSummaryHtml());
  const a = $('#dcAlerts');
  if (a && state.cat === DISCORD_PAGE && !(document.activeElement && a.contains(document.activeElement))) {
    setHtml(a, scheduleAlertsHtml());
    wireScheduleAlerts();
  }
}
function rerenderSchedulesPage() {
  const m = $('#main'),
    y = m.scrollTop;
  setHtml(m, schedulesPageHtml());
  wireSchedulesPage();
  m.scrollTop = y;
}
function refreshScheduleStatusOnly() {
  // refresh status lines only (someone is typing)
  const x = currentServerSchedule(),
    el = x && $(`[data-scst="${CSS.escape(x.id)}"]`);
  if (el) setHtml(el, scheduleStatusHtml(x));
  const ev = $('#scEvents');
  if (ev) setHtml(ev, scheduleEventsHtml());
}
function formatTimeUntil(sec) {
  const m = Math.round(Math.max(0, sec) / 60);
  if (m < 1) return 'now';
  if (m < 60) return `in ${m} min`;
  const h = Math.floor(m / 60),
    r = m % 60;
  return `in ${h} h` + (r && h < 10 ? ` ${r} min` : '');
}
function scheduleStatusHtml(x) {
  return html`${[...scheduleNotesHtml(x), html`<div class="help">${nextRestartText(x)}</div>`]}`;
}
/** The notes above a server's next restart: restarting, crash guard acting, waiting for players, stopped. */
function scheduleNotesHtml(x) {
  const L = [];
  if (restartingNow(x))
    L.push(
      html`<div class="note warn"><b>Restarting now</b> (${x.job.scheduled}). Follow along in the Server log. <button type="button" class="btn small" data-cancel="${x.id}">Cancel restart</button> <span class="help">Works during the countdown.</span></div>`,
    );
  if (x.job?.running && x.job.guard)
    L.push(
      html`<div class="note bad"><b>The crash guard is stopping this server.</b> Follow along in the Server log.</div>`,
    );
  if (x.pending) L.push(waitingNoteHtml(x));
  if (x.awaitUp)
    L.push(
      html`<div class="note">Restarted (${x.awaitUp.reason}) at ${x.awaitUp.sinceText}. Waiting for it to accept players again…</div>`,
    );
  if (crashStoppedRecently(x)) L.push(crashStopNoteHtml(x.crashStop));
  return L;
}
function waitingNoteHtml(x) {
  const p = x.pending;
  return html`<div class="note warn"><b>Waiting for ${p.players} player${p.players == 1 ? '' : 's'} to leave</b> before the ${p.reason} (since ${p.sinceText}; after 6 hours it restarts with the countdown). <button type="button" class="btn small" data-cancel="${x.id}">Cancel this restart</button></div>`;
}
function crashStopNoteHtml(c) {
  return html`<div class="note bad"><b>The crash guard stopped this server</b> at ${c.atText}: ${c.why}. ${c.force ? 'It was not saved.' : 'It was saved first.'} Check the Server log before starting it again.</div>`;
}
/** "Next daily restart: Mon 04:00 (in 3 h)", "No daily restart", ... */
function nextRestartText(x) {
  const r = x.settings.restart;
  if (!r.on) return 'No daily restart';
  const nx = x.next
    ? html`Next daily restart: <b>${x.nextText}</b> (${formatTimeUntil(x.next - schedulesState.data.now)})`
    : 'Daily restart: no day picked';
  return x.state !== 'running' ? html`${nx} · only while the server is running` : nx;
}
function scheduleCheckHtml(x) {
  if (x.checking) return html`<span class="help">Checking for updates…</span>`;
  const c = x.check;
  if (!c)
    return html`<span class="help">${x.settings.updates.on ? 'Not checked yet. The first check is 15 minutes after the server starts.' : 'Not checked yet.'}</span>`;
  const p = [gameCheckText(c)];
  if (c.mods?.length)
    p.push(
      html`<span class="d">⬆ mod update${c.mods.length > 1 ? 's' : ''}: ${c.mods.map((m) => m.title).join(', ')}</span>`,
    );
  else if (!c.error) p.push('mods up to date');
  if (c.error) p.push(html`<span class="mdwhy">${c.error}</span>`);
  return html`<span class="help">Last check ${c.atText}: ${joinHtml(p, ' · ')}</span>`;
}
/** What the last update check found for the game itself. */
function gameCheckText(c) {
  if (c.game === true) return html`<span class="d">⬆ ${c.gameText}</span>`;
  return c.game === false ? 'game up to date' : `game: ${c.gameText}`;
}
function scheduleSummaryHtml() {
  if (!schedulesState.data) return html`<span class="help">Loading…</span>`;
  const x = currentServerSchedule();
  if (!x) return html``;
  const s = x.settings;
  /** @type {(Html | string)[]} */
  const p = [dailyRestartText(s.restart)];
  p.push(s.updates.on ? 'restarts for updates' : 'no update restarts');
  p.push(s.crashGuard ? 'crash guard on' : html`<span class="mdwhy">crash guard off</span>`);
  let h = joinHtml(p, ' · ');
  if (x.pending)
    h = html`${h}<br><span class="mdwhy">Waiting for players to leave before the ${x.pending.reason}.</span>`;
  if (restartingNow(x)) h = html`${h}<br><span class="mdwhy">Restarting now (${x.job.scheduled}).</span>`;
  return h;
}
/** "Daily restart 04:00 (Mon, Thu)" or "No daily restart". */
function dailyRestartText(r) {
  if (!r.on) return 'No daily restart';
  return `Daily restart ${r.time}` + (r.days.length < 7 ? ` (${r.days.map((i) => DAY_NAMES[i]).join(', ')})` : '');
}
/**
 * The Schedules row on Administration: a summary of the open server's schedules and a button.
 * @returns {Html}
 */
export function schedulesAdminRowHtml() {
  if (!schedulesState.data && !schedulesState.err) setTimeout(() => loadSchedules(true), 0);
  return html`<div class="row rounded mb-14"><div><div class="lab">Schedules &amp; crash guard</div><div class="help">Daily restart, restart for updates, and what happens if this server keeps crashing.</div></div><div class="ctl stack"><div id="scSummary">${scheduleSummaryHtml()}</div><button type="button" class="btn small" data-scgo>Edit schedules…</button></div><div></div></div>`;
}
function scheduleCardHtml(x) {
  const s = x.settings,
    id = x.id;
  const row = (lab, help, ctl, extra = '') =>
    html`<div class="row"><div><div class="lab">${lab}</div>${help ? html`<div class="help">${help}</div>` : ''}</div><div class="ctl nwctl">${ctl}</div><div>${extra}</div></div>`;
  const sw = (k, on, label) =>
    html`<label class="sw"><input type="checkbox" data-k="${k}" aria-label="${label}" ${on ? 'checked' : ''}><span></span></label>`;
  const opt = (vals, cur, lab) =>
    vals.map((v) => html`<option value="${v}" ${v == cur ? 'selected' : ''}>${lab(v)}</option>`);
  let h = html`<div class="scc" data-sid="${id}"><div class="scst" data-scst="${id}">${scheduleStatusHtml(x)}</div>`;
  const dayButton = (d, i) => {
    const on = s.restart.days.includes(i);
    return html`<button type="button" class="btn small ${on ? 'primary' : ''}" data-day="${i}" title="${on ? 'Restarts on' : 'No restart on'} ${d}">${d}</button>`;
  };
  h = html`${h}${row(
    'Daily restart',
    'The world is saved, then the server starts again and installs game and mod updates on the way up.',
    html`${sw('restart.on', s.restart.on, 'Daily restart')}<span class="help">at</span><input type="time" class="tin sct" data-k="restart.time" aria-label="Restart time" value="${s.restart.time}"><span class="scdays">${DAY_NAMES.map(dayButton)}</span>`,
  )}`;
  h = html`${h}${row(
    'Restart when an update comes out',
    'Looks for mod updates on the Steam Workshop and asks the server about game updates. Restarts only while it’s running, never in the first 15 minutes after a start.',
    html`${sw('updates.on', s.updates.on, 'Restart when an update comes out')}<span class="help">check every</span><select class="btn" data-k="updates.every" aria-label="Check every">${opt([30, 60, 120, 240], s.updates.every, (v) => (v < 60 ? v + ' min' : v / 60 + ' hour' + (v > 60 ? 's' : '')))}</select><button type="button" class="btn small" data-check="${id}">Check now</button><div class="full-width">${scheduleCheckHtml(x)}</div>${
      x.updateOnStart
        ? ''
        : html`<div class="note warn full-width m-0">This server’s compose.yaml has <code>UPDATE_ON_START</code> off, so a restart doesn’t install updates. Update restarts are skipped for it.</div>`
    }`,
  )}`;
  h = html`${h}${row(
    'Countdown in game',
    'Players see “Server restarting in N minutes” in chat. Skipped when nobody is online.',
    html`<select class="btn" data-k="warn" aria-label="Countdown in game">${opt([0, 1, 2, 5, 10, 15, 20, 30, 45, 60], s.warn, (v) => (v ? v + ' minute' + (v > 1 ? 's' : '') : 'No countdown'))}</select>`,
  )}`;
  const wait = s.players === 'wait';
  h = html`${h}${row(
    'If players are online',
    wait
      ? 'Waits until nobody is on, then restarts. After 6 hours of waiting it restarts with the countdown anyway.'
      : 'Players get the countdown, then the server restarts.',
    html`<button type="button" class="btn ${wait ? '' : 'primary'}" data-pl="countdown">Restart after the countdown</button><button type="button" class="btn ${wait ? 'primary' : ''}" data-pl="wait">Wait until everyone has left</button>`,
  )}`;
  h = html`${h}${row(
    'Crash guard',
    'Stops this server if it keeps crashing (the game crashed twice in 20 minutes, the world didn’t load, or Docker keeps restarting it), so it doesn’t crash-loop all night. It isn’t saved when the world didn’t load: a save could write the fallback world over yours.',
    html`${sw('crashGuard', s.crashGuard, 'Crash guard')}<span class="help">${s.crashGuard ? 'On' : 'Off: you still get an alert'}</span>`,
  )}`;
  return html`${h}</div>`;
}
/**
 * The Discord alert switches (one per kind of alert), for the Discord bot page.
 * @returns {Html}
 */
export function scheduleAlertsHtml() {
  const d = schedulesState.data;
  if (!d)
    return schedulesState.err
      ? html`<div class="note warn">Couldn’t load the alert settings: ${schedulesState.err}</div>`
      : html`<div class="help">Loading…</div>`;
  const a = d.alerts;
  const intro = html`<div class="note">The bot can post an alert when a server crashes, when the crash guard stops one, when a scheduled restart starts and finishes, when an update is found, and whenever a server is started, stopped or restarted by hand (here or with the bot). Schedules and the crash guard are set per server on each server’s <b>Schedules</b> page.</div>`;
  if (!d.discord.hasToken)
    return html`${intro}<div class="note warn">Save the bot token above first: the bot posts the alerts.</div>`;
  const row = (lab, help, ctl) =>
    html`<div class="row"><div><div class="lab">${lab}</div>${help ? html`<div class="help">${help}</div>` : ''}</div><div class="ctl nwctl">${ctl}</div><div></div></div>`;
  const sw = (k, on, l) =>
    html`<label class="hstack"><label class="sw"><input type="checkbox" data-al="${k}" aria-label="${l}" ${on ? 'checked' : ''}><span></span></label>${l}</label>`;
  let h = html`${intro}${row(
    'Channel for alerts',
    d.discord.commandChannel
      ? 'Empty = the channel the commands are limited to (above).'
      : 'A channel ID (right-click the channel → Copy Channel ID). The bot needs View Channel and Send Messages there.',
    html`<input type="text" class="tin" id="scCh" aria-label="Channel for alerts" value="${a.channelId}" placeholder="${d.discord.commandChannel ? 'Same as the commands channel' : 'Channel ID'}" spellcheck="false"><button type="button" class="btn small" id="scChSave">Save</button><button type="button" class="btn small" id="scTest" ${d.discord.alertChannel ? '' : 'disabled'}>Send a test message</button>`,
  )}`;
  h = html`${h}${row(
    'Post in Discord',
    'Every alert is also listed under Recent activity on the server’s Schedules page.',
    html`${sw('crashes', a.crashes, 'Crashes and the crash guard')}${sw('restarts', a.restarts, 'Scheduled restarts')}${sw('updates', a.updates, 'Updates found')}`,
  )}`;
  h = html`${h}${row(
    'Starts and stops',
    'When someone starts, stops or restarts a server by hand: in the manager, or with the bot’s /start and /stop.',
    html`${sw('starts', a.starts, 'Starts')}${sw('stops', a.stops, 'Stops')}${sw('manualRestarts', a.manualRestarts, 'Restarts')}`,
  )}`;
  if (!d.discord.alertChannel)
    h = html`${h}<div class="note warn">No channel yet: alerts are only listed in the manager until you give a channel ID.</div>`;
  const fail = (d.events || []).find((e) => !e.sid && /Discord/.test(e.text) && d.now - e.t < 86400);
  if (fail) h = html`${h}<div class="note bad">${fail.when}: ${fail.text}</div>`;
  return h;
}
/** Wire the alert switches of scheduleAlertsHtml: each change is saved right away. */
export function wireScheduleAlerts() {
  const save = async (body) => {
    try {
      schedulesState.data = await apiPut(apiPath('schedules', 'alerts'), body);
      toast('Saved.');
    } catch (err) {
      toast(err.message, true);
    }
    const a = $('#dcAlerts');
    if (a) {
      setHtml(a, scheduleAlertsHtml());
      wireScheduleAlerts();
    }
  };
  $$('#dcAlerts [data-al]').forEach((el) => (el.onchange = () => save({ [el.dataset.al]: el.checked })));
  const cs = $('#scChSave');
  if (cs) cs.onclick = () => save({ channelId: $('#scCh').value });
  const ch = $('#scCh');
  if (ch)
    ch.onkeydown = (e) => {
      if (e.key === 'Enter') save({ channelId: ch.value });
    };
  const tt = $('#scTest');
  if (tt)
    tt.onclick = async () => {
      try {
        await apiPost(apiPath('schedules', 'alerts', 'test'));
        toast('Test message sent. Check the channel in Discord.');
      } catch (err) {
        toast(err.message, true);
      }
    };
}
function scheduleEventsHtml() {
  const ev = (schedulesState.data?.events || []).filter((e) => e.sid === state.server);
  if (!ev.length)
    return html`<div class="help">Nothing yet. Starts, stops, restarts, updates found and crashes of this server show up here.</div>`;
  const line = (e) => {
    const t = e.text,
      n = e.name || '';
    const at = n ? t.indexOf(n) : -1;
    if (at >= 0) return html`${t.slice(0, at)}<b>${n}</b>${t.slice(at + n.length)}`;
    return html`${n ? html`<b>${n}</b>: ` : ''}${t}`;
  };
  const log = (e) =>
    e.log?.length
      ? html`<details class="mt-4"><summary class="help">Last lines of the server log</summary><pre class="rmlog mt-6">${e.log.join('\n')}</pre></details>`
      : '';
  return html`<table class="bk"><tbody>${ev.map((e) => html`<tr><td class="when shrink">${e.when}</td><td>${line(e)}${log(e)}</td></tr>`)}</tbody></table>`;
}
function schedulesPageHtml() {
  const name = state.servers.find((x) => x.id === state.server)?.name || state.server;
  let h = html`<h2 class="mt-4">Schedules for ${name}</h2>`;
  if (schedulesState.err && !schedulesState.data)
    return html`${h}<div class="note warn">Couldn’t load the schedules: ${schedulesState.err}</div>`;
  if (!schedulesState.data) return html`${h}<div class="empty">Loading…</div>`;
  const d = schedulesState.data,
    x = currentServerSchedule();
  if (!x) return html`${h}<div class="empty">Loading…</div>`;
  h = html`${h}<div class="note">Restart this server at a set time or when an update comes out, and stop it if it keeps crashing. Times use this PC’s clock: it’s <b>${d.nowText}</b> ${d.tz} there now. Changes are saved right away.\n    Alerts in Discord are set up on the <a href="#" data-todiscord>Discord bot page</a>${d.discord.hasToken && d.discord.alertChannel ? '' : ' (not set up yet)'}.</div>`;
  h = html`${h}${scheduleCardHtml(x)}`;
  h = html`${h}<h2>Recent activity</h2><div id="scEvents">${scheduleEventsHtml()}</div>`;
  return h;
}
async function saveSchedules(sid, body) {
  try {
    schedulesState.data = await apiPut(apiPath('schedules', sid), body);
    toast('Saved.');
  } catch (err) {
    toast(err.message, true);
  }
  if (state.cat === SCHEDULES_PAGE) rerenderSchedulesPage();
}
function wireSchedulesPage() {
  $$('.scc').forEach((card) => wireScheduleCard(card));
  onEachClick('[data-check]', (b) => checkForUpdatesNow(b.dataset.check));
  onEachClick('[data-cancel]', (b) => cancelRestart(b.dataset.cancel));
  listen('[data-todiscord]', 'click', (el, e) => {
    e.preventDefault();
    openDiscordPage();
  });
}
/** The fields, day buttons and player buttons of one server's card. */
function wireScheduleCard(card) {
  const sid = card.dataset.sid,
    x = schedulesState.data.servers.find((v) => v.id === sid);
  if (!x) return;
  $$('[data-k]', card).forEach((el) => (el.onchange = () => saveScheduleField(sid, el)));
  $$('[data-day]', card).forEach((b) => (b.onclick = () => toggleRestartDay(x, Number(b.dataset.day))));
  $$('[data-pl]', card).forEach(
    (b) =>
      (b.onclick = () => {
        if (x.settings.players !== b.dataset.pl) saveSchedules(sid, { players: b.dataset.pl });
      }),
  );
}
/** Save the setting of field EL (data-k "warn", "restart.time", ...) of server SID. */
function saveScheduleField(sid, el) {
  const k = el.dataset.k;
  /** @type {string | number | boolean} */
  let v = el.type === 'checkbox' ? el.checked : el.value;
  if (k === 'warn' || k === 'updates.every') v = Number(v);
  if (k === 'restart.time' && !v) return;
  const [a, b] = k.split('.');
  saveSchedules(sid, b ? { [a]: { [b]: v } } : { [a]: v });
}
/** Switch day I (0 = Monday) of server X's daily restart on or off, keeping at least one day. */
function toggleRestartDay(x, i) {
  const days = new Set(x.settings.restart.days);
  days.has(i) ? days.delete(i) : days.add(i);
  if (!days.size && x.settings.restart.on) {
    toast('Pick at least one day, or switch the daily restart off.', true);
    return;
  }
  saveSchedules(x.id, { restart: { days: [...days] } });
}
async function checkForUpdatesNow(sid) {
  try {
    await apiPost(apiPath('schedules', sid, 'check'));
    toast('Checking for updates… This can take a minute.');
    setTimeout(() => loadSchedules(true), 1500);
  } catch (err) {
    toast(err.message, true);
  }
}
async function cancelRestart(sid) {
  if (!(await askToConfirm('Cancel this restart? The server keeps running.'))) return;
  try {
    const j = await apiPost(apiPath('schedules', sid, 'cancel'));
    toast(j.result === 'cancelled' ? 'Restart cancelled.' : 'Cancelling the countdown…');
  } catch (err) {
    toast(err.message, true);
  }
  loadSchedules(true);
}

/** Register this module's page. Called once by startup.js. */
export function initSchedules() {
  registerPage({
    name: SCHEDULES_PAGE,
    group: 'server',
    order: 3,
    available: () => state.mode === 'api' && state.server,
    html: schedulesPageHtml,
    wire: wireSchedulesPage,
    load() {
      if (!schedulesState.data) loadSchedules();
    },
    badge: schedulesNavBadge,
    open: openSchedulesPage,
    autoRefresh: (isOpen) => setSchedulesAutoRefresh(isOpen && state.mode === 'api'),
  });
}
