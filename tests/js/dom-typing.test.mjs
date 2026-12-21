// Typing works in every text box: no key handler may cancel an ordinary key press (a handler such as
// `el.onkeydown = (e) => e.key === 'Enter' && save()` returns false for every other key, which cancels it).
// Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

/** The text boxes on the open page whose ordinary key presses are cancelled. */
function blockedBoxes(page) {
  const boxes = page.document.querySelectorAll('#main input[type="text"], #main input:not([type]), #main textarea');
  const blocked = [];
  for (const box of boxes) {
    const press = new page.window.KeyboardEvent('keydown', { key: 'a', bubbles: true, cancelable: true });
    box.dispatchEvent(press);
    if (press.defaultPrevented) blocked.push(box.id || box.getAttribute('aria-label') || box.outerHTML);
  }
  return { count: boxes.length, blocked };
}

for (const name of ['Presets', 'Players & console', 'Schedules', 'Discord bot', 'Mods', 'New server']) {
  test(`${name}: a key typed in a text box isn't cancelled`, async () => {
    const page = await openEditorPage();
    try {
      await page.open(name);
      const { count, blocked } = blockedBoxes(page);
      assert.ok(count > 0, 'the page has text boxes');
      assert.deepEqual(blocked, []);
    } finally {
      await page.close();
    }
  });
}
