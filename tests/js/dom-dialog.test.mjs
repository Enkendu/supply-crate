// The page's own question dialog (editor/js/dialog.js) in jsdom: yes/no questions, a line of text, the warning
// minutes, text to copy, and questions waiting their turn. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { openEditorPage } from './dom-page.mjs';

test('the question dialog: buttons, text box, focus, Enter, and one question at a time', async (t) => {
  const page = await openEditorPage({ views: t });
  const ask = (code) => page.window.eval(`(async () => ${code})()`);
  const el = (id) => page.$(`#${id}`);
  try {
    const yes = ask("askToConfirm('Go on?', { ok: 'Go', cancel: 'Stay' })");
    await page.settle();
    assert.equal(page.question(), 'Go on?');
    assert.equal(el('askInput').hidden, true);
    assert.equal(el('askCancel').hidden, false);
    assert.deepEqual([el('askOk').textContent, el('askCancel').textContent], ['Go', 'Stay']);
    assert.equal(page.document.activeElement, el('askOk'));
    await page.answer(true);
    assert.equal(await yes, true);

    const plain = ask("askToConfirm('Plain?')");
    await page.settle();
    assert.deepEqual([el('askOk').textContent, el('askCancel').textContent], ['OK', 'Cancel']);
    await page.answer(false);
    assert.equal(await plain, false);

    const text = ask("askForText('Name?', 'old name')");
    const second = ask("askForText('Second?')");
    await page.settle();
    assert.equal(page.question(), 'Name?');
    assert.equal(el('askInput').hidden, false);
    assert.equal(el('askInput').readOnly, false);
    assert.equal(el('askInput').value, 'old name');
    assert.equal(page.document.activeElement, el('askInput'));
    assert.deepEqual([el('askInput').selectionStart, el('askInput').selectionEnd], [0, 8]);
    el('askInput').value = 'new name';
    await page.press('#askInput', 'a');
    assert.equal(page.question(), 'Name?');
    await page.press('#askInput', 'Enter');
    assert.equal(await text, 'new name');
    assert.equal(page.question(), 'Second?');
    assert.equal(el('askInput').value, '');
    await page.answer(false);
    assert.equal(await second, null);

    for (const [typed, minutes] of [
      ['7', 7],
      ['-3', 0],
      ['soon', 0],
      [null, null],
    ]) {
      const warn = ask('askWarnMinutes()');
      await page.settle();
      assert.match(page.question(), /Warn players how many minutes/);
      assert.equal(el('askInput').value, '5');
      if (typed === null) await page.answer(false);
      else await page.answer(true, typed);
      assert.equal(await warn, minutes);
    }

    const copy = ask("showTextToCopy('Copy this:', 'some text')");
    await page.settle();
    assert.equal(el('askInput').readOnly, true);
    assert.equal(el('askInput').value, 'some text');
    assert.equal(el('askCancel').hidden, true);
    assert.equal(el('askCancel').textContent, '');
    assert.equal(el('askOk').textContent, 'Close');
    await page.answer(true);
    assert.equal(await copy, undefined);
    assert.deepEqual(page.errors, []);
  } finally {
    await page.close();
  }
});
