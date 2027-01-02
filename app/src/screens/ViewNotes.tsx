import { StyleSheet, Text, View } from 'react-native';
import { type Drawn, drawnText } from '../live/measuring.ts';
import { Button, color, s } from '../ui.tsx';

/** Over the lower edge of the map, so that the picture keeps its size: what is left out of it, and the way back when the scanner is not in the middle. */
export function ViewNotes({ drawn, words, onFollow }: { drawn: Drawn | null; words: boolean; onFollow: () => void }) {
  const text = words && drawn && drawnText(drawn);
  return (
    <View style={n.over} pointerEvents="box-none">
      {drawn?.away && <View style={n.button}><Button testID="follow" icon="follow" label="To the scanner" onPress={onFollow} /></View>}
      {!!text && <Text testID="drawn" style={[s.dim, n.text]}>{text}</Text>}
    </View>
  );
}

const n = StyleSheet.create({
  over: { position: 'absolute', left: 0, right: 0, bottom: 0, gap: 8 },
  button: { alignSelf: 'flex-end', marginRight: 10, marginBottom: 8 },
  text: { paddingHorizontal: 10, paddingVertical: 4, backgroundColor: `${color.back}cc`, pointerEvents: 'none' },
});
