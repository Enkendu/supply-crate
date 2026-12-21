/* ---------- switching the open server to a saved preset in one go, from the header: one dialog lists the
   changes, then the files are saved the usual way (backup, changed-on-disk check, -newsaveformat guard). The
   settings a switch replaced are kept on the manager, so Switch back restores them the same way. ---------- */

import { html, setHtml } from './html.js';
import { $, $$, $must, openServerId, state } from './state.js';
import { apiGet, apiPath, apiPost, apiPut, errorMessage } from './api.js';
import {
  activePreset,
  applyChanges,
  openIniFiles,
  presetChanges,
  savedPresets,
  settingLabel,
  switchRecord,
  takePresetsAnswer,
  valuesHtml,
} from './presets.js';
import { changedFiles, onFilesChanged, toast, updateSaveButton } from './settings-pages.js';
import { runServerAction, saveFilesToServer } from './server-api.js';
import { setButtonText } from './icons.js';
/** @import { Html } from './html.js' */
/** @import { Preset, PresetChange, PresetSetting } from './presets.js' */

/**
 * A switch the dialog asks about: its heading, the changes, and what to remember once it is saved.
 * @typedef {object} PlannedSwitch
 * @property {string} title
 * @property {PresetChange[]} changes
 * @property {(changes: PresetChange[]) => Promise<void>} remember  keeps (or forgets) the switch on the manager
 */

/** @returns {HTMLDialogElement} */
const switchDialog = () => /** @type {HTMLDialogElement} */ (/** @type {unknown} */ ($must('#presetSwitch')));

/** @returns {boolean} whether the open server is running */
const serverIsRunning = () => state.servers.find((s) => s.id === state.server)?.state === 'running';

/** Show the active preset on the header button (or just "Presets"). */
export function updatePresetButton() {
  const p = activePreset();
  setButtonText($must('#btnPreset'), p ? `Preset: ${p.name}` : 'Presets');
}

/**
 * The settings to remember for switching back: those an earlier switch replaced (kept, so Switch back returns to
 * the settings from before the first switch), plus the ones this switch changes for the first time.
 * @param {PresetSetting[]} earlier
 * @param {PresetChange[]} changes
 * @returns {PresetSetting[]}
 */
export function settingsToSwitchBack(earlier, changes) {
  /** @param {{ file: string, section: string, key: string }} s */
  const id = (s) => [s.file, s.section, s.key].join('\n').toLowerCase();
  const known = new Set(earlier.map(id));
  const added = changes
    .filter((c) => !known.has(id(c)))
    .map((c) => ({ file: c.file, section: c.section, key: c.key, values: c.now }));
  return [...earlier, ...added];
}

/** @returns {Html} the list of presets, the active one marked, with Switch back when there is a switch */
function presetChoicesHtml() {
  const rec = switchRecord();
  const active = activePreset();
  const presets = savedPresets();
  const rows = presets.map(
    (p, i) =>
      html`<tr><td class="nm">${p.name}</td><td class="help">${p.settings.length} settings</td><td class="a">${active?.name === p.name ? html`<span class="tag uns">active</span>` : html`<button type="button" class="btn small" data-switch="${i}">Switch to it</button>`}</td></tr>`,
  );
  const list = presets.length
    ? html`<table class="bk"><tbody>${rows}</tbody></table>`
    : html`<div class="help">No presets yet. Save one on the Presets page (in the menu).</div>`;
  const back = rec
    ? html`<div class="note mt-12">${active ? html`This server runs on the preset <b>${rec.preset}</b>.` : html`This server was switched to <b>${rec.preset}</b>; some of its settings have changed since.`} <button type="button" class="btn small" id="switchBack">Switch back to the settings from before</button></div>`
    : '';
  return html`${list}${back}<div class="askb"><button type="button" class="btn" id="switchClose">Close</button></div>`;
}

/**
 * The changes table and the buttons for PLAN.
 * @param {PlannedSwitch} plan
 * @returns {Html}
 */
function confirmHtml(plan) {
  const back = html`<button type="button" class="btn" id="switchCancel">Back</button>`;
  if (!plan.changes.length)
    return html`<h3>${plan.title}</h3><div class="note">Nothing to change: this server already has these settings.</div><div class="askb">${back}</div>`;
  const rows = plan.changes.map(
    (c) =>
      html`<tr><td>${settingLabel(c.key)}<div class="help">${c.file === 'G' ? 'GameUserSettings.ini' : 'Game.ini'} · ${c.key}</div></td><td>${valuesHtml(c.now)}</td><td>${valuesHtml(c.after)}</td></tr>`,
  );
  const running = serverIsRunning();
  const when = running
    ? 'The running server keeps its current settings until it restarts.'
    : 'They apply when the server next starts.';
  return html`<h3>${plan.title}</h3>
    <div class="help mb-8">${plan.changes.length} setting${plan.changes.length === 1 ? '' : 's'} change and are saved straight away (the old files are backed up first). ${when}</div>
    <div class="reviewb"><table class="bk"><thead><tr><th class="w">Setting</th><th>Now</th><th>After</th></tr></thead><tbody>${rows}</tbody></table></div>
    <div class="askb">${back}${running ? html`<button type="button" class="btn" id="switchRestart">Switch and restart now</button>` : ''}<button type="button" class="btn primary" id="switchGo">Switch</button></div>`;
}

/** Show the list of presets in the dialog. */
function showChoices() {
  setHtml($must('#presetSwitchBody'), presetChoicesHtml());
  $must('#switchClose').onclick = () => switchDialog().close();
  const back = $('#switchBack');
  if (back) back.onclick = () => askAbout(switchBackPlan());
  const presets = savedPresets();
  for (const b of $$('#presetSwitchBody [data-switch]'))
    b.onclick = () => askAbout(switchToPlan(presets[Number(b.dataset.switch)]));
}

/**
 * Show PLAN's changes in the dialog and wait for Switch, Switch and restart now, or Back.
 * @param {PlannedSwitch} plan
 */
function askAbout(plan) {
  setHtml($must('#presetSwitchBody'), confirmHtml(plan));
  $must('#switchCancel').onclick = showChoices;
  const go = $('#switchGo');
  if (go) go.onclick = () => carryOut(plan, false);
  const restart = $('#switchRestart');
  if (restart) restart.onclick = () => carryOut(plan, true);
  (go ?? $must('#switchCancel')).focus();
}

/**
 * The switch to preset P.
 * @param {Preset} p
 * @returns {PlannedSwitch}
 */
function switchToPlan(p) {
  const sid = openServerId();
  return {
    title: `Switch to ${p.name}?`,
    changes: presetChanges(openIniFiles(), p.settings),
    remember: async (changes) => {
      const previous = settingsToSwitchBack(switchRecord()?.previous ?? [], changes);
      takePresetsAnswer(await apiPut(apiPath('servers', sid, 'active-preset'), { preset: p.name, previous }));
    },
  };
}

/** @returns {PlannedSwitch} the switch back to the settings from before the first switch */
function switchBackPlan() {
  const sid = openServerId();
  return {
    title: 'Switch back to the settings from before?',
    changes: presetChanges(openIniFiles(), switchRecord()?.previous ?? []),
    remember: async () => takePresetsAnswer(await apiPost(apiPath('servers', sid, 'active-preset', 'clear'), {})),
  };
}

/**
 * Make PLAN's changes and save them; then remember the switch, and restart if asked. When the save doesn't
 * happen (refused or cancelled), the editor goes back to the settings as they were.
 * @param {PlannedSwitch} plan
 * @param {boolean} restart
 */
async function carryOut(plan, restart) {
  switchDialog().close();
  const files = openIniFiles();
  const before = { G: files.G?.lines.slice(), M: files.M?.lines.slice() };
  applyChanges(files, plan.changes);
  if (!(await saveFilesToServer(changedFiles()))) {
    if (files.G && before.G) files.G.lines = before.G;
    if (files.M && before.M) files.M.lines = before.M;
    updateSaveButton();
    return;
  }
  try {
    await plan.remember(plan.changes);
  } catch (err) {
    toast("Saved, but the manager couldn't remember the switch: " + errorMessage(err), true);
  }
  updatePresetButton();
  if (restart) await runServerAction('restart');
}

/** Open the dialog: fetch the presets afresh (another browser may have changed them), then list them. */
export async function openPresetSwitch() {
  if (changedFiles().length) {
    toast('Save or undo your changes first, then switch presets.', true);
    return;
  }
  try {
    takePresetsAnswer(await apiGet(apiPath('presets')));
  } catch (err) {
    toast("Couldn't load the presets: " + errorMessage(err), true);
    return;
  }
  updatePresetButton();
  showChoices();
  switchDialog().showModal();
}

/** Wire the header button. Called once by startup.js. */
export function initPresetSwitch() {
  $must('#btnPreset').onclick = openPresetSwitch;
  onFilesChanged(() => {
    if (state.mode === 'api' && state.server) updatePresetButton();
  });
}
