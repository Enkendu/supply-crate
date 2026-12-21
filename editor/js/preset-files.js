/* ---------- presets as files: a saved preset written to a .json file to share, and a file read back in. The
   manager checks an imported preset exactly as one saved on the Presets page, and drops what is never copied
   (passwords, ports, the server name ...) again. ---------- */

import { downloadText } from './components.js';
/** @import { PresetSetting } from './presets.js' */

/** What a preset file says it is, so a different JSON file isn't taken for one. */
export const PRESET_FILE_KIND = 'supply-crate-preset';

/**
 * A preset as read from a file, before the manager checks it.
 * @typedef {object} PresetFromFile
 * @property {string} name
 * @property {string} source
 * @property {PresetSetting[]} settings
 */

/**
 * The text of a preset file.
 * @param {{ name: string, source: string, saved: number, settings: PresetSetting[] }} p
 * @returns {string}
 */
export function presetFileText(p) {
  const { name, source, saved, settings } = p;
  return JSON.stringify({ kind: PRESET_FILE_KIND, version: 1, name, source, saved, settings }, null, 1) + '\n';
}

/**
 * A file name for preset NAME: "preset-" and the name's letters and digits.
 * @param {string} name
 * @returns {string}
 */
export function presetFileName(name) {
  const words = name.toLowerCase().match(/[a-z0-9]+/g) ?? [];
  return `preset-${words.join('-') || 'unnamed'}.json`;
}

/**
 * Read a preset file. Only its shape is checked here; the manager checks each setting when it is saved.
 * @param {string} text
 * @returns {PresetFromFile}
 * @throws {Error} with a message for people when it isn't a preset file
 */
export function presetFromFile(text) {
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Error("This file isn't a preset file (it isn't JSON).");
  }
  if (!data || typeof data !== 'object' || data.kind !== PRESET_FILE_KIND)
    throw new Error("This file isn't a Supply Crate preset file.");
  if (typeof data.name !== 'string' || !data.name.trim()) throw new Error('The preset in this file has no name.');
  if (!Array.isArray(data.settings)) throw new Error('The preset in this file has no settings.');
  return { name: data.name, source: typeof data.source === 'string' ? data.source : '', settings: data.settings };
}

/**
 * Download preset P as a file.
 * @param {{ name: string, source: string, saved: number, settings: PresetSetting[] }} p
 */
export function downloadPreset(p) {
  downloadText(presetFileName(p.name), presetFileText(p), 'application/json');
}
