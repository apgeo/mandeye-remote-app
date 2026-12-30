// The sign for the scanner in the picture: an arrowhead that lies flat in space, with the same size on the screen at every zoom.
// Arrowhead.kt does the same on Android, and is checked with the same numbers.
import type { Matrix } from './messages.ts';

const SHAPE = [[1, 0], [-0.75, 0.65], [-0.35, 0], [-0.75, -0.65]]; // tip, left, notch, right: forward and to the left
const TRIANGLES = [0, 1, 2, 0, 2, 3];
const FLATTEST = 0.75; // height by width of what lies flat: seen from lower down it is not drawn flatter, or its tip could not be told from its corners
const EDGE = 0.14; // of the size
const STEEP = [0.2, 0.5]; // length of "forward" seen from above, from which it counts as steep up or down; below the first only the sides of the scanner tell

/**
 * Where the scanner points to, seen from above: x, y of length 1. When it looks steeply up or down, "forward" says nothing any more and would
 * swing to and fro. Its left side still does: forward is at a right angle to it.
 * @param before the last answer, because the sides alone leave two ways
 */
export function heading(pose: Matrix, before: number[] | null): number[] {
  const flat = Math.hypot(pose[0], pose[1]);
  const straight = Math.min(1, Math.max(0, (flat - STEEP[0]) / (STEEP[1] - STEEP[0])));
  let [x, y] = straight ? [pose[0] / flat * straight, pose[1] / flat * straight] : [0, 0];
  if (straight < 1) {
    const side = [pose[5], -pose[4]];
    const like = before ?? pose;
    const f = (1 - straight) / (Math.hypot(...side) || 1) * (side[0] * like[0] + side[1] * like[1] < 0 ? -1 : 1);
    x += f * side[0];
    y += f * side[1];
  }
  const length = Math.hypot(x, y);
  return length > 0.001 ? [x / length, y / length] : before ?? [1, 0];
}

/** Remembers the last answer, but only for one view: in the map the scanner points elsewhere than in the live view. */
export class Heading {
  private last: number[] | null = null;
  private map = false;

  forget() {
    this.last = null;
  }

  of(pose: Matrix, map: boolean): number[] {
    if (map !== this.map) this.last = null;
    this.map = map;
    return this.last = heading(pose, this.last);
  }
}

/** Two times two triangles as x, y in pixels from the place of the scanner, y upwards: first the dark edge, then the arrowhead. turn, height: of the viewer, in degrees */
export function arrowhead([dx, dy]: number[], turn: number, height: number, size: number): Float32Array<ArrayBuffer> {
  const [a, h] = [turn * Math.PI / 180, height * Math.PI / 180];
  const [sinA, cosA] = [Math.sin(a), Math.cos(a)];
  const from = height < 0 ? -1 : 1; // seen from below, what is further forward is lower in the picture
  const steep = from * Math.max(FLATTEST, Math.abs(Math.sin(h)));
  const inner = SHAPE.map(([f, l]) => {
    const [x, y] = [f * dx - l * dy, f * dy + l * dx];
    return [size * (sinA * x - cosA * y), size * steep * (cosA * x + sinA * y)];
  });
  const outer = inner.map(([x, y], i) => {
    const normal = ([ax, ay]: number[], [bx, by]: number[]) => {
      const f = from / Math.hypot(bx - ax, by - ay);
      return [f * (by - ay), -f * (bx - ax)];
    };
    const [m, n] = [normal(inner[(i + 3) % 4], [x, y]), normal([x, y], inner[(i + 1) % 4])];
    const f = EDGE * size / Math.max(0.25, 1 + m[0] * n[0] + m[1] * n[1]); // not endlessly long at a sharp corner
    return [x + f * (m[0] + n[0]), y + f * (m[1] + n[1])];
  });
  return new Float32Array([outer, inner].flatMap((shape) => TRIANGLES.flatMap((i) => shape[i])));
}
