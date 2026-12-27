import { requireNativeView } from 'expo';
import type { ComponentType } from 'react';
import type { ViewProps } from 'react-native';
import type { LiveInfo } from './view.ts';

export type LiveViewProps = {
  /** Every new mapNumber begins a new map. */
  source: 'now' | 'map'; mapNumber: number; pointsPerSecond: number; seconds: number; from: 'behind' | 'top'; onInfo: (info: LiveInfo) => void;
};

type NativeProps = ViewProps & Omit<LiveViewProps, 'onInfo'> & { onInfo: (e: { nativeEvent: LiveInfo }) => void };
let Native: ComponentType<NativeProps> | null = null;

/** The drawing is in LiveView.kt. In a browser LiveView.web.tsx takes this file's place. */
export function LiveView({ onInfo, ...p }: LiveViewProps) {
  Native ??= requireNativeView<NativeProps>('ScannerLink');
  return <Native style={{ flex: 1 }} {...p} onInfo={(e) => onInfo(e.nativeEvent)} />;
}
