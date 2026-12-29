import { requireNativeModule } from 'expo';
import type { Connection } from './connect.ts';

type Native = { followWay(on: boolean): void; placeAt(ms: number): number[] | null };
const native = () => requireNativeModule<Native>('ScannerLink');

/** During a recording: the map begins with it, and the place is known whatever is on the screen. Whereabouts.kt; in a browser way.web.ts takes this file's place. @return ends it */
export function followWay(_: Connection): () => void {
  native().followWay(true);
  return () => native().followWay(false);
}

/** x, y, z in m in the map that grows now; null: not known, or not calculated yet. Never throws: a mark without a place is better than none. @param ms time of the phone */
export function placeAt(ms: number): number[] | null {
  try {
    return native().placeAt(ms) ?? null;
  } catch {
    return null;
  }
}
