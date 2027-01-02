import { useEffect, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import type { Page } from '../book.ts';
import { copies } from '../copies'; // without extension: a browser takes copies.web.ts
import { type CopyState, copyText, copyTitle } from '../copyTypes.ts';
import { Button, Card, color, s } from '../ui.tsx';
import { size } from '../view.ts';

/** The recording itself on the phone: copy, watch, remove. can: the scanner with this recording is connected and offers it */
export function CopyCard({ page, can, waitMinutes }: { page: Page; can: boolean; waitMinutes: number }) {
  const all = copies();
  const [copy, setCopy] = useState<CopyState | null>(() => all?.state(page.key) ?? null);
  const [message, setMessage] = useState<string | null>(null);
  const [remove, setRemove] = useState(false);
  useEffect(() => all?.watch((c) => { if (c.page === page.key) setCopy(c); }), [page.key]);
  if (!all || page.survey.active || (!copy && !can)) return null;

  const start = () => {
    try {
      all.start(page.key, page.survey.id, copyTitle(page.survey), waitMinutes);
      setMessage(null);
      setCopy(all.state(page.key));
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    }
  };
  const drop = async () => {
    setRemove(false);
    await all.remove(page.key).catch((e) => setMessage(String(e?.message ?? e)));
    setCopy(all.state(page.key));
  };
  const going = copy?.state === 'running' || copy?.state === 'waiting';
  return (
    <Card>
      <Text style={s.heading}>Copy on this phone</Text>
      {copy ? (
        <>
          <Text testID="copy" style={[s.text, copy.state === 'failed' && { color: '#ff8a80' }]}>{copyText(copy)}</Text>
          {copy.state !== 'done' && <View style={c.line}><View style={[c.bar, { width: `${copy.bytes ? (copy.bytesDone / copy.bytes) * 100 : 0}%` }]} /></View>}
          <Text style={s.dim}>{copy.place}</Text>
        </>
      ) : <Text style={s.dim}>For HDMapping, or as a second copy. It goes to Download/MANDEYE. The recording also stays on the stick.</Text>}
      {message && <Text testID="copy-message" style={[s.text, { color: '#ffd180' }]}>{message}</Text>}
      {going ? <Button testID="copy-stop" label="Stop copying" onPress={() => all.stop()} />
        : copy?.state === 'done' ? null
          : can ? <Button icon={copy ? undefined : 'copy'} short={size(page.survey.bytes)} testID="copy-start" tone="active" label={copy ? 'Go on copying' : `Copy ${size(page.survey.bytes)} to the phone`} onPress={start} />
            : <Text style={s.dim}>It can go on while the scanner with this recording is connected.</Text>}
      {copy && !going && (remove
        ? <View style={s.buttons}><Button label="Keep" onPress={() => setRemove(false)} /><Button testID="copy-remove-yes" tone="bad" label="Delete the copy now" onPress={drop} /></View>
        : <Button icon="remove" testID="copy-remove" label="Delete the copy from the phone" onPress={() => setRemove(true)} />)}
    </Card>
  );
}

const c = StyleSheet.create({
  line: { height: 10, borderRadius: 5, backgroundColor: color.line, overflow: 'hidden' },
  bar: { height: 10, borderRadius: 5, backgroundColor: color.key },
});
