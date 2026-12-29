import assert from 'node:assert/strict';
import { test } from 'node:test';
import { calls } from './calls.ts';
import type { Connection } from './connect.ts';
import { type CopyState, copyText, copyTitle } from './copyTypes.ts';
import { readScanners, renamed, sameScanner, withScanner } from './scanners.ts';
import { isBusy, offView, type Status, type Survey } from './view.ts';
import { readWorkflow } from './workflow.ts';

const scanner = (ssid: string | null, more: Partial<Connection> = {}): Connection => ({ url: 'http://10.55.0.1:8080', token: `token of ${ssid}`, ssid, password: 'p', name: 'mandeye', ...more });
const names = (list: Connection[]) => list.map((c) => c.name);

test('scanners with the same address are told apart by their WiFi', () => {
  let { list, connection } = withScanner([], scanner('mandeye-1111'));
  assert.equal(connection.name, 'mandeye');
  ({ list, connection } = withScanner(list, scanner('mandeye-2222')));
  assert.deepEqual(names(list), ['mandeye', 'mandeye mandeye-2222']);
  list = renamed(list, connection, '  Blue one ');
  assert.deepEqual(names(list), ['mandeye', 'Blue one']);
  assert.deepEqual(names(renamed(list, connection, '  ')), ['mandeye', 'Blue one']);
  // installed anew: other access code, still the same scanner with the name given here
  ({ list, connection } = withScanner(list, scanner('mandeye-2222', { token: 'new' })));
  assert.deepEqual([list.length, connection.name, connection.token, list[1].token], [2, 'Blue one', 'new', 'new']);
  // without a WiFi name only the access code tells
  assert.ok(!sameScanner(scanner(null, { token: 'a' }), scanner(null, { token: 'b' })));
  assert.ok(!sameScanner(scanner(null), scanner('x')));
});

test('the list survives damage, and takes over the scanner from before', () => {
  assert.deepEqual(readScanners(null, null), []);
  assert.deepEqual(readScanners('{', scanner('a')), [scanner('a')]);
  assert.deepEqual(readScanners('null', null), []);
  assert.deepEqual(readScanners(JSON.stringify([null, 5, { url: 'x' }, scanner('a'), { ...scanner('b'), password: undefined }]), scanner('a')), [scanner('a'), { ...scanner('b'), password: null }]);
});

test('switching off never promises more than is known', () => {
  assert.match(offView(3, 'online', 20)!.hint!, /Do not cut.*17 s/);
  assert.match(offView(3, 'lost', 20)!.hint!, /Do not cut.*17 s/);
  assert.equal(offView(21, 'lost', 20)!.title, 'Switched off');
  assert.match(offView(21, 'online', 20)!.hint!, /still answers/); // time is over, but it is not off
  assert.equal(offView(46, 'online', 20), null); // it is on again, or never went off
  assert.ok(offView(4000, 'lost', 20));
  assert.equal(readWorkflow('{"offS":40}').offS, 40);
  assert.equal(readWorkflow('{"copyWaitMin":120}').copyWaitMin, 120);
  assert.equal(readWorkflow('{"copyWaitMin":0}').copyWaitMin, 30);
  assert.equal(readWorkflow('{}').offS, 20);
});

test('requests for switching off and versions', async () => {
  const sent: unknown[] = [];
  const link = calls(async (...a) => { sent.push(a); return { code: 200, body: '{}' }; });
  await link.powerOff(false);
  await link.info();
  assert.deepEqual(sent, [['POST', '/v1/power/off', '{"anyway":false}'], ['GET', '/v1/info', null]]);
  await assert.rejects(calls(async () => ({ code: 404, body: '404: Not Found' })).info());
});

test('texts of a copy', () => {
  const copy: CopyState = { page: 'a', state: 'running', message: null, files: 40, filesDone: 9, bytes: 200e6, bytesDone: 50e6, bytesPerS: 10e6, place: '' };
  assert.equal(copyText(copy), 'Copying 25 %, 50 MB of 200 MB\n10.0 MB per second, 0:15 left');
  assert.equal(copyText({ ...copy, bytesPerS: 0, bytes: 0, bytesDone: 0 }), 'Copying 0 %, 0 kB of 0 kB');
  assert.equal(copyText({ ...copy, state: 'waiting', message: 'x' }), 'Waiting at 25 %, 50 MB of 200 MB\nx');
  assert.equal(copyText({ ...copy, state: 'done', filesDone: 40 }), 'Copied: everything, 200 MB');
  const survey = { id: 'abc', name: 'Hall', started_at: new Date(2026, 0, 5, 8, 7).toISOString() } as Survey;
  assert.equal(copyTitle(survey), 'Hall 2026-01-05 0807');
  assert.equal(copyTitle({ ...survey, name: null, started_at: null }), 'Unnamed abc');
});

test('leaving a scanner asks from the first moment of a recording, before its details are known', () => {
  const status = (state: Status['state'], recording: object | null = null) => ({ state, recording }) as unknown as Status;
  for (const state of ['recording', 'saving', 'still_countdown', 'still_recording'] as const) assert.ok(isBusy(status(state)), state);
  assert.ok(isBusy(status('storage_error', {})) && isBusy(status('offline', {})));
  for (const state of ['idle', 'starting', 'offline', 'lidar_error'] as const) assert.ok(!isBusy(status(state)), state);
  assert.ok(!isBusy(null));
});
