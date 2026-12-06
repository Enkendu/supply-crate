// Tests for editor/js/html.js, the safe-HTML helper. Run with: npm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../../editor/js/html.js', import.meta.url), 'utf8');
const page = vm.createContext({});
vm.runInContext(`${source}\nthis.api = { SafeHtml, html, raw, joinHtml, setHtml, htmlValue };`, page);
const { SafeHtml, html, raw, joinHtml, setHtml, htmlValue } = page.api;

test('html`` escapes every value', () => {
  assert.equal(html`<b>${'<i>&"\''}</b>`.text, '<b>&lt;i&gt;&amp;&quot;&#39;</b>');
});

test('html`` keeps nested html`` and raw() as they are', () => {
  assert.equal(html`<p>${html`<b>${'a&b'}</b>`}${raw('<br>')}</p>`.text, '<p><b>a&amp;b</b><br></p>');
});

test('null and undefined become empty, numbers become text', () => {
  assert.equal(html`${null}|${undefined}|${0}|${1.5}`.text, '||0|1.5');
});

test('a list is joined without a separator, each item escaped', () => {
  assert.equal(html`${['<', html`<i></i>`]}`.text, '&lt;<i></i>');
});

test('joinHtml escapes items and separator', () => {
  assert.equal(joinHtml(['a<', html`<b>x</b>`], ' & ').text, 'a&lt; &amp; <b>x</b>');
  assert.equal(joinHtml([], ', ').text, '');
});

test('raw() turns null into empty text', () => {
  assert.equal(raw(null).text, '');
  assert.ok(raw('x') instanceof SafeHtml);
});

test('SafeHtml prints as its text', () => {
  assert.equal(`${html`<b>${'x'}</b>`}`, '<b>x</b>');
  assert.equal(htmlValue(html`<i></i>`), '<i></i>');
});

test('setHtml sets innerHTML, or another property', () => {
  const el = {};
  setHtml(el, html`<b>${'<'}</b>`);
  assert.equal(el.innerHTML, '<b>&lt;</b>');
  setHtml(el, html`<p></p>`, 'outerHTML');
  assert.equal(el.outerHTML, '<p></p>');
});

test('setHtml refuses a plain string', () => {
  assert.throws(() => setHtml({}, '<b>x</b>'), { name: 'TypeError' });
});
