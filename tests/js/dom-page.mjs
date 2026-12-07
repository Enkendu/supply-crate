// Helper for the JavaScript tests that drive the whole page: editor/index.html in jsdom, with every editor/js
// module run as its own file (so coverage counts it) against the browser test's fake manager. jsdom has no layout,
// so these tests check what the page does and shows; the browser test checks how it looks and its accessibility.
import { readFileSync } from 'node:fs';
import { JSDOM } from 'jsdom';
import { startFakeManager } from '../browser/fake-manager.mjs';
import { pageModules, runEditorCode } from './editor-source.mjs';

const INDEX = new URL('../../editor/index.html', import.meta.url);
// Every page opened, kept to the end: node reads the coverage when the tests end, and a page whose scripts were
// garbage collected by then would count as never run.
const OPENED = [];

/** Fill in what jsdom doesn't have: scrolling, the dialog element's methods, the log stream, the clipboard. */
function addMissingBrowserParts(w) {
  w.HTMLElement.prototype.scrollIntoView = function scrollIntoView() {};
  const dialog = w.HTMLDialogElement.prototype;
  if (!dialog.showModal) {
    dialog.showModal = function showModal() {
      this.open = true;
    };
    dialog.close = function close(value) {
      if (value !== undefined) this.returnValue = value;
      this.open = false;
      this.dispatchEvent(new w.Event('close'));
    };
  }
  w.EventSource = class EventSource {
    close() {}
  };
  Object.defineProperty(w.navigator, 'clipboard', { value: { writeText: async () => {} } });
  w.URL.createObjectURL = () => 'blob:made-up';
  w.URL.revokeObjectURL = () => {};
}

/**
 * Open the page, with the fake manager (api true; ANSWERS as for startFakeManager) or without one (as when the file
 * is opened from disk), wait until it has asked for what it needs, and return helpers. Every error the page throws goes into errors. Call close().
 */
export async function openEditorPage({ api = true, answers = {} } = {}) {
  const fake = await startFakeManager({ api, answers });
  const dom = new JSDOM(readFileSync(INDEX, 'utf8'), {
    url: fake.url,
    runScripts: 'outside-only',
    pretendToBeVisual: true,
  });
  OPENED.push(dom);
  const w = dom.window;
  const errors = [];
  w.addEventListener('error', (e) => errors.push(e.message));
  w.addEventListener('unhandledrejection', (e) => errors.push(String(e.reason)));
  w.fetch = (url, options) => fetch(new URL(url, fake.url), options);
  w.AbortController = AbortController;
  addMissingBrowserParts(w);
  try {
    runEditorCode(dom.getInternalVMContext(), pageModules({ withStartup: true }));
  } catch (err) {
    w.close();
    await fake.close();
    throw err;
  }
  const page = {
    window: w,
    document: w.document,
    fake,
    errors,
    /** The first element matching SELECTOR (fails when there is none). */
    $(selector) {
      const el = w.document.querySelector(selector);
      if (!el) throw new Error(`nothing matches ${selector}`);
      return el;
    },
    /** Wait until the page has made no new request for a moment and its timers of 0 ms have run. */
    async settle() {
      let seen = -1;
      while (seen !== fake.requests.length) {
        seen = fake.requests.length;
        await new Promise((r) => setTimeout(r, 40));
      }
    },
    /** Click SELECTOR and settle. */
    async click(selector) {
      page.$(selector).click();
      await page.settle();
    },
    /** Type TEXT into the field SELECTOR (input and change events), then settle. */
    async type(selector, text) {
      const el = page.$(selector);
      el.value = text;
      el.dispatchEvent(new w.Event('input', { bubbles: true }));
      el.dispatchEvent(new w.Event('change', { bubbles: true }));
      await page.settle();
    },
    /** Press KEY in SELECTOR (keydown), then settle. */
    async press(selector, key) {
      page.$(selector).dispatchEvent(new w.KeyboardEvent('keydown', { key, bubbles: true }));
      await page.settle();
    },
    /** Open page NAME from the menu. */
    async open(name) {
      await page.click(`#nav a[data-cat="${name}"]`);
    },
    /** Answer the open dialog with OK (true) or Cancel (false), typing TEXT in its box first if given. */
    async answer(ok, text) {
      if (!page.$('#ask').open) throw new Error('no question is open');
      if (text !== undefined) page.$('#askInput').value = text;
      await page.click(ok ? '#askOk' : '#askCancel');
    },
    /** The open question's text ('' when none is open). */
    question: () => (w.document.querySelector('#ask').open ? w.document.querySelector('#askText').textContent : ''),
    /** Pick FILES ([name, text] pairs) with "Open files…", as if chosen in the browser's file picker. */
    async openFiles(files) {
      const input = page.$('#filePick');
      const picked = files.map(([name, text]) => new w.File([text], name));
      Object.defineProperty(input, 'files', { value: picked, configurable: true });
      input.dispatchEvent(new w.Event('change'));
      await page.settle();
    },
    /** The message at the bottom of the page. */
    toast: () => w.document.querySelector('#toast').textContent,
    /** The text of #main. */
    text: () => w.document.querySelector('#main').textContent,
    /** The pages in the menu, in order. */
    menu: () => [...w.document.querySelectorAll('#nav a[data-cat]')].map((a) => a.dataset.cat),
    async close() {
      w.close();
      await fake.close();
    },
  };
  await page.settle();
  return page;
}
