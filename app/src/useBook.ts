import AsyncStorage from '@react-native-async-storage/async-storage';
import { useCallback, useEffect, useMemo, useReducer, useState } from 'react';
import { Book, memory } from './book.ts';
import type { ScannerLink, Snapshot } from './link.ts';

const AGAIN_MS = 15_000;
const CHECK_MS = 4000; // the scanner writes down the last problems a moment after the end

/**
 * The surveys, read from the scanner whenever something about them may have changed.
 * @param finished id of the recording that has just ended. checking: what is known about it may still be incomplete
 */
export function useBook(link: ScannerLink | null, now: Snapshot, scanner: string, demo: boolean, finished: string | null) {
  const [, changed] = useReducer((n: number) => n + 1, 0);
  const [checked, setChecked] = useState<string | null>(null);
  const book = useMemo(() => new Book(demo ? memory() : AsyncStorage, scanner, changed), [demo, scanner]);
  useEffect(() => {
    book.load();
    return () => book.close();
  }, [book]);

  const online = now.link === 'online' && !!link;
  const refresh = useCallback(async () => { if (link && online) await book.refresh(link); }, [book, link, online]);
  const { state, recording } = now.status ?? {};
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

  const waiting = online && book.unsent > 0;
  useEffect(() => {
    if (!waiting || !link) return;
    const timer = setInterval(() => book.send(link), AGAIN_MS);
    return () => clearInterval(timer);
  }, [book, link, waiting]);
  return { book, refresh, checking: open };
}
