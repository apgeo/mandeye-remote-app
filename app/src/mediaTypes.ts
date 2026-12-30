export interface MediaFiles {
  /** Can voice notes be recorded here? */
  readonly voice: boolean;
  /** Keeps a picture under this name, made smaller. @return bytes */
  keepPicture(name: string, from: string | Blob, side: number): Promise<number>;
  startVoice(name: string): Promise<void>;
  /** @return null: too short, nothing is kept */
  stopVoice(): Promise<{ bytes: number; seconds: number } | null>;
  /** What an image can show, or null if it is not here. */
  uri(name: string): Promise<string | null>;
  /** @return seconds until the end */
  play(name: string): Promise<number>;
  silence(): void;
  remove(name: string): Promise<void>;
  /** Removes all whose names begin so. */
  removeAll(prefix: string): Promise<void>;
}
