import { useState } from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';
import { newMark } from '../book.ts';
import { Button, Card, color, s } from '../ui.tsx';
import type { NewMark } from '../view.ts';
import { duration } from '../view.ts';

/** One tap keeps the moment; the text can follow, or not. */
export function Marks(p: { kinds: string[]; at: () => number | null; place?: number[] | null; onMark: (id: string, mark: NewMark | null) => void; unsent: number; count: number }) {
  const [last, setLast] = useState<{ id: string; mark: NewMark } | null>(null);
  const [text, setText] = useState('');
  const [saved, setSaved] = useState(false);

  const finish = () => { // a text that was typed but not saved must not get lost with the next mark
    if (last && text.trim() !== (last.mark.text ?? '')) p.onMark(last.id, { ...last.mark, text: text.trim() || null });
  };
  const add = (kind: string) => {
    finish();
    const made = newMark(kind, p.at(), p.place ?? null);
    setLast(made);
    setText('');
    setSaved(false);
    p.onMark(made.id, made.mark);
  };
  const save = () => {
    if (!last) return;
    const mark = { ...last.mark, text: text.trim() || null };
    p.onMark(last.id, mark);
    setLast({ ...last, mark });
    setSaved(true);
  };
  return (
    <Card>
      <Text style={s.heading}>Mark this place</Text>
      <View style={m.kinds}>
        {p.kinds.map((kind) => <Button key={kind} testID={`mark-${kind}`} tone="active" label={kind} onPress={() => add(kind)} />)}
      </View>
      {last && (
        <>
          <Text testID="last-mark" accessibilityLiveRegion="polite" style={s.text}>{last.mark.kind} at {duration(last.mark.at_s)} kept{saved ? ', with text' : ''}</Text>
          <TextInput testID="mark-text" style={s.input} value={text} maxLength={500} placeholder="What is here? (optional)" placeholderTextColor={color.dim}
            onChangeText={(t) => { setText(t); setSaved(false); }} onSubmitEditing={save} />
          <View style={s.buttons}>
            <Button testID="mark-undo" label="Remove" onPress={() => { p.onMark(last.id, null); setLast(null); }} />
            <Button testID="mark-save" tone="good" label="Save text" disabled={text.trim() === (last.mark.text ?? '')} onPress={save} />
          </View>
        </>
      )}
      <Text style={s.dim}>{p.count} {p.count === 1 ? 'mark' : 'marks'} so far{p.unsent ? `. ${p.unsent} on the phone, sent when the scanner can be reached` : ''}</Text>
    </Card>
  );
}

const m = StyleSheet.create({ kinds: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 } });
