import type { Connection } from './connect.ts';
import { follow } from './live/stream.ts';

const FRESH_MS = 3000;
let last: { place: number[]; at: number } | null = null;

export function followWay(c: Connection): () => void {
  const end = follow({ url: c.url, token: c.token, map: true, begin: false, pointsPerSecond: 0, onlyWay: true }, { live() {}, map() {}, pictures: 0 },
    (info) => { last = info.state === 'live' && info.tracking === 1 && info.place ? { place: info.place, at: Date.now() } : null; });
  return () => { end(); last = null; };
}

export const placeAt = (ms: number): number[] | null => (last && ms - last.at < FRESH_MS && last.at - ms < 1000 ? last.place : null);
