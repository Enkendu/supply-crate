/* ---------- the preset calendar on the Schedules page: switch the server to a saved preset at set times and
   back (every week or once). The manager does the switching, the same way as the header's Presets switch. ---------- */

import { html } from './html.js';
import { $, $$ } from './state.js';
import { apiGet, apiPath, errorMessage } from './api.js';
import { askToConfirm } from './dialog.js';
import { onEachClick } from './components.js';
import { savedPresets, presetsLoaded, takePresetsAnswer } from './presets.js';
import { toast } from './settings-pages.js';
/** @import { Html } from './html.js' */

/**
 * When a plan switches: the weekday (0 = Monday) of a weekly plan or the date of a one-off, and the time.
 * @typedef {{ day: number, date: string, time: string }} PlanTime
 */
/**
 * A preset calendar entry (the manager's PresetPlan): apply 'next' (at the next restart) or 'restart'.
 * @typedef {object} PresetPlan
 * @property {string} [id]
 * @property {string} preset
 * @property {'weekly' | 'once'} repeat
 * @property {PlanTime} start
 * @property {PlanTime} end
 * @property {'next' | 'restart'} apply
 */
/**
 * A coming switch: when, and the preset switched to (to) or back from (from).
 * @typedef {{ at: number, atText: string, to: string, from: string }} PresetSwitch
 */

/** Whether the presets were asked for (the form needs their names). */
const loading = { asked: false };

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

/** The plan being added (kept while the page redraws). @type {PresetPlan} */
const draft = {
  preset: '',
  repeat: 'weekly',
  start: { day: 4, date: '', time: '18:00' },
  end: { day: 0, date: '', time: '06:00' },
  apply: 'next',
};

/**
 * "Every week, Friday 18:00 to Monday 06:00" or "24 Dec 2026 12:00 to 26 Dec 2026 12:00".
 * @param {PresetPlan} p
 * @returns {string}
 */
export function planText(p) {
  /** @param {PlanTime} t */
  const when = (t) => (p.repeat === 'weekly' ? `${DAYS[t.day]} ${t.time}` : `${t.date} ${t.time}`);
  return `${p.repeat === 'weekly' ? 'Every week, ' : 'Once, '}${when(p.start)} to ${when(p.end)}`;
}

/**
 * Two buttons for a two-choice setting.
 * @param {string} name  the data attribute's name
 * @param {string} cur
 * @param {[string, string][]} choices  [value, label]
 * @returns {Html[]}
 */
function choiceButtons(name, cur, choices) {
  return choices.map(
    ([v, l]) =>
      html`<button type="button" class="btn small ${v === cur ? 'primary' : ''}" data-${name}="${v}">${l}</button>`,
  );
}

/**
 * The fields of one switch time in the form: a weekday or a date, and the time.
 * @param {'start' | 'end'} which
 * @returns {Html}
 */
function timeFieldsHtml(which) {
  const t = draft[which],
    lab = which === 'start' ? 'Switch' : 'Switch back';
  const day =
    draft.repeat === 'weekly'
      ? html`<select class="btn" data-pc-day="${which}" aria-label="${lab}: day">${DAYS.map((d, i) => html`<option value="${i}" ${i === t.day ? 'selected' : ''}>${d}</option>`)}</select>`
      : html`<input type="date" class="tin" data-pc-date="${which}" aria-label="${lab}: date" value="${t.date}">`;
  return html`<span class="help">${lab}</span>${day}<input type="time" class="tin sct" data-pc-time="${which}" aria-label="${lab}: time" value="${t.time}">`;
}

/**
 * The plans saved for the server, each with a Delete button.
 * @param {PresetPlan[]} plans
 * @returns {Html}
 */
function plansTableHtml(plans) {
  if (!plans.length) return html`<div class="help">No plans yet.</div>`;
  const rows = plans.map(
    (p, i) =>
      html`<tr><td class="nm">${p.preset}</td><td>${planText(p)}</td><td class="help">${p.apply === 'restart' ? 'Restarts at each switch' : 'Applies at the next restart'}</td><td class="a"><button type="button" class="btn small danger" data-pc-del="${i}">Delete</button></td></tr>`,
  );
  return html`<table class="bk"><tbody>${rows}</tbody></table>`;
}

/**
 * The coming switches, soonest first.
 * @param {PresetSwitch[]} coming
 * @returns {Html | string}
 */
function comingHtml(coming) {
  if (!coming.length) return '';
  const rows = coming
    .slice(0, 6)
    .map(
      (c) =>
        html`<tr><td class="when shrink">${c.atText}</td><td>${c.to ? html`Switch to <b>${c.to}</b>` : html`Switch back from <b>${c.from}</b>`}</td></tr>`,
    );
  return html`<div class="lab mt-12">Coming switches</div><table class="bk"><tbody>${rows}</tbody></table>`;
}

/**
 * The form to add a plan.
 * @param {boolean} dailyRestart  whether the server has a daily restart
 * @returns {Html}
 */
function addFormHtml(dailyRestart) {
  const names = savedPresets().map((p) => p.name);
  if (!presetsLoaded()) return html`<div class="help">Loading the presets…</div>`;
  if (!names.length)
    return html`<div class="help">No presets yet. Save one on the Presets page (in the menu) first.</div>`;
  if (!names.includes(draft.preset)) draft.preset = names[0];
  const opts = names.map((n) => html`<option value="${n}" ${n === draft.preset ? 'selected' : ''}>${n}</option>`);
  const noDaily =
    draft.apply === 'next' && !dailyRestart
      ? html`<div class="note warn full-width m-0">This server has no daily restart, so the settings apply when it’s next restarted or started by hand.</div>`
      : '';
  return html`<div class="row"><div><div class="lab">Add a plan</div><div class="help">New settings take effect when the server starts, so pick when they apply.</div></div><div class="ctl nwctl">
    <select class="btn" id="pcPreset" aria-label="Preset to switch to">${opts}</select>${choiceButtons(
      'pc-repeat',
      draft.repeat,
      [
        ['weekly', 'Every week'],
        ['once', 'Once'],
      ],
    )}
    <div class="full-width hstack">${timeFieldsHtml('start')}</div><div class="full-width hstack">${timeFieldsHtml('end')}</div>
    <div class="full-width hstack">${choiceButtons('pc-apply', draft.apply, [
      ['next', 'At the next restart'],
      ['restart', 'Restart at each switch'],
    ])}</div>${noDaily}
    <button type="button" class="btn primary" id="pcAdd">Add the plan</button></div><div></div></div>`;
}

/**
 * The Preset calendar section of the Schedules page.
 * @param {PresetPlan[]} plans
 * @param {PresetSwitch[]} coming
 * @param {boolean} dailyRestart
 * @returns {Html}
 */
export function presetCalendarHtml(plans, coming, dailyRestart) {
  return html`<h2>Preset calendar</h2><div class="note">Switch this server to a saved preset at set times and back again, for example a breeding weekend. Each switch backs up the settings files first. If the settings were changed by hand in the meantime, the switch back is skipped and you get an alert. A restart at a switch uses the countdown set above.</div>
  <div class="scc"><div class="row"><div><div class="lab">Plans</div></div><div class="ctl stack">${plansTableHtml(plans)}${comingHtml(coming)}</div><div></div></div>${addFormHtml(dailyRestart)}</div>`;
}

/**
 * Read a changed form field into the draft.
 * @param {HTMLInputElement} el
 */
function takeField(el) {
  const which = /** @type {'start' | 'end'} */ (el.dataset.pcDay ?? el.dataset.pcDate ?? el.dataset.pcTime);
  if (el.dataset.pcDay) draft[which].day = Number(el.value);
  else if (el.dataset.pcDate) draft[which].date = el.value;
  else draft[which].time = el.value;
}

/**
 * The draft as a plan to save: only the fields its kind uses.
 * @returns {PresetPlan}
 */
function draftPlan() {
  /** @param {PlanTime} t */
  const time = (t) =>
    draft.repeat === 'weekly' ? { day: t.day, date: '', time: t.time } : { day: 0, date: t.date, time: t.time };
  return { ...draft, start: time(draft.start), end: time(draft.end) };
}

/**
 * Wire the section. SAVE saves the server's new list of plans (and redraws the page); REDRAW redraws it.
 * @param {PresetPlan[]} plans
 * @param {(plans: PresetPlan[]) => unknown} save
 * @param {() => void} redraw
 */
export function wirePresetCalendar(plans, save, redraw) {
  if (!presetsLoaded() && !loading.asked) loadPresetsFor(redraw);
  const pick = $('#pcPreset');
  if (pick) pick.onchange = () => (draft.preset = pick.value);
  $$('[data-pc-day], [data-pc-date], [data-pc-time]').forEach(
    (el) => (el.onchange = () => takeField(/** @type {HTMLInputElement} */ (el))),
  );
  onEachClick('[data-pc-repeat]', (b) => {
    draft.repeat = b.dataset.pcRepeat === 'once' ? 'once' : 'weekly';
    redraw();
  });
  onEachClick('[data-pc-apply]', (b) => {
    draft.apply = b.dataset.pcApply === 'restart' ? 'restart' : 'next';
    redraw();
  });
  const add = $('#pcAdd');
  if (add) add.onclick = () => save([...plans, draftPlan()]);
  onEachClick('[data-pc-del]', async (b) => {
    const p = plans[Number(b.dataset.pcDel)];
    if (!(await askToConfirm(`Delete the plan for ${p.preset} (${planText(p)})?`, { ok: 'Delete' }))) return;
    save(plans.filter((x) => x !== p));
  });
}

/**
 * Load the saved presets for the form, then redraw.
 * @param {() => void} redraw
 */
async function loadPresetsFor(redraw) {
  loading.asked = true; // asked once per page load: an error isn't asked again on every redraw
  try {
    takePresetsAnswer(await apiGet(apiPath('presets')));
  } catch (err) {
    toast("Couldn't load the presets: " + errorMessage(err), true);
    return;
  }
  redraw();
}
