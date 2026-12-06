/* ---------- safe HTML: html`<b>${value}</b>` escapes every value; raw() marks trusted HTML ---------- */

class SafeHtml {
  constructor(text) {
    this.text = text;
  }
  toString() {
    return this.text;
  }
}
const HTML_ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
/** A value as HTML: html`` stays as it is, a list is joined, null and undefined are empty, anything else escaped. */
function htmlValue(value) {
  if (value instanceof SafeHtml) return value.text;
  if (Array.isArray(value)) return value.map(htmlValue).join('');
  return String(value ?? '').replace(/[&<>"']/g, (c) => HTML_ESCAPES[c]);
}
/** Tag for template literals: the fixed parts are trusted, every ${value} is escaped (see htmlValue). */
export function html(strings, ...values) {
  let out = strings[0];
  values.forEach((v, i) => (out += htmlValue(v) + strings[i + 1]));
  return new SafeHtml(out);
}
/** Mark HTML as trusted, e.g. markup from the editor's own constants. Never pass it text from a file or server. */
export const raw = (text) => new SafeHtml(String(text ?? ''));
/** Join a list of values with a separator, each escaped unless it is html`` already. */
export const joinHtml = (items, separator) => raw(items.map(htmlValue).join(htmlValue(separator)));
/** The only way the page sets HTML: el.innerHTML (or outerHTML) from html``; a plain string is a mistake. */
export function setHtml(el, content, property = 'innerHTML') {
  if (!(content instanceof SafeHtml)) throw new TypeError('setHtml needs html`...`: it escapes every value');
  el[property] = content.text;
}
