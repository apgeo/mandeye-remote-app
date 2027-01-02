import { useEffect, useRef, useState } from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';
import { type Book, newMark } from '../book.ts';
import { Button, Card, color, s } from '../ui.tsx';
import { duration, type NewMark } from '../view.ts';
import { Attachments } from './Attachments.tsx';

const PAUSE_MS = 1500;

/** One tap keeps the moment; the text can follow, or not. Whatever is typed is kept, also when another tab is opened. */
export function Marks(p: { book: Book; page: string; kinds: string[]; at: () => number | null; placeAt: (ms: number) => number[] | null; placed: (id: string) => boolean; onMark: (id: string, mark: NewMark | null) => void; count: number; unsent: number; unsafe: number }) {
  const [last, setLast] = useState<{ id: string; mark: NewMark } | null>(null);
  const [text, setText] = useState('');
  const [sure, setSure] = useState(false);
  const kept = !!last && text.trim() === (last.mark.text ?? '');

  const keep = () => {
    if (!last || kept) return;
    const mark = { ...last.mark, text: text.trim() || null };
    p.onMark(last.id, mark);
    setLast({ ...last, mark });
  };
  const newest = useRef(keep);
  newest.current = keep;
  useEffect(() => {
    const timer = setTimeout(() => newest.current(), PAUSE_MS);
    return () => clearTimeout(timer);
  }, [text]);
  useEffect(() => () => newest.current(), []);

  const add = (kind: string) => {
    keep();
    const made = newMark(kind, p.at(), p.placeAt(Date.now()));
    setLast(made);
    setText('');
    setSure(false);
    p.onMark(made.id, made.mark);
  };
  const sent = p.book.marks(p.page).find((x) => x.id === last?.id)?.media;
  const remove = () => {
    if (!last) return;
    if (!sure && (sent?.length || p.book.media.of(p.page, last.id).length)) return setSure(true);
    p.onMark(last.id, null);
    setLast(null);
    setSure(false);
  };
  return (
    <Card>
      <Text style={s.heading}>Mark this place</Text>
      <View style={m.kinds}>
        {p.kinds.map((kind) => <Button key={kind} testID={`mark-${kind}`} tone="active" label={kind} onPress={() => add(kind)} />)}
      </View>
      {last && (
        <>
          <Text testID="last-mark" accessibilityLiveRegion="polite" style={s.text}>{last.mark.kind} at {duration(last.mark.at_s)}{kept ? ` kept${p.placed(last.id) ? '' : ', without a place on the map'}` : ''}</Text>
          <TextInput testID="mark-text" style={s.input} value={text} maxLength={500} placeholder="What is here? (optional)" placeholderTextColor={color.dim}
            onChangeText={setText} onSubmitEditing={keep} />
          <Attachments key={last.id} book={p.book} page={p.page} mark={last.id} media={sent} add />
          <Button icon={sure ? undefined : 'remove'} testID="mark-undo" tone={sure ? 'bad' : 'quiet'} label={sure ? 'Really remove it, with its pictures and voice notes?' : 'Remove this mark'} onPress={remove} />
        </>
      )}
      <Text style={s.dim}>{p.count} {p.count === 1 ? 'mark' : 'marks'} so far{p.unsent ? `. ${p.unsent} on the phone, not yet on the scanner` : ''}</Text>
      {!!p.unsafe && <Text testID="unsafe" style={[s.text, { color: '#ffd180' }]}>The phone's storage is full. Keep the app open until the marks are on the scanner.</Text>}
    </Card>
  );
}

const m = StyleSheet.create({ kinds: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 } });
