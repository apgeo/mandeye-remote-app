/** What the calculation on the phone tells, and pure helpers around its settings. */
export type Where = 'scanner' | 'phone' | 'both';
export type Quality = 'automatic' | 'fast' | 'balanced' | 'precise';
export type Kind = 'lost' | 'weak' | 'direction' | 'turn' | 'covered' | 'gap' | 'stopped' | 'clock' | 'walls' | 'tilt' | 'methods' | 'behind';

export type OdometryEvent = {
  id: number; kind: Kind; phase: 'begin' | 'repeat' | 'end';
  time: string; // of the phone, ISO
  survey: string | null; elapsed_s: number | null; // of the recording, if one ran
  x: number | null; y: number | null; z: number | null; // m, in the map; null: "stopped" has no place
  value: number; text: string; // the unit of value depends on the kind, see docs/live-odometry.md
  show: boolean; sound: boolean; vibrate: boolean; notify: boolean;
};

export type OdometryState = {
  available: boolean; where: Where; state: 'off' | 'connecting' | 'live' | 'silent' | 'unavailable' | 'failed';
  numbers: { preset?: string; reason?: string; load?: number; waiting_s?: number; matched?: number; walked_m?: number; breaks?: number };
  mapSince: number; open: OdometryEvent[];
  dropped: string[]; // settings that an update of the app no longer takes, until droppedRead()
};

/** How far the calculation followed one recording. Seconds count from the start of the recording; sinceS null: it never did. */
export type Followed = { survey: string; walkedM: number; losses: number; sinceS: number | null; untilS: number | null; anew: number };

export type Check = { on: boolean; show: boolean; sound: boolean; vibrate: boolean; notify: boolean };
export type OdometrySettings = { where: Where; quality: Quality; trial: { minutes: number; paced: string }; checks: Record<Kind, Check> };

export type Trial = { available: boolean; running: boolean; step: string; part: number; report: string };

export interface Odometry {
  state(): OdometryState;
  /** changes: only what differs from the defaults, as text */
  settings(): { changes: string; all: OdometrySettings; text: string };
  /** Throws with a plain message when something is wrong; nothing is changed then. A new map begins only if the calculation itself changes. */
  change(changes: string): void;
  droppedRead(): void;
  events(): OdometryEvent[];
  recording(survey: string): Followed | null;
  watch(listener: (e: OdometryEvent) => void): () => void;
  trial(): Trial;
  startTrial(): void;
  stopTrial(): void;
  watchTrial(listener: (t: Trial) => void): () => void;
}

export const KINDS: Record<Kind, { name: string; bad?: boolean }> = {
  lost: { name: 'Tracking lost', bad: true }, weak: { name: 'Poor view' }, direction: { name: 'Smooth passage' }, turn: { name: 'Turned too fast' },
  covered: { name: 'Lidar covered' }, gap: { name: 'Gap in the data', bad: true }, stopped: { name: 'Phone stopped calculating', bad: true }, clock: { name: "Lidar's clock jumped", bad: true },
  walls: { name: 'Double walls' }, tilt: { name: 'Map tilted', bad: true }, methods: { name: 'Phone and scanner disagree' }, behind: { name: 'Phone too slow' },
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
  return events.filter((e) => e.phase === 'begin').reverse();
}
