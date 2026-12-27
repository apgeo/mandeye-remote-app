import { requireNativeView } from 'expo';
import { type ComponentType, useState } from 'react';
import { StyleSheet, Text, View, type ViewProps } from 'react-native';
import { Button, color, s, TONE } from '../ui.tsx';
import { liveHint, type LiveInfo, mapHint } from '../view.ts';

type NativeProps = ViewProps & {
  source: 'now' | 'map'; mapNumber: number; pointsPerSecond: number; seconds: number; from: 'behind' | 'top'; onInfo: (e: { nativeEvent: LiveInfo }) => void;
};
let Native: ComponentType<NativeProps> | null = null;
const NOTHING: LiveInfo = { state: 'connecting', pictures: 0, points: 0, missed: 0, tracking: 0, breaks: 0, walked: 0 };

/** What the lidar sees now, or the map that grows while walking. The drawing is in LiveView.kt. */
export function LiveScreen(p: { possible: boolean; online: boolean }) {
  const [info, setInfo] = useState(NOTHING);
  const [source, setSource] = useState<'now' | 'map'>('now');
  const [from, setFrom] = useState<'behind' | 'top'>('behind');
  const [mapNumber, setMapNumber] = useState(0);
  if (!p.possible) return <View style={v.empty}><Text style={s.text}>The view of the lidar needs a real scanner.</Text></View>;
  Native ??= requireNativeView<NativeProps>('ScannerLink');
  const hint = source === 'map' ? mapHint(info, p.online) : { text: liveHint(info, p.online), tone: 'quiet' as const };
  const show = (next: 'now' | 'map') => { setInfo(NOTHING); setSource(next); };
  return (
    <View style={v.all}>
      <Text testID="live" accessibilityLiveRegion="polite" style={[s.text, v.hint, source === 'map' && { backgroundColor: TONE[hint.tone].back, color: TONE[hint.tone].text }]}>{hint.text}</Text>
      <Native style={v.all} source={source} mapNumber={mapNumber} pointsPerSecond={40000} seconds={1} from={from} onInfo={(e) => setInfo(e.nativeEvent)} />
      <View style={v.buttons}>
        <Button testID="source" tone="active" label={source === 'map' ? 'Show now' : 'Show map'} onPress={() => show(source === 'map' ? 'now' : 'map')} />
        <Button testID="from" label={from === 'top' ? 'From behind' : 'From above'} onPress={() => setFrom(from === 'top' ? 'behind' : 'top')} />
        {source === 'map' && <Button testID="new" label="New map" onPress={() => { setInfo(NOTHING); setMapNumber(mapNumber + 1); }} />}
      </View>
    </View>
  );
}

const v = StyleSheet.create({
  all: { flex: 1 },
  empty: { flex: 1, padding: 16 },
  hint: { textAlign: 'center', padding: 8, color: color.dim },
  buttons: { flexDirection: 'row', gap: 10, justifyContent: 'center', padding: 10 },
});
