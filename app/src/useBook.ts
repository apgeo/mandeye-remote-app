import AsyncStorage from '@react-native-async-storage/async-storage';
import { useCallback, useEffect, useMemo, useReducer, useState } from 'react';
import { Book, memory } from './book.ts';
import type { ScannerLink, Snapshot } from './link.ts';
import { mediaFiles } from './mediaFiles'; // without extension: a browser takes mediaFiles.web.ts

const AGAIN_MS = 15_000;
const DEMO = 'demo-';
const CHECK_MS = 4000; // the scanner writes down the last problems a moment after the end

/**
 * The surveys, read from the scanner whenever something about them may have changed.
 * @param media the scanner takes pictures and voice notes, null: not known. side: longest side of a picture
 * @param finished id of the recording that has just ended. checking: what is known about it may still be incomplete
 */
export function useBook(link: ScannerLink | null, now: Snapshot, scanner: string, demo: boolean, finished: string | null, media: boolean | null, side: number) {
  const [, changed] = useReducer((n: number) => n + 1, 0);
  const [checked, setChecked] = useState<string | null>(null);
  const book = useMemo(() => new Book(demo ? memory() : AsyncStorage, scanner, changed, mediaFiles.remove), [demo, scanner]);
  Object.assign(book.media, { side, taken: media, prefix: demo ? DEMO : '' });
  useEffect(() => {
    if (demo) mediaFiles.removeAll(DEMO).catch(() => {});
    book.load();
    return () => book.close();
  }, [book]);

  const online = now.link === 'online' && !!link;
  const { state, recording } = now.status ?? {};
  const quiet = online && !!media && (state === 'idle' || state === 'lidar_error');
  book.media.quiet = quiet;
  const refresh = useCallback(async () => {
    if (!link || !online) return;
    await book.refresh(link);
    if (quiet) await book.sendMedia(link);
  }, [book, link, online, quiet]);
  useEffect(() => { refresh(); }, [refresh, state, recording?.survey_id]);

  const failed = !!book.error;
  const open = finished !== null && checked !== finished;
  useEffect(() => {
    if (!open && !failed) return;
    const timer = setInterval(async () => {
      if (!link || !online) return;
      await book.refresh(link);
      const page = book.pages().find((p) => p.here && p.survey.id === finished);
      if (finished && !book.error && !page?.survey.active) setChecked(finished);
    }, CHECK_MS);
    return () => clearInterval(timer);
  }, [book, link, online, finished, open, failed]);

  const waiting = online && book.unsent + book.unsentNames > 0;
  useEffect(() => {
    if (!waiting || !link) return;
    const timer = setInterval(() => book.send(link), AGAIN_MS);
    return () => clearInterval(timer);
  }, [book, link, waiting]);

  const files = quiet && book.media.waiting() > 0;
  useEffect(() => {
    if (!files || !link) return;
    book.sendMedia(link);
    const timer = setInterval(() => book.sendMedia(link), AGAIN_MS);
    return () => clearInterval(timer);
  }, [book, link, files]);
  return { book, refresh, checking: open };
}
