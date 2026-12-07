/* ---------- the page's own dialog, in place of the browser's confirm() and prompt(): a modal <dialog> that
   matches the page, works with the keyboard (Enter = OK, Escape = Cancel) and is read out by screen readers.
   One question at a time: a second one waits until the first is answered. ---------- */

import { $, $must } from './state.js';

/** The questions asked so far, in order: each new one starts when the one before is answered. */
let queue = Promise.resolve();

/**
 * @typedef {object} Question
 * @property {string} message What to ask; line breaks are kept.
 * @property {string | null} value The text box's starting text, or null for no text box.
 * @property {boolean} readOnly The text is there to copy, not to change.
 * @property {string} ok The OK button's label.
 * @property {string | null} cancel The Cancel button's label, or null for no Cancel button.
 */

/**
 * Show one question and wait for the answer.
 * @param {Question} q
 * @returns {Promise<{ ok: boolean, text: string }>}
 */
function ask(q) {
  const show = () =>
    new Promise((resolve) => {
      const dialog = /** @type {HTMLDialogElement} */ (/** @type {unknown} */ ($('#ask')));
      const input = $must('#askInput'),
        okButton = $must('#askOk'),
        cancelButton = $must('#askCancel');
      $must('#askText').textContent = q.message;
      input.hidden = q.value === null;
      input.readOnly = q.readOnly;
      input.value = q.value ?? '';
      okButton.textContent = q.ok;
      cancelButton.hidden = q.cancel === null;
      cancelButton.textContent = q.cancel ?? '';
      okButton.onclick = () => dialog.close('ok');
      cancelButton.onclick = () => dialog.close('cancel');
      input.onkeydown = (e) => {
        if (e.key !== 'Enter') return;
        e.preventDefault();
        dialog.close('ok');
      };
      dialog.onclose = () => resolve({ ok: dialog.returnValue === 'ok', text: input.value });
      dialog.returnValue = '';
      dialog.showModal();
      if (q.value === null) okButton.focus();
      else {
        input.focus();
        input.select();
      }
    });
  const answer = queue.then(show);
  queue = answer.then(() => undefined);
  return answer;
}

/**
 * Ask a yes/no question (the page's confirm()). Escape answers Cancel.
 * @param {string} message
 * @param {{ ok?: string, cancel?: string }} [labels] The two buttons' labels, OK and Cancel unless given.
 * @returns {Promise<boolean>} true for OK
 */
export async function askToConfirm(message, { ok = 'OK', cancel = 'Cancel' } = {}) {
  return (await ask({ message, value: null, readOnly: false, ok, cancel })).ok;
}

/**
 * Ask for a line of text (the page's prompt()). Enter answers OK, Escape Cancel.
 * @param {string} message
 * @param {string} [value] The text box's starting text.
 * @returns {Promise<string | null>} the text, or null for Cancel
 */
export async function askForText(message, value = '') {
  const a = await ask({ message, value, readOnly: false, ok: 'OK', cancel: 'Cancel' });
  return a.ok ? a.text : null;
}

/**
 * Ask how many minutes of in-game warning players get before the server stops.
 * @returns {Promise<number | null>} whole minutes (0 or more), or null for Cancel
 */
export async function askWarnMinutes() {
  const w = await askForText('Warn players how many minutes before shutting down? (0 = no warning)', '5');
  return w === null ? null : Math.max(0, parseInt(w, 10) || 0);
}

/**
 * Show text to copy by hand, selected (where the clipboard can't be used).
 * @param {string} message
 * @param {string} text
 * @returns {Promise<void>}
 */
export async function showTextToCopy(message, text) {
  await ask({ message, value: text, readOnly: true, ok: 'Close', cancel: null });
}
