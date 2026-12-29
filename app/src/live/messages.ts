// What the scanner sends for the live view and the map. gateway/mandeye_gateway/live.py and track.py describe the
// formats; LiveMessage.kt reads the same ones on Android.

export const POINT_BYTES = 8;
export type Matrix = Float32Array<ArrayBuffer>; // 4x4, column by column
const MAX_POINTS = 100_000;
const MAX_BYTES = 4_000_000;

/** One picture of the live view. gravity in g, points as sent: x, y, z in cm (int16), brightness, 0 */
export type LiveMessage = { count: number; lidar: number; missed: number; gravity: [number, number, number]; points: Uint8Array };

export type MapMessage =
  | { kind: 'new'; map?: number; points?: number } // everything so far is void. map: its number, so that the same one is recognised after a lost link; points: how many it has already
  | { kind: 'thin'; step: number } // only one in 2 ** step points is left, see rank() in tiles.ts
  | { kind: 'pose'; status: 0 | 1 | 2 | 3; breaks: number; pose: Matrix; walked: number; time: number } // time: of the lidar, in ms
  | { kind: 'points'; count: number; points: Uint8Array; place?: number[] }; // counted from this place, in cm

/** Puts messages together from pieces that may end anywhere. Throws when it is not the expected format. */
export class MessageReader<T> {
  private head: Uint8Array<ArrayBuffer>;
  private body: Uint8Array<ArrayBuffer> | null = null; // null: still reading the head
  private filled = 0;
  private size: (head: DataView, kind: string) => number;
  private make: (head: DataView, kind: string, body: Uint8Array<ArrayBuffer>) => T;

  constructor(headBytes: number, size: (head: DataView, kind: string) => number, make: (head: DataView, kind: string, body: Uint8Array<ArrayBuffer>) => T) {
    this.head = new Uint8Array(headBytes);
    this.size = size;
    this.make = make;
  }

  /** One after the other, so that those before a damaged one are not lost. */
  *push(piece: Uint8Array): Generator<T, void> {
    const head = new DataView(this.head.buffer);
    const kind = () => String.fromCharCode(...this.head.subarray(0, 4));
    let at = 0;
    while (true) {
      const into = this.body ?? this.head;
      const part = piece.subarray(at, at + into.length - this.filled);
      into.set(part, this.filled);
      at += part.length;
      this.filled += part.length;
      if (this.filled < into.length) return;
      this.filled = 0;
      if (this.body) {
        const body = this.body;
        this.body = null;
        yield this.make(head, kind(), body);
      } else this.body = new Uint8Array(this.size(head, kind()));
    }
  }
}

export const liveReader = () => new MessageReader<LiveMessage>(28,
  (head, kind) => {
    if (kind !== 'MPC1') throw new Error('Not a live picture');
    const count = head.getUint32(4, true);
    if (count > MAX_POINTS) throw new Error(`Wrong number of points: ${count}`);
    return count * POINT_BYTES;
  },
  (head, _, points) => ({
    count: points.length / POINT_BYTES, lidar: head.getUint8(16), missed: head.getUint16(18, true),
    gravity: [head.getInt16(20, true) / 1000, head.getInt16(22, true) / 1000, head.getInt16(24, true) / 1000], points,
  }));

export const mapReader = () => new MessageReader<MapMessage>(8,
  (head, kind) => {
    const size = head.getUint32(4, true);
    if (!['MPX1', 'MPX2', 'MPM1', 'MPM2', 'MPS1', 'MPP1'].includes(kind)) throw new Error(`Unknown message ${kind}`);
    if (size > MAX_BYTES || (kind === 'MPP1' && size !== 48) || (kind === 'MPM1' && size % POINT_BYTES) || (kind === 'MPM2' && (size < 12 || (size - 12) % POINT_BYTES))
      || (kind === 'MPX2' && size !== 8) || (kind === 'MPS1' && size !== 4)) throw new Error(`Wrong size: ${size}`);
    return size;
  },
  (_, kind, body): MapMessage => {
    if (kind === 'MPX1') return { kind: 'new' };
    if (kind === 'MPM1') return { kind: 'points', count: body.length / POINT_BYTES, points: body };
    const b = new DataView(body.buffer);
    if (kind === 'MPX2') return { kind: 'new', map: b.getUint32(0, true), points: b.getUint32(4, true) };
    if (kind === 'MPS1') {
      const step = b.getUint32(0, true);
      if (step > 8) throw new Error(`Wrong step: ${step}`);
      return { kind: 'thin', step };
    }
    if (kind === 'MPM2') return { kind: 'points', count: (body.length - 12) / POINT_BYTES, points: body.subarray(12), place: [0, 4, 8].map((i) => b.getInt32(i, true)) };
    const [px, py, pz, x, y, z, w, walked] = Array.from({ length: 8 }, (_unused, i) => b.getFloat32(16 + 4 * i, true));
    return {
      kind: 'pose', status: b.getInt32(8, true) as 0 | 1 | 2 | 3, breaks: b.getInt32(12, true), walked, time: Number(b.getBigUint64(0, true) / 1_000_000n),
      pose: new Float32Array([
        1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w), 0,
        2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w), 0,
        2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y), 0,
        px, py, pz, 1]),
    };
  });

/** The live view is served on the port after the gateway's. */
export function liveAddress(url: string): string {
  const { protocol, hostname, port } = new URL(url);
  return `${protocol}//${hostname}:${Number(port || 80) + 1}`;
}

export const STILL: Matrix = new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);

/**
 * Rotation that turns the lidar's points so that up is up. The accelerometer of a scanner at
 * rest points upwards. Forward stays as near to the lidar's forward (x) as possible.
 */
export function level(gravity: readonly number[]): Matrix {
  const length = Math.hypot(...gravity);
  if (length < 0.3) return STILL;
  const [x, y, z] = gravity.map((g) => g / length);
  // shortest turn from "up" to z; for an upside-down scanner any half turn, here about x
  if (z < -0.9999) return new Float32Array([1, 0, 0, 0, 0, -1, 0, 0, 0, 0, -1, 0, 0, 0, 0, 1]);
  const k = 1 / (1 + z);
  return new Float32Array([1 - k * x * x, -k * x * y, x, 0, -k * x * y, 1 - k * y * y, y, 0, -x, -y, z, 0, 0, 0, 0, 1]);
}
