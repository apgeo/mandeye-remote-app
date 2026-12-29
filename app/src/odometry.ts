import { requireNativeModule } from 'expo';
import type { Odometry, OdometryEvent, Trial } from './odometryTypes.ts';

type Native = {
  odometry(): string;
  odometrySettings(): { changes: string; all: string };
  changeOdometry(changes: string): void;
  odometryBeforeStart(open: boolean): void;
  odometryLoop(what: number): void;
  odometryMaps(): string;
  odometryForgetMap(survey: string): boolean;
  odometryContinue(survey: string | null): void;
  odometryMoved(places: string): Promise<string | null>;
  odometryDroppedRead(): void;
  odometryEvents(): string;
  odometryRecording(survey: string): string | null;
  trial(): string;
  startTrial(): void;
  stopTrial(): void;
  addListener(event: string, listener: (e: { value: string }) => void): { remove(): void };
};

/** The way, calculated on the phone by Odometry.kt. In a browser odometry.web.ts takes this file's place. */
export function odometry(): Odometry | null {
  const n = requireNativeModule<Native>('ScannerLink');
  const watch = <T>(event: string, listener: (v: T) => void) => {
    const s = n.addListener(event, (e) => listener(JSON.parse(e.value)));
    return () => s.remove();
  };
  return {
    state: () => JSON.parse(n.odometry()),
    settings: () => {
      const { changes, all } = n.odometrySettings();
      const parsed = JSON.parse(all);
      return { changes, all: parsed, text: JSON.stringify(parsed, null, 2) };
    },
    change: (changes) => n.changeOdometry(changes),
    beforeStart: (open) => n.odometryBeforeStart(open),
    loop: (what) => n.odometryLoop(['check', 'start', 'straighten', 'undo'].indexOf(what)),
    moved: async (places) => JSON.parse((await n.odometryMoved(JSON.stringify(places.map((p) => [Date.parse(p.time), ...p.place.slice(0, 3)])))) ?? 'null'),
    maps: () => JSON.parse(n.odometryMaps()),
    forgetMap: (survey) => { n.odometryForgetMap(survey); },
    continueMap: (survey) => n.odometryContinue(survey),
    droppedRead: () => n.odometryDroppedRead(),
    events: () => JSON.parse(n.odometryEvents()),
    recording: (survey) => JSON.parse(n.odometryRecording(survey) ?? 'null'),
    watch: (listener) => watch<OdometryEvent>('onOdometryEvent', listener),
    trial: () => JSON.parse(n.trial()),
    startTrial: () => n.startTrial(),
    stopTrial: () => n.stopTrial(),
    watchTrial: (listener) => watch<Trial>('onTrial', listener),
  };
}
