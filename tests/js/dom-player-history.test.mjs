// Player history on Players & console: players seen, the daily peak chart, joins and leaves.
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';
import { NOW } from '../browser/fake-manager.mjs';

test('Player history: players newest first with playtime, a chart of daily peaks, the joins and leaves', async (t) => {
  const page = await openEditorPage({ views: t }); // the page's clock says the fake manager's NOW
  try {
    await page.open('Players & console');
    const body = page.$('#phBody');
    const rows = [...body.querySelectorAll('tbody tr')].map((r) => r.textContent);
    assert.equal(rows.length, 2);
    assert.match(rows[0], /^Made-up Rex online/);
    assert.match(rows[0], /3 h 5 min$/);
    assert.match(rows[1], /Made-up Dodo.*9 min$/);
    const bars = [...body.querySelectorAll('.peak-bar')];
    assert.equal(bars.length, 14);
    assert.deepEqual(
      bars.map((b) => b.getAttribute('height')).filter((h) => h !== '0'),
      ['60', '30'],
    );
    assert.match(body.querySelector('svg').getAttribute('aria-label'), /last 14 days/);
    assert.match(body.textContent, /highest: 2/);
    assert.match(body.querySelector('details summary').textContent, /Recent joins and leaves \(2\)/);
    assert.match(body.querySelector('pre').textContent, /joined {2}Made-up Rex/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});

test('Player history: none yet, a failed load, and Show all for a long list', async () => {
  const many = Array.from({ length: 25 }, (_, i) => ({
    id: `00020000000001${String(i).padStart(2, '0')}`,
    name: `Made-up ${i}`,
    first: NOW - 600,
    last: NOW - i * 60,
    playtime: 30,
    online: false,
  }));
  let answer = { players: [], events: [], peaks: [] };
  const page = await openEditorPage({ answers: { 'GET servers/test-island/player-history': () => answer } });
  try {
    await page.open('Players & console');
    assert.match(page.$('#phBody').textContent, /No players seen yet/);
    answer = { players: many, events: [], peaks: [] };
    await page.click('#phReload');
    assert.equal(page.$('#phBody').querySelectorAll('tbody tr').length, 20);
    assert.match(page.$('#phBody').textContent, /under a minute/);
    await page.click('#phAll');
    assert.equal(page.$('#phBody').querySelectorAll('tbody tr').length, 25);
    answer = { status: 500, body: { error: 'Made-up failure' } };
    await page.click('#phReload');
    assert.match(page.$('#phBody').textContent, /Couldn’t read the player history: Made-up failure/);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
