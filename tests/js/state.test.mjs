// Tests for the settings helpers in editor/js/state.js: reading and writing settings in the open files, and
// formatting values. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import vm from 'node:vm';
import { runEditorCode } from './editor-source.mjs';

/** state.js with GameUserSettings.ini text gus and Game.ini text game open. */
function loadState(gus = '[ServerSettings]\n', game = '[/script/shootergame.shootergamemode]\n') {
  const page = vm.createContext({});
  runEditorCode(page, [
    'constants.js',
    'ini-files.js',
    'state.js',
    `state.G = new IniFile(${JSON.stringify(gus)});\nstate.M = new IniFile(${JSON.stringify(game)});`,
    'this.api = { state, readSetting, writeSetting, originalSetting, clearSetting, settingFilesLabel, isTruthy, formatArkFloat, formatNumber, isDefaultValue, labelFromKey, guessSettingType, formatDateTime };',
  ]);
  return page.api;
}
const GUS_SETTING = { k: 'DifficultyOffset', f: 'G', t: 'n', d: '1' };
const BOTH_SETTING = { k: 'MaxTamedDinos', f: 'GM', t: 'i', d: '5000' };
const SESSION_SETTING = { k: 'SessionName', f: 'G:SessionSettings', t: 's', d: '' };

test('a setting is read from its own file and section', () => {
  const s = loadState(
    '[ServerSettings]\nDifficultyOffset=0.5\nMaxTamedDinos=100\n[SessionSettings]\nSessionName=Test\n',
    '[/script/shootergame.shootergamemode]\nMaxTamedDinos=200\n',
  );
  assert.equal(s.readSetting(GUS_SETTING), '0.5');
  assert.equal(s.readSetting(SESSION_SETTING), 'Test');
  assert.equal(s.readSetting(BOTH_SETTING), '200', 'a setting kept in both files is read from Game.ini first');
  assert.equal(s.readSetting({ k: 'Missing', f: 'M' }), undefined);
  assert.equal(s.settingFilesLabel(BOTH_SETTING), 'Game.ini + GameUserSettings.ini');
  assert.equal(s.settingFilesLabel(SESSION_SETTING), 'GameUserSettings.ini');
});

test('writing a setting sets it in every file it is kept in; clearing removes it', () => {
  const s = loadState();
  s.writeSetting(BOTH_SETTING, '300');
  assert.equal(s.state.G.get('ServerSettings', 'MaxTamedDinos'), '300');
  assert.equal(s.state.M.get('/script/shootergame.shootergamemode', 'MaxTamedDinos'), '300');
  s.clearSetting(BOTH_SETTING);
  assert.equal(s.readSetting(BOTH_SETTING), undefined);
});

test('a value written back with the same meaning keeps the text the file had', () => {
  const s = loadState('[ServerSettings]\nDifficultyOffset=1.000000\nbAllowFlyers=true\n');
  s.writeSetting(GUS_SETTING, '1');
  s.writeSetting({ k: 'bAllowFlyers', f: 'G', t: 'b' }, 'True');
  assert.equal(s.state.G.dirty(), false);
  s.writeSetting(GUS_SETTING, '2');
  assert.equal(s.readSetting(GUS_SETTING), '2');
  assert.equal(s.originalSetting(GUS_SETTING), '1.000000');
});

test('values are compared with the default by type', () => {
  const s = loadState();
  assert.equal(s.isDefaultValue(GUS_SETTING, undefined), true);
  assert.equal(s.isDefaultValue(GUS_SETTING, '1.000000'), true);
  assert.equal(s.isDefaultValue(GUS_SETTING, '1.5'), false);
  assert.equal(s.isDefaultValue({ t: 'b', d: 'False' }, 'false'), true);
  assert.equal(s.isDefaultValue({ t: 'b', d: 'False' }, '1'), false);
  assert.equal(s.isDefaultValue({ t: 's', d: '' }, ''), false, 'no default: any value counts as changed');
});

test('values are formatted the way ARK and the page show them', () => {
  const s = loadState();
  assert.equal(s.isTruthy(' TRUE '), true);
  assert.equal(s.isTruthy('1'), true);
  assert.equal(s.isTruthy('yes'), false);
  assert.equal(s.formatArkFloat('1.5'), '1.500000');
  assert.equal(s.formatArkFloat('abc'), 'abc');
  assert.equal(s.formatNumber('1.500000'), '1.5');
  assert.equal(s.formatNumber(0.1 + 0.2), '0.3');
  assert.equal(s.formatNumber('x'), 'x');
});

test('labels and types are made for settings that are not in the catalog', () => {
  const s = loadState();
  assert.equal(s.labelFromKey('bAllowFlyerCarryPvE'), 'Allow Flyer Carry Pv E');
  assert.equal(s.labelFromKey('HUDOpacity_Value'), 'HUD Opacity Value');
  assert.equal(s.guessSettingType('False'), 'b');
  assert.equal(s.guessSettingType('-12'), 'i');
  assert.equal(s.guessSettingType('.5'), 'n');
  assert.equal(s.guessSettingType('1e5'), 's');
});

test('formatDateTime writes a time in seconds as a date and time, the same way on every page', () => {
  const s = loadState();
  const seconds = new Date(2026, 0, 2, 3, 4).getTime() / 1000;
  const want = new Date(seconds * 1000).toLocaleString([], {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
  assert.equal(s.formatDateTime(seconds), want);
  assert.match(want, /2026/);
});
