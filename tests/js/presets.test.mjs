// Tests for editor/js/presets.js: which settings a preset or copy takes, and the changes it makes. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import vm from 'node:vm';
import { editorSource } from './editor-source.mjs';

const CATALOG = [
  { k: 'DifficultyOffset', f: 'G', c: 'Rules', l: 'Difficulty' },
  { k: 'MaxPlayers', f: 'G:/Script/Engine.GameSession', c: 'Administration', l: 'Max players' },
  { k: 'SessionName', f: 'G:SessionSettings', c: 'Administration', l: 'Server name' },
];
const page = vm.createContext({});
vm.runInContext(
  [
    editorSource('constants.js').replace('/*CATALOG*/ []', JSON.stringify(CATALOG)),
    editorSource('ini-files.js'),
    editorSource('html.js'),
    // stubs for what the page part needs
    `const $ = () => null, $$ = () => [], PRESETS_PAGE = 'Presets', state = {}, labelFromKey = (k) => k;
     const registerPage = () => {}, render = () => {}, apiGet = null, apiPath = null, apiPost = null, apiPut = null;
     const askToConfirm = null, changedFiles = () => [], toast = () => {}, updateSaveButton = () => {};`,
    editorSource('presets.js'),
    'this.api = { IniFile, presetSections, isExcluded, settingsOf, presetChanges, applyChanges };',
  ].join('\n'),
  page,
);
const { IniFile, presetSections, isExcluded, settingsOf, presetChanges, applyChanges } = page.api;
const plain = (x) => JSON.parse(JSON.stringify(x));

const RULE = { keys: ['SessionName', 'ServerAdminPassword', 'Port', 'ActiveMods'], sections: ['SessionSettings'] };

const SOURCE_G = `[ServerSettings]
DifficultyOffset=5.0
ServerAdminPassword=secret
SomePassword=x
ActiveMods=123
XPMultiplier=2

[/Script/Engine.GameSession]
MaxPlayers=20

[SessionSettings]
SessionName=Source
Port=7777

[/Script/ShooterGame.ShooterGameUserSettings]
Resolution=1920
`;
const SOURCE_M = `[/Script/ShooterGame.ShooterGameMode]
ConfigOverrideItemCraftingCosts=(a)
ConfigOverrideItemCraftingCosts=(b)
bDisableFriendlyFire=True
`;
const TARGET_G = `; my notes
[ServerSettings]
DifficultyOffset=5.000000
ServerAdminPassword=mine
XPMultiplier=1
ActiveMods=999

[SessionSettings]
SessionName=Target
`;
const TARGET_M = `[/script/shootergame.shootergamemode]
bDisableFriendlyFire=true
ConfigOverrideItemCraftingCosts=(old)
`;

test('the sections taken are those the settings pages show', () => {
  assert.deepEqual(plain(presetSections()), [
    ['G', 'ServerSettings'],
    ['G', '/Script/Engine.GameSession'],
    ['G', 'SessionSettings'],
    ['M', '/script/shootergame.shootergamemode'],
  ]);
});

test('passwords, ports, the session settings and mods are never taken', () => {
  assert.ok(isExcluded(RULE, 'ServerSettings', 'serveradminpassword'));
  assert.ok(isExcluded(RULE, 'ServerSettings', 'AnyOtherPassword'));
  assert.ok(isExcluded(RULE, 'sessionsettings', 'MaxPlayers'));
  assert.ok(!isExcluded(RULE, 'ServerSettings', 'DifficultyOffset'));
  const taken = settingsOf({ G: new IniFile(SOURCE_G), M: new IniFile(SOURCE_M) }, RULE);
  assert.deepEqual(plain(taken), [
    { file: 'G', section: 'ServerSettings', key: 'DifficultyOffset', values: ['5.0'] },
    { file: 'G', section: 'ServerSettings', key: 'XPMultiplier', values: ['2'] },
    { file: 'G', section: '/Script/Engine.GameSession', key: 'MaxPlayers', values: ['20'] },
    {
      file: 'M',
      section: '/script/shootergame.shootergamemode',
      key: 'ConfigOverrideItemCraftingCosts',
      values: ['(a)', '(b)'],
    },
    { file: 'M', section: '/script/shootergame.shootergamemode', key: 'bDisableFriendlyFire', values: ['True'] },
  ]);
});

test('only real differences are changes, and applying them keeps everything else', () => {
  const source = settingsOf({ G: new IniFile(SOURCE_G), M: new IniFile(SOURCE_M) }, RULE);
  const files = { G: new IniFile(TARGET_G), M: new IniFile(TARGET_M) };
  const changes = presetChanges(files, source);
  assert.deepEqual(
    plain(changes).map((c) => [c.key, c.now, c.after]),
    [
      ['XPMultiplier', ['1'], ['2']],
      ['MaxPlayers', [], ['20']],
      ['ConfigOverrideItemCraftingCosts', ['(old)'], ['(a)', '(b)']],
    ],
  );
  applyChanges(files, changes);
  assert.equal(
    files.G.text(),
    `; my notes
[ServerSettings]
DifficultyOffset=5.000000
ServerAdminPassword=mine
XPMultiplier=2
ActiveMods=999

[SessionSettings]
SessionName=Target

[/Script/Engine.GameSession]
MaxPlayers=20
`,
  );
  assert.equal(
    files.M.text(),
    `[/script/shootergame.shootergamemode]
bDisableFriendlyFire=true
ConfigOverrideItemCraftingCosts=(a)
ConfigOverrideItemCraftingCosts=(b)
`,
  );
  assert.deepEqual(plain(presetChanges(files, source)), [], 'applied: nothing left to change');
});
