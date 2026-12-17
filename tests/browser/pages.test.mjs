// Browser test: opens the built page against a fake manager, and with files from this PC, visits every page in the
// menu and fails on any error in the console or anything axe-core finds against WCAG 2.1 AA. Needs Firefox or
// Chrome/Chromium (found on its own, or set SUPPLY_CRATE_TEST_BROWSER to its program); without one the test is
// skipped. Run with: npm run test:browser
import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { after, before, test } from 'node:test';
import puppeteer from 'puppeteer-core';
import { FIXTURE_FILES, startFakeManager } from './fake-manager.mjs';

// axe-core's source: run in the page by the test driver, which the page's security policy doesn't apply to.
const AXE = readFileSync(createRequire(import.meta.url).resolve('axe-core/axe.min.js'), 'utf8');
/** The WCAG 2.1 A and AA rules of axe-core. */
const WCAG_AA = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];

const CANDIDATES = [
  '/usr/lib/firefox/firefox',
  '/usr/bin/firefox',
  '/usr/bin/google-chrome',
  '/usr/bin/google-chrome-stable',
  '/usr/bin/chromium',
  '/usr/bin/chromium-browser',
];
const BROWSER = process.env.SUPPLY_CRATE_TEST_BROWSER || CANDIDATES.find((p) => existsSync(p));
const skip = BROWSER ? false : 'no Firefox or Chrome found (set SUPPLY_CRATE_TEST_BROWSER)';

let browser;
before(async () => {
  if (skip) return;
  const executablePath = realpathSync(BROWSER);
  browser = await puppeteer.launch({
    browser: /firefox/i.test(executablePath) ? 'firefox' : 'chrome',
    executablePath,
    headless: true,
    args: /firefox/i.test(executablePath) ? [] : ['--no-sandbox'],
  });
});
after(() => browser?.close());

/** A new page that collects every script error and console error into errors. */
async function openPage(url, errors) {
  const page = await browser.newPage();
  await page.setViewport({ width: 1400, height: 900 });
  // Anything the Content-Security-Policy blocks counts as an error.
  await page.evaluateOnNewDocument(() =>
    document.addEventListener('securitypolicyviolation', (e) =>
      console.error(`blocked by the security policy: ${e.violatedDirective} ${e.blockedURI}`),
    ),
  );
  page.on('pageerror', (err) => errors.push(`page error: ${err.message}`));
  page.on('console', (msg) => {
    if (msg.type() === 'error') errors.push(`console: ${msg.text()}`);
  });
  await page.goto(url);
  await page.evaluate(AXE);
  return page;
}

/** What axe-core finds against WCAG 2.1 AA on the page as it is now: "rule: element (help)" lines. */
async function accessibilityProblems(page) {
  return page.evaluate(async (tags) => {
    const r = await window.axe.run(document, { runOnly: { type: 'tag', values: tags } });
    return r.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(' ')} (${v.help})`));
  }, WCAG_AA);
}

/** Elements with the hidden attribute that are shown all the same (a class's display wins): "hidden: …" lines. */
async function hiddenButShown(page) {
  return page.evaluate(() =>
    [...document.querySelectorAll('[hidden]')]
      .filter((e) => getComputedStyle(e).display !== 'none')
      .map((e) => `hidden: ${e.tagName.toLowerCase()}${e.id ? '#' + e.id : ''}.${[...e.classList].join('.')} is shown`),
  );
}

/** Wait until the fake manager has had no new request for a moment (the page has what it asked for). */
async function settle(fake, page) {
  let seen = -1;
  while (seen !== fake.requests.length) {
    seen = fake.requests.length;
    await new Promise((r) => setTimeout(r, 250));
  }
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => r())));
}

/** Each problem once (the first page it was seen on), as the header and menu repeat on every page. */
function firstOfEach(problems) {
  const seen = new Map();
  for (const p of problems) {
    const [page, ...rest] = p.split(': ');
    const key = rest.join(': ');
    if (!seen.has(key)) seen.set(key, page);
  }
  return [...seen].map(([key, page]) => `${page}: ${key}`);
}

/** Click the element (CSS selector), wait for the page's dialog to open and return its question. */
async function openDialogWith(page, selector) {
  await page.evaluate((sel) => document.querySelector(sel).click(), selector);
  await page.waitForFunction(() => document.querySelector('#ask').open);
  return page.evaluate(() => document.querySelector('#askText').textContent);
}

/** The Crafting costs page names the mods it read (and those not downloaded yet) and finds a mod's item. */
async function checkModItems(page, fake) {
  await page.evaluate(() => document.querySelector('#nav a[data-cat="Crafting costs"]').click());
  await settle(fake, page);
  const text = await page.evaluate(() => document.querySelector('#main').textContent);
  assert.ok(
    text.includes('game files and its mod (') && text.includes('Mods read: TestMod.'),
    'the mods read are not named',
  );
  assert.ok(text.includes('hasn’t downloaded them: Mod 222222'), 'the mod not downloaded yet is not named');
  await page.evaluate(() => document.querySelector('#crAdd').click());
  await page.waitForSelector('#crPick');
  await page.type('#crPick', 'stairs');
  await page.waitForFunction(() => document.querySelector('#main').textContent.includes('Test Stairs'));
  const chip = await page.evaluate(() => [...document.querySelectorAll('#main .chip')].map((c) => c.textContent));
  assert.ok(chip.includes('TestMod'), "the mod's item is not labelled with the mod");
}

/** Wait until the page's dialog has closed. */
async function dialogClosed(page) {
  await page.waitForFunction(() => !document.querySelector('#ask').open);
}

/**
 * Click every page in the menu, in menu order (the menu can change on the way); returns the pages shown. Adds what
 * axe-core finds on each page to problems.
 */
async function visitEveryPage(page, fake, problems) {
  const shown = [];
  for (;;) {
    const next = await page.evaluate(
      (done) =>
        [...document.querySelectorAll('#nav a[data-cat]')].map((a) => a.dataset.cat).find((c) => !done.includes(c)),
      shown,
    );
    if (!next) return shown;
    shown.push(next);
    await page.evaluate((cat) => document.querySelector(`#nav a[data-cat="${CSS.escape(cat)}"]`).click(), next);
    await settle(fake, page);
    const main = await page.evaluate(() => document.querySelector('#main').textContent.trim().length);
    assert.ok(main > 0, `${next}: the page is empty`);
    for (const p of await accessibilityProblems(page)) problems.push(`${next}: ${p}`);
    for (const p of await hiddenButShown(page)) problems.push(`${next}: ${p}`);
  }
}

/** Clusters: a new cluster shows its file changes first, then is saved, and the list shows it. */
async function checkClustersPage(page, fake, problems) {
  await page.evaluate(() => document.querySelector('#nav a[data-cat="Clusters"]').click());
  await settle(fake, page);
  await page.evaluate(() => document.querySelector('#clNew').click());
  await settle(fake, page);
  for (const p of await accessibilityProblems(page)) problems.push(`New cluster: ${p}`);
  await page.evaluate(() => {
    document.querySelector('#clName').value = 'MadeUp';
    for (const c of document.querySelectorAll('[data-clmember]')) c.click();
    document.querySelector('#clShow').click();
  });
  await page.waitForFunction(() => document.querySelector('#review').open);
  const added = await page.evaluate(() =>
    [...document.querySelectorAll('#reviewBody tr.add')].map((r) => r.textContent),
  );
  assert.ok(
    added.some((l) => l.includes('CLUSTER_ID=MadeUp')),
    `no CLUSTER_ID line: ${added}`,
  );
  assert.ok(!fake.requests.includes('POST /api/clusters/apply'), 'applied before Save');
  await page.evaluate(() => document.querySelector('#reviewSave').click());
  await settle(fake, page);
  const [, body] = fake.bodies.find(([r]) => r === 'POST /api/clusters/apply');
  const sent = JSON.parse(body);
  assert.deepEqual(sent.members.sort(), ['test-center', 'test-island']);
  assert.equal(sent.seen['test-island/server.env'], 'SESSION_NAME=Test Island\n');
  const listed = await page.evaluate(() => document.querySelector('#main tbody').textContent);
  assert.ok(listed.includes('MadeUp') && listed.includes('Test Center'), `the cluster is not listed: ${listed}`);
  assert.ok(
    (await page.evaluate(() => document.querySelector('#toast').textContent)).includes('Restart Test Island'),
    'no restart hint for the running server',
  );
}

/** Save first shows the changes, line by line: Back writes nothing, Save writes the file. */
async function checkReviewBeforeSaving(page, fake, problems) {
  await page.evaluate(() => document.querySelector('#save').click());
  await page.waitForFunction(() => document.querySelector('#review').open);
  for (const p of await accessibilityProblems(page)) problems.push(`Changes to save: ${p}`);
  const lines = await page.evaluate(() =>
    [...document.querySelectorAll('#reviewBody tr.del, #reviewBody tr.add')].map(
      (r) => r.className + ' ' + r.textContent,
    ),
  );
  assert.ok(
    lines.some((l) => /^add .*XPMultiplier=2/.test(l)),
    `the added line is not shown: ${lines}`,
  );
  await page.evaluate(() => document.querySelector('#reviewBack').click());
  await page.waitForFunction(() => !document.querySelector('#review').open);
  await settle(fake, page);
  assert.ok(!fake.requests.some((r) => r.startsWith('PUT /api/servers/')), 'Back to editing wrote the files');
  await page.evaluate(() => document.querySelector('#save').click());
  await page.waitForFunction(() => document.querySelector('#review').open);
  await page.evaluate(() => document.querySelector('#reviewSave').click());
  await settle(fake, page);
  assert.ok(fake.requests.includes('PUT /api/servers/test-island/files'), 'Save in the dialog did not save');
  assert.ok(await page.evaluate(() => document.querySelector('#save').disabled), 'still unsaved after saving');
}

/** Presets: a preset's changes (an unchanged setting left out), untick one, apply; save a preset without passwords. */
async function checkPresetsPage(page, fake, problems) {
  await page.evaluate(() => document.querySelector('#nav a[data-cat="Presets"]').click());
  await settle(fake, page);
  await page.evaluate(() => document.querySelector('[data-psshow="0"]').click());
  await settle(fake, page);
  for (const p of await accessibilityProblems(page)) problems.push(`Presets changes: ${p}`);
  const rows = await page.evaluate(() => [...document.querySelectorAll('#main tbody tr')].map((r) => r.textContent));
  assert.equal(rows.length, 2, `DifficultyOffset 1.0 = 1.000000 is no change: ${rows}`);
  await page.evaluate(() => {
    const box = document.querySelector('[data-pstick="0"]');
    box.click();
  });
  assert.equal(await page.evaluate(() => document.querySelector('#psApply').textContent), 'Apply 1 change');
  await page.evaluate(() => document.querySelector('#psApply').click());
  await settle(fake, page);
  assert.ok(!(await page.evaluate(() => document.querySelector('#save').disabled)), 'the change is not unsaved');
  assert.ok(!fake.requests.some((r) => r.startsWith('PUT /api/servers/')), 'applying wrote the files');
  await checkReviewBeforeSaving(page, fake, problems);
  await page.evaluate(() => {
    document.querySelector('#psName').value = 'Saved';
    document.querySelector('#psSave').click();
  });
  await settle(fake, page);
  const [, body] = fake.bodies.find(([r]) => r === 'PUT /api/presets');
  const sent = JSON.parse(body);
  assert.equal(sent.name, 'Saved');
  assert.ok(
    sent.settings.some((x) => x.key === 'XPMultiplier' && x.values[0] === '2'),
    'the applied change is in the new preset',
  );
  assert.ok(!body.includes('adminpass'), 'the admin password was sent');
  assert.ok(!sent.settings.some((x) => /^(SessionName|ServerPassword)$/.test(x.key)), 'the name or password was sent');
}

test('every page opens without errors through the manager', { skip }, async () => {
  const fake = await startFakeManager();
  const errors = [],
    problems = [];
  try {
    const page = await openPage(fake.url, errors);
    await page.waitForSelector('#nav a[data-cat="Players & console"]');
    await settle(fake, page);
    const shown = await visitEveryPage(page, fake, problems);
    for (const name of ['Administration', 'Players & console', 'Backups', 'Launch line', 'Mods', 'Schedules'])
      assert.ok(shown.includes(name), `${name} was not in the menu`);
    for (const name of ['Discord bot', 'New server', 'Crafting costs', 'Stack sizes', 'Engrams', 'Dino spawns'])
      assert.ok(shown.includes(name), `${name} was not in the menu`);
    assert.ok(shown.length >= 25, `only ${shown.length} pages`);

    await page.evaluate(() => document.querySelector('#btnLog').click());
    await page.waitForFunction(() => document.querySelector('#logBody').textContent.includes('Server started'));

    // A crash event carries the end of the server log, folded away under the event.
    await page.evaluate(() => document.querySelector('#nav a[data-cat="Schedules"]').click());
    await settle(fake, page);
    assert.ok(
      await page.evaluate(() =>
        [...document.querySelectorAll('#main details pre')].some((x) => x.textContent.includes('made-up crash')),
      ),
      'the crash event has no log lines',
    );

    // The page's own dialog in place of confirm(): Escape answers Cancel, OK goes ahead.
    await page.evaluate(() => document.querySelector('#nav a[data-cat="New server"]').click());
    await settle(fake, page);
    assert.equal(await openDialogWith(page, '#nwReset'), 'Clear the form and start over?');
    for (const p of await accessibilityProblems(page)) problems.push(`dialog: ${p}`);
    let seen = fake.requests.length;
    await page.keyboard.press('Escape');
    await dialogClosed(page);
    await settle(fake, page);
    assert.ok(!fake.requests.slice(seen).includes('GET /api/new-server'), 'Cancel cleared the form');
    await openDialogWith(page, '#nwReset');
    seen = fake.requests.length;
    await page.evaluate(() => document.querySelector('#askOk').click());
    await dialogClosed(page);
    await settle(fake, page);
    assert.ok(fake.requests.slice(seen).includes('GET /api/new-server'), 'OK did not clear the form');

    await checkModItems(page, fake);
    await checkPresetsPage(page, fake, problems);
    await checkClustersPage(page, fake, problems);
    await page.close();
  } finally {
    await fake.close();
  }
  assert.deepEqual(errors, []);
  assert.deepEqual(fake.missing, [], 'requests the fake manager has no answer for');
  assert.deepEqual(firstOfEach(problems), []);
});

test('every page opens without errors with files from this PC', { skip }, async () => {
  const fake = await startFakeManager({ api: false });
  const dir = mkdtempSync(join(tmpdir(), 'supply-crate-test-'));
  const errors = [],
    problems = [];
  try {
    const files = [
      ['GameUserSettings.ini', FIXTURE_FILES.GUS],
      ['Game.ini', FIXTURE_FILES.GAME],
      ['server.env', FIXTURE_FILES.ENV],
    ].map(([name, text]) => {
      writeFileSync(join(dir, name), text);
      return join(dir, name);
    });
    const page = await openPage(fake.url, errors);
    await settle(fake, page);
    const pick = await page.waitForSelector('#filePick');
    await pick.uploadFile(...files);
    await page.waitForFunction(() => document.querySelector('#where').textContent.includes('download mode'));
    const shown = await visitEveryPage(page, fake, problems);
    assert.ok(shown.includes('Raw files') && shown.includes('Administration'), shown.join(', '));
    assert.ok(!shown.includes('Players & console'), 'server pages need the manager');

    // The page's own dialog in place of prompt(): Enter answers OK with the text, Escape Cancel.
    await page.evaluate(() => document.querySelector('#nav a[data-cat="Administration"]').click());
    const modIds = () => page.evaluate(() => [...document.querySelectorAll('[data-mod]')].map((i) => i.value));
    const before = await modIds();
    assert.equal(await openDialogWith(page, '[data-modadd]'), 'Steam Workshop mod ID');
    for (const p of await accessibilityProblems(page)) problems.push(`dialog: ${p}`);
    await page.keyboard.press('Escape');
    await dialogClosed(page);
    assert.deepEqual(await modIds(), before);
    await openDialogWith(page, '[data-modadd]');
    await page.keyboard.type('333333333');
    await page.keyboard.press('Enter');
    await dialogClosed(page);
    await page.waitForFunction((n) => document.querySelectorAll('[data-mod]').length > n, {}, before.length);
    assert.deepEqual(await modIds(), [...before, '333333333']);
    await page.close();
  } finally {
    await fake.close();
    rmSync(dir, { recursive: true, force: true });
  }
  // A page opened without a manager first asks for one; the browser reports that answer (404) as an error.
  assert.deepEqual(
    errors.filter((e) => !/404|Not Found/i.test(e)),
    [],
  );
  assert.deepEqual(firstOfEach(problems), []);
});

/** Whether the element (CSS selector) takes up room on the page. */
async function isShown(page, selector) {
  return page.evaluate((sel) => {
    const el = document.querySelector(sel);
    return Boolean(el) && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  }, selector);
}

/** The page whose menu entry is marked open. */
async function openPageName(page) {
  return page.evaluate(() => document.querySelector('#nav a[aria-current]')?.dataset.cat);
}

/** On a phone: the menu row reaches a settings page, and Menu opens the whole menu and closes when a page is picked. */
async function checkPhoneMenu(page, fake) {
  assert.ok(await isShown(page, '#nav'), 'the menu is hidden on a phone');
  const headerHeight = await page.evaluate(() => document.querySelector('header').getBoundingClientRect().height);
  assert.ok(headerHeight < 60, `the header is ${headerHeight}px high: more than one row`);
  await page.click('#nav a[data-cat="Taming & Breeding"]');
  await settle(fake, page);
  assert.equal(await openPageName(page), 'Taming & Breeding');
  assert.ok(await isShown(page, '#main .row'), 'the settings page shows no settings');
  await page.click('#phoneMenu');
  assert.ok(await isShown(page, '#nav h3'), 'Menu does not show the whole menu');
  assert.equal(await page.evaluate(() => document.querySelector('#phoneMenu').getAttribute('aria-expanded')), 'true');
  await page.click('#nav a[data-cat="Structures"]');
  await settle(fake, page);
  assert.equal(await openPageName(page), 'Structures');
  assert.ok(!(await isShown(page, '#nav h3')), 'the whole menu stayed open after picking a page');
}

/** On a phone: each bottom-bar button is shown, on and clicked like the header button it copies. */
async function checkPhoneBar(page, fake) {
  const states = () =>
    page.evaluate(() =>
      [...document.querySelectorAll('#phoneBar [data-same-as]')].map((b) => {
        const source = document.getElementById(b.dataset.sameAs);
        return [b.dataset.sameAs, b.hidden === source.hidden && b.disabled === source.disabled];
      }),
    );
  for (const [id, same] of await states()) assert.ok(same, `the bottom bar's copy of #${id} is not like it`);
  await page.click('#phoneBar [data-same-as="btnPlayers"]');
  await settle(fake, page);
  assert.equal(await openPageName(page), 'Players & console');
  await page.click('#phoneBar [data-same-as="btnLog"]');
  await page.waitForFunction(() => !document.querySelector('#logPanel').hidden);
  await page.evaluate(() => document.querySelector('#logClose').click());
  await page.click('#phoneBar [data-same-as="btnRestart"]');
  await page.waitForFunction(() => document.querySelector('#ask').open);
  await page.keyboard.press('Escape');
  await dialogClosed(page);
  // a change turns Save on in the header and in the bottom bar; it saves like the header's Save
  await page.click('#nav a[data-cat="Taming & Breeding"]');
  await settle(fake, page);
  await page.evaluate(() => {
    const n = document.querySelector('#main input[type=number]');
    n.value = '3';
    n.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await page.waitForFunction(() => !document.querySelector('#phoneBar [data-same-as="save"]').disabled);
  for (const [id, same] of await states()) assert.ok(same, `the bottom bar's copy of #${id} is not like it`);
}

test('on a phone: one header row, the menu as a row and in full, and the bottom bar', { skip }, async () => {
  const fake = await startFakeManager();
  const errors = [],
    problems = [];
  try {
    const page = await openPage(fake.url, errors);
    await page.setViewport({ width: 390, height: 844 });
    await page.waitForSelector('#nav a[data-cat="Players & console"]');
    await settle(fake, page);
    for (const id of ['#viewButtons', '#powerButtons']) assert.ok(!(await isShown(page, id)), `${id} shows`);
    assert.ok(await isShown(page, '#phoneBar'), 'no bottom bar');
    await checkPhoneMenu(page, fake);
    await checkPhoneBar(page, fake);
    const shown = await visitEveryPage(page, fake, problems);
    assert.ok(shown.length >= 25, `only ${shown.length} pages`);
    await page.close();
  } finally {
    await fake.close();
  }
  assert.deepEqual(errors, []);
  assert.deepEqual(firstOfEach(problems), []);
});
