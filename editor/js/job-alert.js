/* ---------- a short sound, and a browser notification when the tab is in the background, when a job ends ---------- */

/** The sound player, made while the person clicks (browsers only play sound a page was allowed to make). */
const jobAlert = { audio: /** @type {AudioContext | null} */ (null) };

/** A job was just started by a click: get the sound and (once) the permission for notifications ready. */
export function getJobAlertReady() {
  try {
    jobAlert.audio ??= new AudioContext();
    jobAlert.audio.resume();
  } catch {
    // no sound in this browser
  }
  if (typeof Notification !== 'undefined' && Notification.permission === 'default')
    Notification.requestPermission().catch(() => {});
}
/**
 * Two short tones: rising when the job worked, falling when it failed.
 * @param {boolean} ok
 */
function playJobSound(ok) {
  const ctx = jobAlert.audio;
  if (!ctx) return;
  const tones = ok ? [660, 880] : [440, 330];
  tones.forEach((hz, i) => {
    const osc = ctx.createOscillator(),
      gain = ctx.createGain(),
      at = ctx.currentTime + i * 0.18;
    osc.frequency.value = hz;
    gain.gain.setValueAtTime(0.0001, at);
    gain.gain.exponentialRampToValueAtTime(0.2, at + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.16);
    osc.connect(gain).connect(ctx.destination);
    osc.start(at);
    osc.stop(at + 0.17);
  });
}
/**
 * A job this page started has ended: play the sound, and show a notification while the tab is in the background.
 * @param {string} text  e.g. "Restart finished."
 * @param {boolean} ok
 */
export function alertJobFinished(text, ok) {
  playJobSound(ok);
  if (!document.hidden || typeof Notification === 'undefined' || Notification.permission !== 'granted') return;
  try {
    new Notification('Supply Crate', { body: text, tag: 'supply-crate-job' });
  } catch {
    // some browsers only show notifications from a service worker
  }
}
