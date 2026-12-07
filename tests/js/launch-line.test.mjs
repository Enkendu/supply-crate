// Tests for what the Launch line page and its warnings show (editor/js/launch-line.js), with a made-up answer as
// the manager sends it. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { loadPage } from './editor-source.mjs';

const LINE = {
  text: 'TheIsland?listen?Port=7777 -NoBattlEye',
  args: ['TheIsland?listen?Port=7777', '-NoBattlEye', 'My Server'],
};
/** The launch answer: a running server in the new save format, one pending change and one danger. */
function launch(extra = {}) {
  return {
    state: 'running',
    world: { exists: true, file: 'TheIsland.ark', format: 'new', version: 11, time: 1_800_000_000 },
    checks: [
      { level: 'danger', id: 'newsave-missing', text: 'The world needs -newsaveformat.' },
      { level: 'info', text: 'All ports are free.' },
    ],
    running: { ...LINE, parsed: parsed() },
    logged: null,
    next: { ...LINE, parsed: parsed() },
    pending: [
      { what: '-NoBattlEye', from: null, to: '-NoBattlEye' },
      { what: '?MaxPlayers', from: '10', to: null },
    ],
    flags: { '-nobattleye': 'BattlEye off' },
    ...extra,
  };
}
function parsed() {
  return {
    map: 'TheIsland',
    query: [
      ['listen', null],
      ['Port', '7777'],
      ['ServerPassword', ''],
      ['Unknown', 'x'],
    ],
    opts: ['-NoBattlEye', '-ActiveEvent=Summer', '-newsaveformat'],
  };
}
function open(data, env = 'ARK_EXTRA_OPTS=-newsaveformat\n') {
  const { run } = loadPage();
  run(`state.mode = 'api'; state.server = 'srv1'; state.env = new EnvFile(${JSON.stringify(env)});`);
  run(`launchLineState.data = ${JSON.stringify(data)}; launchLineState.err = null;`);
  return run;
}

test('the page shows the save format, the checks, the lines and what changes at the next restart', () => {
  const run = open(launch());
  const page = String(run('launchPageHtml()'));
  assert.match(page, /<b>TheIsland\.ark<\/b><span class="chip new">New save format · v11<\/span>/);
  assert.match(page, /<span class="chip run">Running<\/span>/);
  assert.match(page, /<div class="note bad">The world needs -newsaveformat\.<\/div>/);
  assert.match(page, /<div class="note ">All ports are free\.<\/div>/);
  assert.match(page, /<h2>Running now<\/h2>/);
  assert.match(page, /<span class="o">-NoBattlEye<\/span> <span class="u">&quot;My Server&quot;<\/span>/);
  assert.match(page, /<span class="help">—<\/span>.*<span class="add">-NoBattlEye<\/span>/s);
  assert.match(page, /<span class="del">10<\/span>.*<span class="help">removed<\/span>/s);
  assert.match(page, /What’s in the running line/);
  assert.match(
    page,
    /<td class="k">\?listen<\/td><td class="v"><span class="help">\(on\)<\/span><\/td><td class="help">Accept players/,
  );
  assert.match(page, /\?ServerPassword<\/td><td class="v"><span class="help">\(empty\)<\/span>/);
  assert.match(page, /\?Unknown<\/td><td class="v">x<\/td><td class="help"><\/td>/);
  assert.match(
    page,
    /-NoBattlEye<\/td><td class="v"><span class="help">\(on\)<\/span><\/td><td class="help">BattlEye off/,
  );
  assert.match(page, /-ActiveEvent<\/td><td class="v">Summer<\/td>/);
  assert.equal(
    String(run('launchLineNavBadge()')),
    '<span class="n bad" title="Problem: open Launch line">⚠ check</span>',
  );
});

test('a stopped server shows its last logged line, a classic or unknown world, or no world yet', () => {
  const logged = { ...LINE, time: 1_800_000_000, file: 'ShooterGame.log', newer: 2, parsed: parsed() };
  let run = open(
    launch({
      state: 'exited',
      running: null,
      logged,
      pending: [],
      checks: [],
      world: { exists: true, file: 'TheIsland.ark', format: 'classic', version: 9, time: 1 },
    }),
  );
  let page = String(run('launchPageHtml()'));
  assert.match(page, /<span class="chip">Classic save format · v9<\/span>/);
  assert.match(page, /<span class="chip off">Stopped<\/span>/);
  assert.match(page, /<h2>Last logged<\/h2>/);
  assert.match(page, /The server is stopped\. This is the newest command line/);
  assert.match(page, / 2 newer logs don’t have it/);
  assert.match(page, /What’s in the next line/);
  assert.doesNotMatch(page, /Changes at the next restart/);
  assert.equal(String(run('launchLineNavBadge()')), '');

  run = open(
    launch({
      running: null,
      logged: { ...logged, newer: 1 },
      checks: [],
      world: { exists: true, file: 'X.ark', format: '', version: 7, time: 1 },
    }),
  );
  page = String(run('launchPageHtml()'));
  assert.match(page, /Unknown format · v7/);
  assert.match(page, /The game process isn’t up yet, so this is/);
  assert.match(page, / 1 newer log doesn’t have it/);
  assert.match(String(run('launchLineNavBadge()')), /restart to apply/);

  run = open(launch({ running: null, logged: null, world: { exists: false, file: 'New.ark' } }));
  page = String(run('launchPageHtml()'));
  assert.match(page, /<b>No saved world yet<\/b><span class="help">New\.ark appears after the first save/);
  assert.doesNotMatch(page, /<h2>(Last logged|Running now)/);
});

test('the page says when the launch line is loading or could not be read', () => {
  const { run } = loadPage();
  assert.match(String(run('launchPageHtml()')), /Reading the launch line…/);
  assert.equal(String(run('launchLineNavBadge()')), '');
  run(`launchLineState.err = 'no answer';`);
  assert.match(String(run('launchPageHtml()')), /Couldn’t load the launch line: no answer/);
  assert.match(String(run('launchPageHtml()')), /id="llReload">Try again/);
});

test('Administration warns about -newsaveformat while the options are edited', () => {
  const w = (format) => launch({ world: { exists: true, file: 'W.ark', format, version: 11 } });
  let run = open(w('new'), 'ARK_EXTRA_OPTS=-NoBattlEye\n');
  assert.match(String(run('launchLineLiveNote()')), /W\.ark needs -newsaveformat/);
  assert.match(String(run('launchLineAdminNotes()')), /The world needs -newsaveformat\. <a href="#" data-golaunch>/);
  run = open(w('new'));
  assert.equal(String(run('launchLineLiveNote()')), '');
  assert.equal(String(run('launchLineAdminNotes()')), '<div id="llAdmin"></div>');
  run = open(w('classic'));
  assert.match(String(run('launchLineLiveNote()')), /-newsaveformat converts this world/);
  run = open(w('classic'), 'ARK_EXTRA_OPTS=\n');
  assert.equal(String(run('launchLineLiveNote()')), '');
  run = open(launch({ world: { exists: false } }));
  assert.equal(String(run('launchLineLiveNote()')), '');
});

test('opening another server forgets the last one’s launch line', () => {
  const run = open(launch());
  run(`launchLineState.srv = 'srv1'; forgetLaunchLineOfOtherServer('srv1');`);
  assert.notEqual(run('launchLineState.data'), null);
  run(`forgetLaunchLineOfOtherServer('srv2');`);
  assert.equal(run('launchLineState.data'), null);
  assert.equal(run('launchLineState.srv'), 'srv2');
});
