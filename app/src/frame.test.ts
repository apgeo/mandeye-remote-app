import assert from 'node:assert/strict';
import { test } from 'node:test';
import { type Frame, worthSaying } from './view.ts';

const good = { text: 'Following', tone: 'good' as const };
const poor = { text: 'Poor view', tone: 'warning' as const };
const lost = { text: 'Tracking lost', tone: 'bad' as const };
const wait = { text: 'Connecting', tone: 'quiet' as const };
const all: Frame[] = ['all', 'bare', 'full'];

test('the line above the map', () => {
  assert.deepEqual(all.map((f) => worthSaying(f, good, 'live', true, true)), [good, null, null]);
  assert.deepEqual(all.map((f) => worthSaying(f, poor, 'live', true, true)), [poor, poor, null]);
  assert.deepEqual(all.map((f) => worthSaying(f, lost, 'live', true, true)), [lost, lost, lost]);
  assert.deepEqual(all.map((f) => worthSaying(f, wait, 'connecting', true, false)), [wait, wait, null]); // why the picture is empty
});

test('a lost link is told during a recording, also on the full screen', () => {
  assert.deepEqual(worthSaying('all', wait, 'connecting', false, true), wait);
  for (const f of ['bare', 'full'] as const) assert.match(worthSaying(f, wait, 'connecting', false, true)!.text, /^Link lost/);
  assert.equal(worthSaying('full', wait, 'connecting', false, false), null);
});
