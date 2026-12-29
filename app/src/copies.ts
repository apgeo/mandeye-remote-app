import { requireNativeModule } from 'expo';
import type { Copies, CopyState } from './copyTypes.ts';

type Native = {
  copyState(page: string): string | null;
  startCopy(page: string, survey: string, title: string, waitMinutes: number): void;
  stopCopy(): void;
  deleteCopy(page: string): Promise<void>;
  addListener(event: 'onCopy', listener: (e: { value: string }) => void): { remove(): void };
};

/** Copies of recordings on this phone, made by Copier.kt. In a browser copies.web.ts takes this file's place. */
export function copies(): Copies | null {
  const n = requireNativeModule<Native>('ScannerLink');
  return {
    state: (page) => JSON.parse(n.copyState(page) ?? 'null'),
    start: (page, survey, title, waitMinutes) => n.startCopy(page, survey, title, waitMinutes),
    stop: () => n.stopCopy(),
    remove: (page) => n.deleteCopy(page),
    watch: (listener) => {
      const s = n.addListener('onCopy', (e) => listener(JSON.parse(e.value) as CopyState));
      return () => s.remove();
    },
  };
}
