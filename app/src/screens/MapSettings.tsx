import AsyncStorage from '@react-native-async-storage/async-storage';
import { useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import { readViewLimits, VIEW_LIMITS, type ViewLimits } from '../live/measuring.ts';
import { Button, s } from '../ui.tsx';

const KEY = 'viewLimits';

/** The defaults until they are read. */
export function useViewLimits(): ViewLimits {
  const [limits, setLimits] = useState(VIEW_LIMITS);
  useEffect(() => { AsyncStorage.getItem(KEY).then((text) => { if (text) setLimits(readViewLimits(text)); }).catch(() => {}); }, []);
  return limits;
}

const CHOICES: { key: keyof ViewLimits; text: string; values: [number, string][] }[] = [
  { key: 'millions', text: 'Points of a map kept on this phone. When there are more, every second point is left out, everywhere alike',
    values: [[1, '1 million'], [2, '2 million'], [4, '4 million'], [8, '8 million']] },
  { key: 'pictures', text: 'Pictures per second while the map moves. More pictures mean fewer points far away', values: [[10, '10'], [20, '20'], [30, '30']] },
  { key: 'most', text: 'Points in one picture, at most', values: [[500, '0.5 million'], [1000, '1 million'], [3000, '3 million']] },
  { key: 'least', text: 'Points in one picture, at least, however slow this phone is', values: [[50, '50,000'], [150, '150,000'], [400, '400,000']] },
  { key: 'finger', text: 'Measuring: how far from the finger a point is found', values: [[16, 'Near'], [28, 'Normal'], [44, 'Far, for gloves']] },
];

export function MapSettings() {
  const saved = useViewLimits();
  const [changed, setChanged] = useState<ViewLimits | null>(null);
  const now = changed ?? saved;
  const set = (key: keyof ViewLimits, value: number) => {
    const next = { ...now, [key]: value };
    setChanged(next);
    AsyncStorage.setItem(KEY, JSON.stringify(next)).catch(() => {});
  };
  return (
    <>
      <Text style={s.heading}>Map view</Text>
      {CHOICES.map(({ key, text, values }) => (
        <View key={key} style={{ gap: 10 }}>
          <Text style={s.dim}>{text}</Text>
          <View style={[s.buttons, { flexWrap: 'wrap' }]}>
            {values.map(([n, label]) => <Button key={n} testID={`view-${key}-${n}`} label={label} tone={now[key] === n ? 'active' : 'quiet'} onPress={() => set(key, n)} />)}
          </View>
        </View>
      ))}
    </>
  );
}
