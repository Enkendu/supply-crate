/* ---------- Discord bot page ---------- */

import { html, setHtml } from './html.js';
import { $, $must, DISCORD_PAGE, NEW_PAGE, state } from './state.js';
import { formRowHtml, listen, onEachClick } from './components.js';
import { isPageIn, pageToReturnTo, registerPage, rememberPageToReturnTo, render } from './pages.js';
import { apiGet, apiPath, apiPost, apiPut, errorMessage } from './api.js';
import { askToConfirm } from './dialog.js';
import { loadSchedulesIfNeeded, scheduleAlertsHtml, wireScheduleAlerts } from './schedules.js';
import { fillServerDropdown } from './server-api.js';
import { toast } from './settings-pages.js';

/** @import { Html } from './html.js' */

/**
 * The bot's connection as the manager reports it.
 * @typedef {object} BotStatus
 * @property {string} state  connected, connecting, error or off
 * @property {string} message
 * @property {string | null} [user]  the bot's name in Discord
 * @property {{ name: string }[]} [guilds]  the Discord servers it is in
 * @property {string[]} [events]  recent activity, oldest first
 */
/**
 * The bot settings and status (GET discord); the token itself is never sent.
 * @typedef {object} DiscordSettings
 * @property {boolean} enabled
 * @property {boolean} hasToken
 * @property {string} tokenEnd  the token's last 4 characters
 * @property {string} access  list or discord
 * @property {string[]} allowedUsers
 * @property {string[]} allowedRoles
 * @property {string} channelId
 * @property {string} invite  the link that adds the bot to a Discord server ('' until it has a token)
 * @property {string} configFile
 * @property {BotStatus} status
 * @property {string} [warning]  after a save: a problem with the new settings
 */
/**
 * The settings form while it is being filled in (users and roles one per line).
 * @typedef {{ token: string, access: string, users: string, roles: string, channel: string, enabled: boolean }} DiscordForm
 */
/**
 * The bot settings, or why they couldn't be read; the refresh timer, whether a save runs, the form, and whether
 * Recent activity is open.
 * @type {{
 *   data: DiscordSettings | null, err: string | null, timer: ReturnType<typeof setInterval> | null, busy: boolean,
 *   form: DiscordForm | null, showLog?: boolean
 * }}
 */
const discordState = { data: null, err: null, timer: null, busy: false, form: null };
/** @type {Record<string, [string, string]>} the status chip's class and text for each state */
const BOT_STATE_CHIP = {
  connected: ['run', 'Connected'],
  connecting: ['busy', 'Connecting…'],
  error: ['bad', 'Not working'],
  off: ['off', 'Off'],
};
/** Open the Discord bot page (remembering the page to come back to) and load the bot's status. */
export function openDiscordPage() {
  if (state.cat !== DISCORD_PAGE) {
    rememberPageToReturnTo(['server', 'manager']);
    state.cat = DISCORD_PAGE;
  }
  discordState.form = null;
  render();
  $must('#main').scrollTop = 0;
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
  $must('#main').scrollTop = 0;
}
/**
 * Refresh the bot's status every 3 s while its page is open.
 * @param {boolean} on
 */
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
/**
 * Read the bot settings and status, then redraw the page (only the status while the form is in use, if quiet).
 * @param {boolean} [quiet]
 */
async function loadDiscordStatus(quiet) {
  try {
    discordState.data = await apiGet(apiPath('discord'));
    discordState.err = null;
  } catch (err) {
    discordState.err = errorMessage(err);
  }
  if (state.cat !== DISCORD_PAGE) return;
  if (quiet && discordState.form) {
    refreshDiscordStatusOnly();
    return;
  } // don't wipe what is being typed
  setHtml($must('#main'), discordPageHtml());
  wireDiscordPage();
}
/**
 * @param {BotStatus} st
 * @returns {Html}
 */
function discordStatusChip(st) {
  const m = BOT_STATE_CHIP[st.state] || ['', st.state];
  return html`<span class="chip ${m[0]}">${m[1]}</span>`;
}
/**
 * @param {DiscordSettings} d
 * @returns {Html}
 */
function discordStatusHtml(d) {
  /** @type {BotStatus} */
  const st = d.status || { state: '', message: '' };
  let h = html`<div class="dcst">${discordStatusChip(st)} <span>${discordStatusText(d, st)}</span></div>`;
  if (st.state === 'connected') h = html`${h}${discordGuildsHtml(st)}`;
  if (st.events?.length)
    h = html`${h}<details class="mt-8"${discordState.showLog ? ' open' : ''} id="dcLogBox"><summary class="help">Recent activity (${st.events.length})</summary><pre class="rmlog mt-6">${st.events.slice().reverse().join('\n')}</pre></details>`;
  return h;
}
/**
 * @param {DiscordSettings} d
 * @param {BotStatus} st
 * @returns {string}
 */
function discordStatusText(d, st) {
  if (st.message) return st.message;
  if (!d.hasToken) return 'Not set up yet.';
  return d.enabled ? '' : 'Switched off.';
}
/**
 * Which Discord servers the bot is in, or how to invite it.
 * @param {BotStatus} st
 * @returns {Html}
 */
function discordGuildsHtml(st) {
  if (!st.guilds?.length)
    return html`<div class="note warn">The bot isn’t in any Discord server yet. Use <b>Invite the bot</b> below.</div>`;
  return html`<div class="help">In Discord server${st.guilds.length > 1 ? 's' : ''}: <b>${st.guilds.map((g) => g.name).join(', ')}</b>. The commands are <code>/status</code>, <code>/players</code>, <code>/start</code>, <code>/stop</code>, <code>/restart</code>, <code>/save</code> and <code>/backup</code>.</div>`;
}
function refreshDiscordStatusOnly() {
  const b = $('#dcStatus');
  if (b && discordState.data) {
    setHtml(b, discordStatusHtml(discordState.data));
    wireDiscordLogBox();
  }
}
/** Remember whether Recent activity is open, so a refresh keeps it so. */
function wireDiscordLogBox() {
  listen('#dcLogBox', 'toggle', (l) => {
    discordState.showLog = l.hasAttribute('open');
  });
}
/** @returns {Html} */
function discordPageHtml() {
  if (discordState.err && !discordState.data)
    return html`<div class="note warn">Couldn’t load the Discord settings: ${discordState.err}</div>`;
  if (!discordState.data) return html`<div class="empty">Loading…</div>`;
  const d = discordState.data;
  const f = discordState.form || (discordState.form = discordFormFrom(d));
  let h = html`${discordIntroHtml(d)}${discordStepsHtml(d)}${discordTokenRowHtml(d, f)}${discordAccessHtml(d, f)}`;
  h = html`${h}${formRowHtml(
    'Bot on',
    'Runs while the manager runs. Switch off to disconnect it.',
    html`<label class="sw"><input type="checkbox" id="dcOn" aria-label="Bot on" ${f.enabled ? 'checked' : ''}><span></span></label>`,
  )}`;
  h = html`${h}<div class="toolbar"><button type="button" class="btn primary" id="dcSave" ${discordState.busy ? 'disabled' : ''}>${discordState.busy ? 'Saving…' : 'Save'}</button>\n    ${d.invite ? html`<a class="btn" href="${d.invite}" target="_blank" rel="noopener">Invite the bot to your Discord server</a>` : ''}</div>`;
  h = html`${h}<h2>Alerts</h2><div id="dcAlerts">${scheduleAlertsHtml()}</div>`;
  return html`${h}${discordCommandsHtml(d)}`;
}
/**
 * The form's starting values: the saved settings (the token is never sent back).
 * @param {DiscordSettings} d
 * @returns {DiscordForm}
 */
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
/**
 * @param {DiscordSettings} d
 * @returns {Html}
 */
function discordIntroHtml(d) {
  const back = state.server
    ? `Back to ${state.servers.find((x) => x.id === state.server)?.name || state.server}`
    : 'Back';
  return html`<div class="title-row mb-8"><span class="grow"></span><button type="button" class="btn small" id="dcBackBtn">← ${back}</button></div>\n  <div class="note">Start, stop, restart, save, back up and check your servers from Discord with <code>/status</code>, <code>/players</code>, <code>/start</code>, <code>/stop</code>, <code>/restart</code>, <code>/save</code> and <code>/backup</code>, from anywhere.\n  The bot connects <b>out</b> to Discord, like a browser does: nothing on this PC is opened to the internet and no router changes are needed.\n  It can only do those things, and only for the people you list below. Nothing to install.</div>\n  <h2>Status</h2><div id="dcStatus">${discordStatusHtml(d)}</div>`;
}
/**
 * @param {DiscordSettings} d
 * @returns {Html}
 */
function discordStepsHtml(d) {
  return html`<h2>Set up</h2>\n  <details class="dcsteps" ${d.hasToken ? '' : 'open'}><summary><b>Step by step</b> <span class="help">(about 10 minutes, once)</span></summary><ol>\n   <li>Open the <a href="https://discord.com/developers/applications" target="_blank" rel="noopener">Discord Developer Portal</a> and sign in with your Discord account. Click <b>New Application</b> and give it a name, for example <i>ARK Servers</i>. That name is what the bot is called in Discord.</li>\n   <li>On the left click <b>Bot</b>. Click <b>Reset Token</b>, confirm, and <b>Copy</b> the token. Paste it below under <b>Bot token</b>. Treat it like a password.\n     The three “Privileged Gateway Intents” switches on that page can stay <b>off</b>.</li>\n   <li>Still on the Bot page, switch <b>Public Bot</b> off, so only you can add the bot to a Discord server.</li>\n   <li>Choose who may use the commands (below). <b>Only people I list</b>: in Discord open <b>User Settings → Advanced</b>, switch on <b>Developer Mode</b>, then right-click your own name (on a phone: tap your name, then the ⋯ menu) and choose <b>Copy User ID</b>, and paste it below. Add friends the same way, or use a role.\n     <b>Let Discord decide</b>: you control it in Discord instead, with who can see the channel and <b>Server Settings → Integrations → your bot</b>.</li>\n   <li>Click <b>Save</b>, then <b>Invite the bot</b>, pick your Discord server and click <b>Authorize</b>.</li>\n   <li>In your Discord server, type <code>/status</code>. The commands can take a minute to show up the first time.</li>\n  </ol></details>`;
}
/**
 * @param {DiscordSettings} d
 * @param {DiscordForm} f
 * @returns {Html}
 */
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
/**
 * Who may use the commands (listed people, or Discord decides), and in which channel.
 * @param {DiscordSettings} d
 * @param {DiscordForm} f
 * @returns {Html}
 */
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
/**
 * @param {DiscordSettings} d
 * @returns {Html}
 */
function discordDecidesNoteHtml(d) {
  return html`<div class="note">Control access in Discord: put the bot in a private channel that only the right people can see (and set <b>Only in this channel</b> below),\n      and/or open <b>Server Settings → Integrations → ${d.status?.user || 'your bot'} → Manage</b> to choose which roles and channels may use <code>/start</code>, <code>/stop</code>, <code>/restart</code>, <code>/save</code>, <code>/backup</code>, <code>/status</code> and <code>/players</code>.\n      Without that, <b>everyone</b> in your Discord server who can see a channel with the bot can start and stop your servers.</div>`;
}
/**
 * @param {DiscordForm} f
 * @returns {Html}
 */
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
/**
 * @param {DiscordSettings} d
 * @returns {Html}
 */
function discordCommandsHtml(d) {
  return html`<h2>Commands</h2><div class="note"><b>/status</b>: which servers are up, who is online, and free memory on this PC.<br>\n   <b>/players</b> [<i>server</i>]: who is online on each running server (or just that one), and for how long.<br>\n   <b>/start</b> <i>server</i>: starts it (refuses if this PC has less than 12 GB of free memory, unless you add <i>force</i>), then posts when the server is ready for players.<br>\n   <b>/stop</b> <i>server</i> [<i>minutes</i>]: asks you to confirm, then does the same safe stop as the Stop button (warning, save, stop) and posts when it’s done.<br>\n   <b>/restart</b> <i>server</i> [<i>minutes</i>]: asks you to confirm, then the same safe stop, starts the server again and posts when it’s ready.<br>\n   <b>/save</b> <i>server</i>: saves the world now and says when the save has been written. While a save, stop or restart runs, the other commands wait their turn: nothing can stop a server in the middle of a save.<br>\n   <b>/backup</b> <i>server</i>: backs the server up now, as the Back up now button does (a running server is saved first), and says when the backup is written.<br>\n   Server names fill in as you type. Settings are kept in <code>${d.configFile}</code>, readable only by you.</div>`;
}
function wireDiscordPage() {
  listen('#dcBackBtn', 'click', () => leaveManagerPage());
  wireScheduleAlerts();
  loadSchedulesIfNeeded();
  const f = discordState.form;
  if (!f) return;
  /**
   * @param {string} id
   * @param {'token' | 'users' | 'roles' | 'channel'} k
   */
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
    const access = b.dataset.acc ?? 'list';
    if (f.access === access) return;
    f.access = access;
    const y = $must('#main').scrollTop;
    setHtml($must('#main'), discordPageHtml());
    wireDiscordPage();
    $must('#main').scrollTop = y;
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
    toast(errorMessage(err), true);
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
    setHtml($must('#main'), discordPageHtml());
    wireDiscordPage();
    toast('Token removed.');
  } catch (err) {
    toast(errorMessage(err), true);
  }
}
async function saveDiscordSettings() {
  const f = discordState.form;
  if (discordState.busy || !f) return;
  if (!discordState.data?.hasToken && !f.token.trim()) {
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
    /** @type {DiscordSettings} */
    const saved = await apiPut(apiPath('discord'), discordRequest(f));
    discordState.data = saved;
    discordState.form = null;
    showDiscordSaved(saved);
  } catch (err) {
    toast(errorMessage(err), true);
  }
  discordState.busy = false;
  if (state.cat === DISCORD_PAGE) {
    setHtml($must('#main'), discordPageHtml());
    wireDiscordPage();
  }
}
/**
 * "Let Discord decide" with no channel leaves the commands to everyone: ask first.
 * @param {DiscordForm} f
 * @returns {Promise<boolean>}
 */
async function mayLeaveCommandsOpen(f) {
  if (f.access !== 'discord' || f.channel.trim()) return true;
  return askToConfirm(
    'With “Let Discord decide” and no channel set, everyone in your Discord server who can see a channel with the bot can start and stop your servers, unless you limit the commands in Discord (Server Settings → Integrations).\n\nSave anyway?',
  );
}
/**
 * The PUT discord body from the form (the token only when a new one was pasted).
 * @param {DiscordForm} f
 * @returns {{ access: string, allowedUsers: string, allowedRoles: string, channelId: string, enabled: boolean, token?: string }}
 */
function discordRequest(f) {
  /** @type {ReturnType<typeof discordRequest>} */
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
/**
 * Say the settings are saved, warning when nobody may use the commands yet.
 * @param {DiscordSettings} d
 */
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
    icon: 'chat',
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
