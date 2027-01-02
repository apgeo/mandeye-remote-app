import assert from 'node:assert/strict';
import { test } from 'node:test';
import { about, above, below, exactSize, iconOf, nameOf, noteOn, opens, type StickEntry, type StickFile } from './stick.ts';

const entry = (name: string, more: Partial<StickEntry> = {}): StickEntry => ({ name, kind: 'file', bytes: 1, changed_at: null, ...more });
const file = (more: Partial<StickFile>): StickFile => ({ path: 'x', bytes: 5, kind: 'text', text: 'hello', picture: null, complete: true, ...more });

test('ways through the folders', () => {
  assert.equal(below('', 'notes'), 'notes');
  assert.equal(below('notes', 'a b'), 'notes/a b');
  assert.equal(above('notes/a b'), 'notes');
  assert.equal(above('notes'), '');
  assert.equal(nameOf('notes/a b'), 'a b');
  assert.equal(nameOf(''), 'USB stick');
});

test('what can be opened', () => {
  assert.deepEqual(['a.txt', 'imu0001.csv', 'status0001.json', 'lidar0001.sn', 'p.JPG', 'noending'].map((n) => opens(entry(n))), Array(6).fill(true));
  assert.deepEqual(['lidar0001.laz', 'x.LAS', 'voice.m4a', 'x.tar.gz'].map((n) => opens(entry(n))), Array(4).fill(false));
  assert.equal(opens(entry('lidar.laz', { kind: 'folder', bytes: null })), true);
  assert.equal(opens(entry('link', { kind: 'other', bytes: null })), false);
  assert.deepEqual([entry('a', { kind: 'folder' }), entry('a.jpeg'), entry('a.txt')].map(iconOf), ['folder', 'picture', 'file']);
});

test('sizes and notes', () => {
  assert.deepEqual([0, 1, 999, 1000, 52_300, 1_840_000, 48e9].map(exactSize), ['0 bytes', '1 byte', '999 bytes', '1.0 kB', '52 kB', '1.8 MB', '48 GB']);
  assert.equal(about(entry('a', { bytes: 0 })), '0 bytes');
  assert.equal(about(entry('a', { kind: 'other', bytes: null })), 'cannot be read');
  assert.equal(noteOn(file({})), null);
  assert.match(noteOn(file({ complete: false }))!, /beginning/);
  assert.match(noteOn(file({ bytes: 0, text: '' }))!, /empty/);
  assert.match(noteOn(file({ kind: 'picture', text: null }))!, /too large/);
  assert.equal(noteOn(file({ kind: 'picture', text: null, picture: 'data:' })), null);
  assert.match(noteOn(file({ kind: 'other', text: null }))!, /neither/);
});
