// Follows the live view or the map of a scanner until told to end. No drawing and no React here.
import type { LiveInfo } from '../view.ts';
import { liveAddress, type LiveMessage, liveReader, type MapMessage, mapReader } from './messages.ts';

const TELL_MS = 500;
const RETRY_MS = 1500;
const SILENCE_MS = { live: 3000, map: 6000 };

export type Source = { url: string; token: string; map: boolean; begin: boolean; pointsPerSecond: number; onlyWay?: boolean };
/** Where the messages go. pictures: how many have been drawn so far; map: number of the map that is shown, if it has one */
export type Sink = { live(m: LiveMessage): void; map(m: MapMessage): void; readonly pictures: number; readonly mapNumber?: number };

export const NOTHING: LiveInfo = { state: 'connecting', pictures: 0, points: 0, missed: 0, tracking: 0, breaks: 0, walked: 0 };

/** @return ends it: the connection is closed at once and nothing more is told */
export function follow(source: Source, sink: Sink, tell: (info: LiveInfo) => void): () => void {
  const end = new AbortController();
  let begin = source.begin;
  const say = (more: Partial<LiveInfo>) => { if (!end.signal.aborted) tell({ ...NOTHING, ...more }); };

  async function once(): Promise<LiveInfo['state']> {
    const stop = new AbortController();
    const passOn = () => stop.abort();
    end.signal.addEventListener('abort', passOn);
    let silent = false;
    const wait = () => setTimeout(() => { silent = true; stop.abort(); }, source.map ? SILENCE_MS.map : SILENCE_MS.live);
    let timer = wait();
    try {
      const path = source.map ? `/v1/map?large=1${begin ? '&new=1' : ''}${source.onlyWay ? '&points=0' : ''}` : `/v1/live?points_per_second=${source.pointsPerSecond}`;
      const answer = await fetch(liveAddress(source.url) + path, { headers: { 'X-Mandeye-Token': source.token }, signal: stop.signal, cache: 'no-store' });
      if (!answer.ok || !answer.body) return 'unavailable';
      begin = false; // a new map is wanted once, not after every lost link
      const input = answer.body.getReader();
      const use = source.map ? map() : live();
      while (true) {
        const { value, done } = await input.read();
        if (done || stop.signal.aborted) return silent ? 'silent' : 'unavailable';
        clearTimeout(timer);
        timer = wait();
        use(value);
      }
    } catch {
      return silent ? 'silent' : 'unavailable';
    } finally {
      clearTimeout(timer);
      end.signal.removeEventListener('abort', passOn);
      stop.abort();
    }
  }

  function map() {
    const reader = mapReader();
    let told = 0;
    let status = -1;
    let [all, got] = [0, 0]; // points of the map so far
    let pose: MapMessage & { kind: 'pose' } | null = null;
    let complete = true;
    return (piece: Uint8Array) => {
      for (const m of reader.push(piece)) {
        sink.map(m);
        if (m.kind === 'new') [all, got, pose] = [m.points ?? 0, 0, null];
        if (m.kind === 'points') got += m.count;
        if (m.kind === 'pose') pose = m;
        const loading = got < all;
        if (!pose || (m.kind !== 'pose' && !loading)) continue;
        if (pose.status === status && Date.now() - told < TELL_MS && complete === !loading) continue;
        complete = !loading;
        told = Date.now();
        status = pose.status;
        say({ state: 'live', tracking: pose.status, breaks: pose.breaks, walked: pose.walked, map: sink.mapNumber, place: [pose.pose[12], pose.pose[13], pose.pose[14]],
          ...(loading && { loading: got / all }) });
      }
    };
  }

  function live() {
    const reader = liveReader();
    let since = Date.now();
    let drawn = sink.pictures;
    let points = 0;
    let missed = 0;
    return (piece: Uint8Array) => {
      for (const m of reader.push(piece)) {
        if (m.lidar !== 0) continue; // two lidars need their calibration first
        sink.live(m);
        points += m.count;
        missed += m.missed;
      }
      const passed = Date.now() - since;
      if (passed < TELL_MS) return;
      say({ state: 'live', pictures: Math.round((sink.pictures - drawn) * 1000 / passed), points: Math.round(points * 1000 / passed), missed });
      since += passed;
      drawn = sink.pictures;
      points = missed = 0;
    };
  }

  (async () => {
    while (!end.signal.aborted) {
      say({ state: 'connecting' });
      say({ state: await once() });
      if (end.signal.aborted) return; // at once, because this holds on to the view
      await new Promise<void>((done) => {
        const timer = setTimeout(done, RETRY_MS);
        end.signal.addEventListener('abort', () => { clearTimeout(timer); done(); }, { once: true });
      });
    }
  })();
  return () => end.abort();
}
