import type { Connection } from './connect.ts';
import { follow } from './live/stream.ts';
import { Whereabouts } from './live/whereabouts.ts';

const here = new Whereabouts();

export function followWay(c: Connection): () => void {
  const end = follow({ url: c.url, token: c.token, map: true, begin: false, pointsPerSecond: 0, onlyWay: true },
    { live() {}, map: (m) => here.step(m, Date.now()), pictures: 0 }, () => {});
  return () => { end(); here.clear(); };
}

export const placeAt = (ms: number): number[] | null => here.at(ms);
