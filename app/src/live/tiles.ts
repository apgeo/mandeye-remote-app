// The points of a map in cubes, so that a map of any length can be drawn: cubes out of view are skipped, far ones get
// fewer points. MapTiles.kt does the same on Android, and is checked with the same numbers.
import { type Matrix, POINT_BYTES } from './messages.ts';

export const TILE = 1000; // cm, the side of a cube
const TAIL = 2048;
const SHARE = 256; // of ranks

/** 0 to 255, the same for all points of a cell of 8 cm. The scanner calculates the same, see spread.py. */
export function rank(x: number, y: number, z: number): number {
  let h = Math.imul(x >> 3, 73856093) ^ Math.imul(y >> 3, 19349669) ^ Math.imul(z >> 3, 83492791);
  h = Math.imul(h ^ (h >>> 15), 0x2c1b3c6d);
  return (h ^ (h >>> 12)) & 255;
}

/** Puts points in the order of their rank, so that any first part of them is spread evenly. */
function sort(data: Int16Array<ArrayBuffer>, from: number, to: number) {
  const words = new Uint32Array(data.buffer);
  const old = words.slice(2 * from, 2 * to);
  const next = new Uint32Array(SHARE + 1).fill(from);
  const counts = new Uint32Array(SHARE);
  for (let i = 1; i < old.length; i += 2) counts[old[i] >>> 24]++;
  for (let r = 0; r < SHARE; r++) next[r + 1] = next[r] + counts[r];
  for (let i = 0; i < old.length; i += 2) {
    const k = 2 * next[old[i + 1] >>> 24]++;
    words[k] = old[i];
    words[k + 1] = old[i + 1];
  }
}

/** One cube. Points as in the messages, counted from its corner, with the rank in the last byte. */
export class Tile {
  data = new Int16Array(4 * 64);
  count = 0;
  /** So many are in the order of their rank; those after them, the newest, are in an order of their own. */
  sorted = 0;
  /** So many have not changed since the graphics memory got them. */
  sent = 0;
  low = [TILE, TILE, TILE];
  high = [0, 0, 0];
  readonly corner: number[];

  constructor(corner: number[]) {
    this.corner = corner;
  }

  add(x: number, y: number, z: number, last: number) {
    if (4 * this.count === this.data.length) {
      const larger = new Int16Array(2 * this.data.length);
      larger.set(this.data);
      this.data = larger;
    }
    const at = 4 * this.count++;
    this.data[at] = x;
    this.data[at + 1] = y;
    this.data[at + 2] = z;
    this.data[at + 3] = last;
    if (x < this.low[0]) this.low[0] = x;
    if (y < this.low[1]) this.low[1] = y;
    if (z < this.low[2]) this.low[2] = z;
    if (x > this.high[0]) this.high[0] = x;
    if (y > this.high[1]) this.high[1] = y;
    if (z > this.high[2]) this.high[2] = z;
  }

  /** Before drawing: puts what is new in order; everything the first time, and whenever there is much that is new. @return the first point to send, or count */
  settle(): number {
    if (this.sent === this.count) return this.count;
    if (!this.sent || this.count - this.sorted > Math.max(TAIL, this.sorted / 4)) this.sorted = this.sent = 0;
    sort(this.data, this.sorted, this.count);
    const first = Math.min(this.sent, this.sorted);
    if (!this.sorted) this.sorted = this.count;
    this.sent = this.count;
    return first;
  }

  thin(below: number) {
    let [to, sorted] = [0, 0];
    for (let i = 0; i < this.count; i++) {
      if ((this.data[4 * i + 3] >> 8 & 255) >= below) continue;
      this.data.copyWithin(4 * to++, 4 * i, 4 * i + 4);
      if (i < this.sorted) sorted = to;
    }
    this.count = to;
    this.sorted = sorted;
    this.sent = 0;
    this.data = this.data.slice(0, 4 * Math.max(64, to));
  }
}

export class Tiles {
  all = new Map<number, Tile>();
  count = 0;
  /** Of all points there were, one in 2 ** step is kept. */
  step = 0;
  private limit: number;

  constructor(most: number) {
    this.limit = most;
  }

  set most(value: number) {
    this.limit = value;
    this.fit();
  }

  /** Points as sent, counted from this place in cm. */
  add(points: Uint8Array, place: readonly number[] = [0, 0, 0]) {
    const n = points.length / POINT_BYTES;
    const p = new Int16Array(points.buffer, points.byteOffset, 4 * n);
    const below = SHARE >> this.step;
    let tile: Tile | undefined;
    let last = NaN;
    for (let i = 0; i < 4 * n; i += 4) {
      const [x, y, z] = [p[i] + place[0], p[i + 1] + place[1], p[i + 2] + place[2]];
      const r = rank(x, y, z);
      if (r >= below) continue;
      const [a, b, c] = [Math.floor(x / TILE), Math.floor(y / TILE), Math.floor(z / TILE)];
      const key = ((a + 65536) * 131072 + b + 65536) * 131072 + c + 65536;
      if (key !== last) {
        tile = this.all.get(key);
        if (!tile) this.all.set(key, tile = new Tile([a * TILE, b * TILE, c * TILE]));
        last = key;
      }
      tile!.add(x - a * TILE, y - b * TILE, z - c * TILE, r << 8 | p[i + 3] & 255);
      this.count++;
    }
    this.fit();
  }

  /** The scanner, or the limit of this phone, gives up every second point. */
  thin(step: number) {
    if (step <= this.step) return;
    this.step = step;
    this.count = 0;
    for (const t of this.all.values()) {
      t.thin(SHARE >> step);
      this.count += t.count;
    }
  }

  private fit() {
    while (this.count > this.limit && this.step < 8) this.thin(this.step + 1);
  }

  /** How far the map goes from this place, in cm. */
  reach(place: readonly number[]): number {
    let most = 0;
    for (const t of this.all.values()) most = Math.max(most, Math.hypot(...t.corner.map((c, i) => Math.max(place[i] - c, c + TILE - place[i]))));
    return most;
  }
}

/** Where the camera puts a point given in cm: x and y from -1 to 1 after a division by the last one, the distance forward in m. */
export function project(m: Matrix, x: number, y: number, z: number): [number, number, number, number] {
  x /= 100; y /= 100; z /= 100;
  return [m[0] * x + m[4] * y + m[8] * z + m[12], m[1] * x + m[5] * y + m[9] * z + m[13], m[2] * x + m[6] * y + m[10] * z + m[14], m[3] * x + m[7] * y + m[11] * z + m[15]];
}

/** True only if nothing of the cube can be in this part of the picture; all of it goes from -1 to 1. */
function outside(t: Tile, m: Matrix, left: number, right: number, bottom: number, top: number): boolean {
  let all = 63; // the sides that every corner is beyond
  for (let i = 0; i < 8 && all; i++) {
    const [x, y, z, w] = project(m, t.corner[0] + (i & 1 ? t.high : t.low)[0], t.corner[1] + (i & 2 ? t.high : t.low)[1], t.corner[2] + (i & 4 ? t.high : t.low)[2]);
    all &= (x < left * w ? 1 : 0) | (x > right * w ? 2 : 0) | (y < bottom * w ? 4 : 0) | (y > top * w ? 8 : 0) | (z < -w ? 16 : 0) | (z > w ? 32 : 0);
  }
  return all !== 0;
}

export type Chosen = { tile: Tile; take: number };

/**
 * The cubes in view, the nearest first, and how many points of each to draw. Everything, if that is not more than the budget;
 * otherwise a far cube, which covers less of the picture, is thinned before a near one.
 * @param eye in cm  @return also how many points are in view
 */
export function choose(tiles: Iterable<Tile>, camera: Matrix, eye: readonly number[], budget: number): { chosen: Chosen[]; inView: number } {
  const list: (Chosen & { weight: number })[] = [];
  let inView = 0;
  for (const tile of tiles) {
    if (!tile.count || outside(tile, camera, -1, 1, -1, 1)) continue;
    let square = 0;
    for (let i = 0; i < 3; i++) square += Math.max(tile.corner[i] + tile.low[i] - eye[i], 0, eye[i] - tile.corner[i] - tile.high[i]) ** 2;
    list.push({ tile, take: tile.count, weight: 1 / Math.max(square, 10_000) });
    inView += tile.count;
  }
  if (inView > budget) {
    // the same number of points for the same part of the picture; what a cube does not have is left to the others
    let [left, weights] = [budget, list.reduce((sum, c) => sum + c.weight, 0)];
    for (const c of list.sort((a, b) => a.tile.count / a.weight - b.tile.count / b.weight)) {
      c.take = Math.min(c.tile.count, Math.max(1, Math.floor(left * c.weight / weights)));
      left = Math.max(0, left - c.take);
      weights -= c.weight;
    }
  }
  return { chosen: list.sort((a, b) => b.weight - a.weight), inView };
}

/** How many points the next picture may have, after one with so many took ms. */
export function nextBudget(budget: number, drawn: number, ms: number, wantedMs: number, least: number, most: number): number {
  if (ms > wantedMs) budget = Math.min(budget, drawn * Math.max(0.5, wantedMs / ms));
  else if (ms < 0.6 * wantedMs && drawn > 0.9 * budget) budget *= 1.2;
  return Math.round(Math.min(most, Math.max(least, budget)));
}

/**
 * The point under the finger, in cm; null if there is none. The nearest to the finger counts, but not one that is hidden
 * behind a wall: first only a small part of the picture is searched, and there what is in front.
 * @param x, y from the upper left corner of the picture  @param radius how far beside the finger a point may be, in the same unit
 */
export function pick(tiles: Iterable<Tile>, camera: Matrix, x: number, y: number, width: number, height: number, radius: number): number[] | null {
  const [cx, cy] = [2 * x / width - 1, 1 - 2 * y / height];
  const [mx, my] = [2 * radius / width, 2 * radius / height];
  const found: { off: number; w: number; tile: Tile; i: number }[] = [];
  for (const tile of tiles) {
    if (outside(tile, camera, cx - mx, cx + mx, cy - my, cy + my)) continue;
    for (let i = 0; i < tile.count; i++) {
      const [px, py, , w] = project(camera, tile.corner[0] + tile.data[4 * i], tile.corner[1] + tile.data[4 * i + 1], tile.corner[2] + tile.data[4 * i + 2]);
      if (w < 0.1) continue;
      const off = Math.hypot((px / w - cx) / mx, (py / w - cy) / my);
      if (off <= 1) found.push({ off, w, tile, i });
    }
  }
  for (const near of [0.25, 0.5, 1]) {
    const here = found.filter((f) => f.off <= near).sort((a, b) => a.w - b.w);
    if (!here.length) continue;
    let best = here[0]; // of the points in front, up to the first gap behind them
    for (let k = 1; k < here.length && here[k].w - here[k - 1].w <= Math.max(0.5, 0.05 * here[k].w); k++) if (here[k].off < best.off) best = here[k];
    const { tile, i } = best;
    return tile.corner.map((c, k) => c + tile.data[4 * i + k]);
  }
  return null;
}

/** The way walked: a place every 10 cm, for very long ways every 20 or more. */
export class Way {
  /** x, y, z in cm and the metres walked until there */
  data: Float32Array<ArrayBuffer>;
  steps = 0;
  /** So many have not changed since the graphics memory got them. */
  sent = 0;
  private gap = 10;

  constructor(capacity: number) {
    this.data = new Float32Array(4 * capacity);
  }

  add(x: number, y: number, z: number, walked: number) {
    const last = 4 * (this.steps - 1);
    if (this.steps && Math.hypot(x - this.data[last], y - this.data[last + 1], z - this.data[last + 2]) <= this.gap) return;
    if (4 * this.steps === this.data.length) { // every second one is enough
      for (let i = 0; i < this.steps; i += 2) this.data.copyWithin(2 * i, 4 * i, 4 * i + 4);
      this.steps = Math.ceil(this.steps / 2);
      this.sent = 0;
      this.gap *= 2;
    }
    this.data.set([x, y, z, walked], 4 * this.steps++);
  }

  /** Metres walked until the scanner was next to this place for the first time; null without a way. */
  walkedTo(place: readonly number[]): number | null {
    const off = (i: number) => Math.hypot(place[0] - this.data[4 * i], place[1] - this.data[4 * i + 1], place[2] - this.data[4 * i + 2]);
    let near = Infinity;
    for (let i = 0; i < this.steps; i++) near = Math.min(near, off(i));
    near += 100; // the way back may lead by a little nearer
    let best = -1;
    for (let i = 0; i < this.steps; i++) {
      if (off(i) > near) {
        if (best >= 0) break;
      } else if (best < 0 || off(i) < off(best)) best = i;
    }
    return best < 0 ? null : this.data[4 * best + 3];
  }

  clear() {
    this.steps = this.sent = 0;
    this.gap = 10;
  }
}
