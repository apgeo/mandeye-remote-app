import { requireNativeModule } from 'expo';
import type { MediaFiles } from './mediaTypes.ts';

type Native = {
  keepPicture(name: string, from: string, side: number): Promise<number>;
  startVoice(name: string): void;
  stopVoice(): { bytes: number; seconds: number } | null;
  mediaUri(name: string): string | null;
  playVoice(name: string): number;
  silence(): void;
  removeMedia(name: string): Promise<void>;
  removeAllMedia(prefix: string): Promise<void>;
};
const native = () => requireNativeModule<Native>('ScannerLink');

/** Pictures and voice notes in the app's own folder, made by MediaFiles.kt. In a browser mediaFiles.web.ts takes this file's place. */
export const mediaFiles: MediaFiles = {
  voice: true,
  keepPicture: (name, from, side) => native().keepPicture(name, from as string, side),
  startVoice: async (name) => native().startVoice(name),
  stopVoice: async () => native().stopVoice(),
  uri: async (name) => native().mediaUri(name),
  play: async (name) => native().playVoice(name),
  silence: () => native().silence(),
  remove: (name) => native().removeMedia(name),
  removeAll: (prefix) => native().removeAllMedia(prefix),
};
