/* ---------- safe HTML: html`<b>${value}</b>` escapes every value; raw() marks trusted HTML ---------- */

/** HTML that is safe to put in the page: made by html``, raw() or joinHtml(). */
class SafeHtml {
  /** @param {string} text */
  constructor(text) {
    this.text = text;
  }
  toString() {
    return this.text;
  }
}
/** @typedef {SafeHtml} Html */
/** @type {Record<string, string>} */
const HTML_ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
/**
 * A value as HTML: html`` stays as it is, a list is joined, null and undefined are empty, anything else escaped.
 * @param {unknown} value
 * @returns {string}
 */
function htmlValue(value) {
  if (value instanceof SafeHtml) return value.text;
  if (Array.isArray(value)) return value.map(htmlValue).join('');
  return String(value ?? '').replace(/[&<>"']/g, (c) => HTML_ESCAPES[c]);
}
/**
 * Tag for template literals: the fixed parts are trusted, every ${value} is escaped (see htmlValue).
 * @param {TemplateStringsArray} strings
 * @param {...unknown} values
 * @returns {Html}
 */
export function html(strings, ...values) {
  let out = strings[0];
  values.forEach((v, i) => (out += htmlValue(v) + strings[i + 1]));
  return new SafeHtml(out);
}
/**
 * Mark HTML as trusted, e.g. markup from the editor's own constants. Never pass it text from a file or server.
 * @param {unknown} text
 * @returns {Html}
 */
export const raw = (text) => new SafeHtml(String(text ?? ''));
/**
 * Join a list of values with a separator, each escaped unless it is html`` already.
 * @param {unknown[]} items
 * @param {unknown} separator
 * @returns {Html}
 */
export const joinHtml = (items, separator) => raw(items.map(htmlValue).join(htmlValue(separator)));
/**
 * The only way the page sets HTML: el.innerHTML (or outerHTML) from html``; a plain string is a mistake.
 * @param {Element} el
 * @param {Html} content
 * @param {'innerHTML' | 'outerHTML'} [property]
 */
export function setHtml(el, content, property = 'innerHTML') {
  if (!(content instanceof SafeHtml)) throw new TypeError('setHtml needs html`...`: it escapes every value');
  el[property] = content.text;
}
