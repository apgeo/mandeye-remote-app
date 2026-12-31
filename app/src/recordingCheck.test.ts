import assert from 'node:assert/strict';
import { test } from 'node:test';
import { Refused } from './calls.ts';
import { DemoScanner } from './demo.ts';
import { maintenance } from './maintenance.ts';
import { checked, checkRows, checkVerdict, reasonText, type RecordingCheck, telemetryLines } from './recordingCheck.ts';
import { readWorkflow } from './workflow.ts';

const done: RecordingCheck = { state: 'done', share: 1, verdict: 'good', text: 'Good.', reasons: [], values: { points_percent: 100, motion_percent: null, save_s: 0.2 } };

test('it asks until the scanner is done, also over a short gap of the link', async () => {
  const answers = [{ state: 'running', share: 0.1 }, new Error('No connection to the scanner'), new Error('No connection to the scanner'), { state: 'running', share: 0.7 }, done] as (RecordingCheck | Error)[];
  const shares: number[] = [];
  const x = await checked(async () => { const a = answers.shift()!; if (a instanceof Error) throw a; return a; }, (s) => shares.push(s), () => true, 1);
  assert.deepEqual([x, shares, answers.length], [done, [0.1, 0.7], 0]);
});

test('it ends when the scanner refuses, when the link is gone, and when nobody waits', async () => {
  let asked = 0;
  await assert.rejects(checked(async () => { asked++; throw new Refused(409, 'Only while nothing is being recorded.'); }, () => {}, () => true, 1), /nothing is being recorded/);
  assert.equal(asked, 1);
  await assert.rejects(checked(async () => { asked++; throw new Error('No connection'); }, () => {}, () => true, 1), /No connection/);
  assert.equal(asked, 6);
  assert.equal(await checked(async () => { asked++; return { state: 'running', share: 0 }; }, () => {}, () => asked < 9, 1), null);
  assert.equal(asked, 9);
});

test('checking again forgets what was found before, but only until the first answer', async () => {
  const paths: string[] = [];
  const api = maintenance(async (_, path) => {
    paths.push(path);
    if (paths.length === 1) throw new Error('No connection to the scanner');
    return (paths.length < 4 ? { state: 'running', share: 0 } : done) as never;
  });
  await checked((first) => api.check('a b', first), () => {}, () => true, 1);
  assert.deepEqual(paths, ['/v1/surveys/a%20b/check?again=true', '/v1/surveys/a%20b/check?again=true', '/v1/surveys/a%20b/check', '/v1/surveys/a%20b/check']);
});

test('what is not known is never shown as good', () => {
  assert.deepEqual(checkVerdict(done), { text: 'Good.', tone: 'good' });
  assert.equal(checkVerdict({ state: 'done' }).tone, 'quiet');
  assert.equal(checkVerdict({ state: 'done', verdict: 'excellent' as 'good' }).tone, 'quiet');
  assert.deepEqual(checkRows(done).map((r) => r.value), ['100 %', '–', '0.2 s']);
  assert.deepEqual(checkRows({ state: 'done' }).map((r) => r.value), ['–', '–', '–']);
  assert.equal(reasonText({ level: 'unknown', code: 'rate', text: 'Whether all points arrived.', at_s: null, file: null }), 'Not known: Whether all points arrived.');
});

test('telemetry', () => {
  const t = { mode: 'off', writing: false, stopped: null, files: 0, bytes: 0, most_bytes: 50e6 } as const;
  assert.deepEqual(telemetryLines(t), []);
  assert.match(telemetryLines({ ...t, mode: 'never' })[0], /mandeye-remote telemetry on/);
  assert.match(telemetryLines({ ...t, stopped: 'stick_full', files: 1, bytes: 600_000 }).join(' '), /almost full.*not affected\. On the stick: 1 file, /);
  assert.deepEqual(telemetryLines({ ...t, files: null, bytes: null }), []);
});

test('off as delivered, also with settings of an older version', () => {
  assert.equal(readWorkflow(null).check, false);
  assert.equal(readWorkflow('{"summary": true}').check, false);
  assert.equal(readWorkflow('{"check": true}').check, true);
  assert.equal(readWorkflow('{"check": "yes"}').check, false);
});

test('the demo', async () => {
  const d = new DemoScanner();
  await d.command('start');
  await assert.rejects(checked(() => d.maintenance.check('1'), () => {}, () => true, 1), /nothing is being recorded/);
  await d.command('stop');
  const x = await checked(() => d.maintenance.check('1'), () => {}, () => true, 1);
  assert.equal(x?.verdict, 'good');
  assert.equal((await d.maintenance.telemetry()).mode, 'off');
  assert.equal((await d.maintenance.setTelemetry('next')).mode, 'next');
  d.stop();
});
