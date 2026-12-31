import { KINDS, type Kind } from './odometryTypes.ts';
import { ALERT_TEXT, type Alert } from './view.ts';

/** spoken: the sound, then the words */
export type How = 'silent' | 'sound' | 'spoken';
/** sound: a built-in one, or "own" (recorded here) or "phone" (one of the phone's, named by title) */
export type SoundGroup = { id: string; name: string; how: How; sound: string; title: string | null; vibrate: boolean };
/** null: as its group */
export type SoundMessage = { code: string; group: string; say: string; how: How | null; sound: string | null; title: string | null };
export type SoundsNow = {
  voice: boolean; on_silent: boolean; built_in: string[]; groups: SoundGroup[]; messages: SoundMessage[];
  changes: string; // only what differs from the defaults, as JSON
  files: string[]; // own-PLACE and phone-PLACE, where PLACE is a group or a message
  alarm_volume: number; alarm_volume_most: number;
  blocked: string[]; // kinds of notifications that are switched off in Android, which are silent then
};

export interface Sounds {
  now(): SoundsNow;
  /** Whatever does not fit is left out. */
  change(changes: string): void;
  /** Lets a group or message sound. @return why nothing is heard, or null */
  tryOut(place: string): string | null;
  /** Records for a group or message, until stop() or for 10 seconds. */
  record(place: string): Promise<void>;
  stop(): Promise<{ bytes: number; seconds: number } | null>;
  /** Android's list of its sounds. @return the name of the one that was chosen, or null */
  pick(place: string): Promise<string | null>;
  /** Ends what sounds again and again. */
  quiet(): void;
  /** The app was touched, which ends it too. */
  touched(): void;
  /** Whether not even a recording at risk could be heard: the phone is on silent, and its alarms are too. */
  unheard(): boolean;
  insisting(): boolean;
  watch(listener: (insisting: boolean) => void): () => void;
  /** Whether an update has moved the settings of the sounds, and nobody was told yet. */
  moved(): boolean;
  movedRead(): void;
}

export const BUILT_IN: Record<string, string> = { siren: 'Siren', two_tones: 'Two tones', horn: 'Horn', falling: 'Falling', rising: 'Rising', beeps: 'Beeps', trill: 'Bell', ping: 'Chime' };

export function messageName(code: string): string {
  if (code === 'link_lost') return 'No contact with the scanner';
  return (code.startsWith('way_') ? KINDS[code.slice(4) as Kind]?.name : ALERT_TEXT[code as Alert['code']]?.text) ?? code;
}

/** How a group or message is really told; null: a message that differs in nothing from its group */
export function howTold(x: { group?: string; how: How | null; sound: string | null }, now: Pick<SoundsNow, 'groups'>): How | null {
  return x.how ?? (x.sound ? now.groups.find((g) => g.id === x.group)?.how ?? 'spoken' : null);
}

export function described(x: { group?: string; how: How | null; sound: string | null; title: string | null }, now: Pick<SoundsNow, 'groups' | 'voice'>): string {
  const how = howTold(x, now);
  if (!how) return 'as its group';
  if (how === 'silent') return 'silent';
  const sound = x.sound === 'own' ? 'own recording' : x.sound === 'phone' ? (x.title ?? 'sound of the phone') : x.sound ? BUILT_IN[x.sound] ?? x.sound : 'sound of its group';
  return how === 'spoken' && now.voice ? `${sound}, then spoken` : sound;
}

/** The changes with these values for a group or message; null: as delivered, for a message as its group. */
export function changed(changes: string, what: 'groups' | 'messages', id: string, values: Partial<{ how: How; sound: string; title: string; vibrate: boolean }> | null): string {
  const all = JSON.parse(changes || '{}');
  const { [id]: old, ...rest } = all[what] ?? {};
  return JSON.stringify({ ...all, [what]: values ? { ...rest, [id]: { ...old, ...values } } : rest });
}
