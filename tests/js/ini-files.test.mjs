// Tests for editor/js/ini-files.js: INI files and server.env, edited line by line. Run with: npm test
import assert from 'node:assert/strict';
import { test } from 'node:test';
import vm from 'node:vm';
import { editorSource } from './editor-source.mjs';

const page = vm.createContext({});
vm.runInContext(`${editorSource('ini-files.js')}\nthis.api = { IniFile, EnvFile };`, page);
const { IniFile, EnvFile } = page.api;

const GUS = `; made by hand
[ServerSettings]
DifficultyOffset=1.000000
; a comment in the section
ServerPassword=secret

[SessionSettings]
SessionName=Test server
`;

test('a file reads back as it was, with a line end at the end', () => {
  assert.equal(new IniFile(GUS).text(), GUS);
  assert.equal(new IniFile('[A]\nx=1').text(), '[A]\nx=1\n');
});

test('a byte order mark and Windows line ends are dropped', () => {
  const f = new IniFile('﻿[A]\r\nx=1\r\n');
  assert.equal(f.text(), '[A]\nx=1\n');
  assert.equal(f.dirty(), false);
});

test('values are found by section and key, in any case', () => {
  const f = new IniFile(GUS);
  assert.equal(f.get('serversettings', 'difficultyoffset'), '1.000000');
  assert.equal(f.get('SessionSettings', 'SessionName'), 'Test server');
  assert.equal(f.get('ServerSettings', 'SessionName'), undefined);
  assert.equal(f.get('Missing', 'x'), undefined);
  assert.deepEqual([...f.sections()], ['ServerSettings', 'SessionSettings']);
  assert.deepEqual(JSON.parse(JSON.stringify(f.entries('ServerSettings'))), [
    ['DifficultyOffset', '1.000000'],
    ['ServerPassword', 'secret'],
  ]);
});

test('set changes the line in place and keeps comments and order', () => {
  const f = new IniFile(GUS);
  f.set('ServerSettings', 'difficultyoffset', '5.000000');
  assert.equal(f.text(), GUS.replace('DifficultyOffset=1.000000', 'DifficultyOffset=5.000000'));
  assert.equal(f.dirty(), true);
});

test('set adds a missing key after the last line of its section, and a missing section at the end', () => {
  const f = new IniFile(GUS);
  f.set('ServerSettings', 'MaxPlayers', 10);
  f.set('MessageOfTheDay', 'Message', 'Hi');
  assert.equal(
    f.text(),
    GUS.replace('ServerPassword=secret\n', 'ServerPassword=secret\nMaxPlayers=10\n') +
      '\n[MessageOfTheDay]\nMessage=Hi\n',
  );
});

test('set keeps one line when a key is listed twice; remove drops every line', () => {
  const f = new IniFile('[A]\nx=1\ny=2\nX=3\n');
  f.set('A', 'x', '9');
  assert.equal(f.text(), '[A]\nx=9\ny=2\n');
  f.remove('A', 'y');
  assert.equal(f.text(), '[A]\nx=9\n');
});

test('getAll and setAll handle list keys', () => {
  const f = new IniFile('[A]\nL=1\nk=v\nL=2\n');
  assert.deepEqual([...f.getAll('A', 'l')], ['1', '2']);
  f.setAll('A', 'L', ['1', '5']);
  assert.equal(f.text(), '[A]\nL=1\nk=v\nL=5\n', 'same count: changed in place');
  f.setAll('A', 'L', ['7']);
  assert.equal(f.text(), '[A]\nL=7\nk=v\n', 'other count: written where the first one was');
  f.setAll('A', 'L', []);
  assert.equal(f.text(), '[A]\nk=v\n');
  f.setAll('B', 'L', ['1', '2']);
  assert.equal(f.text(), '[A]\nk=v\n\n[B]\nL=1\nL=2\n');
  f.setAll('C', 'L', []);
  assert.equal(f.text(), '[A]\nk=v\n\n[B]\nL=1\nL=2\n', 'no empty section is added');
});

test('comment, blank and section lines are not key=value lines', () => {
  assert.equal(IniFile.kv('; x=1'), null);
  assert.equal(IniFile.kv('# x=1'), null);
  assert.equal(IniFile.kv('[x=1]'), null);
  assert.equal(IniFile.kv('   '), null);
  assert.equal(IniFile.kv('novalue'), null);
  assert.deepEqual([...IniFile.kv(' a = b=c ')], ['a', 'b=c']);
});

test('server.env: values are read as written and set in place or added', () => {
  const f = new EnvFile('# server\nSESSION_NAME=Test\nexport ADMIN_PASSWORD="a b"\r\n');
  assert.equal(f.get('SESSION_NAME'), 'Test');
  assert.equal(f.get('ADMIN_PASSWORD'), '"a b"');
  assert.equal(f.get('MAX_PLAYERS'), undefined);
  assert.equal(f.dirty(), false);
  f.set('SESSION_NAME', 'Other');
  f.set('MAX_PLAYERS', '10');
  assert.equal(f.text(), '# server\nSESSION_NAME=Other\nexport ADMIN_PASSWORD="a b"\nMAX_PLAYERS=10\n');
  assert.equal(f.dirty(), true);
});
