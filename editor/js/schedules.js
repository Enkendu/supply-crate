/* ---------- Schedules page (daily restart, restart for updates, crash guard, alerts) ---------- */
const schedulesState = { data: null, err: null, timer: null };
const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
function openSchedulesPage() {
  if (state.cat !== SCHEDULES_PAGE) {
    if (!SERVER_PAGES.includes(state.cat) && !MANAGER_PAGES.includes(state.cat)) state.prevCat = state.cat;
    state.cat = SCHEDULES_PAGE;
  }
  render();
  $('#main').scrollTop = 0;
  loadSchedules(true);
}
function currentServerSchedule() {
  return schedulesState.data?.servers.find((v) => v.id === state.server);
}
function schedulesNavBadge() {
  // for the server picked in the dropdown
  const x = currentServerSchedule();
  if (!x) return '';
  if (x.crashStop && schedulesState.data.now - x.crashStop.at < 86400 && x.state !== 'running' && !x.job?.running)
    return '<span class="n bad">stopped</span>';
  if (x.job?.running && x.job.scheduled) return '<span class="d">restarting</span>';
  if (x.pending) return '<span class="d">waiting</span>';
  return x.settings.restart.on ? `<span class="n">${escapeHtml(x.settings.restart.time)}</span>` : '';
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
async function loadSchedules(quiet) {
  try {
    schedulesState.data = await apiRequest('api/schedules');
    schedulesState.err = null;
  } catch (err) {
    schedulesState.err = err.message;
  }
  if (state.cat === SCHEDULES_PAGE) {
    const a = document.activeElement;
    if (
      quiet &&
      schedulesState.data &&
      a &&
      $('#main').contains(a) &&
      /^(INPUT|SELECT)$/.test(a.tagName) &&
      a.type !== 'checkbox'
    )
      return refreshScheduleStatusOnly();
    rerenderSchedulesPage();
  } else {
    const b = $('#scSummary');
    if (b) b.innerHTML = scheduleSummaryHtml();
    const a = $('#dcAlerts');
    if (a && state.cat === DISCORD_PAGE && !(document.activeElement && a.contains(document.activeElement))) {
      a.innerHTML = scheduleAlertsHtml();
      wireScheduleAlerts();
    }
  }
  renderNav();
}
function rerenderSchedulesPage() {
  const m = $('#main'),
    y = m.scrollTop;
  m.innerHTML = schedulesPageHtml();
  wireSchedulesPage();
  m.scrollTop = y;
}
function refreshScheduleStatusOnly() {
  // refresh status lines only (someone is typing)
  const x = currentServerSchedule(),
    el = x && document.querySelector(`[data-scst="${CSS.escape(x.id)}"]`);
  if (el) el.innerHTML = scheduleStatusHtml(x);
  const ev = $('#scEvents');
  if (ev) ev.innerHTML = scheduleEventsHtml();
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
  const L = [],
    now = schedulesState.data.now,
    s = x.settings;
  if (x.job?.running && x.job.scheduled)
    L.push(
      `<div class="note warn"><b>Restarting now</b> (${escapeHtml(x.job.scheduled)}). Follow along in ` +
        `the Server log. <button class="btn small" data-cancel="${escapeHtml(x.id)}">Cancel ` +
        `restart</button> <span class="help">Works during the countdown.</span></div>`,
    );
  if (x.job?.running && x.job.guard)
    L.push(
      `<div class="note bad"><b>The crash guard is stopping this server.</b> Follow along in the Server log.</div>`,
    );
  if (x.pending)
    L.push(
      `<div class="note warn"><b>Waiting for ${x.pending.players} ` +
        `player${x.pending.players == 1 ? '' : 's'} to leave</b> before ` +
        `the ${escapeHtml(x.pending.reason)} (since ${escapeHtml(x.pending.sinceText)}; after 6 hours it ` +
        `restarts with the countdown). <button class="btn small" data-cancel="${escapeHtml(x.id)}">Cancel ` +
        `this restart</button></div>`,
    );
  if (x.awaitUp)
    L.push(
      `<div class="note">Restarted (${escapeHtml(x.awaitUp.reason)}) ` +
        `at ${escapeHtml(x.awaitUp.sinceText)}. Waiting for it to accept players again…</div>`,
    );
  if (x.crashStop && now - x.crashStop.at < 86400 && x.state !== 'running' && !x.job?.running)
    L.push(
      `<div class="note bad"><b>The crash guard stopped this server</b> ` +
        `at ${escapeHtml(x.crashStop.atText)}: ${escapeHtml(x.crashStop.why)}` +
        `. ${x.crashStop.force ? 'It was not saved.' : 'It was saved first.'} Check the Server log ` +
        `before starting it again.</div>`,
    );
  let nx = s.restart.on
    ? x.next
      ? `Next daily restart: <b>${escapeHtml(x.nextText)}</b> (${formatTimeUntil(x.next - now)})`
      : 'Daily restart: no day picked'
    : 'No daily restart';
  if (s.restart.on && x.state !== 'running') nx += ' · only while the server is running';
  L.push(`<div class="help">${nx}</div>`);
  return L.join('');
}
function scheduleCheckHtml(x) {
  if (x.checking) return '<span class="help">Checking for updates…</span>';
  const c = x.check;
  if (!c)
    return (
      `<span class="help">${x.settings.updates.on ? 'Not checked yet. The first check is 15 minutes after the server starts.' : 'Not checked yet.'}` +
      `</span>`
    );
  const p = [];
  if (c.game === true) p.push(`<span class="d">⬆ ${escapeHtml(c.gameText)}</span>`);
  else if (c.game === false) p.push('game up to date');
  else p.push(`game: ${escapeHtml(c.gameText)}`);
  if (c.mods?.length)
    p.push(
      `<span class="d">⬆ mod update${c.mods.length > 1 ? 's' : ''}` +
        `: ${escapeHtml(c.mods.map((m) => m.title).join(', '))}</span>`,
    );
  else if (!c.error) p.push('mods up to date');
  if (c.error) p.push(`<span class="mdwhy">${escapeHtml(c.error)}</span>`);
  return `<span class="help">Last check ${escapeHtml(c.atText)}: ${p.join(' · ')}</span>`;
}
function scheduleSummaryHtml() {
  if (!schedulesState.data) return '<span class="help">Loading…</span>';
  const x = schedulesState.data.servers.find((v) => v.id === state.server);
  if (!x) return '';
  const s = x.settings,
    p = [];
  p.push(
    s.restart.on
      ? `Daily restart ${escapeHtml(s.restart.time)}` +
          (s.restart.days.length < 7 ? ` (${s.restart.days.map((i) => DAY_NAMES[i]).join(', ')})` : '')
      : 'No daily restart',
  );
  p.push(s.updates.on ? 'restarts for updates' : 'no update restarts');
  p.push(s.crashGuard ? 'crash guard on' : '<span class="mdwhy">crash guard off</span>');
  let h = p.join(' · ');
  if (x.pending)
    h += `<br><span class="mdwhy">Waiting for players to leave before the ${escapeHtml(x.pending.reason)}.</span>`;
  if (x.job?.running && x.job.scheduled)
    h += `<br><span class="mdwhy">Restarting now (${escapeHtml(x.job.scheduled)}).</span>`;
  return h;
}
function schedulesAdminRowHtml() {
  if (!schedulesState.data && !schedulesState.err) setTimeout(() => loadSchedules(true), 0);
  return (
    `<div class="row" style="border-radius:8px;margin-bottom:14px"><div><div class="lab">Schedules ` +
    `&amp; crash guard</div><div class="help">Daily restart, restart for updates, and what happens ` +
    `if this server keeps crashing.</div></div><div class="ctl" ` +
    `style="flex-direction:column;align-items:flex-start;gap:8px"><div ` +
    `id="scSummary">${scheduleSummaryHtml()}</div><button class="btn small" data-scgo>Edit ` +
    `schedules…</button></div><div></div></div>`
  );
}
function scheduleCardHtml(x) {
  const s = x.settings,
    id = escapeHtml(x.id);
  const row = (lab, help, ctl, extra = '') =>
    `<div class="row"><div><div class="lab">${lab}</div>${help ? `<div class="help">${help}</div>` : ''}` +
    `</div><div class="ctl nwctl">${ctl}</div><div>${extra}</div></div>`;
  const sw = (k, on) =>
    `<label class="sw"><input type="checkbox" data-k="${k}" ${on ? 'checked' : ''}><span></span></label>`;
  const opt = (vals, cur, lab) =>
    vals.map((v) => `<option value="${v}" ${v == cur ? 'selected' : ''}>${lab(v)}</option>`).join('');
  let h = `<div class="scc" data-sid="${id}"><div class="scst" data-scst="${id}">${scheduleStatusHtml(x)}</div>`;
  const dayButton = (d, i) => {
    const on = s.restart.days.includes(i);
    return (
      `<button class="btn small ${on ? 'primary' : ''}" data-day="${i}" ` +
      `title="${on ? 'Restarts on' : 'No restart on'} ${d}">${d}</button>`
    );
  };
  h += row(
    'Daily restart',
    'The world is saved, then the server starts again and installs game and mod updates on the way up.',
    `${sw('restart.on', s.restart.on)}<span class="help">at</span><input type="time" class="tin sct" ` +
      `data-k="restart.time" value="${escapeHtml(s.restart.time)}"><span ` +
      `class="scdays">${DAY_NAMES.map(dayButton).join('')}` +
      `</span>`,
  );
  h += row(
    'Restart when an update comes out',
    'Looks for mod updates on the Steam Workshop and asks the server about game updates. Restarts only while it’s running, never in the first 15 minutes after a start.',
    `${sw('updates.on', s.updates.on)}<span class="help">check every</span><select class="btn" ` +
      `data-k="updates.every">${opt([30, 60, 120, 240], s.updates.every, (v) => (v < 60 ? v + ' min' : v / 60 + ' hour' + (v > 60 ? 's' : '')))}` +
      `</select><button class="btn small" data-check="${id}">Check now</button><div ` +
      `style="flex-basis:100%">${scheduleCheckHtml(x)}</div>` +
      (x.updateOnStart
        ? ''
        : `<div class="note warn" style="flex-basis:100%;margin:0">This server’s compose.yaml has ` +
          `<code>UPDATE_ON_START</code> off, so a restart doesn’t install updates. Update restarts are ` +
          `skipped for it.</div>`),
  );
  h += row(
    'Countdown in game',
    'Players see “Server restarting in N minutes” in chat. Skipped when nobody is online.',
    `<select class="btn" data-k="warn">${opt([0, 1, 2, 5, 10, 15, 20, 30, 45, 60], s.warn, (v) => (v ? v + ' minute' + (v > 1 ? 's' : '') : 'No countdown'))}` +
      `</select>`,
  );
  const wait = s.players === 'wait';
  h += row(
    'If players are online',
    wait
      ? 'Waits until nobody is on, then restarts. After 6 hours of waiting it restarts with the countdown anyway.'
      : 'Players get the countdown, then the server restarts.',
    `<button class="btn ${wait ? '' : 'primary'}" data-pl="countdown">Restart after the ` +
      `countdown</button><button class="btn ${wait ? 'primary' : ''}" data-pl="wait">Wait until ` +
      `everyone has left</button>`,
  );
  h += row(
    'Crash guard',
    'Stops this server if it keeps crashing (the game crashed twice in 20 minutes, the world didn’t load, or Docker keeps restarting it), so it doesn’t crash-loop all night. It isn’t saved when the world didn’t load: a save could write the fallback world over yours.',
    `${sw('crashGuard', s.crashGuard)}<span class="help">${s.crashGuard ? 'On' : 'Off: you still get an alert'}</span>`,
  );
  return h + '</div>';
}
function scheduleAlertsHtml() {
  const d = schedulesState.data;
  if (!d)
    return schedulesState.err
      ? `<div class="note warn">Couldn’t load the alert settings: ${escapeHtml(schedulesState.err)}</div>`
      : '<div class="help">Loading…</div>';
  const a = d.alerts;
  const intro =
    `<div class="note">The bot can post an alert when a server crashes, when the crash guard stops ` +
    `one, when a scheduled restart starts and finishes, when an update is found, and whenever a server is ` +
    `started, stopped or restarted by hand (here or with the bot). Schedules and the crash guard are set ` +
    `per server on each server’s <b>Schedules</b> page.</div>`;
  if (!d.discord.hasToken)
    return intro + `<div class="note warn">Save the bot token above first: the bot posts the alerts.</div>`;
  const row = (lab, help, ctl) =>
    `<div class="row"><div><div class="lab">${lab}</div>${help ? `<div class="help">${help}</div>` : ''}` +
    `</div><div class="ctl nwctl">${ctl}</div><div></div></div>`;
  const sw = (k, on, l) =>
    `<label style="display:flex;gap:8px;align-items:center"><label class="sw"><input type="checkbox" ` +
    `data-al="${k}" ${on ? 'checked' : ''}><span></span></label>${l}</label>`;
  let h =
    intro +
    row(
      'Channel for alerts',
      d.discord.commandChannel
        ? 'Empty = the channel the commands are limited to (above).'
        : 'A channel ID (right-click the channel → Copy Channel ID). The bot needs View Channel and Send Messages there.',
      `<input type="text" class="tin" id="scCh" value="${escapeHtml(a.channelId)}" ` +
        `placeholder="${d.discord.commandChannel ? 'Same as the commands channel' : 'Channel ID'}" ` +
        `spellcheck="false"><button class="btn small" id="scChSave">Save</button><button ` +
        `class="btn small" id="scTest" ${d.discord.alertChannel ? '' : 'disabled'}>Send a test ` +
        `message</button>`,
    );
  h += row(
    'Post in Discord',
    'Every alert is also listed under Recent activity on the server’s Schedules page.',
    `${sw('crashes', a.crashes, 'Crashes and the crash guard')}` +
      `${sw('restarts', a.restarts, 'Scheduled restarts')}${sw('updates', a.updates, 'Updates found')}`,
  );
  h += row(
    'Starts and stops',
    'When someone starts, stops or restarts a server by hand: in the manager, or with the bot’s /start and /stop.',
    `${sw('starts', a.starts, 'Starts')}${sw('stops', a.stops, 'Stops')}` +
      `${sw('manualRestarts', a.manualRestarts, 'Restarts')}`,
  );
  if (!d.discord.alertChannel)
    h +=
      `<div class="note warn">No channel yet: alerts are only listed in the manager until you give a ` +
      `channel ID.</div>`;
  const fail = (d.events || []).find((e) => !e.sid && /Discord/.test(e.text) && d.now - e.t < 86400);
  if (fail) h += `<div class="note bad">${escapeHtml(fail.when)}: ${escapeHtml(fail.text)}</div>`;
  return h;
}
function wireScheduleAlerts() {
  const save = async (body) => {
    try {
      schedulesState.data = await apiRequest('api/schedules/alerts', { method: 'PUT', body: JSON.stringify(body) });
      toast('Saved.');
    } catch (err) {
      toast(err.message, true);
    }
    const a = $('#dcAlerts');
    if (a) {
      a.innerHTML = scheduleAlertsHtml();
      wireScheduleAlerts();
    }
  };
  document
    .querySelectorAll('#dcAlerts [data-al]')
    .forEach((el) => (el.onchange = () => save({ [el.dataset.al]: el.checked })));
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
        await apiRequest('api/schedules/alerts/test', { method: 'POST', body: '{}' });
        toast('Test message sent. Check the channel in Discord.');
      } catch (err) {
        toast(err.message, true);
      }
    };
}
function scheduleEventsHtml() {
  const ev = (schedulesState.data?.events || []).filter((e) => e.sid === state.server);
  if (!ev.length)
    return '<div class="help">Nothing yet. Starts, stops, restarts, updates found and crashes of this server show up here.</div>';
  const line = (e) => {
    const t = escapeHtml(e.text),
      n = escapeHtml(e.name || '');
    return n && t.includes(n) ? t.replace(n, `<b>${n}</b>`) : (n ? `<b>${n}</b>: ` : '') + t;
  };
  return (
    `<table class="bk">` +
    `<tbody>${ev.map((e) => `<tr><td class="when" style="width:1%">${escapeHtml(e.when)}</td><td>${line(e)}</td></tr>`).join('')}` +
    `</tbody></table>`
  );
}
function schedulesPageHtml() {
  const name = state.servers.find((x) => x.id === state.server)?.name || state.server;
  let h = `<h2 style="margin-top:4px">Schedules for ${escapeHtml(name)}</h2>`;
  if (schedulesState.err && !schedulesState.data)
    return h + `<div class="note warn">Couldn’t load the schedules: ${escapeHtml(schedulesState.err)}</div>`;
  if (!schedulesState.data) return h + '<div class="empty">Loading…</div>';
  const d = schedulesState.data,
    x = currentServerSchedule();
  if (!x) return h + '<div class="empty">Loading…</div>';
  h +=
    `<div class="note">Restart this server at a set time or when an update comes out, and stop it if ` +
    `it keeps crashing. Times use this PC’s clock: it’s <b>${escapeHtml(d.nowText)}` +
    `</b> ${escapeHtml(d.tz)} there now. Changes are saved right away.\n` +
    `    Alerts in Discord are set up on the <a href="#" data-todiscord>Discord bot ` +
    `page</a>${d.discord.hasToken && d.discord.alertChannel ? '' : ' (not set up yet)'}.</div>`;
  h += scheduleCardHtml(x);
  h += `<h2>Recent activity</h2><div id="scEvents">${scheduleEventsHtml()}</div>`;
  return h;
}
async function saveSchedules(sid, body) {
  try {
    schedulesState.data = await apiRequest(`api/schedules/${encodeURIComponent(sid)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
    toast('Saved.');
  } catch (err) {
    toast(err.message, true);
  }
  if (state.cat === SCHEDULES_PAGE) rerenderSchedulesPage();
}
function wireSchedulesPage() {
  document.querySelectorAll('.scc').forEach((card) => {
    const sid = card.dataset.sid,
      x = schedulesState.data.servers.find((v) => v.id === sid);
    if (!x) return;
    card.querySelectorAll('[data-k]').forEach(
      (el) =>
        (el.onchange = () => {
          const k = el.dataset.k;
          let v = el.type === 'checkbox' ? el.checked : el.value;
          if (k === 'warn' || k === 'updates.every') v = Number(v);
          if (k === 'restart.time' && !v) return;
          const [a, b] = k.split('.');
          saveSchedules(sid, b ? { [a]: { [b]: v } } : { [a]: v });
        }),
    );
    card.querySelectorAll('[data-day]').forEach(
      (b) =>
        (b.onclick = () => {
          const i = Number(b.dataset.day),
            days = new Set(x.settings.restart.days);
          days.has(i) ? days.delete(i) : days.add(i);
          if (!days.size && x.settings.restart.on) {
            toast('Pick at least one day, or switch the daily restart off.', true);
            return;
          }
          saveSchedules(sid, { restart: { days: [...days] } });
        }),
    );
    card.querySelectorAll('[data-pl]').forEach(
      (b) =>
        (b.onclick = () => {
          if (x.settings.players !== b.dataset.pl) saveSchedules(sid, { players: b.dataset.pl });
        }),
    );
  });
  document.querySelectorAll('[data-check]').forEach(
    (b) =>
      (b.onclick = async () => {
        try {
          await apiRequest(`api/schedules/${encodeURIComponent(b.dataset.check)}/check`, {
            method: 'POST',
            body: '{}',
          });
          toast('Checking for updates… This can take a minute.');
          setTimeout(() => loadSchedules(true), 1500);
        } catch (err) {
          toast(err.message, true);
        }
      }),
  );
  document.querySelectorAll('[data-cancel]').forEach(
    (b) =>
      (b.onclick = async () => {
        if (!confirm('Cancel this restart? The server keeps running.')) return;
        try {
          const j = await apiRequest(`api/schedules/${encodeURIComponent(b.dataset.cancel)}/cancel`, {
            method: 'POST',
            body: '{}',
          });
          toast(j.result === 'cancelled' ? 'Restart cancelled.' : 'Cancelling the countdown…');
        } catch (err) {
          toast(err.message, true);
        }
        loadSchedules(true);
      }),
  );
  const td = document.querySelector('[data-todiscord]');
  if (td)
    td.onclick = (e) => {
      e.preventDefault();
      openDiscordPage();
    };
}
