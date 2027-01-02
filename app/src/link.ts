// One interface for the real scanner (Kotlin service) and the demo. link.web.ts takes this file's place in a browser:
// import it as './link', because with the extension the bundler always takes this one.
import { requireNativeModule } from 'expo';
import { calls } from './calls.ts';
import type { Connection } from './connect.ts';
import { DemoScanner } from './demo.ts';
import type { Maintenance } from './maintenance.ts';
import type { StickFile, StickFolder } from './stick.ts';
import type { Command, CommandResult, Details, Info, LinkState, NewMark, Status, Survey } from './view.ts';

/** at: when the status arrived, if it is not new */
export type Snapshot = { link: LinkState; status: Status | null; at?: number };
export type SurveyList = { available: boolean; writable: boolean; surveys: Survey[] };

export interface ScannerLink {
  watch(listener: (s: Snapshot) => void): () => void;
  /** details: of the new survey, for start and still */
  command(command: Command, details?: Details): Promise<CommandResult>;
  surveys(): Promise<SurveyList>;
  /** Changes what is given; empty text clears. */
  /** expected: the name that is to be replaced. The scanner refuses (409) when the survey has another one by now */
  describe(id: string, details: Details, expected?: string | null): Promise<Survey>;
  /** Adds or changes a mark. The same one can be sent again. */
  mark(survey: string, id: string, mark: NewMark): Promise<Survey>;
  unmark(survey: string, id: string): Promise<Survey>;
  /** Sends a picture or voice note of a mark that is on the scanner already; the file is known by its name, see mediaFiles.ts. */
  attach(survey: string, mark: string, name: string): Promise<Survey>;
  detach(survey: string, mark: string, name: string): Promise<Survey>;
  info(): Promise<Info>;
  /** Statistics and logs of the scanner */
  maintenance: Maintenance;
  /** What is on the USB stick, to look at. path: below it, '' for the stick itself. from: so many entries are known already */
  stickFolder(path: string, from: number): Promise<StickFolder>;
  stickFile(path: string): Promise<StickFile>;
  /** Wakes a resting lidar without a recording */
  wake(): Promise<CommandResult>;
  /** anyway: also when it is not certain that everything is saved */
  powerOff(anyway: boolean): Promise<CommandResult>;
  /** Asks Android again for the scanner's WiFi. */
  again?(): void;
  stop(): void;
}

type Native = {
  snapshot(): { link: LinkState; status: string | null; ageMs: number };
  start(target: string): void;
  again(): void;
  stop(): void;
  request(method: string, path: string, body: string | null): Promise<{ code: number; body: string }>;
  sendMedia(path: string, name: string): Promise<{ code: number; body: string }>;
  addListener(event: 'onLink' | 'onStatus', listener: (e: { value: string }) => void): { remove(): void };
};

const native = () => requireNativeModule<Native>('ScannerLink');

let newest = 0;

export function connect(connection: Connection, linkLostAfterS: number): ScannerLink {
  const service = native();
  const mine = ++newest; // the service has one target, so an earlier link would ask the wrong scanner
  service.start(JSON.stringify({ ...connection, linkLostAfterS }));

  return {
    watch(listener) {
      const read = () => {
        const s = service.snapshot();
        listener({ link: s.link, status: s.status ? JSON.parse(s.status) : null, at: Date.now() - s.ageMs });
      };
      const subscriptions = [service.addListener('onLink', read), service.addListener('onStatus', read)];
      read();
      return () => subscriptions.forEach((s) => s.remove());
    },
    ...calls(async (method, path, body) => {
      if (mine !== newest) throw new Error('This scanner is no longer connected');
      return service.request(method, path, body);
    }, async (path, name) => {
      if (mine !== newest) throw new Error('This scanner is no longer connected');
      return service.sendMedia(path, name);
    }),
    again: connection.ssid ? () => service.again() : undefined,
    stop: () => service.stop(),
  };
}

export const demo = (): ScannerLink => new DemoScanner();
