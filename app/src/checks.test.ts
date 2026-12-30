import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { parseCode } from './connect.ts';
import { DemoScanner } from './demo.ts';
import { ALERT_TEXT, type Alert, alertTitle, criticalLine, duration, liveHint, type LiveInfo, type LinkState, mainView, mapHint, minutes, size, type State, type Status } from './view.ts';

const states: State[] = ['starting', 'idle', 'waking', 'recording', 'saving', 'still_countdown', 'still_recording', 'lidar_error', 'storage_error', 'offline'];
const base = new DemoScanner().status();
const status = (state: State, more: Partial<Status> = {}): Status => ({ ...base, state, ...more });

test('lists here and in the interface file are the same', () => {
  const spec = readFileSync(new URL('../../api/openapi.yaml', import.meta.url), 'utf8');
  assert.deepEqual(states, /enum: \[(starting.*?)\]/.exec(spec)![1].split(', '));
  const alerts = /AlertCode:[\s\S]*?enum:\n([\s\S]*?)\n    Alert:/.exec(spec)![1].match(/- (\w+)/g)!.map((a) => a.slice(2));
  assert.deepEqual(Object.keys(ALERT_TEXT).sort(), alerts.sort());
});

test('generated types are up to date', () => {
  const out = join(mkdtempSync(join(tmpdir(), 'types-')), 'api.ts');
  execFileSync('npx', ['-y', 'openapi-typescript@7.13.0', '../api/openapi.yaml', '-o', out], { stdio: 'ignore' });
  assert.equal(readFileSync(out, 'utf8'), readFileSync(new URL('./api.ts', import.meta.url), 'utf8'), 'run: npm run types');
});

test('critical alerts, and only those, are shown on the other tabs', () => {
  const alert = (code: Alert['code'], severity: Alert['severity']): Alert => ({ code, severity, message: '', since_s: 1, lidar: null });
  const alerts = [alert('imu_lost', 'critical'), alert('lidar_lost', 'critical'), alert('hot', 'warning')];
  assert.equal(criticalLine('online', status('recording', { alerts })), 'No motion data · Lidar silent');
  assert.equal(criticalLine('online', status('recording', { alerts: alerts.slice(2) })), null);
  assert.equal(criticalLine('lost', status('recording', { alerts })), null);
  assert.equal(criticalLine('online', null), null);
});

test('a weak battery is named, also after the link was lost', () => {
  const alerts = (...codes: Alert['code'][]) => ({ health: 'critical' as const, alerts: codes.map((code): Alert => ({ code, severity: 'critical', message: '', since_s: 1, lidar: null })) });
  for (const state of ['starting', 'idle', 'lidar_error', 'offline'] as State[]) {
    const v = mainView('online', status(state, alerts('lidar_no_power')));
    assert.deepEqual([v.title, v.tone, v.hint], ['Lidar without power', 'bad', 'Charge or change the battery.']);
    assert.equal(v.can.start, state === 'idle');
  }
  assert.equal(mainView('online', status('lidar_error', alerts('lidar_lost', 'under_voltage'))).title, 'Battery too low');
  assert.equal(mainView('online', status('lidar_error', alerts('lidar_lost'))).title, 'Lidar error');
  assert.equal(mainView('online', status('recording', alerts('lidar_no_power'))).title, 'Recording');
  assert.match(mainView('lost', status('starting', alerts('lidar_no_power'))).hint!, /battery was low/);
  assert.doesNotMatch(mainView('lost', status('idle')).hint!, /battery/);
});

test('buttons fit every state', () => {
  for (const state of states) {
    const v = mainView('online', status(state));
    assert.equal(v.can.start, state === 'idle', state);
    assert.equal(v.can.still, state === 'idle', state);
    assert.equal(v.can.stop, state === 'recording', state);
    assert.ok(v.title && !v.stale);
  }
});

test('a lost link is never shown as stopped and offers no buttons', () => {
  for (const state of states) {
    const v = mainView('lost', status(state));
    assert.equal(v.title, 'Link lost');
    assert.ok(v.stale && !v.can.start && !v.can.stop && !v.can.still);
    assert.doesNotMatch(v.hint!, /stopp|ended/i);
    assert.equal(/continues/.test(v.hint!), ['waking', 'recording', 'saving', 'still_countdown', 'still_recording'].includes(state), state);
  }
});

test('WiFi switched off during a recording: it goes on, and the screen says what to do', () => {
  const v = mainView('wifi_off', status('recording'));
  assert.ok(v.stale && !v.can.stop);
  assert.match(v.hint!, /continues.*WiFi of this phone is off/);
});

test('a VPN in the way is named, also during a recording', () => {
  assert.match(mainView('vpn', null).title + mainView('vpn', null).hint, /VPN.*Switch the VPN off, or exclude this app/);
  const v = mainView('vpn', status('recording'));
  assert.ok(v.stale && !v.can.stop);
  assert.match(v.hint!, /continues.*A VPN on this phone may be in the way/);
});

test('every link state has a title and a hint', () => {
  for (const link of ['off', 'connecting', 'waiting_wifi', 'wifi_off', 'wifi_refused', 'vpn', 'lost', 'unauthorized', 'online'] as LinkState[]) {
    const v = mainView(link, null);
    assert.ok(v.title && v.hint && !v.can.start, link);
  }
});

test('alerts change the colour', () => {
  for (const code of Object.keys(ALERT_TEXT) as Alert['code'][]) assert.ok(ALERT_TEXT[code].text && ALERT_TEXT[code].advice);
  assert.equal(mainView('online', status('recording')).tone, 'active');
  assert.equal(mainView('online', status('recording', { health: 'warning' })).tone, 'warning');
  assert.equal(mainView('online', status('idle', { health: 'critical' })).tone, 'bad');
});

test('QR code', () => {
  const ok = parseCode('mandeye://connect?url=http://10.55.0.1:8080&token=abc&ssid=mandeye%201&password=p%26w%3D&name=Scanner');
  assert.deepEqual(ok, { url: 'http://10.55.0.1:8080', token: 'abc', ssid: 'mandeye 1', password: 'p&w=', name: 'Scanner' });
  assert.equal(parseCode('mandeye://connect?url=http://10.0.2.2:8080/&token=abc')?.ssid, null);
  for (const bad of ['', 'https://example.org', 'mandeye://connect?url=http://a', 'mandeye://connect?token=x&url=javascript:1',
    'mandeye://connect?token=x&url=http://a/b', 'mandeye://connect?token=%E0&url=http://a']) assert.equal(parseCode(bad), null, bad);
});

test('numbers', () => {
  assert.deepEqual([0, 59.9, 60, 3725, null].map(duration), ['0:00', '0:59', '1:00', '1:02:05', '–']);
  assert.deepEqual([500, 2.2e6, 4.81e10, null].map(size), ['1 kB', '2 MB', '48.1 GB', '–']);
  assert.deepEqual([4.9, 119, 1700, null].map(minutes), ['4 min', '119 min', '28 h', '–']);
});

test('demo scanner records, stops and names', async (t) => {
  t.mock.timers.enable({ apis: ['setInterval', 'setTimeout', 'Date'], now: 1_800_000_000_000 });
  const scanner = new DemoScanner();
  let last: Status | null = null;
  const end = scanner.watch((s) => { last = s.status; });
  const state = () => last!.state;
  assert.equal((await scanner.command('stop')).result, 'rejected');
  assert.equal((await scanner.command('start', { name: 'Cave' })).result, 'accepted');
  assert.equal((await scanner.command('still')).reason, 'not_idle');
  t.mock.timers.tick(12_000);
  assert.deepEqual([state(), last!.recording!.files, last!.recording!.survey_name], ['recording', 2, 'Cave']);
  await scanner.command('stop');
  assert.equal(state(), 'saving');
  t.mock.timers.tick(3_000);
  await scanner.command('still');
  t.mock.timers.tick(6_000);
  assert.equal(state(), 'still_recording');
  t.mock.timers.tick(31_000);
  assert.equal(state(), 'saving');
  t.mock.timers.tick(3_000);
  assert.equal(state(), 'idle');
  const { surveys } = await scanner.surveys();
  assert.deepEqual(surveys.map((s) => [s.kind, s.name, s.active, s.files]), [['still', null, false, 1], ['continuous', 'Cave', false, 3]]);
  assert.equal((await scanner.describe(surveys[0].id, { name: ' x ' })).name, 'x');
  end();
});

test('the map says clearly when it cannot be trusted', () => {
  const info = (more: Partial<LiveInfo>): LiveInfo => ({ state: 'live', pictures: 0, points: 0, missed: 0, tracking: 1, breaks: 0, walked: 12.4, ...more });
  assert.deepEqual(mapHint(info({}), true), { text: 'Following, 12 m walked.', tone: 'good' });
  assert.equal(mapHint(info({ loading: 0.999 }), true).text, 'Loading the map: 99 %.');
  assert.equal(mapHint(info({ tracking: 3, breaks: 1 }), true).tone, 'bad');
  assert.match(mapHint(info({ tracking: 3, breaks: 1 }), true).text, /recording is not affected/);
  assert.match(mapHint(info({ breaks: 2 }), true).text, /2 times/); // stays visible after tracking is back
  assert.equal(mapHint(info({ breaks: 2 }), true).tone, 'warning');
  assert.equal(mapHint(info({ state: 'unavailable' }), false).text, 'Connecting');
  assert.match(mapHint(info({ state: 'unavailable' }), true).text, /scanner does not offer/);
  assert.match(mapHint(info({ state: 'failed' }), true).text, /phone has stopped/); // the scanner has nothing to do with it
  assert.equal(mapHint(info({ state: 'failed' }), true).tone, 'bad');
  assert.match(liveHint(info({ state: 'unavailable' }), true), /does not offer/);
  assert.match(liveHint(info({ missed: 3, pictures: 19 }), true), /19 .* gaps/);
});

test('a resting lidar is told, not alarming', () => {
  const info = (more: Partial<LiveInfo>): LiveInfo => ({ state: 'live', pictures: 0, points: 0, missed: 0, tracking: 1, breaks: 0, walked: 12.4, ...more });
  const v = mainView('online', status('idle', { lidar_rest: 'resting' }));
  assert.deepEqual([v.title, v.can.start], ['Ready', true]);
  assert.match(v.hint!, /rests.*start wakes it/i);
  assert.match(mainView('online', status('idle', { lidar_rest: 'waking' })).hint!, /waking up/);
  const w = mainView('online', status('waking', { lidar_rest: 'waking' }));
  assert.deepEqual([w.title, w.tone, w.can], ['Waking the lidar', 'active', { start: false, stop: false, still: false }]);
  assert.match(mainView('lost', status('waking')).hint!, /continues/);
  assert.match(liveHint(info({ state: 'silent' }), true, 'resting'), /rests/);
  assert.match(liveHint(info({ state: 'live' }), true, 'waking'), /^Live/);
  assert.match(mapHint(info({ state: 'live', tracking: 0 }), true, 'waking').text, /waking up/);
  assert.match(mapHint(info({ state: 'connecting' }), false, 'resting').text, /Connecting/);
});

test('what the lidar reports itself', () => {
  const alert = (code: Alert['code'], more: Partial<Alert> = {}): Alert => ({ code, severity: 'critical', message: 'x', since_s: 1, ...more });
  assert.equal(alertTitle(alert('lidar_fault', { detail: '0118' })), 'Lidar reports a fault (0118)');
  assert.equal(alertTitle(alert('lidar_dirty', { detail: null, lidar: 'L1' })), 'Lidar window dirty (L1)');
  assert.equal(alertTitle(alert('from_the_future' as Alert['code'])), 'x');
  assert.equal(mainView('online', status('idle', { alerts: [alert('lidar_voltage')] })).title, 'Battery too low');
});
