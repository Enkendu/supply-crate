/* ---------- Discord bot page ---------- */

import { html, setHtml } from './html.js';
import { $, DISCORD_PAGE, NEW_PAGE, state } from './state.js';
import { formRowHtml, listen, onEachClick } from './components.js';
import { isPageIn, pageToReturnTo, registerPage, rememberPageToReturnTo, render } from './pages.js';
import { apiGet, apiPath, apiPost, apiPut } from './api.js';
import { askToConfirm } from './dialog.js';
import { loadSchedulesIfNeeded, scheduleAlertsHtml, wireScheduleAlerts } from './schedules.js';
import { fillServerDropdown } from './server-api.js';
import { toast } from './settings-pages.js';

const discordState = { data: null, err: null, timer: null, busy: false, form: null };
/** Open the Discord bot page (remembering the page to come back to) and load the bot's status. */
export function openDiscordPage() {
  if (state.cat !== DISCORD_PAGE) {
    rememberPageToReturnTo(['server', 'manager']);
    state.cat = DISCORD_PAGE;
  }
  discordState.form = null;
  render();
  $('#main').scrollTop = 0;
  loadDiscordStatus();
}
/**
 * Leave a manager-wide page (Discord bot, Schedules) for the page that was open before, or the New
 * server page when no server is open.
 */
export function leaveManagerPage() {
  if (!state.server) {
    state.cat = NEW_PAGE;
    fillServerDropdown();
    render();
    return;
  }
  const back = pageToReturnTo();
  state.cat = back && !isPageIn(['server', 'manager'], back) ? back : 'Administration';
  render();
  $('#main').scrollTop = 0;
}
function setDiscordAutoRefresh(on) {
  if (on && !discordState.timer)
    discordState.timer = setInterval(() => {
      if (!document.hidden) loadDiscordStatus(true);
    }, 3000);
  if (!on && discordState.timer) {
    clearInterval(discordState.timer);
    discordState.timer = null;
  }
}
async function loadDiscordStatus(quiet) {
  try {
    discordState.data = await apiGet(apiPath('discord'));
    discordState.err = null;
  } catch (err) {
    discordState.err = err.message;
  }
  if (state.cat !== DISCORD_PAGE) return;
  if (quiet && discordState.form) {
    refreshDiscordStatusOnly();
    return;
  } // don't wipe what is being typed
  setHtml($('#main'), discordPageHtml());
  wireDiscordPage();
}
function discordStatusChip(st) {
  const m = {
    connected: ['run', 'Connected'],
    connecting: ['busy', 'Connecting…'],
    error: ['bad', 'Not working'],
    off: ['off', 'Off'],
  }[st.state] || ['', st.state];
  return html`<span class="chip ${m[0]}">${m[1]}</span>`;
}
function discordStatusHtml() {
  const d = discordState.data,
    st = d.status || {};
  let h = html`<div class="dcst">${discordStatusChip(st)} <span>${discordStatusText(d, st)}</span></div>`;
  if (st.state === 'connected') h = html`${h}${discordGuildsHtml(st)}`;
  if (st.events?.length)
    h = html`${h}<details class="mt-8"${discordState.showLog ? ' open' : ''} id="dcLogBox"><summary class="help">Recent activity (${st.events.length})</summary><pre class="rmlog mt-6">${st.events.slice().reverse().join('\n')}</pre></details>`;
  return h;
}
function discordStatusText(d, st) {
  if (st.message) return st.message;
  if (!d.hasToken) return 'Not set up yet.';
  return d.enabled ? '' : 'Switched off.';
}
/** Which Discord servers the bot is in, or how to invite it. */
function discordGuildsHtml(st) {
  if (!st.guilds?.length)
    return html`<div class="note warn">The bot isn’t in any Discord server yet. Use <b>Invite the bot</b> below.</div>`;
  return html`<div class="help">In Discord server${st.guilds.length > 1 ? 's' : ''}: <b>${st.guilds.map((g) => g.name).join(', ')}</b>. The commands are <code>/status</code>, <code>/start</code>, <code>/stop</code>, <code>/restart</code> and <code>/save</code>.</div>`;
}
function refreshDiscordStatusOnly() {
  const b = $('#dcStatus');
  if (b) {
    setHtml(b, discordStatusHtml());
    wireDiscordLogBox();
  }
}
/** Remember whether Recent activity is open, so a refresh keeps it so. */
function wireDiscordLogBox() {
  listen('#dcLogBox', 'toggle', (l) => {
    discordState.showLog = l.hasAttribute('open');
  });
}
function discordPageHtml() {
  if (discordState.err && !discordState.data)
    return html`<div class="note warn">Couldn’t load the Discord settings: ${discordState.err}</div>`;
  if (!discordState.data) return html`<div class="empty">Loading…</div>`;
  const d = discordState.data;
  const f = discordState.form || (discordState.form = discordFormFrom(d));
  let h = html`${discordIntroHtml()}${discordStepsHtml(d)}${discordTokenRowHtml(d, f)}${discordAccessHtml(d, f)}`;
  h = html`${h}${formRowHtml(
    'Bot on',
    'Runs while the manager runs. Switch off to disconnect it.',
    html`<label class="sw"><input type="checkbox" id="dcOn" aria-label="Bot on" ${f.enabled ? 'checked' : ''}><span></span></label>`,
  )}`;
  h = html`${h}<div class="toolbar"><button type="button" class="btn primary" id="dcSave" ${discordState.busy ? 'disabled' : ''}>${discordState.busy ? 'Saving…' : 'Save'}</button>\n    ${d.invite ? html`<a class="btn" href="${d.invite}" target="_blank" rel="noopener">Invite the bot to your Discord server</a>` : ''}</div>`;
  h = html`${h}<h2>Alerts</h2><div id="dcAlerts">${scheduleAlertsHtml()}</div>`;
  return html`${h}${discordCommandsHtml(d)}`;
}
/** The form's starting values: the saved settings (the token is never sent back). */
function discordFormFrom(d) {
  return {
    token: '',
    access: d.access || 'list',
    users: d.allowedUsers.join('\n'),
    roles: d.allowedRoles.join('\n'),
    channel: d.channelId,
    enabled: d.enabled || !d.hasToken,
  };
}
function discordIntroHtml() {
  const back = state.server
    ? `Back to ${(state.servers.find((x) => x.id === state.server) || {}).name || state.server}`
    : 'Back';
  return html`<div class="title-row"><h2 class="m-0">Discord bot</h2><span class="grow"></span><button type="button" class="btn small" id="dcBackBtn">← ${back}</button></div>\n  <div class="note">Start, stop, restart, save and check your servers from Discord with <code>/status</code>, <code>/start</code>, <code>/stop</code>, <code>/restart</code> and <code>/save</code>, from anywhere.\n  The bot connects <b>out</b> to Discord, like a browser does: nothing on this PC is opened to the internet and no router changes are needed.\n  It can only do those things, and only for the people you list below. Nothing to install.</div>\n  <h2>Status</h2><div id="dcStatus">${discordStatusHtml()}</div>`;
}
function discordStepsHtml(d) {
  return html`<h2>Set up</h2>\n  <details class="dcsteps" ${d.hasToken ? '' : 'open'}><summary><b>Step by step</b> <span class="help">(about 10 minutes, once)</span></summary><ol>\n   <li>Open the <a href="https://discord.com/developers/applications" target="_blank" rel="noopener">Discord Developer Portal</a> and sign in with your Discord account. Click <b>New Application</b> and give it a name, for example <i>ARK Servers</i>. That name is what the bot is called in Discord.</li>\n   <li>On the left click <b>Bot</b>. Click <b>Reset Token</b>, confirm, and <b>Copy</b> the token. Paste it below under <b>Bot token</b>. Treat it like a password.\n     The three “Privileged Gateway Intents” switches on that page can stay <b>off</b>.</li>\n   <li>Still on the Bot page, switch <b>Public Bot</b> off, so only you can add the bot to a Discord server.</li>\n   <li>Choose who may use the commands (below). <b>Only people I list</b>: in Discord open <b>User Settings → Advanced</b>, switch on <b>Developer Mode</b>, then right-click your own name (on a phone: tap your name, then the ⋯ menu) and choose <b>Copy User ID</b>, and paste it below. Add friends the same way, or use a role.\n     <b>Let Discord decide</b>: you control it in Discord instead, with who can see the channel and <b>Server Settings → Integrations → your bot</b>.</li>\n   <li>Click <b>Save</b>, then <b>Invite the bot</b>, pick your Discord server and click <b>Authorize</b>.</li>\n   <li>In your Discord server, type <code>/status</code>. The commands can take a minute to show up the first time.</li>\n  </ol></details>`;
}
function discordTokenRowHtml(d, f) {
  return formRowHtml(
    'Bot token',
    d.hasToken
      ? html`Saved (ends in <code>${d.tokenEnd}</code>). Paste a new one only to replace it.`
      : 'From the Developer Portal: your app → Bot → Reset Token.',
    html`<input type="password" id="dcToken" value="${f.token}" placeholder="${d.hasToken ? '•••••••• (saved)' : 'Paste the bot token'}" autocomplete="off" spellcheck="false">${
      d.hasToken
        ? html`<button type="button" class="btn small" id="dcCheck">Check token</button><button type="button" class="btn small" id="dcClear">Remove</button>`
        : ''
    }`,
  );
}
/** Who may use the commands (listed people, or Discord decides), and in which channel. */
function discordAccessHtml(d, f) {
  const disc = f.access === 'discord';
  let h = formRowHtml(
    'Who may use the commands',
    disc
      ? 'Discord decides: anyone who can see the channel and use the bot’s commands there. The manager doesn’t check any IDs.'
      : 'Only the Discord users and roles you list below. Everyone else is refused, even if Discord lets them type the command.',
    html`<button type="button" class="btn ${disc ? '' : 'primary'}" data-acc="list">Only people I list</button><button type="button" class="btn ${disc ? 'primary' : ''}" data-acc="discord">Let Discord decide</button>`,
  );
  h = html`${h}${disc ? discordDecidesNoteHtml(d) : discordListsHtml(f)}`;
  return html`${h}${formRowHtml(
    'Only in this channel',
    disc
      ? 'Recommended with “Let Discord decide”. A channel ID (right-click the channel → Copy Channel ID). Empty = any channel the bot can see.'
      : 'Optional. A channel ID (right-click the channel → Copy Channel ID). Empty = any channel the bot can see.',
    html`<input type="text" id="dcChannel" value="${f.channel}" placeholder="(any channel)" spellcheck="false">`,
  )}`;
}
function discordDecidesNoteHtml(d) {
  return html`<div class="note">Control access in Discord: put the bot in a private channel that only the right people can see (and set <b>Only in this channel</b> below),\n      and/or open <b>Server Settings → Integrations → ${d.status?.user || 'your bot'} → Manage</b> to choose which roles and channels may use <code>/start</code>, <code>/stop</code>, <code>/restart</code>, <code>/save</code> and <code>/status</code>.\n      Without that, <b>everyone</b> in your Discord server who can see a channel with the bot can start and stop your servers.</div>`;
}
function discordListsHtml(f) {
  const users = formRowHtml(
    'Users',
    'Discord user IDs, one per line (Developer Mode → right-click a name → Copy User ID). If this and the roles are both empty, nobody can use the commands.',
    html`<textarea id="dcUsers" rows="3" spellcheck="false" placeholder="e.g. 123456789012345678">${f.users}</textarea>`,
  );
  return html`${users}${formRowHtml(
    'Roles',
    'Optional: anyone with one of these roles may use the commands. Role IDs, one per line (Server Settings → Roles → right-click a role → Copy Role ID).',
    html`<textarea id="dcRoles" rows="2" spellcheck="false" placeholder="(none)">${f.roles}</textarea>`,
  )}`;
}
function discordCommandsHtml(d) {
  return html`<h2>Commands</h2><div class="note"><b>/status</b>: which servers are up, who is online, and free memory on this PC.<br>\n   <b>/start</b> <i>server</i>: starts it (refuses if this PC has less than 12 GB of free memory, unless you add <i>force</i>), then posts when the server is ready for players.<br>\n   <b>/stop</b> <i>server</i> [<i>minutes</i>]: asks you to confirm, then does the same safe stop as the Stop button (warning, save, stop) and posts when it’s done.<br>\n   <b>/restart</b> <i>server</i> [<i>minutes</i>]: asks you to confirm, then the same safe stop, starts the server again and posts when it’s ready.<br>\n   <b>/save</b> <i>server</i>: saves the world now and says when the save has been written. While a save, stop or restart runs, the other commands wait their turn: nothing can stop a server in the middle of a save.<br>\n   Server names fill in as you type. Settings are kept in <code>${d.configFile}</code>, readable only by you.</div>`;
}
function wireDiscordPage() {
  listen('#dcBackBtn', 'click', () => leaveManagerPage());
  wireScheduleAlerts();
  loadSchedulesIfNeeded();
  const f = discordState.form;
  if (!f) return;
  const inp = (id, k) =>
    listen(id, 'input', (el) => {
      f[k] = el.value;
    });
  inp('#dcToken', 'token');
  inp('#dcUsers', 'users');
  inp('#dcRoles', 'roles');
  inp('#dcChannel', 'channel');
  listen('#dcOn', 'change', (on) => {
    f.enabled = on.checked;
  });
  onEachClick('[data-acc]', (b) => {
    if (f.access === b.dataset.acc) return;
    f.access = b.dataset.acc;
    const y = $('#main').scrollTop;
    setHtml($('#main'), discordPageHtml());
    wireDiscordPage();
    $('#main').scrollTop = y;
  });
  wireDiscordLogBox();
  listen('#dcSave', 'click', () => saveDiscordSettings());
  listen('#dcCheck', 'click', checkDiscordToken);
  listen('#dcClear', 'click', removeDiscordToken);
}
async function checkDiscordToken() {
  try {
    const j = await apiPost(apiPath('discord', 'test'));
    toast(`The token works: the bot is called “${j.name}”.`);
  } catch (err) {
    toast(err.message, true);
  }
}
async function removeDiscordToken() {
  if (
    !(await askToConfirm(
      'Remove the saved bot token? The bot disconnects and the Discord commands stop working until you paste a token again.',
    ))
  )
    return;
  try {
    discordState.data = await apiPut(apiPath('discord'), { clearToken: true });
    discordState.form = null;
    setHtml($('#main'), discordPageHtml());
    wireDiscordPage();
    toast('Token removed.');
  } catch (err) {
    toast(err.message, true);
  }
}
async function saveDiscordSettings() {
  const f = discordState.form;
  if (discordState.busy) return;
  if (!discordState.data.hasToken && !f.token.trim()) {
    toast('Paste the bot token first (step 2).', true);
    return;
  }
  if (!(await mayLeaveCommandsOpen(f))) return;
  discordState.busy = true;
  const b = $('#dcSave');
  if (b) {
    b.disabled = true;
    b.textContent = 'Saving…';
  }
  try {
    discordState.data = await apiPut(apiPath('discord'), discordRequest(f));
    discordState.form = null;
    showDiscordSaved(discordState.data);
  } catch (err) {
    toast(err.message, true);
  }
  discordState.busy = false;
  if (state.cat === DISCORD_PAGE) {
    setHtml($('#main'), discordPageHtml());
    wireDiscordPage();
  }
}
/** "Let Discord decide" with no channel leaves the commands to everyone: ask first. */
async function mayLeaveCommandsOpen(f) {
  if (f.access !== 'discord' || f.channel.trim()) return true;
  return askToConfirm(
    'With “Let Discord decide” and no channel set, everyone in your Discord server who can see a channel with the bot can start and stop your servers, unless you limit the commands in Discord (Server Settings → Integrations).\n\nSave anyway?',
  );
}
function discordRequest(f) {
  const body = {
    access: f.access,
    allowedUsers: f.users,
    allowedRoles: f.roles,
    channelId: f.channel,
    enabled: f.enabled,
  };
  if (f.token.trim()) body.token = f.token.trim();
  return body;
}
/** Say the settings are saved, warning when nobody may use the commands yet. */
function showDiscordSaved(d) {
  const noOne = d.access !== 'discord' && !d.allowedUsers.length && !d.allowedRoles.length;
  const text = noOne
    ? 'Saved. Add your Discord user ID so you can use the commands.'
    : d.enabled
      ? 'Saved. The bot is connecting…'
      : 'Saved. The bot is off.';
  toast(d.warning || text, !!d.warning || noOne);
}

/** Register this module's page. Called once by startup.js. */
export function initDiscord() {
  registerPage({
    name: DISCORD_PAGE,
    group: 'manager',
    order: 2,
    available: () => state.mode === 'api',
    html: discordPageHtml,
    wire: wireDiscordPage,
    load() {
      if (!discordState.data) loadDiscordStatus();
    },
    open: openDiscordPage,
    autoRefresh: (isOpen) => setDiscordAutoRefresh(isOpen && state.mode === 'api'),
  });
}
