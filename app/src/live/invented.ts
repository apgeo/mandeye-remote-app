// Invented points for measuring: a winding passage as in simulator/make_replay.py, in the messages of the scanner.
import { type LiveMessage, type MapMessage, POINT_BYTES, STILL } from './messages.ts';

const PER_METRE = 1800; // about one point for every 8 x 8 cm of wall, like the points that track.py sends
const LENGTH = 600; // metres; then the next passage beside it, because a map reaches 320 m from its origin
const PART = 3000;

function random(seed: number) { // always the same points
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const middle = (x: number) => [3 * Math.sin(x / 8), 0.5 * Math.sin(x / 5)];

function passage(count: number, place: (i: number) => number, next: () => number): Uint8Array {
  const out = new Int16Array(count * 4);
  for (let i = 0; i < count; i++) {
    const s = place(i);
    const row = Math.floor(s / LENGTH);
    const x = s % LENGTH;
    const a = 2 * Math.PI * next();
    const wall = 1.7 + 0.3 * Math.sin(1.3 * x) + 0.25 * Math.sin(3 * a + x) + 0.1 * Math.sin(7 * a - 2.3 * x) + 0.03 * (next() - 0.5);
    const [y, z] = middle(x);
    out.set([(x - LENGTH / 2) * 100, (15 * row + y + wall * Math.cos(a)) * 100, (z + wall * Math.sin(a)) * 100, 60 + 195 * next()], 4 * i);
  }
  return new Uint8Array(out.buffer);
}

/** A map of so many points with the way through it. The scanner stands where it ends. */
export function* inventedMap(count: number): Generator<MapMessage> {
  const next = random(360);
  yield { kind: 'new' };
  for (let first = 0; first < count; first += PART) {
    const n = Math.min(PART, count - first);
    yield { kind: 'points', count: n, points: passage(n, (i) => (first + i) / PER_METRE, next) };
    const s = (first + n) / PER_METRE;
    const [y, z] = middle(s % LENGTH);
    const pose = STILL.slice();
    pose.set([s % LENGTH - LENGTH / 2, 15 * Math.floor(s / LENGTH) + y, z], 12);
    yield { kind: 'pose', status: 1, breaks: 0, walked: s, pose, time: s * 1000 };
  }
}

/** One picture of the live view: a twentieth of a second at 40,000 points per second. */
export function inventedPicture(number: number): LiveMessage {
  const next = random(number);
  const points = passage(2000, () => 292 + 16 * next() ** 2 * (next() < 0.7 ? 1 : -0.4), next);
  const p = new Int16Array(points.buffer);
  const [y, z] = middle(292);
  for (let i = 0; i < p.length; i += 4) p.set([p[i] + 800, p[i + 1] - y * 100, p[i + 2] - z * 100], i); // seen from the scanner
  return { count: points.length / POINT_BYTES, lidar: 0, missed: 0, gravity: [0, 0, 1], points };
}
