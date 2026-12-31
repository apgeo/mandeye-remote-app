import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { BUILT_IN, changed, described, messageName } from './soundTypes.ts';

const folder = new URL('../modules/scanner-link/android/src/main/', import.meta.url);

test('every message and built-in sound has a name here', () => {
  const { messages } = JSON.parse(readFileSync(new URL('assets/sounds/messages.json', folder), 'utf8'));
  for (const code of Object.keys(messages)) assert.notEqual(messageName(code), code);
  const kotlin = readFileSync(new URL('java/io/github/apgeo/scannerlink/SoundSettings.kt', folder), 'utf8');
  const names = /BUILT_IN = listOf\((.*?)\)/.exec(kotlin)![1].match(/\w+/g)!;
  assert.deepEqual(Object.keys(BUILT_IN).sort(), names.sort());
  assert.equal(messageName('of_a_newer_scanner'), 'of_a_newer_scanner');
});

test('a change keeps the others, and null takes one back', () => {
  const one = changed('{"voice":false}', 'groups', 'lidar', { how: 'sound' });
  const two = changed(changed(one, 'groups', 'lidar', { sound: 'horn' }), 'messages', 'hot', { how: 'silent' });
  assert.deepEqual(JSON.parse(two), { voice: false, groups: { lidar: { how: 'sound', sound: 'horn' } }, messages: { hot: { how: 'silent' } } });
  assert.deepEqual(JSON.parse(changed(two, 'messages', 'hot', null)).messages, {});
  assert.deepEqual(JSON.parse(changed('', 'messages', 'hot', null)), { messages: {} });
});

test('in one line', () => {
  const x = { how: null, sound: null, title: null };
  assert.equal(described(x), 'as its group');
  assert.equal(described({ ...x, how: 'silent', sound: 'horn' }), 'silent');
  assert.equal(described({ ...x, how: 'spoken', sound: 'horn' }), 'Horn, then spoken');
  assert.equal(described({ ...x, how: 'spoken' }), 'sound of its group, then spoken');
  assert.equal(described({ ...x, how: 'sound', sound: 'phone', title: 'Argon' }), 'Argon');
  assert.equal(described({ ...x, sound: 'own' }), 'own recording');
});
