// Helper for the JavaScript tests that drive the whole page: editor/index.html in jsdom, with every editor/js
// module run as its own file (so coverage counts it) against the browser test's fake manager. jsdom has no layout,
// so these tests check what the page does and shows; the browser test checks how it looks and its accessibility.
import { readFileSync } from 'node:fs';
import { JSDOM } from 'jsdom';
import { NOW as FAKE_NOW, startFakeManager } from '../browser/fake-manager.mjs';
import { pageModules, runEditorCode } from './editor-source.mjs';
import { lineDiff } from './view-diff.mjs';

const INDEX = new URL('../../editor/index.html', import.meta.url);
// The page shows times in the test's time zone; with views recorded its clock also stands still (at FAKE_NOW).
process.env.TZ = 'UTC';
const FAKE_NOW_MS = FAKE_NOW * 1000;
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
  // The log streams the page opens, newest last: a test plays the server's side with onopen/onmessage/onerror.
  w.logStreams = [];
  w.EventSource = class EventSource {
    constructor(url) {
      this.url = url;
      this.closed = false;
      w.logStreams.push(this);
    }
    close() {
      this.closed = true;
    }
  };
  Object.defineProperty(w.navigator, 'clipboard', { value: { writeText: async () => {} } });
  w.URL.createObjectURL = () => 'blob:made-up';
  w.URL.revokeObjectURL = () => {};
}

/**
 * What the page shows: the message at the bottom, an open question, #main's HTML one tag per line, and the changes
 * shown before saving when they are open.
 */
function viewText(doc) {
  const ask = doc.querySelector('#ask');
  return [
    `header: ${headerText(doc)}`,
    `menu: ${menuText(doc)}`,
    `toast: ${doc.querySelector('#toast').textContent}`,
    `question: ${ask.open ? doc.querySelector('#askText').textContent : ''}`,
    doc.querySelector('#main').innerHTML.replace(/>\s*</g, '>\n<'),
    ...(doc.querySelector('#review').open
      ? ['review:', doc.querySelector('#reviewBody').innerHTML.replace(/>\s*</g, '>\n<')]
      : []),
  ].join('\n');
}
/** The header as a person sees it: where they are, the server chosen, and each shown control (and if it's off). */
function headerText(doc) {
  // the controls straight in the header and in its button groups, in page order
  const shown = [...doc.querySelectorAll('header > :not([hidden], .hgroup), header > .hgroup > :not([hidden])')].filter(
    (el) => el.tagName !== 'H1',
  );
  return shown
    .map((el) => {
      const text = el.tagName === 'SELECT' ? `[${el.value}]` : el.textContent.trim();
      return el.disabled ? `${text} (off)` : text;
    })
    .filter(Boolean)
    .join(' | ');
}
/**
 * The menu in one line: each heading and page; the open page is marked with *. A page's badge (a count) is left
 * out: some fill in when a background request ends, which makes the view depend on timing.
 */
function menuText(doc) {
  return [...doc.querySelectorAll('#nav > *')]
    .map((el) => {
      const text = (el.querySelector(':scope > span') ?? el).textContent.replace(/\s+/g, ' ').trim();
      return el.getAttribute('aria-current') ? `*${text}*` : text;
    })
    .join(' | ');
}
// Saved as the text itself, not as a JavaScript string, so the .snapshot file reads like the page.
const VIEW_SERIALIZER = { serializers: [(text) => text] };
// How many of the test's latest views a new view is compared with when it is saved as differences.
const VIEWS_BACK = 8;

/**
 * A view as it is saved: the whole view, or, when shorter, its differences (view-diff.mjs) from the opening page
 * (OPENING) or from one of the test's earlier views (EARLIER, oldest first: "view 1" is the test's first), or that
 * it is the same as one of them. Either way every view is saved exactly, so a change to any of them is noticed.
 */
function savedView(view, opening, earlier) {
  let best = view;
  const compare = (label, text) => {
    const diff = lineDiff(text, view);
    const saved = diff ? `${label}, changed:\n${diff}` : `${label}, unchanged)`;
    if (saved.length < best.length) best = saved;
  };
  if (opening !== undefined) compare('(the opening page', opening);
  earlier.forEach((text, i) => {
    if (i >= earlier.length - VIEWS_BACK) compare(`(view ${i + 1}`, text);
  });
  return best;
}

/** The opening page's view (once per test file): what most page tests' views are saved as differences from. */
let openingView;
async function theOpeningView() {
  if (openingView === undefined) {
    const page = await openEditorPage({ views: true, opening: false });
    openingView = viewText(page.document);
    await page.close();
  }
  return openingView;
}

/**
 * Make the page repeatable: its clock (Date.now() and new Date()) always says NOW (milliseconds since 1970), its
 * random numbers (crypto.getRandomValues) are the same on every run, and its repeating timers wait for the test.
 */
function makeRepeatable(context, now) {
  context.__now = now;
  // Timers that repeat (status refreshes every few seconds) run only when the test calls page.runRepeatingTimers().
  context.repeatingTimers = new Map();
  let nextTimer = 1;
  context.setInterval = (fn, ms) => {
    context.repeatingTimers.set(nextTimer, { fn, ms });
    return nextTimer++;
  };
  context.clearInterval = (id) => context.repeatingTimers.delete(id);
  runEditorCode(context, [
    `window.Date = class FixedDate extends Date {
       constructor(...args) { if (args.length) super(...args); else super(__now); }
       static now() { return __now; }
     };
     let __seed = 1;
     crypto.getRandomValues = (array) => {
       for (let i = 0; i < array.length; i++) array[i] = __seed = (Math.imul(__seed, 1103515245) + 12345) >>> 0;
       return array;
     };`,
  ]);
}

/**
 * Open the page, with the fake manager (api true; ANSWERS as for startFakeManager) or without one (as when the file
 * is opened from disk), wait until it has asked for what it needs, and return helpers. Every error the page throws
 * goes into errors. Call close().
 *
 * With VIEWS (a test's context, `t`), every view the page shows after an action (#main, the message at the bottom
 * and an open question) is compared with the one saved in the test file's .snapshot file, so a change to anything
 * a page shows is noticed; the page's clock then stands still, its random numbers repeat, and its repeating timers
 * run only on page.runRepeatingTimers(). page.viewsTo(t) moves the views to another test
 * (VIEWS true: a page shared by several tests, which each call viewsTo). STORAGE (key: value) is in the page's
 * localStorage before it starts, as if saved on an earlier visit. Views are saved as differences from the opening
 * page unless OPENING is false (dom-snapshots.test.mjs saves the opening page itself, whole).
 */
export async function openEditorPage({ api = true, answers = {}, views, storage = {}, opening = true } = {}) {
  const opened = views && opening ? await theOpeningView() : undefined;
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
  let answering = 0; // requests the page has made that have no answer yet
  w.fetch = async (url, options) => {
    answering++;
    try {
      return await fetch(new URL(url, fake.url), options);
    } finally {
      answering--;
    }
  };
  w.AbortController = AbortController;
  addMissingBrowserParts(w);
  for (const [key, value] of Object.entries(storage)) w.localStorage.setItem(key, value);
  if (views) makeRepeatable(dom.getInternalVMContext(), FAKE_NOW_MS);
  let viewsTest = views === true ? undefined : views;
  let lastView = '';
  let earlier = []; // the views saved in this test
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
    /** Wait until every request has its answer, no new one came for a moment, and timers of 0 ms have run. */
    async settle() {
      let seen = -1;
      while (seen !== fake.requests.length || answering) {
        seen = fake.requests.length;
        await new Promise((r) => setTimeout(r, 40));
      }
      page.recordView();
    },
    /** Compare the view with the saved one if views are recorded and it changed since the last. */
    recordView() {
      if (!viewsTest) return;
      const view = viewText(w.document);
      if (view === lastView) return;
      lastView = view;
      viewsTest.assert.snapshot(savedView(view, opened, earlier), VIEW_SERIALIZER);
      earlier.push(view);
    },
    /** With views: the intervals (ms) of the page's repeating timers. */
    repeatingTimers: () => [...w.repeatingTimers.values()].map((r) => r.ms).sort((a, b) => a - b),
    /** With views: run each repeating timer once, as if its time had come, then settle. */
    async runRepeatingTimers() {
      for (const { fn } of [...w.repeatingTimers.values()]) fn();
      await page.settle();
    },
    /** Record the views from now on in test T (a test's context). */
    viewsTo(t) {
      viewsTest = t;
      lastView = '';
      earlier = [];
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
