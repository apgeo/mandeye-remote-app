import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text } from 'react-native';
import { sounds } from './sounds'; // without extension: sounds.web.ts takes its place in a browser
import { s, TONE } from './ui.tsx';

/** On every tab: ends a warning that sounds again and again. At the bottom, so that it does not move "Stop" under a finger. */
export function QuietBar() {
  const [insisting, setInsisting] = useState(false);
  useEffect(() => {
    const x = sounds();
    if (!x) return;
    setInsisting(x.insisting());
    return x.watch(setInsisting);
  }, []);
  if (!insisting) return null;
  return (
    <Pressable testID="quiet" accessibilityRole="button" accessibilityLabel="Quiet" style={[b.bar, b.quiet]} onPress={() => sounds()?.quiet()}>
      <Text style={b.quietText}>Quiet</Text>
    </Pressable>
  );
}

/** Where a recording is started. */
export function Unheard() {
  const [unheard, setUnheard] = useState(() => sounds()?.unheard() ?? false);
  useEffect(() => {
    const x = sounds();
    if (!x) return;
    const look = () => setUnheard(x.unheard());
    look();
    const again = setInterval(look, 2000); // the volume can change at any time
    return () => clearInterval(again);
  }, []);
  if (!unheard) return null;
  return <Text testID="unheard" accessibilityLiveRegion="polite" style={[s.text, { color: '#ffd180' }]}>Warnings cannot be heard now: this phone is on silent, its alarms too.</Text>;
}

/** Once after an update: where sounds are set now. */
export function SoundsMoved() {
  const [moved, setMoved] = useState(() => sounds()?.moved() ?? false);
  if (!moved) return null;
  return (
    <Pressable testID="sounds-moved" accessibilityRole="button" style={[b.bar, { backgroundColor: TONE.active.back }]} onPress={() => { sounds()?.movedRead(); setMoved(false); }}>
      <Text style={b.text}>New: the sounds of warnings are set here in the app, in Settings under "Warnings", no longer in Android. Tap to close.</Text>
    </Pressable>
  );
}

const b = StyleSheet.create({
  bar: { padding: 12, alignItems: 'center', justifyContent: 'center' },
  quiet: { minHeight: 84, backgroundColor: TONE.warning.back },
  quietText: { fontSize: 28, fontWeight: '700', color: TONE.warning.text },
  text: { fontSize: 16, lineHeight: 22, textAlign: 'center', color: TONE.active.text },
});
