import assert from 'node:assert/strict';
import { test } from 'node:test';
import { demoMaintenance } from './demoMaintenance.ts';
import { explanation, METHOD, METHODS } from './mapMethod.ts';
import type { Status } from './view.ts';

test('every choice is explained by its name, and only what this device can do', () => {
  const all = (phone: boolean) => explanation(phone).flatMap((x) => x.text);
  const begins = (phone: boolean, name: string) => all(phone).some((t) => t.startsWith(`${name}:`));
  for (const name of METHODS.map((m) => METHOD[m])) assert.ok(begins(true, name) && begins(false, name), name);
  for (const name of ['Scanner', 'Phone', 'Both', 'Automatic', 'Fast']) assert.ok(begins(true, name) && !begins(false, name), name);
  assert.doesNotMatch(all(false).join(' '), /this phone|"Both"/);
  assert.equal(new Set(all(true)).size, all(true).length); // they are keys
});

test('the demo keeps the choice', async () => {
  const m = demoMaintenance(() => ({ recording: null }) as unknown as Status);
  assert.deepEqual(await m.mapMethod(), { method: 'hdmapping', methods: ['hdmapping', 'rko'] });
  await m.setMapMethod('rko');
  assert.equal((await m.mapMethod()).method, 'rko');
});
