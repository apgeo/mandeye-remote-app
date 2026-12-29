import assert from 'node:assert/strict';
import { test } from 'node:test';
import { odometry } from './odometry.web.ts';
import { KINDS, mapBegan, type OdometryEvent, openAfter, problems, set } from './odometryTypes.ts';

const event = (kind: OdometryEvent['kind'], phase: OdometryEvent['phase'], id = 1): OdometryEvent =>
  ({ id, kind, phase, time: '2026-01-01T00:00:00.000Z', survey: null, elapsed_s: null, x: 0, y: 0, z: 0, value: 0, text: kind, show: true, sound: false, vibrate: false, notify: false });

test('one setting is changed and the others stay', () => {
  const once = set('', ['checks', 'lost', 'sound'], false);
  const twice = JSON.parse(set(once, ['checks', 'weak', 'on'], false));
  assert.deepEqual(twice, { checks: { lost: { sound: false }, weak: { on: false } } });
  assert.deepEqual(JSON.parse(set('{"where":"phone"}', ['where'], 'both')), { where: 'both' });
});

test('a problem is open until it ends, and repeating it does not double it', () => {
  let open = openAfter([], event('lost', 'begin'));
  open = openAfter(open, event('weak', 'begin'));
  open = openAfter(open, event('lost', 'repeat', 2));
  assert.deepEqual(open.map((e) => [e.kind, e.id]), [['weak', 1], ['lost', 2]]);
  open = openAfter(open, event('lost', 'end'));
  assert.deepEqual(open.map((e) => e.kind), ['weak']);
  assert.deepEqual(openAfter([], event('gap', 'end')), []);
});

test('the list has each problem once, the newest first', () => {
  const all = [event('lost', 'begin', 1), event('lost', 'repeat', 2), event('lost', 'end', 3), event('gap', 'begin', 4)];
  assert.deepEqual(problems(all).map((e) => e.id), [4, 1]);
});

test('places from before a new map are left out, whoever began it', () => {
  const state = (where: 'scanner' | 'phone', available = true) => ({ available, where, mapSince: 500 });
  assert.equal(mapBegan(100, state('phone')), 500); // the phone began again by itself
  assert.equal(mapBegan(900, state('phone')), 900);
  assert.equal(mapBegan(100, state('scanner')), 100);
  assert.equal(mapBegan(100, state('phone', false)), 100);
  assert.equal(mapBegan(100, undefined), 100);
});

test('every check of the calculation has a name here, and a browser calculates nothing', async () => {
  const { readFile } = await import('node:fs/promises');
  const source = await readFile(new URL('../../odometry/src/settings.cpp', import.meta.url), 'utf8');
  const checks = source.slice(source.indexOf('"checks": {'), source.indexOf('"trial":'));
  assert.deepEqual([...checks.matchAll(/"(\w+)":\s+\{ "on"/g)].map((m) => m[1]).sort(), Object.keys(KINDS).sort());
  assert.equal(odometry(), null);
});
