import assert from 'node:assert/strict';
import { test } from 'node:test';
import { DemoScanner } from './demo.ts';
import { ORIGINAL, versionRows, versionText } from './versions.ts';
import type { Info, Status } from './view.ts';

const status = new DemoScanner().status();
const info = (controller: Info['controller'], features: Info['features'] = []): Info => ({ api: '1.5.0', gateway_version: '0.4.6', controller, features });
const row = (i: Info | null, s: Status | null = status) => Object.fromEntries(versionRows('0.4.7', i, s).map((r) => [r.name, r.value]));

test('versions: ours, the original one, one that is silent, and none', async () => {
  const mine = info({ version: '0.82', hash: 'f0a9c36', hardware: 'mandeye-direct-cm5.h' }, ['status-locking']);
  assert.deepEqual(row(mine), { App: '0.4.7', 'Scanner service': '0.4.6', Recorder: '0.82, build f0a9c36', Hardware: 'mandeye-direct-cm5' });
  assert.match(versionText(mine, status), /modified version of mandeye_controller, based on 0\.82\. .*not made or endorsed/);
  assert.equal(row(info({ version: '0.83', hash: null }, ['status-locking'])).Recorder, '0.83');
  const named = { version: '0.82', hash: 'f0a9c36', build: 'v0.82-15-gf0a9c36' };
  assert.equal(row(info(named, ['status-locking'])).Recorder, '0.82, build v0.82-15-gf0a9c36');

  const original = info({ version: null, hash: null, hardware: null });
  assert.deepEqual(row(original), { App: '0.4.7', 'Scanner service': '0.4.6', Recorder: 'original version, number not known' });
  for (const other of [original, info({ version: '0.82', hash: 'x' }), info({ version: null }, ['status-locking'])]) {
    assert.equal(row(other).Recorder, 'original version, number not known');
    assert.doesNotMatch(versionText(other, status), /based on/);
  }
  for (const s of [null, { ...status, state: 'offline' as const }, { ...status, state: 'starting' as const }]) {
    assert.equal(row(original, s).Recorder, 'does not answer yet');
    assert.doesNotMatch(versionText(original, s), /with the original/);
  }

  assert.deepEqual(row(null, null), { App: '0.4.7' });
  assert.deepEqual(row(await new DemoScanner().info()), { App: '0.4.7', Scanner: 'demo, made up by this app' });
  assert.equal(new URL(ORIGINAL).pathname, '/JanuszBedkowski/mandeye_controller');
});
