import { useEffect, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { odometry } from './odometry'; // without extension: odometry.web.ts takes its place in a browser
import type { OdometryState } from './odometryTypes.ts';
import { Button, s } from './ui.tsx';

const look = (): OdometryState | null => {
  const now = odometry()?.state() ?? null;
  return now?.available && now.where !== 'scanner' ? now : null;
};

function useCalculation(): OdometryState | null {
  const [state, setState] = useState(look); // known at once, so that nothing appears a moment later
  useEffect(() => {
    const timer = setInterval(() => setState(look()), 1000);
    return () => clearInterval(timer);
  }, []);
  return state;
}

/** Before a recording: go on in the map of an earlier one. */
export function EarlierMap() {
  const state = useCalculation();
  const [open, setOpen] = useState(false);
  const o = odometry();
  if (!o || !state || !o.settings().all.loops.on) return null;
  const maps = open || state.earlier ? o.maps() : [];
  const late = (state.numbers.waiting_s ?? 0) > 3;
  const chosen = maps.find((m) => m.survey === state.earlier);
  const title = (m: { name: string | null; time: string; metres: number }) => `${m.name ?? new Date(m.time).toLocaleString()}, ${Math.round(m.metres)} m`;
  const unread = !!state.earlier && state.earlier_unread;
  if (chosen || unread) return (
    <View style={v.all}>
      {unread || !chosen
        ? <Text testID="earlier-unread" accessibilityLiveRegion="polite" style={v.text}>{chosen ? `The map of ${title(chosen)}` : 'That map'} cannot be read. This will be a new map.</Text>
        : <>
          <Text testID="earlier-chosen" style={v.text}>On trial: goes on in the map of {title(chosen)}. Begin at a place you walked through then, best where the walls are uneven.</Text>
          <Text testID="earlier-said" accessibilityLiveRegion="polite" style={v.text}>{state.numbers.loop?.said || 'Waiting for the lidar.'}</Text>
        </>}
      <Button testID="earlier-none" label="Begin a new map instead" onPress={() => { o.continueMap(null); setOpen(false); }} />
    </View>
  );
  return (
    <View style={v.all}>
      <Button testID="earlier" label={open ? 'Begin a new map' : 'Go on in an earlier map (on trial)'} onPress={() => setOpen(!open)} />
      {open && late && <Text testID="earlier-late" style={v.text}>The phone is still calculating the last recording. Its map appears here when that is done.</Text>}
      {open && !maps.length && !late && <Text style={v.text}>There is none yet. The phone keeps the map of each recording that it has calculated itself.</Text>}
      {open && !!maps.length && <Text style={v.text}>This is on trial. The phone may not recognise the old place, or in rare cases take another one for it. The recording is the same in every case.</Text>}
      {open && maps.map((m) => <Button key={m.survey} testID={`earlier-${m.survey}`} tone="active" label={title(m)} onPress={() => o.continueMap(m.survey)} />)}
    </View>
  );
}

/** During a recording: is this the earlier map? The answer itself comes as a message. */
export function EarlierLine() {
  const state = useCalculation();
  const loop = state?.numbers.loop;
  if (state?.state !== 'live' || state.recording_s === null) return null;
  if (state.earlier && state.earlier_unread) return <Text testID="earlier-line" style={v.text}>The earlier map cannot be read. This is a new map.</Text>;
  if (loop?.earlier === 'found') return <Text testID="earlier-line" style={v.text}>Grey: the earlier map.</Text>;
  if (loop?.earlier !== 'looking') return null;
  return <Text testID="earlier-line" style={v.text}>{loop.said}</Text>;
}

const v = StyleSheet.create({ all: { gap: 8 }, text: { ...StyleSheet.flatten(s.text), textAlign: 'center' } });
