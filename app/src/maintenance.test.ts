import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { calls, Refused } from './calls.ts';
import { DemoScanner } from './demo.ts';
import { clockTime, eventLine, fileName, groups, type LidarEvent, type Maintenance, missing, PARTS, report, startName, type Statistics, toShare, withoutPlaces } from './maintenance.ts';

const demo = new DemoScanner();
const value = (x: Statistics, title: string, name: string, rest: 'resting' | 'waking' | null = null) => groups(x, rest).find((g) => g.title.startsWith(title))!.lines.find((l) => l.name === name)!;

/** Everything that may be null is null. */
const unknown: Statistics = {
  seconds: 2, cpu: { load: null, cores: [], mhz: null, most_mhz: null, temp_c: null, fan_rpm: null }, memory: { total_mb: null, available_mb: null, swap_used_mb: null },
  stick: { read_mb_per_s: null, write_mb_per_s: null, busy: null, free_bytes: null, total_bytes: null }, internal: { free_bytes: null, total_bytes: null },
  services: [{ name: 'recorder', running: null, cpu: null, memory_mb: null, running_s: null, restarts: null }], processes: [], wifi: null,
  lidars: [{ serial: 'A', model: null, points_per_s: null, points_normal: null, imu_per_s: null, imu_normal: null, temp_c: null, faults: null }],
  clock: { lidar_ms: null, network_ns: null, network_ppb: null, network_steady: null },
};

test('what is not known is a dash, and neither good nor bad', () => {
  for (const g of groups(unknown)) for (const l of g.lines) {
    assert.match(l.value, /^(–( · –)*)$/, `${g.title}, ${l.name}`);
    assert.ok(!l.bad, `${g.title}, ${l.name}`);
  }
  assert.match(groups(unknown).find((g) => g.title === 'WiFi to this phone')!.note!, /Not known/);
});

test('extra services are named only when they fail', async () => {
  const x = await demo.maintenance.statistics();
  const shown = (extras: Statistics['extras']) => groups({ ...x, extras }).find((g) => g.title === 'Extra services that fail')?.lines;
  assert.equal(shown([]), undefined);
  assert.equal(shown(undefined), undefined); // an older service
  assert.deepEqual(shown([{ name: 'camera0', restarts: 125, reason: 'no_camera' }, { name: 'gnss', restarts: 1, reason: null }]), [
    { name: 'Camera', value: 'no camera found · 125 restarts', bad: true }, { name: 'GNSS receiver', value: 'fails · 1 restart', bad: true }]);
  assert.deepEqual(shown([{ name: 'new', restarts: 4, reason: 'other' } as never]), [{ name: 'new', value: 'fails · 4 restarts', bad: true }]); // a newer service
  const note = (...names: string[]) => groups({ ...x, extras: names.map((name) => ({ name, restarts: 4, reason: null })) as never }).find((g) => g.title === 'Extra services that fail')?.note ?? '';
  assert.match(note('gnss'), /mandeye-remote extras/);
  assert.doesNotMatch(note('gnss'), /time services/);
  assert.doesNotMatch(note('fake-pps'), /mandeye-remote/); // it refuses these
  assert.match(note('gnss', 'slave-pps'), /mandeye-remote extras.*time services/);
});

test('statistics in words', async () => {
  const x = await demo.maintenance.statistics();
  assert.ok(groups(x).every((g) => g.lines.every((l) => !l.bad && !/undefined|NaN|null/.test(l.value))), JSON.stringify(groups(x)));
  assert.equal(value(x, 'Lidar', 'Points').value, '1041 of 1041 packets/s');
  const lidar = { ...x.lidars[0], points_per_s: 900, imu_per_s: null, faults: [{ id: '0104', level: 'warning' as const, text: 'Its window is dirty or covered' }, { id: '0999', level: 'unknown' as const, text: null }] };
  const bad: Statistics = { ...x, lidars: [lidar], clock: { lidar_ms: 104.2, network_ns: 39_000_000, network_ppb: -47_000, network_steady: false }, stick: { ...x.stick, busy: 95 },
    services: [{ name: 'recorder', running: false, cpu: 0, memory_mb: null, running_s: null, restarts: 3 }, { name: 'time', running: true, cpu: 1, memory_mb: 4, running_s: 3725, restarts: 1 }], wifi: { signal_dbm: -80, send_mbit: null, receive_mbit: 6, failed: 0 } };
  assert.deepEqual(value(bad, 'Lidar', 'Points'), { name: 'Points', value: '900 of 1041 packets/s', bad: true });
  assert.equal(value(bad, 'Lidar', 'Motion data', 'resting').value, 'rests');
  assert.deepEqual(value(bad, 'Lidar', 'It reports'), { name: 'It reports', value: 'Its window is dirty or covered (0104); Unknown fault (0999)', bad: true });
  assert.deepEqual(['Lidar and scanner', 'Network port', 'Its correction'].map((n) => value(bad, 'Clocks', n).value), ['104.2 ms apart', '39.00 ms off, not steady', '-47.0 ppm']);
  assert.deepEqual(groups(bad).find((g) => g.title === 'Programs of the scanner')!.lines, [{ name: 'Recorder', value: 'does not run', bad: true }, { name: 'Time for the lidar', value: '1 % · 4 MB · 1:02:05 · 1 restart', bad: true }]);
  assert.deepEqual(value(bad, 'WiFi', 'Signal'), { name: 'Signal', value: '-80 dBm, weak', bad: true });
  assert.ok(value(bad, 'USB stick', 'Busy').bad);
  assert.equal(value({ ...x, clock: { ...x.clock, lidar_ms: 1.7e12 } }, 'Clocks', 'Lidar and scanner').value, 'lidar not set by the scanner');
});

test('a silent lidar is bad, one that rests is not', async () => {
  const x = await demo.maintenance.statistics();
  assert.ok(value({ ...x, lidars: [{ ...x.lidars[0], points_per_s: 0, points_normal: null }] }, 'Lidar', 'Points').bad);
  for (const [rest, said] of [['resting', 'rests'], ['waking', 'wakes up']] as const) for (const name of ['Points', 'Motion data']) {
    for (const now of [0, null]) assert.deepEqual(value({ ...x, lidars: [{ ...x.lidars[0], points_per_s: now, imu_per_s: now }] }, 'Lidar', name, rest), { name, value: said, bad: false });
    assert.ok(!value({ ...x, lidars: [{ ...x.lidars[0], points_per_s: 90, imu_per_s: 90 }] }, 'Lidar', name, rest).bad); // it is just going to rest, or beginning again
  }
});

test('logs in words', () => {
  const e: LidarEvent = { at: '2026-12-30T10:04:05+02:00', until: '2026-12-30T10:06:05+02:00', times: 60, kind: 'silence', level: 'warning', text: 'Does not answer' };
  assert.equal(eventLine(e), '2026-12-30 10:04:05  ! Does not answer (60 times until 10:06:05)');
  assert.equal(eventLine({ ...e, times: 1, until: null, level: 'info' }), '2026-12-30 10:04:05  Does not answer');
  assert.equal(clockTime(e.at), '2026-12-30 10:04:05'); // the scanner's clock, wherever the phone is
  assert.equal(startName({ start: -1, first_at: e.at, last_at: e.until! }), '1 before: 2026-12-30 10:04, 2:00 long');
  assert.match(missing({ cut: true, limited: true })!, /^[^\d]*recorded[^\d]*$/); // how many is a setting of the scanner
  assert.match(missing({ cut: true, limited: false })!, /more/);
  assert.equal(missing({ cut: false, limited: false }), null);
  assert.equal(fileName('report', new Date(2026, 0, 2, 3, 4, 5)), 'Scanner report 2026-01-02 030405');
  assert.equal(toShare('a\nb'), 'a\nb');
  const long = toShare(Array.from({ length: 20_000 }, (_, i) => `line ${i}`).join('\n'));
  assert.ok(long.length < 101_000 && long.endsWith('line 19999') && /^\(Only the end/.test(long));
  assert.match(long.split('\n')[1], /^line \d+$/);
  const spec = readFileSync(new URL('../../api/openapi.yaml', import.meta.url), 'utf8');
  assert.deepEqual(PARTS.map(([p]) => p), /LogPart:\n.*\n\s+enum: \[(.*?)\]/.exec(spec)![1].split(', '));
});

test('places are taken out of the status file of the recorder', () => {
  const x = { state: 'IDLE', gnss: { gga: { latitude: 48.07 }, nmea: { last_line: '$GNGGA' } }, lidar: [{ ok: true, latitude: 1 }] };
  assert.deepEqual(withoutPlaces(x), { state: 'IDLE', gnss: '(removed)', lidar: [{ ok: true, latitude: '(removed)' }] });
});

const about = { name: 'Blue', app: '0.4.7', phone: 'android 35', info: null, status: demo.status(), now: new Date(0) };

test('the report has everything, one question at a time, and names what failed', async () => {
  let open = 0;
  const asked: string[] = [];
  const answers: Record<string, unknown> = {
    '/v1/statistics': await demo.maintenance.statistics(), '/v1/logs/starts': await demo.maintenance.starts(),
    '/v1/surveys': { surveys: [{ id: 'now', active: true }, { id: 'a b', active: false }] }, '/v1/surveys/a%20b/files': { files: [{ path: 'c_0001/status0001.json' }, { path: 'c_0001/status0002.json' }, { path: 'c_0001/lidar0002.laz' }] },
    '/v1/surveys/a%20b/files/c_0001/status0002.json': { state: 'SCANNING', gnss: { x: 48.07 } },
  };
  const { maintenance } = calls(async (method, path) => {
    assert.equal(++open, 1, 'two questions at once');
    asked.push(`${method} ${path}`);
    await new Promise((done) => setTimeout(done, 1));
    open--;
    if (path.includes('part=kernel')) return { code: 503, body: '{"error":"busy","message":"The log is being read already."}' };
    if (path.startsWith('/v1/logs/lidar')) return { code: 200, body: JSON.stringify(await demo.maintenance.lidarEvents(0)) };
    if (path.startsWith('/v1/logs?')) return { code: 200, body: JSON.stringify({ part: 'x', start: 0, lines: 1, cut: true, limited: false, text: `text of ${path}` }) };
    return answers[path] ? { code: 200, body: JSON.stringify(answers[path]) } : { code: 404, body: 'Not Found' };
  });
  const steps: number[] = [];
  const text = (await report(maintenance, about, (done, all) => { steps.push(done); assert.equal(all, 17); }))!;
  assert.deepEqual(steps, Array.from({ length: 17 }, (_, i) => i));
  assert.equal(asked.filter((a) => a.includes('/v1/logs?')).length, 12);
  assert.ok(asked.every((a) => a.startsWith('GET ')));
  for (const part of ['Report about the scanner Blue', '1041 of 1041', 'status0002.json', 'SCANNING', 'text of /v1/logs?part=recorder&start=-1&level=all', 'Found: DEMO', 'Not available: The log is being read already.', '1 before', 'There is more in the log'])
    assert.ok(text.includes(part), part);
  assert.doesNotMatch(text, /48\.07/);
});

test('the report ends when nobody waits for it, and old software is named', async () => {
  let left = 3;
  assert.equal(await report(demo.maintenance, about, () => {}, () => left-- > 0), null);
  assert.equal(left, -1);
  const { maintenance } = calls(async () => ({ code: 404, body: '404: Not Found' }));
  await assert.rejects(maintenance.statistics(), (e: Refused) => e.code === 404);
  assert.match((await report(maintenance, about, () => {}))!, /Statistics\n=+\nNot available: The scanner answered 404/);
});

test('the invented scanner obeys its switch', async () => {
  const m: Maintenance = new DemoScanner().maintenance;
  assert.deepEqual(await m.allow('statistics', false), { statistics: 'off', logs: 'on' });
  await assert.rejects(m.statistics());
  await m.log('recorder', 0, false);
  await m.allow('statistics', true);
  await m.statistics();
});
