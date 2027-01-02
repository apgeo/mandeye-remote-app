// The check of a finished recording, and the telemetry. No React here, so it can be checked directly.
import { Refused } from './calls.ts';
import { type Schemas, size, type Tone } from './view.ts';

export type RecordingCheck = Schemas['RecordingCheck'];
export type Telemetry = Schemas['Telemetry'];
export type TelemetryMode = 'off' | 'next' | 'always';
type Reason = NonNullable<RecordingCheck['reasons']>[number];

const EVERY_MS = 1000;
const PATIENCE = 5; // answers that may be missing one after the other; the scanner gives up after 15 s without a question

/** Asks until it is done. @param ask is told whether nothing was answered yet. open: whether somebody still waits. Nobody: null, and the scanner stops by itself */
export async function checked(ask: (first: boolean) => Promise<RecordingCheck>, onShare: (share: number) => void, open: () => boolean, pause = EVERY_MS): Promise<RecordingCheck | null> {
  for (let missing = 0, first = true; open();) {
    try {
      const x = await ask(first);
      missing = 0;
      first = false;
      if (x.state === 'done') return x;
      onShare(x.share ?? 0);
    } catch (e) {
      if (e instanceof Refused || ++missing >= PATIENCE) throw e;
    }
    await new Promise((done) => setTimeout(done, pause));
  }
  return null;
}

const VERDICT: Record<NonNullable<RecordingCheck['verdict']>, [string, Tone]> = {
  good: ['Good: complete, and the lidar sent everything.', 'good'], look: ['Look at the points below before you leave.', 'warning'],
  bad: ['Bad: consider repeating it.', 'bad'], unknown: ['No fault found, but not everything could be checked.', 'quiet'],
};

/** Newer software on the scanner may have other words, but a verdict that this app does not know is never good. */
export function checkVerdict(x: RecordingCheck): { text: string; tone: Tone } {
  const [text, tone] = VERDICT[x.verdict ?? 'unknown'] ?? VERDICT.unknown;
  return { text: x.text ?? text, tone };
}

export const reasonText = (r: Reason) => `${r.level === 'unknown' ? 'Not known: ' : ''}${r.text}`;

export function checkRows(x: RecordingCheck): { name: string; value: string }[] {
  const v = x.values;
  const say = (n: number | null | undefined, unit: string) => (n == null ? '–' : `${n}${unit}`);
  return [{ name: 'Points received', value: say(v?.points_percent, ' %') }, { name: 'Motion data received', value: say(v?.motion_percent, ' %') }, { name: 'Slowest save', value: say(v?.save_s, ' s') }];
}

const STOPPED: Record<NonNullable<Telemetry['stopped']>, string> = {
  stick_full: 'It ended early in the last recording, because the USB stick is almost full.', limit: 'It ended early in the last recording, because it reached its limit.',
  not_written: 'It ended early in the last recording, because the USB stick did not take it.',
};

export function telemetryLines(t: Telemetry): string[] {
  const out = [];
  if (t.mode === 'never') out.push('It is forbidden in the settings of the scanner itself. To allow it, enter there: sudo mandeye-remote telemetry on');
  if (t.writing) out.push('It is being written now.');
  if (t.stopped) out.push(`${STOPPED[t.stopped] ?? 'It ended early in the last recording.'} The recording itself is not affected.`);
  if (t.files) out.push(`On the stick: ${t.files} ${t.files === 1 ? 'file' : 'files'}, ${size(t.bytes)}. With more than ${size(t.most_bytes)}, the oldest go.`);
  return out;
}
