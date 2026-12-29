import assert from 'node:assert/strict';
import { test } from 'node:test';
import { odometry } from './odometry.web.ts';
import { distance, KINDS, mapBegan, type OdometryEvent, type OdometryState, openAfter, problems, set, stillBefore, stillNow } from './odometryTypes.ts';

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
  const all = [event('loop', 'begin', 9), event('lost', 'begin', 1), event('lost', 'repeat', 2), event('lost', 'end', 3), event('gap', 'begin', 4)];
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

test('distances', () => assert.deepEqual([distance(0.351), distance(1.24)], ['35 cm', '1.2 m']));

test('standing still: asked for, praised, and then quiet', () => {
  const rest = { enough_s: 3, again_s: 12, hints: true };
  const state = (rest_s: number, recording_s: number | null, open: OdometryEvent[] = []): OdometryState =>
    ({ available: true, where: 'phone', state: 'live', numbers: { rest_s }, recording_s, mapSince: 0, open, dropped: [], earlier: null, earlier_unread: false });
  assert.equal(stillBefore(state(1, null), rest)?.text, 'Stand still for a moment.');
  assert.equal(stillBefore(state(3, null), rest)?.text, 'Good, start.');
  assert.equal(stillBefore(state(3, 1), rest), null);
  assert.equal(stillBefore(state(3, null), { ...rest, hints: false }), null);
  assert.equal(stillBefore({ ...state(3, null), state: 'silent' }, rest), null); // old numbers
  const now = (rest_s: number, recording_s: number | null, open?: OdometryEvent[], over: number | null = null) => stillNow(state(rest_s, recording_s, open), rest, over)?.text;
  assert.equal(now(60, 1), 'Keep still for a moment.'); // the time before the recording does not count
  assert.equal(now(63, 4), 'Good, walk on.');
  assert.equal(now(0, 4), 'Keep still for a moment.');
  assert.equal(now(0, 11), undefined); // no nagging
  assert.equal(now(90, 60), undefined);
  assert.equal(now(0, 60, [event('lost', 'begin')]), undefined); // the message has said it
  assert.equal(now(2, 60, [event('lost', 'begin')]), 'Good, keep still.');
  assert.equal(now(2, 60, [], 1), 'Good, walk on.');
  assert.equal(now(0, 60, [], 1), undefined);
  assert.equal(now(8, 60, [event('tilt', 'begin')]), 'Good, keep still.');
  assert.equal(now(12, 60, [event('tilt', 'begin')]), 'The map stays tilted. Begin a new map.');
});

test('every check of the calculation has a name here, and a browser calculates nothing', async () => {
  const { readFile } = await import('node:fs/promises');
  const source = await readFile(new URL('../../odometry/src/settings.cpp', import.meta.url), 'utf8');
  const checks = source.slice(source.indexOf('"checks": {'), source.indexOf('"trial":'));
  assert.deepEqual([...checks.matchAll(/"(\w+)":\s+\{ "on"/g)].map((m) => m[1]).sort(), Object.keys(KINDS).sort());
  assert.equal(odometry(), null);
});
