import AsyncStorage from '@react-native-async-storage/async-storage';
import { useCallback, useEffect, useMemo, useReducer } from 'react';
import { Book, memory } from './book.ts';
import type { ScannerLink, Snapshot } from './link.ts';

const AGAIN_MS = 15_000;

/** The surveys, read from the scanner whenever something about them may have changed. */
export function useBook(link: ScannerLink | null, now: Snapshot, scanner: string, demo: boolean) {
  const [version, changed] = useReducer((n: number) => n + 1, 0);
  const book = useMemo(() => new Book(demo ? memory() : AsyncStorage, scanner, changed), [demo, scanner]);
  useEffect(() => { book.load(); }, [book]);

  const online = now.link === 'online' && !!link;
  const refresh = useCallback(async () => { if (link && online) await book.refresh(link); }, [book, link, online]);
  const { state, recording } = now.status ?? {};
  useEffect(() => { refresh(); }, [refresh, state, recording?.survey_id]);

  const waiting = online && book.unsent > 0;
  useEffect(() => {
    if (!waiting || !link) return;
    const timer = setInterval(() => book.send(link), AGAIN_MS);
    return () => clearInterval(timer);
  }, [book, link, waiting]);
  return { book, refresh, version };
}
