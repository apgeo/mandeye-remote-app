import { useEffect, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { odometry } from './odometry'; // without extension: odometry.web.ts takes its place in a browser
import { KINDS, type OdometryEvent, openAfter, problems } from './odometryTypes.ts';
import { EarlierLine } from './EarlierMap.tsx';
import { LoopPanel } from './LoopPanel.tsx';
import { StillHint } from './StillHint.tsx';
import { Button, s, TONE } from './ui.tsx';

/** What is wrong with the way right now, on every tab. serious: nothing else, because the map fills the screen */
export function OdometryBanner({ serious }: { serious: boolean }) {
  const [open, setOpen] = useState<OdometryEvent[]>([]);
  const [dropped, setDropped] = useState<string[]>([]);
  useEffect(() => {
    const o = odometry();
    if (!o) return;
    const state = o.state();
    setOpen(state.open);
    setDropped(state.dropped);
    return o.watch((e) => setOpen((old) => openAfter(old, e)));
  }, []);
  return (
    <>
      {open.filter((e) => e.show && (!serious || KINDS[e.kind].bad)).map((e) => {
        const tone = TONE[KINDS[e.kind].bad ? 'bad' : KINDS[e.kind].good ? 'good' : 'warning'];
        return <Text key={e.kind} testID={`odometry-${e.kind}`} accessibilityLiveRegion="assertive" style={[v.banner, { backgroundColor: tone.back, color: tone.text }]}>{e.text}</Text>;
      })}
      {!serious && <StillHint />}
      {!serious && <EarlierLine />}
      {!serious && dropped.length > 0 && (
        <Pressable testID="odometry-dropped" accessibilityRole="button" onPress={() => { odometry()?.droppedRead(); setDropped([]); }}>
          <Text style={[v.banner, { backgroundColor: TONE.warning.back, color: TONE.warning.text }]}>Way and map: some settings do not fit this version of the app and are back to their defaults: {dropped.join(', ')}. Tap to close.</Text>
        </Pressable>
      )}
    </>
  );
}

/** All problems since the map began, for the list and as places in the map. */
export function useProblems(): OdometryEvent[] {
  const [seen, setSeen] = useState<OdometryEvent[]>([]);
  useEffect(() => {
    const o = odometry();
    if (!o) return;
    const read = () => {
      const { mapSince, where } = o.state();
      setSeen(where === 'scanner' ? [] : problems(o.events()).filter((e) => Date.parse(e.time) >= mapSince));
    };
    read();
    return o.watch((e) => { if (e.phase === 'begin') read(); });
  }, []);
  return seen;
}

/** Below the map: what went wrong, and what can be done where the way meets itself. */
export function ProblemList({ seen }: { seen: OdometryEvent[] }) {
  const [open, setOpen] = useState(false);
  if (!seen.length) return <LoopPanel />;
  return (
    <View style={v.list}>
      <LoopPanel />
      {open && (
        <ScrollView style={v.lines}>
          {seen.map((e) => <Text key={`${e.time}${e.id}`} style={s.text}>{new Date(e.time).toLocaleTimeString()}  {e.text}</Text>)}
        </ScrollView>
      )}
      <Button icon={open ? 'close' : 'problems'} short={open ? undefined : String(seen.length)} testID="problems" label={open ? 'Close the list' : `Problems: ${seen.length}`} onPress={() => setOpen(!open)} />
    </View>
  );
}

const v = StyleSheet.create({
  banner: { padding: 10, textAlign: 'center', fontSize: 17, fontWeight: '700' },
  list: { paddingHorizontal: 10, gap: 8 },
  lines: { maxHeight: 180 },
});
