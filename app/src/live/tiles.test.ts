import assert from 'node:assert/strict';
import { test } from 'node:test';
import { describe, drawnText, leg, type Picked, readViewLimits, total, VIEW_LIMITS } from './measuring.ts';
import { cameraMatrix } from './renderer.ts';
import { choose, nextBudget, pick, project, rank, Tiles, Way } from './tiles.ts';

// MapTilesTest.kt has the same numbers.
const RANKS: [number[], number][] = [[[0, 0, 0], 0], [[8, 0, 0], 228], [[7, 7, 7], 0], [[-1, -1, -1], 50], [[100, -250, 30], 21], [[31999, -32000, 5], 17], [[123456, -98765, 4321], 29]];

/** A straight corridor along x: walls at y = -200 and 200 cm, a point every 10 cm in x and z (0 to 240 cm). */
function corridor(metres: number, most = 1e9): Tiles {
  const tiles = new Tiles(most);
  for (let x = 0; x < metres * 100; x += 1000) {
    const p: number[] = [];
    for (let i = x; i < x + 1000; i += 10) for (let z = 0; z < 250; z += 10) for (const y of [-200, 200]) p.push(i - x, y, z, 255);
    tiles.add(new Uint8Array(Int16Array.from(p).buffer), [x, 0, 0]);
  }
  return tiles;
}
const looking = (x: number, distance = 7, height = 25, far = 400) => cameraMatrix(0, height, distance, [x, 0, 1], 0.5, far);
const eye = (x: number, distance = 7, height = 25) => {
  const h = height * Math.PI / 180;
  return [100 * (x - distance * Math.cos(h)), 0, 100 * (1 + distance * Math.sin(h))];
};
const drawn = (r: ReturnType<typeof choose>) => r.chosen.reduce((sum, c) => sum + c.take, 0);

test('the rank of a point is that of the scanner', () => {
  for (const [p, r] of RANKS) assert.equal(rank(p[0], p[1], p[2]), r, `${p}`);
});

test('every point is kept, also far away and below zero, and any first part of a cube is even', () => {
  const tiles = new Tiles(1e9);
  const places = [[-1, -1001, 5], [999, 0, 0], [1000, 0, 0], [250_050, -130_025, -4000]];
  for (const p of places) tiles.add(new Uint8Array(Int16Array.from([0, 0, 0, 200]).buffer), p);
  const found = [...tiles.all.values()].flatMap((t) => Array.from({ length: t.count }, (_, i) => t.corner.map((c, k) => c + t.data[4 * i + k])));
  assert.deepEqual(found, places);

  const long = corridor(60);
  assert.equal(long.count, 60 * 10 * 25 * 2);
  for (const t of long.all.values()) {
    assert.equal(t.settle(), 0);
    assert.equal(t.settle(), t.count); // nothing new
    const ranks = Array.from({ length: t.sorted }, (_, i) => t.data[4 * i + 3] >> 8 & 255);
    assert.ok(ranks.every((r, i) => !i || r >= ranks[i - 1]));
    const half = Array.from({ length: t.count / 4 }, (_, i) => t.data[4 * i]);
    const left = half.filter((x) => x < 500).length / half.length;
    assert.ok(Math.abs(left - 0.5) < 0.08, `${left}`);
  }
});

test('what is new in a cube is sent alone, until it is much', () => {
  const tiles = corridor(10);
  const t = [...tiles.all.values()].find((q) => q.count > 2000)!;
  t.settle();
  const before = t.count;
  for (let i = 0; i < 100; i++) t.add(i, i, i, (i * 37 % 256) << 8);
  assert.equal(t.settle(), before);
  assert.equal(t.sorted, before);
  for (let i = 0; i < 3000; i++) t.add(i % 1000, 1, 1, (i % 256) << 8);
  assert.equal(t.settle(), 0);
  assert.equal(t.sorted, t.count);
});

test('a map over the limit is thinned everywhere alike and goes on', () => {
  const tiles = corridor(400, 60_000); // 200,000 points
  assert.ok(tiles.step === 2 && tiles.count > 40_000 && tiles.count <= 60_000, `${tiles.step} ${tiles.count}`);
  const per100 = [0, 0, 0, 0];
  for (const t of tiles.all.values()) per100[Math.floor(t.corner[0] / 10_000)] += t.count;
  assert.ok(Math.max(...per100) < 1.1 * Math.min(...per100), `${per100}`);
  tiles.thin(1); // the scanner says less than what was already done
  assert.equal(tiles.step, 2);
  tiles.most = 30_000;
  assert.equal(tiles.step, 3);
});

test('cubes out of view are skipped, far ones are thinned first, and nothing without need', () => {
  const tiles = corridor(400);
  const all = choose(tiles.all.values(), looking(200), eye(200), 1e9);
  assert.equal(drawn(all), all.inView);
  assert.ok(all.inView > 0.45 * tiles.count && all.inView < 0.6 * tiles.count, `${all.inView}`); // what is behind is not in view
  const less = choose(tiles.all.values(), looking(200), eye(200), 20_000);
  assert.equal(less.inView, all.inView);
  assert.ok(drawn(less) > 19_000 && drawn(less) <= 20_000 + less.chosen.length, `${drawn(less)}`);
  const share = less.chosen.map((c) => c.take / c.tile.count);
  assert.equal(share[0], 1);
  assert.ok(share.at(-1)! < 0.1 && share.at(-1)! > 0, `${share.at(-1)}`);
  assert.ok(less.chosen.every((c) => c.take >= 1)); // every part of the map leaves a trace
  // from far above everything is in view
  const above = choose(tiles.all.values(), looking(200, 500, 89, 2000), eye(200, 500, 89), 1e9);
  assert.equal(above.inView, tiles.count);
  assert.equal(choose([], looking(0), eye(0), 10).inView, 0);
});

test('the number of points follows the time of a picture', () => {
  const next = (budget: number, points: number, ms: number) => nextBudget(budget, points, ms, 50, 100_000, 3_000_000);
  assert.equal(next(1_000_000, 1_000_000, 100), 500_000);
  assert.equal(next(1_000_000, 1_000_000, 1000), 500_000); // never faster than by half
  assert.equal(next(1_000_000, 300_000, 60), 250_000); // too slow with less than was allowed
  assert.equal(next(1_000_000, 1_000_000, 40), 1_000_000);
  assert.equal(next(1_000_000, 1_000_000, 20), 1_200_000);
  assert.equal(next(1_000_000, 200_000, 5), 1_000_000); // there were no more to draw
  assert.equal(next(120_000, 120_000, 900), 100_000);
  assert.equal(next(2_900_000, 2_900_000, 5), 3_000_000);
});

test('a tap finds the nearest point in front, never empty space', () => {
  const tiles = corridor(60);
  const camera = looking(20);
  const [width, height] = [400, 800];
  const at = (p: number[]) => { const [x, y, , w] = project(camera, p[0], p[1], p[2]); return [(x / w + 1) * width / 2, (1 - y / w) * height / 2]; };
  const tap = ([x, y]: number[], radius = 28) => pick(tiles.all.values(), camera, x, y, width, height, radius);
  for (const p of [[2300, 200, 100], [2500, -200, 50], [3000, 200, 0]]) {
    assert.deepEqual(tap(at(p)), p);
    const [x, y] = at(p);
    const got = tap([x + 2, y - 2])!;
    assert.ok(Math.hypot(...got.map((v, i) => v - p[i])) < 40, `${got}`);
  }
  assert.equal(tap([200, 5]), null); // above the walls there is nothing
  // a point hidden behind the near wall is not taken, though the finger is exactly on it
  const [front, behind] = [[2300, 200, 100], [2500, 400, 100]];
  const both = new Tiles(1e9);
  const side = cameraMatrix(90, 0, 7, [23, 0, 1], 0.5); // looks along y
  both.add(new Uint8Array(Int16Array.from([...front, 0, ...behind, 0]).buffer));
  const [x, y, , w] = project(side, behind[0], behind[1], behind[2]);
  assert.deepEqual(pick(both.all.values(), side, (x / w + 1) * 200, (1 - y / w) * 400, 400, 800, 28), behind); // alone under the finger
  const wall: number[] = [];
  for (let i = 2300; i < 2700; i += 7) for (let z = 0; z < 200; z += 7) wall.push(i, 200, z, 0);
  both.add(new Uint8Array(Int16Array.from(wall).buffer));
  assert.equal(pick(both.all.values(), side, (x / w + 1) * 200, (1 - y / w) * 400, 400, 800, 28)![1], 200);
});

test('the way has room for any length, and tells the metres walked', () => {
  const way = new Way(100);
  for (let i = 0; i <= 5000; i++) way.add(i, 0, 0, i / 100);
  assert.ok(way.steps > 40 && way.steps <= 100, `${way.steps}`);
  assert.ok(Math.abs(way.walkedTo([2000, 300, 50])! - 20) < 1, `${way.walkedTo([2000, 300, 50])}`);
  const back = new Way(10_000); // in and out again, a little nearer to the wall on the way back
  for (let i = 0; i <= 20_000; i += 10) back.add(i, 0, 0, i / 100);
  for (let i = 20_000; i >= 0; i -= 10) back.add(i, 15, 0, 400 - i / 100);
  assert.ok(Math.abs(back.walkedTo([5000, 200, 0])! - 50) < 0.2, `${back.walkedTo([5000, 200, 0])}`);
  way.clear();
  assert.equal(way.walkedTo([0, 0, 0]), null);
  way.add(0, 0, 0, 0);
  way.add(5, 0, 0, 0.05);
  assert.equal(way.steps, 1); // 10 cm at least
});

test('distances', () => {
  assert.deepEqual(leg([1, 1, 1], [4, 5, 13]), { straight: 13, level: 5, up: 12, direction: 307 });
  assert.equal(leg([0, 0, 0], [1, 0, 0]).direction, 0); // where the scanner looked
  assert.equal(leg([0, 0, 0], [0, -1, 0]).direction, 90); // to the right of it
  assert.equal(leg([0, 0, 0], [0, 1, 0]).direction, 270);
  assert.equal(leg([0, 0, 0], [0.01, 0, 3]).direction, null);
  const places: Picked[] = [{ at: [0, 0, 0], walked: 0, mark: false }, { at: [3, 4, 0], walked: null, mark: false }, { at: [3, 4, -2], walked: 12.4, mark: true }];
  assert.equal(total(places), 7);
  assert.equal(describe([]).main, 'Tap the first point');
  assert.deepEqual(describe(places.slice(0, 1)).lines, ['Walked from the start to here: about 0 m']);
  assert.equal(describe(places.slice(0, 2)).main, '5.00 m');
  assert.match(describe(places.slice(0, 2)).lines.join('\n'), /^Horizontal 5.00 m, height \+0.00 m\nDirection 307° in the map, not from north/);
  const three = describe(places);
  assert.equal(three.main, '2.00 m');
  assert.deepEqual(three.lines, ['Horizontal 0.00 m, height −2.00 m', 'Straight up or down', 'Total of 2 distances: 7.00 m', 'Walked from the start to this mark: about 12 m']);
});

test('settings of the view, and what is said about points left out', () => {
  assert.deepEqual(readViewLimits(null), VIEW_LIMITS);
  assert.deepEqual(readViewLimits('damaged'), VIEW_LIMITS);
  assert.deepEqual(readViewLimits('{"millions":8,"pictures":0,"finger":"x"}'), { ...VIEW_LIMITS, millions: 8 });
  assert.equal(drawnText({ share: 1, step: 0, away: true }), null);
  assert.match(drawnText({ share: 0.35, step: 0, away: false })!, /^35 % of the points in view drawn/);
  assert.match(drawnText({ share: 1, step: 2, away: false })!, /1 of 4 points kept, evenly/);
});
