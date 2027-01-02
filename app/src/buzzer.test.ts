import assert from 'node:assert/strict';
import { test } from 'node:test';
import { INTERVALS, note, VOLUMES } from './buzzer.ts';
import { demoMaintenance } from './demoMaintenance.ts';
import type { Status } from './view.ts';

test('what is lost is said with every choice', () => {
  assert.match(note({ enabled: false, volume: 100, interval_s: 0 }), /also when something goes wrong/);
  assert.match(note({ enabled: true, volume: 100, interval_s: 60 }), /once in 1 min.*notice later/);
  assert.match(note({ enabled: true, volume: 100, interval_s: 90 }), /once in 90 s/);
  assert.match(note({ enabled: true, volume: 100, interval_s: 0 }), /each saved file/);
  assert.match(note({ enabled: true, volume: 25, interval_s: 0 }), /depends on the buzzer/);
  assert.doesNotMatch(note({ enabled: true, volume: 100, interval_s: 0 }), /depends on the buzzer/);
});

test('the scanner accepts every choice, and its defaults are among them', () => {
  for (const [v] of VOLUMES) assert.ok(v >= 1 && v <= 100);
  for (const [s] of INTERVALS) assert.ok(s >= 0 && s <= 3600);
  assert.ok(VOLUMES.some(([v]) => v === 100) && INTERVALS.some(([s]) => s === 0));
});

test('the demo changes only what it is asked', async () => {
  const m = demoMaintenance(() => ({ recording: null }) as unknown as Status);
  await m.setBuzzer({ volume: 25 });
  assert.deepEqual(await m.setBuzzer({ enabled: false }), { enabled: false, volume: 25, interval_s: 0 });
  assert.deepEqual(await m.buzzer(), { enabled: false, volume: 25, interval_s: 0 });
});
