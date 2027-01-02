// The files on the USB stick, to look at. No React here, so it can be checked directly.
import type { Schemas } from './view.ts';

export type StickFolder = Schemas['StickFolder'];
export type StickFile = Schemas['StickFile'];
export type StickEntry = StickFolder['entries'][number];

/** Neither texts nor pictures: recordings, packed files, sound and film. */
const CLOSED = /\.(la[sz]|zip|gz|7z|tar|bag|mcap|pcap|bin|m4a|mp[34]|h26[45]|pdf)$/i;
const PICTURE = /\.(jpe?g|png)$/i;

export const opens = (e: StickEntry) => e.kind === 'folder' || (e.kind === 'file' && !CLOSED.test(e.name));
export const iconOf = (e: StickEntry) => (e.kind === 'folder' ? 'folder' : PICTURE.test(e.name) ? 'picture' : 'file');
export const below = (path: string, name: string) => (path ? `${path}/${name}` : name);
export const above = (path: string) => path.split('/').slice(0, -1).join('/');
export const nameOf = (path: string) => path.split('/').at(-1) || 'USB stick';

/** Small ones to the byte, because an empty file matters here. */
export function exactSize(bytes: number): string {
  if (bytes < 1000) return `${bytes} ${bytes === 1 ? 'byte' : 'bytes'}`;
  const [n, unit] = bytes < 1e6 ? [bytes / 1e3, 'kB'] : bytes < 1e9 ? [bytes / 1e6, 'MB'] : [bytes / 1e9, 'GB'];
  return `${n < 10 ? n.toFixed(1) : Math.round(n)} ${unit}`;
}

export const about = (e: StickEntry) =>
  [e.kind === 'other' && 'cannot be read', e.bytes !== null && exactSize(e.bytes), e.changed_at && new Date(e.changed_at).toLocaleString()].filter(Boolean).join(', ');

/** What to say above an open file, or instead of it. */
export function noteOn(f: StickFile): string | null {
  if (f.kind === 'other') return 'This is neither a text nor a picture, so it cannot be shown here.';
  if (f.kind === 'picture') return f.picture ? null : 'This picture is too large to be shown here.';
  return !f.bytes ? 'This file is empty.' : f.complete ? null : 'Only the beginning is shown.';
}
