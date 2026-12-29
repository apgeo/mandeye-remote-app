/** What the calculation on the phone tells, and pure helpers around its settings. */
export type Where = 'scanner' | 'phone' | 'both';
export type Quality = 'automatic' | 'fast' | 'balanced' | 'precise';
export type Kind = 'lost' | 'weak' | 'direction' | 'turn' | 'covered' | 'gap' | 'stopped' | 'clock' | 'walls' | 'tilt' | 'methods' | 'behind' | 'loop';

export type OdometryEvent = {
  id: number; kind: Kind; phase: 'begin' | 'repeat' | 'end';
  time: string; // of the phone, ISO
  survey: string | null; elapsed_s: number | null; // of the recording, if one ran
  x: number | null; y: number | null; z: number | null; // m, in the map; null: "stopped" has no place
  value: number; text: string; // the unit of value depends on the kind, see docs/live-odometry.md
  show: boolean; sound: boolean; vibrate: boolean; notify: boolean;
};

/** What is known about places that were mapped twice. */
export type Loop = {
  closed: number; gap_m: number; // so far apart are both visits, if straightening the map would help; else 0
  straightened: number; // so many times "undo" is possible
  changes: number; // grows with every change of the whole map: marks have to be moved then
  checking: boolean; said: string; // what came out of the last check
  earlier: 'none' | 'looking' | 'found' | 'not'; // whether the way goes on in the earlier map that was chosen
};

/** The map of a recording, kept on the phone. */
export type KeptMap = { survey: string; name: string | null; time: string; metres: number; bytes: number };

export type OdometryState = {
  available: boolean; where: Where; state: 'off' | 'connecting' | 'live' | 'silent' | 'unavailable' | 'failed';
  numbers: { preset?: string; reason?: string; load?: number; waiting_s?: number; matched?: number; walked_m?: number; breaks?: number; rest_s?: number; loop?: Loop };
  earlier: string | null; // the recording whose map the next one is to go on in
  earlier_unread: boolean; // but that map cannot be used, so it is a new one
  recording_s: number | null; // since the start of the recording, null: none runs
  mapSince: number; open: OdometryEvent[];
  dropped: string[]; // settings that an update of the app no longer takes, until droppedRead()
};

/** How far the calculation followed one recording. Seconds count from the start of the recording; sinceS null: it never did. */
export type Followed = { survey: string; walkedM: number; losses: number; sinceS: number | null; untilS: number | null; anew: number };

export type Check = { on: boolean; show: boolean; sound: boolean; vibrate: boolean; notify: boolean };
export type OdometrySettings = { where: Where; quality: Quality; rest: { enough_s: number; again_s: number; hints: boolean }; loops: { on: boolean; automatic: boolean }; maps: { keep: number }; trial: { minutes: number; paced: string }; checks: Record<Kind, Check> };

export type Trial = { available: boolean; running: boolean; step: string; part: number; report: string };

export interface Odometry {
  state(): OdometryState;
  /** changes: only what differs from the defaults, as text */
  settings(): { changes: string; all: OdometrySettings; text: string };
  /** Throws with a plain message when something is wrong; nothing is changed then. A new map begins only if the calculation itself changes. */
  change(changes: string): void;
  /** While the screen from which a recording is started is open, the phone calculates, to tell whether the scanner is still. */
  beforeStart(open: boolean): void;
  /** check: was this place mapped before? start: the same for the beginning of the way. The answer is in state().numbers.loop. */
  loop(what: 'check' | 'start' | 'straighten' | 'undo'): void;
  /** Where places are now that were taken from the map at `time` (of the phone, ISO), after it was straightened. null: not known. */
  moved(places: { time: string; place: number[] }[]): Promise<number[][] | null>;
  /** The newest first. */
  maps(): KeptMap[];
  /** For a recording that is deleted from the phone. */
  forgetMap(survey: string): void;
  /** The next recording goes on in this map if it begins at a place known from there; null: it does not. Does nothing during a recording. */
  continueMap(survey: string | null): void;
  droppedRead(): void;
  events(): OdometryEvent[];
  recording(survey: string): Followed | null;
  watch(listener: (e: OdometryEvent) => void): () => void;
  trial(): Trial;
  startTrial(): void;
  stopTrial(): void;
  watchTrial(listener: (t: Trial) => void): () => void;
}

export const KINDS: Record<Kind, { name: string; bad?: boolean; good?: boolean }> = {
  lost: { name: 'Tracking lost', bad: true }, weak: { name: 'Poor view' }, direction: { name: 'Smooth passage' }, turn: { name: 'Turned too fast' },
  covered: { name: 'Lidar covered' }, gap: { name: 'Gap in the data', bad: true }, stopped: { name: 'Phone stopped calculating', bad: true }, clock: { name: "Lidar's clock jumped", bad: true },
  walls: { name: 'Double walls' }, tilt: { name: 'Map tilted', bad: true }, methods: { name: 'Phone and scanner disagree' }, behind: { name: 'Phone too slow' },
  loop: { name: 'Loop closed', good: true },
};

/** The changes with one more value, such as set('{}', ['checks', 'lost', 'sound'], false). */
export function set(changes: string, path: string[], value: unknown): string {
  const all = JSON.parse(changes || '{}');
  let at = all;
  for (const name of path.slice(0, -1)) at = at[name] ??= {};
  at[path.at(-1)!] = value;
  return JSON.stringify(all, null, 2);
}

/** The problems that are open after one more event, the newest last. */
export function openAfter(open: OdometryEvent[], e: OdometryEvent): OdometryEvent[] {
  const rest = open.filter((o) => o.kind !== e.kind);
  return e.phase === 'end' ? rest : [...rest, e];
}

/** When the map on the screen began: places from before are of another map. The phone can begin a new one by itself. */
export function mapBegan(asked: number, state: Pick<OdometryState, 'available' | 'where' | 'mapSince'> | undefined): number {
  return state?.available && state.where !== 'scanner' ? Math.max(asked, state.mapSince) : asked;
}

/** One line for each problem, the newest first: a repeated message is the same problem, and its end is not a new one. */
export function problems(events: OdometryEvent[]): OdometryEvent[] {
  return events.filter((e) => e.phase === 'begin' && !KINDS[e.kind]?.good).reverse();
}

export type Still = { text: string; tone: 'quiet' | 'good' | 'warning' } | null;

/** Before a recording. */
export function stillBefore(state: OdometryState, rest: OdometrySettings['rest']): Still {
  const still = state.numbers.rest_s;
  if (!rest.hints || state.state !== 'live' || still === undefined || state.recording_s !== null) return null;
  return still < rest.enough_s ? { text: 'Stand still for a moment.', tone: 'quiet' } : { text: 'Good, start.', tone: 'good' };
}

/** In the first seconds of a recording, and while standing still is to repair something.
 *  @param repaired s since "lost" or "tilt" was over; null: it was not, or long ago */
export function stillNow(state: OdometryState, rest: OdometrySettings['rest'], repaired: number | null): Still {
  const still = state.numbers.rest_s;
  if (!rest.hints || state.state !== 'live' || still === undefined) return null;
  const open = (kind: Kind) => state.open.some((e) => e.kind === kind && e.show);
  if (open('lost') || open('tilt')) {
    if (still === 0) return null; // the message itself asks for it
    if (!open('lost') && still >= rest.again_s) return { text: 'The map stays tilted. Begin a new map.', tone: 'warning' };
    return { text: 'Good, keep still.', tone: 'quiet' };
  }
  if (repaired !== null && repaired < 4 && still > 0) return { text: 'Good, walk on.', tone: 'good' };
  const since = state.recording_s;
  if (since === null || since > 10 + rest.enough_s) return null;
  if (Math.min(still, since) >= rest.enough_s) return { text: 'Good, walk on.', tone: 'good' };
  return since < 10 ? { text: 'Keep still for a moment.', tone: 'quiet' } : null;
}

/** "35 cm", "1.2 m" */
export const distance = (m: number) => (m < 1 ? `${Math.round(m * 100)} cm` : `${m.toFixed(1)} m`);
