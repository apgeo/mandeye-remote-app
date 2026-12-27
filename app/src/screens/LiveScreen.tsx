import { requireNativeView } from 'expo';
import { type ComponentType, useState } from 'react';
import { StyleSheet, Text, View, type ViewProps } from 'react-native';
import { Button, color, s } from '../ui.tsx';
import { liveHint, type LiveInfo } from '../view.ts';

type NativeProps = ViewProps & { pointsPerSecond: number; seconds: number; from: 'behind' | 'top'; onInfo: (e: { nativeEvent: LiveInfo }) => void };
let Native: ComponentType<NativeProps> | null = null;

/** What the lidar sees now. The drawing is in LiveView.kt. */
export function LiveScreen(p: { possible: boolean; online: boolean }) {
  const [info, setInfo] = useState<LiveInfo>({ state: 'connecting', pictures: 0, points: 0, missed: 0 });
  const [from, setFrom] = useState<'behind' | 'top'>('behind');
  const [long, setLong] = useState(false);
  if (!p.possible) return <View style={v.empty}><Text style={s.text}>The view of the lidar needs a real scanner.</Text></View>;
  Native ??= requireNativeView<NativeProps>('ScannerLink');
  return (
    <View style={v.all}>
      <Native style={v.all} pointsPerSecond={40000} seconds={long ? 4 : 1} from={from} onInfo={(e) => setInfo(e.nativeEvent)} />
      <Text testID="live" style={[s.text, v.hint]}>{liveHint(info, p.online)}</Text>
      <View style={v.buttons}>
        <Button testID="from" label={from === 'top' ? 'From behind' : 'From above'} onPress={() => setFrom(from === 'top' ? 'behind' : 'top')} />
        <Button testID="long" label={long ? 'Last second' : 'Last 4 seconds'} onPress={() => setLong(!long)} />
      </View>
    </View>
  );
}

const v = StyleSheet.create({
  all: { flex: 1 },
  empty: { flex: 1, padding: 16 },
  hint: { textAlign: 'center', padding: 8, color: color.dim },
  buttons: { flexDirection: 'row', gap: 12, justifyContent: 'center', paddingBottom: 12 },
});
