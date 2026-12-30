import assert from 'node:assert/strict';
import { test } from 'node:test';
import { arrowhead, Heading, heading } from './arrowhead.ts';
import type { Matrix } from './messages.ts';

const D = Math.PI / 180;
/** First rolled about its forward axis, then its front lifted, then turned to the left; in degrees */
function pose(turn: number, lift: number, roll = 0): Matrix {
  const [ct, st, cl, sl, cr, sr] = [turn, lift, roll].flatMap((v) => [Math.cos(v * D), Math.sin(v * D)]);
  return new Float32Array([ct * cl, st * cl, sl, 0, -st * cr + ct * sl * sr, ct * cr + st * sl * sr, -cl * sr, 0, -st * sr - ct * sl * cr, ct * sr - st * sl * cr, cl * cr, 0, 1, 2, 3, 1]);
}
const degrees = ([x, y]: number[]) => Math.round(Math.atan2(y, x) / D);
const near = (a: number, b: number, by: number) => assert.ok(Math.abs(((a - b + 540) % 360) - 180) <= by, `${a} is not near ${b}`);

test('heading: also tilted, looking steeply up or down, and upside down', () => {
  for (const turn of [0, 40, -130]) {
    for (const lift of [0, 30, -45, 70, 85, 89.9, -70, -89.9]) near(degrees(heading(pose(turn, lift), null)), turn, 1);
    for (const roll of [30, 90, -90, 180]) near(degrees(heading(pose(turn, 0, roll), null)), turn, 1);
  }
  assert.deepEqual(heading(new Float32Array(16), null), [1, 0]);
  assert.deepEqual(heading(new Float32Array(16), [0, 1]), [0, 1]);
});

test('heading: does not jump while the scanner is lifted to the top and a little beyond, or sways there', () => {
  let last = heading(pose(20, 0, 8), null);
  for (let lift = 1; lift <= 100; lift++) {
    const now = heading(pose(20, lift, 8), last);
    near(degrees(now), degrees(last), 4);
    last = now;
  }
  near(degrees(last), 20, 15);
  for (let i = 0; i < 100; i++) {
    const now = heading(pose(20, 90 + 6 * Math.sin(i), 6 * Math.cos(1.7 * i)), last);
    near(degrees(now), 20, 15);
    last = now;
  }
  for (let lift = 100; lift <= 180; lift++) last = heading(pose(20, lift), last); // now it looks backwards
  near(degrees(last), 200, 1);
});

test('heading: after a switch of the view it does not keep the side of the other one', () => {
  const kept = new Heading();
  near(degrees(kept.of(pose(0, 0), false)), 0, 1);
  near(degrees(kept.of(pose(170, 85), true)), 170, 1);
  near(degrees(kept.of(pose(0, 85), false)), 0, 1);
  near(degrees(kept.of(pose(0, 100), false)), 0, 1); // in the same view it does
  kept.forget();
  near(degrees(kept.of(pose(0, 100), false)), 180, 1);
});

const box = (a: Float32Array) => {
  const [x, y] = [0, 1].map((k) => [...a].filter((_, i) => i % 2 === k));
  return { left: Math.min(...x), right: Math.max(...x), low: Math.min(...y), high: Math.max(...y) };
};

test('arrowhead: points where the scanner does, is never only a line, and has an edge all around', () => {
  const tip = (d: number[], turn: number, height: number) => [...arrowhead(d, turn, height, 20).subarray(12, 14)].map(Math.round);
  assert.deepEqual(tip([1, 0], 0, 90), [0, 20]); // from above and behind: up
  assert.deepEqual(tip([0, 1], 0, 90), [-20, 0]); // to the left
  assert.deepEqual(tip([1, 0], 90, 90), [20, 0]); // the viewer has turned to the left
  assert.deepEqual(tip([1, 0], 0, 25), [0, 15]);
  assert.deepEqual(tip([1, 0], 0, 0), [0, 15]);
  assert.deepEqual(tip([1, 0], 180, 5), [0, -15]); // it comes towards the viewer
  assert.deepEqual(tip([1, 0], 0, -89), [0, -20]); // from below
  for (const height of [-89, -20, 0, 10, 25, 60, 89]) for (let turn = 0; turn < 360; turn += 30) {
    const all = arrowhead([1, 0], turn, height, 20);
    assert.ok(all.length === 24 && all.every(Number.isFinite));
    const [edge, inner] = [box(all.subarray(0, 12)), box(all.subarray(12))];
    assert.ok(inner.right - inner.left > 17 && inner.high - inner.low > 17, `${turn} ${height}: ${JSON.stringify(inner)}`);
    for (const d of [inner.left - edge.left, edge.right - inner.right, inner.low - edge.low, edge.high - inner.high]) assert.ok(d > 1.4 && d < 12, `${turn} ${height}: edge of ${d}`);
  }
});

test('arrowhead: the edge of a sharp corner goes no further out than 0.4 of the size, and the others are not cut', () => {
  let most = 0;
  for (const height of [-89, -20, 0, 10, 25, 60, 89]) for (let turn = 0; turn < 360; turn += 5) {
    const all = arrowhead([1, 0], turn, height, 20);
    for (let i = 0; i < 12; i += 2) most = Math.max(most, Math.hypot(all[i] - all[i + 12], all[i + 1] - all[i + 13]));
  }
  assert.ok(most > 7.5 && most < 8, `${most}`);
});

test('arrowhead: the same numbers as on Android', () => {
  const all = [...arrowhead([0.6, 0.8], 30, 25, 20)].map((v) => Math.round(v * 100) / 100);
  assert.deepEqual([all.slice(0, 4), all.slice(12, 16)], [[-11.05, 19.89, -8.44, -20.78], [-7.86, 13.79, -6.06, -14.18]]);
});
