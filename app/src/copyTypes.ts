/** What copying a recording to the phone tells, and its texts. */
import { duration, size, type Survey } from './view.ts';

/** waiting: goes on by itself. paused, failed: only when somebody says so */
export type CopyState = {
  page: string; state: 'running' | 'waiting' | 'paused' | 'failed' | 'done'; message: string | null;
  files: number; filesDone: number; bytes: number; bytesDone: number; bytesPerS: number; place: string;
};

export interface Copies {
  state(page: string): CopyState | null;
  /** title: name of the folder. The same survey again goes on where it stopped. waitMinutes: without a link */
  start(page: string, survey: string, title: string, waitMinutes: number): void;
  stop(): void;
  /** Only the copy on the phone. */
  remove(page: string): Promise<void>;
  watch(listener: (s: CopyState) => void): () => void;
}

export function copyText(c: CopyState): string {
  const part = c.bytes ? Math.floor((c.bytesDone / c.bytes) * 100) : 0;
  const so = `${part} %, ${size(c.bytesDone)} of ${size(c.bytes)}`;
  if (c.state === 'done') return `Copied: everything, ${size(c.bytes)}`;
  if (c.state === 'running') return `Copying ${so}${c.bytesPerS > 0 ? `\n${(c.bytesPerS / 1e6).toFixed(1)} MB per second, ${duration((c.bytes - c.bytesDone) / c.bytesPerS)} left` : ''}`;
  return `${c.state === 'waiting' ? 'Waiting' : c.state === 'paused' ? 'Stopped' : 'Not finished'} at ${so}${c.message ? `\n${c.message}` : ''}`;
}

/** Folder on the phone, with the date because names may be used twice. */
export function copyTitle(survey: Survey): string {
  const at = survey.started_at ?? survey.phone_started_at;
  const d = at ? new Date(at) : null;
  const two = (n: number) => String(n).padStart(2, '0');
  const day = d ? `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}${two(d.getMinutes())}` : survey.id;
  return `${survey.name ?? 'Unnamed'} ${day}`;
}
