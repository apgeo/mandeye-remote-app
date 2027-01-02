// The beeps of the scanner itself: the choices, and what they mean. No React here, so it can be checked directly.
import type { Schemas } from './view.ts';

export type Buzzer = Schemas['Buzzer'];

export const VOLUMES: [number, string][] = [[10, '10 %'], [25, '25 %'], [50, '50 %'], [100, 'Full']];
export const INTERVALS: [number, string][] = [[0, 'Each file'], [30, '30 s'], [60, '1 min'], [300, '5 min']];

const time = (s: number) => (s < 60 || s % 60 ? `${s} s` : `${s / 60} min`);

/** What the scanner does with these settings, and what somebody without a phone would miss */
export function note(b: Buzzer): string {
  if (!b.enabled) return 'The scanner is silent, also when something goes wrong. Then only its lights and this app tell you.';
  const every = b.interval_s
    ? `It beeps for saved files as little as once in ${time(b.interval_s)}. A new error sounds at once, then it is repeated after the same time. Without the phone you notice later that no files are saved.`
    : 'It beeps for each saved file, about every 5 seconds, if this kind of scanner does so. Errors sound nearly without a pause.';
  return b.volume < 100 ? `${every} How much quieter it gets depends on the buzzer.` : every;
}
