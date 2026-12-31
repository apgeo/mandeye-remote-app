import { requireNativeModule } from 'expo';
import type { Sounds } from './soundTypes.ts';

type Native = {
  sounds(): string;
  changeSounds(changes: string): void;
  trySound(place: string): string | null;
  startOwnSound(place: string): void;
  stopVoice(): { bytes: number; seconds: number } | null;
  pickSound(place: string): Promise<string | null>;
  quiet(): void;
  touched(): void;
  unheard(): boolean;
  insisting(): boolean;
  soundsMoved(): boolean;
  soundsMovedRead(): void;
  addListener(event: 'onInsisting', listener: (e: { value: string }) => void): { remove(): void };
};

/** What warnings sound like, kept and played by Announcer.kt. In a browser sounds.web.ts takes this file's place. */
export function sounds(): Sounds | null {
  const n = requireNativeModule<Native>('ScannerLink');
  return {
    now: () => JSON.parse(n.sounds()),
    change: (changes) => n.changeSounds(changes),
    tryOut: (place) => n.trySound(place),
    record: async (place) => n.startOwnSound(place),
    stop: async () => n.stopVoice(),
    pick: (place) => n.pickSound(place),
    quiet: () => n.quiet(),
    touched: () => n.touched(),
    unheard: () => n.unheard(),
    insisting: () => n.insisting(),
    watch: (listener) => {
      const s = n.addListener('onInsisting', (e) => listener(e.value === 'true'));
      return () => s.remove();
    },
    moved: () => n.soundsMoved(),
    movedRead: () => n.soundsMovedRead(),
  };
}
