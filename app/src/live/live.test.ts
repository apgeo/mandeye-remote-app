import assert from 'node:assert/strict';
import { createServer, type ServerResponse } from 'node:http';
import type { AddressInfo } from 'node:net';
import { test } from 'node:test';
import type { LiveInfo } from '../view.ts';
import { level, liveAddress, type LiveMessage, liveReader, type MapMessage, mapReader, type MessageReader } from './messages.ts';
import { cameraMatrix, markPlaces, pictureSize } from './renderer.ts';
import { follow } from './stream.ts';
import { Whereabouts } from './whereabouts.ts';

// made by gateway/tests, the same as in LinkTest.kt: two points, 3 packets missed, gravity (0.1, 0, 0.995)
const LIVE = Buffer.from('4d5043310200000015cd5b070000000000000300' + '64000000e3030000' + '0a00ecff1e002500' + 'ff7f0080000001' + '00', 'hex');
const message = (kind: string, body = Buffer.alloc(0)) => {
  const head = Buffer.from(kind + '....');
  head.writeUInt32LE(body.length, 4);
  return Buffer.concat([head, body]);
};
const pose = (status: number, breaks: number, place: number[], turn: number[], walked: number) => {
  const b = Buffer.alloc(48);
  b.writeInt32LE(status, 8);
  b.writeInt32LE(breaks, 12);
  [...place, ...turn, walked].forEach((v, i) => b.writeFloatLE(v, 16 + 4 * i));
  return message('MPP1', b);
};
const points = (n: number) => message('MPM1', Buffer.from(Int16Array.from({ length: 4 * n }, (_, i) => i - 100).buffer));
const HALF = Math.SQRT1_2; // a quarter turn to the left
const MAP = Buffer.concat([message('MPX1'), pose(3, 2, [1, 2, 3], [0, 0, HALF, HALF], 9.5), points(3), message('MPM1'), points(1)]);

function inPieces<T>(reader: MessageReader<T>, data: Buffer, size: number): T[] {
  const out: T[] = [];
  for (let i = 0; i < data.length; i += size) {
    const piece = Uint8Array.from(data.subarray(i, i + size));
    out.push(...reader.push(piece));
    piece.fill(0xee); // the network may use its memory again, so nothing may point into it
  }
  return out;
}

test('live pictures are read however the network cuts them', () => {
  const data = Buffer.concat([LIVE, LIVE.subarray(0, 0), LIVE, LIVE]);
  for (let size = 1; size <= data.length; size++) {
    const got = inPieces<LiveMessage>(liveReader(), data, size);
    assert.equal(got.length, 3, `pieces of ${size}`);
    for (const m of got) {
      assert.deepEqual([m.count, m.lidar, m.missed, m.gravity], [2, 0, 3, [0.1, 0, 0.995]]);
      assert.deepEqual([...m.points], [...LIVE.subarray(28)]);
    }
  }
  const empty = Buffer.from(LIVE.subarray(0, 28));
  empty.writeUInt32LE(0, 4);
  assert.deepEqual([...liveReader().push(Buffer.concat([empty, empty]))].map((m) => m.count), [0, 0]);
});

test('way and map are read however the network cuts them', () => {
  for (let size = 1; size <= MAP.length; size++) {
    const got = inPieces<MapMessage>(mapReader(), MAP, size);
    assert.deepEqual(got.map((m) => m.kind), ['new', 'pose', 'points', 'points', 'points'], `pieces of ${size}`);
    const [, p, three, none, one] = got as [MapMessage, MapMessage & { kind: 'pose' }, ...(MapMessage & { kind: 'points' })[]];
    assert.deepEqual([p.status, p.breaks, p.walked], [3, 2, 9.5]);
    [0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 1, 0, 1, 2, 3, 1].forEach((v, i) => assert.ok(Math.abs(p.pose[i] - v) < 1e-6));
    assert.deepEqual([three.count, none.count, one.count], [3, 0, 1]);
    assert.deepEqual([...new Int16Array(three.points.buffer)], Array.from({ length: 12 }, (_, i) => i - 100));
  }
});

test('wrong sizes and unknown kinds end the stream', () => {
  const size = (kind: string, n: number) => { const m = message(kind); m.writeUInt32LE(n, 4); return m; };
  for (const bad of [size('MPM1', 4_000_008), size('MPM1', 0xffffffff), size('MPM1', 7), size('MPP1', 40), size('MPP1', 0), message('MPX2'), message('HTTP')]) {
    assert.throws(() => [...mapReader().push(bad)], /Wrong size|Unknown message/);
    assert.throws(() => [...mapReader().push(Buffer.concat([MAP, bad]))], /Wrong size|Unknown message/); // also later
    const reader = mapReader();
    assert.equal([...reader.push(bad.subarray(0, 5))].length, 0);
    assert.throws(() => [...reader.push(bad.subarray(5))]);
  }
  const many = Buffer.from(LIVE);
  many.writeUInt32LE(100_001, 4);
  assert.throws(() => [...liveReader().push(many)], /Wrong number/);
  assert.throws(() => [...liveReader().push(message('MPX1', Buffer.alloc(40)))], /Not a live picture/);
});

test('address, levelling and camera', () => {
  assert.equal(liveAddress('http://10.55.0.1:8080'), 'http://10.55.0.1:8081');
  assert.equal(liveAddress('http://scanner'), 'http://scanner:81');
  const apply = (m: ArrayLike<number>, v: number[]) => [0, 1, 2, 3].map((r) => [0, 1, 2, 3].reduce((sum, c) => sum + m[4 * c + r] * v[c], 0));
  for (const g of [[0, 0, 1], [0.5, -0.3, 0.8], [0, 0, -1], [1, 0, 0]]) {
    const up = apply(level(g), [...g.map((x) => x / Math.hypot(...g)), 0]);
    [0, 0, 1].forEach((v, i) => assert.ok(Math.abs(up[i] - v) < 1e-5, `${g}`));
  }
  assert.equal(level([0, 0, 0])[0], 1);
  // From behind: the scanner in the middle, forward is up on the screen, its left on the left. From above the same.
  for (const [height, distance] of [[25, 7], [89, 14]]) {
    const at = (p: number[]) => { const [x, y, , w] = apply(cameraMatrix(0, height, distance, [1, 2, 3], 0.5), [...p, 1]); return [x / w, y / w, w]; };
    const middle = at([1, 2, 3]);
    assert.ok(Math.hypot(middle[0], middle[1]) < 1e-5 && Math.abs(middle[2] - distance) < 1e-4);
    assert.ok(at([2, 2, 3])[1] > 0.01 && Math.abs(at([2, 2, 3])[0]) < 1e-5);
    assert.ok(at([1, 3, 3])[0] < -0.01);
  }
});

test('stream: live, silent, ended, refused, new map only once, closed at once', async () => {
  const open = new Set<ServerResponse>();
  const asked: string[] = [];
  let answer: (r: ServerResponse) => void = () => {};
  const server = createServer((q, r) => {
    asked.push(`${q.url} ${q.headers['x-mandeye-token']}`);
    open.add(r);
    r.on('close', () => open.delete(r));
    answer(r);
  });
  await new Promise<void>((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${(server.address() as AddressInfo).port - 1}`;
  const got = { live: [] as LiveMessage[], map: [] as MapMessage[] };
  const sink = { live: (m: LiveMessage) => { got.live.push(m); }, map: (m: MapMessage) => { got.map.push(m); }, get pictures() { return got.live.length; }, mapNumber: 5 };
  const until = async (what: string, condition: () => boolean, limit = 9000) => {
    for (const end = Date.now() + limit; !condition(); await new Promise((d) => setTimeout(d, 10))) assert.ok(Date.now() < end, what);
  };
  const run = (map: boolean, begin = false) => {
    const told: LiveInfo[] = [];
    return { told, end: follow({ url, token: 't', map, begin, pointsPerSecond: 40000 }, sink, (i) => told.push(i)) };
  };

  // the map: whole messages in odd pieces, a damaged one, then again without beginning a new map
  answer = (r) => { r.write(MAP.subarray(0, 30)); setTimeout(() => r.write(Buffer.concat([MAP.subarray(30), message('XXXX')])), 20); };
  const a = run(true, true);
  await until('two connections', () => asked.length === 2);
  assert.deepEqual(asked, ['/v1/map?large=1&new=1 t', '/v1/map?large=1 t']);
  assert.deepEqual(got.map.slice(0, 5).map((m) => m.kind), ['new', 'pose', 'points', 'points', 'points']);
  assert.deepEqual(a.told.slice(0, 3).map((i) => [i.state, i.tracking, i.breaks, i.walked]), [['connecting', 0, 0, 0], ['live', 3, 2, 9.5], ['unavailable', 0, 0, 0]]);
  assert.deepEqual(a.told.slice(0, 3).map((i) => i.place), [undefined, [1, 2, 3], undefined]);
  a.end();
  await until('closed', () => !open.size);

  // a map that is already long: the way first, then the points, and it says how much of it is there
  const pose8 = pose(1, 0, [1, 2, 3], [0, 0, 0, 1], 9.5);
  const two = message('MPM1', Buffer.alloc(16));
  answer = (r) => { r.write(Buffer.concat([message('MPX2', Buffer.from([1, 0, 0, 0, 4, 0, 0, 0])), pose8, two])); setTimeout(() => r.write(Buffer.concat([two, pose8])), 700); };
  const l = run(true);
  await until('all of the map', () => l.told.some((i) => i.state === 'live' && i.loading === undefined));
  assert.deepEqual(l.told.map((i) => [i.state, i.loading]), [['connecting', undefined], ['live', 0], ['live', undefined]]);
  l.end();
  await until('closed', () => !open.size);

  // the live view: told about twice a second, then the lidar falls silent
  let pictures: NodeJS.Timeout;
  const other = Buffer.from(LIVE);
  other.writeUInt8(1, 16); // of a second lidar
  answer = (r) => { let n = 0; pictures = setInterval(() => (n++ < 60 ? r.write(Buffer.concat([LIVE, other])) : clearInterval(pictures)), 20); };
  const b = run(false);
  await until('silent', () => b.told.some((i) => i.state === 'silent'));
  assert.ok(got.live.length === 60 && got.live.every((m) => m.lidar === 0));
  const live = b.told.filter((i) => i.state === 'live');
  assert.ok(live.length >= 1 && live.length <= 3, `${live.length}`);
  assert.ok(live[0].pictures > 20 && live[0].pictures <= 55 && live[0].missed > 0, JSON.stringify(live[0]));
  assert.ok(asked.at(-1)!.startsWith('/v1/live?points_per_second=40000'));
  b.end();
  await until('closed', () => !open.size);

  answer = (r) => { r.writeHead(503).end(); };
  const c = run(false);
  await until('unavailable', () => c.told.some((i) => i.state === 'unavailable'));
  c.end();
  const [told, count] = [c.told.length, asked.length];
  await new Promise((d) => setTimeout(d, 1800));
  assert.deepEqual([c.told.length, asked.length], [told, count]); // nothing more after the end
  server.close();
});

test('marks and size of the picture', () => {
  assert.deepEqual([...markPlaces([[1, -2.5, 0.25], [NaN, 0, 0], [0, Infinity, 0], [1, 2], [999, -999, 1], [1, 1, 1, 1]])], [100, -250, 25, 0, 99900, -99900, 100, 0, 100, 100, 100, 1]);
  assert.equal(markPlaces([]).length, 0);
  assert.deepEqual(pictureSize(1080, 1920), [450, 800]);
  assert.deepEqual(pictureSize(1600, 900), [800, 450]);
  assert.deepEqual(pictureSize(300, 150), [300, 150]);
  assert.deepEqual(pictureSize(5000, 1), [800, 1]);
});

test('messages of large maps: number, points far from the origin, thinning', () => {
  const far = Buffer.alloc(12 + 8);
  [40000, -20000, 0].forEach((v, i) => far.writeInt32LE(v, 4 * i));
  far.writeInt16LE(-7, 12);
  const eight = Buffer.from([1, 0, 0, 128, 7, 0, 0, 0]);
  const data = Buffer.concat([message('MPX2', eight), message('MPM2', far), message('MPS1', Buffer.from([2, 0, 0, 0]))]);
  for (let size = 1; size <= data.length; size++) {
    const [begin, points, thin] = inPieces<MapMessage>(mapReader(), data, size) as [MapMessage & { kind: 'new' }, MapMessage & { kind: 'points' }, MapMessage & { kind: 'thin' }];
    assert.deepEqual([begin.map, begin.points, points.count, points.place, thin.step], [0x80000001, 7, 1, [40000, -20000, 0], 2]);
    assert.equal(new Int16Array(points.points.buffer, points.points.byteOffset)[0], -7);
  }
  for (const bad of [message('MPX2'), message('MPS1', Buffer.alloc(8)), message('MPS1', Buffer.from([32, 0, 0, 0])), message('MPM2', Buffer.alloc(8)), message('MPM2', Buffer.alloc(16))]) assert.throws(() => [...mapReader().push(bad)], /Wrong (size|step)/);
});

test('where the scanner was at some time, by the time of the lidar', () => {
  const pose = (time: number, status: 0 | 1 | 2 | 3 = 1): MapMessage => ({ kind: 'pose', status, breaks: 0, walked: 0, time, pose: new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, time / 1000, 2, 3, 1]) }); // 1 m/s
  const here = new Whereabouts();
  const phone = 5_000_000; // this computer's time when the lidar's clock was 0
  const check = (from: number, to: number) => { for (let t = from; t <= to; t += 300) assert.ok(Math.abs(here.at(phone + t)![0] - t / 1000) < 0.61, `${t}`); };
  assert.equal(here.at(0), null);
  here.step({ kind: 'new' }, phone + 100_000);
  for (let s = 0; s < 100; s++) here.step(pose(s * 1000), phone + 100_000); // the way so far, at once
  assert.equal(here.at(phone + 100_000), null, 'not all of it has come');
  for (let i = 1; i <= 100; i++) here.step(pose(99_000 + 100 * i), phone + 99_000 + 100 * i + 50);
  check(60_000, 109_000);
  assert.equal(here.at(phone + 111_000), null, 'not yet');
  for (let i = 1; i <= 100; i++) here.step(pose(109_000 + 100 * i), phone + 119_500); // a gap in the WiFi, then all at once
  check(105_000, 119_000);
  here.step({ kind: 'new' }, phone + 200_000); // the link was lost for longer
  for (let s = 0; s < 200; s++) here.step(pose(s * 1000), phone + 200_000);
  here.step(pose(199_900), phone + 200_000); // the last place, which can be old
  assert.equal(here.at(phone + 199_900), null, 'not sure yet');
  here.step(pose(200_000), phone + 200_100);
  check(119_000, 199_900);
  here.step(pose(200_100, 3), phone + 200_200);
  assert.equal(here.at(phone + 200_200), null, 'lost');
  here.step(pose(5000), phone + 201_000);
  assert.equal(here.at(phone + 150_000), null, 'the clock was set back');
  here.clear();
  for (const time of [1000, 2000, 3000, 3900]) here.step(pose(time), phone + 64_000); // the calculation has been silent for a minute
  assert.equal(here.at(phone + 64_000), null, 'only old places');
});
