import { requireNativeView } from 'expo';
import type { ComponentType } from 'react';
import type { ViewProps } from 'react-native';
import type { Drawn, Picked, ViewLimits } from './live/measuring.ts';
import type { LiveInfo } from './view.ts';

export type LiveViewProps = {
  /** Every new mapNumber begins a new map. */
  source: 'now' | 'map'; mapNumber: number; pointsPerSecond: number; seconds: number; from: 'behind' | 'top'; onInfo: (info: LiveInfo) => void;
  /** Places in the map, x, y, z in m. Only the map shows them. */
  marks: number[][]; // x, y, z in m, and 1 for a problem (red)
  /** Every new value but 0 takes one picture of the view, a JPEG data URL. None comes when none can be made. */
  pictureNumber: number; onPicture: (data: string) => void;
  limits: ViewLimits; onDrawn: (d: Drawn) => void;
  /** While measuring, the map stays where it is and a tap tells the point under the finger, null if there is none. */
  measuring: boolean; onPick: (p: Picked | null) => void;
  measured: number[][]; // places joined by a line, in m
  /** Every new value puts the scanner in the middle again. */
  followNumber: number;
};

type NativeProps = ViewProps & Omit<LiveViewProps, 'onInfo' | 'onPicture' | 'onDrawn' | 'onPick'> & {
  onInfo: (e: { nativeEvent: LiveInfo }) => void; onPicture: (e: { nativeEvent: { data: string } }) => void;
  onDrawn: (e: { nativeEvent: Drawn }) => void; onPick: (e: { nativeEvent: { picked?: { at: number[]; walked?: number; mark: boolean } } }) => void;
};
let Native: ComponentType<NativeProps> | null = null;

/** The drawing is in LiveView.kt. In a browser LiveView.web.tsx takes this file's place. */
export function LiveView({ onInfo, onPicture, onDrawn, onPick, ...p }: LiveViewProps) {
  Native ??= requireNativeView<NativeProps>('ScannerLink');
  return <Native style={{ flex: 1 }} {...p} onInfo={(e) => onInfo(e.nativeEvent)} onPicture={(e) => onPicture(e.nativeEvent.data)}
    onDrawn={(e) => onDrawn(e.nativeEvent)} onPick={({ nativeEvent: { picked } }) => onPick(picked ? { ...picked, walked: picked.walked ?? null } : null)} />;
}
