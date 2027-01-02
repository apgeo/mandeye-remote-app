import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { describe, type Picked } from '../live/measuring.ts';
import { Button, color, s } from '../ui.tsx';

/**
 * Places tapped in the map, and what can be done with them.
 * @param since changes when a new map begins or all of it is moved  @param map its number, if the scanner tells: not while there is no link
 * @param possible only the map can be measured
 */
export function useDistances(since: string, map: number | undefined, possible: boolean) {
  const [on, setOn] = useState(false);
  const [picked, setPicked] = useState<Picked[]>([]);
  const [missed, setMissed] = useState(false);
  const clear = useCallback(() => { setPicked([]); setMissed(false); }, []);
  const end = useCallback(() => { clear(); setOn(false); }, [clear]);
  useEffect(() => { if (!possible) end(); }, [possible, end]);
  // places of the map before mean nothing any more
  const known = useRef(map);
  useEffect(clear, [since, clear]);
  useEffect(() => {
    if (map === undefined) return;
    if (known.current !== undefined && known.current !== map) clear();
    known.current = map;
  }, [map, clear]);
  const pick = useCallback((p: Picked | null) => {
    setMissed(!p);
    if (p) setPicked((all) => [...all, p]);
  }, []);
  const places = useMemo(() => picked.map((p) => p.at), [picked]);
  return { on, picked, places, missed, pick, clear, end, begin: () => setOn(true), undo: () => { setPicked(picked.slice(0, -1)); setMissed(false); } };
}

/** Takes the place of the other buttons, so that there is room for large ones. */
export function DistancePanel(p: Pick<ReturnType<typeof useDistances>, 'picked' | 'missed' | 'undo' | 'clear' | 'end'>) {
  const { main, lines } = describe(p.picked);
  return (
    <View style={d.panel}>
      <View accessibilityLiveRegion="polite" style={d.text}>
        <Text testID="distance" style={d.main}>{p.missed ? 'No point there. Tap on a wall.' : main}</Text>
        {lines.map((l) => <Text key={l} style={s.text}>{l}</Text>)}
        {p.picked.length > 1 && <Text testID="preview" style={s.dim}>Only from the preview map, not a survey measurement.</Text>}
      </View>
      <View style={d.buttons}>
        <Button icon="undo" testID="measure-undo" label="Undo" disabled={!p.picked.length} onPress={p.undo} />
        <Button icon="clear" testID="measure-clear" label="Clear" disabled={!p.picked.length} onPress={p.clear} />
        <Button icon="done" testID="measure-end" tone="active" label="Done" onPress={p.end} />
      </View>
    </View>
  );
}

const d = StyleSheet.create({
  panel: { padding: 12, gap: 12, backgroundColor: color.card },
  text: { minHeight: 200 }, // the map keeps its size when there is more to say
  main: { color: color.text, fontSize: 28, fontWeight: '700', fontVariant: ['tabular-nums'] },
  buttons: { flexDirection: 'row', gap: 12 },
});
