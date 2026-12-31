import type { Sounds } from './soundTypes.ts';

/** A browser cannot warn while the phone is locked, so it has no sounds. */
export const sounds = (): Sounds | null => null;
