import { useEffect, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { odometry } from './odometry'; // without extension: odometry.web.ts takes its place in a browser
import { distance, type Loop } from './odometryTypes.ts';
import { Button, s } from './ui.tsx';

/** What the calculation knows about places that were mapped twice; null while the phone calculates nothing. */
export function useLoop(): Loop | null {
  const [loop, setLoop] = useState<Loop | null>(null);
  useEffect(() => {
    const look = () => {
      const state = odometry()?.state();
      const now = state && state.where !== 'scanner' && state.state !== 'off' ? state.numbers.loop ?? null : null;
      setLoop((old) => (JSON.stringify(old) === JSON.stringify(now) ? old : now));
    };
    look();
    const timer = setInterval(look, 500);
    return () => clearInterval(timer);
  }, []);
  return loop;
}

/** "Was I here before?", and taking out of the map what is missing between both visits. */
export function LoopPanel() {
  const loop = useLoop();
  const [open, setOpen] = useState(false);
  const o = odometry();
  if (!o || !loop || !o.settings().all.loops.on) return null;
  return (
    <View style={v.all}>
      {loop.gap_m > 0 && <Text testID="loop-gap" style={v.text}>Both visits of this place are {distance(loop.gap_m)} apart on the map.</Text>}
      {!!loop.said && <Text testID="loop-said" accessibilityLiveRegion="polite" style={v.text}>{loop.said}</Text>}
      <View style={v.buttons}>
        {loop.gap_m > 0 && <Button testID="loop-straighten" tone="active" label="Straighten the map" onPress={() => o.loop('straighten')} />}
        {loop.straightened > 0 && <Button icon="undo" testID="loop-undo" label="Undo straightening" onPress={() => o.loop('undo')} />}
        <Button testID="loop-open" label={open ? 'Close' : 'Been here before?'} onPress={() => setOpen(!open)} />
        {open && <Button testID="loop-check" tone="active" label="Check this place" disabled={loop.checking} onPress={() => o.loop('check')} />}
        {open && <Button testID="loop-start" tone="active" label="I am at the start again" disabled={loop.checking} onPress={() => o.loop('start')} />}
      </View>
    </View>
  );
}

/** Marks in the map, where they are after it was straightened. */
export function useMoved(places: { time: string; place: number[] }[]): number[][] {
  const changes = useLoop()?.changes ?? 0;
  const key = JSON.stringify([changes, places]);
  const [moved, setMoved] = useState<{ key: string; places: number[][] } | null>(null);
  useEffect(() => {
    if (!changes || !places.length) return;
    let gone = false;
    odometry()?.moved(places).then((now) => { if (!gone && now) setMoved({ key, places: now }); }, () => {});
    return () => { gone = true; };
  }, [key]);
  return changes && moved?.key === key ? moved.places : places.map((p) => p.place);
}

const v = StyleSheet.create({
  all: { paddingHorizontal: 10, gap: 6 },
  text: { ...StyleSheet.flatten(s.text), textAlign: 'center' },
  buttons: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, justifyContent: 'center' },
});
