import { useEffect, useRef, useState } from 'react';
import { Image, Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import type { Book } from '../book.ts';
import { mediaFiles } from '../mediaFiles'; // without extension: a browser takes mediaFiles.web.ts
import { PictureButton } from '../PictureButton'; // like mediaFiles
import { Tips } from '../icons.tsx';
import { Button, color, s } from '../ui.tsx';
import { duration, type Media } from '../view.ts';
import { VoiceButton } from '../VoiceButton.tsx';

const text = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Pictures and voice notes of one mark: those of this phone, and what else the scanner has. @param add with the buttons for new ones */
export function Attachments({ book, page, mark, media, add }: { book: Book; page: string; mark: string; media?: Media[]; add?: boolean }) {
  const [message, setMessage] = useState<string | null>(null);
  const [shown, setShown] = useState<string | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const [uris, setUris] = useState<Record<string, string | null>>({});
  const over = useRef<ReturnType<typeof setTimeout>>(undefined);
  const mine = book.media.of(page, mark);
  const pictures = mine.filter((i) => i.type === 'picture');
  const voices = mine.filter((i) => i.type === 'voice');
  const elsewhere = (media ?? []).filter((m) => !mine.some((i) => i.name === m.name) && !book.media.isGone(m.name)).length;
  const unsent = mine.filter((i) => i.state === 'new' && !i.refused).length;
  const refused = mine.find((i) => i.refused)?.refused;

  const names = pictures.map((i) => i.name).join();
  useEffect(() => {
    let open = true;
    for (const name of names.split(',').filter((n) => n && !(n in uris))) mediaFiles.uri(name).catch(() => null).then((uri) => { if (open) setUris((all) => ({ ...all, [name]: uri })); });
    return () => { open = false; };
  }, [names]);

  const silence = () => { clearTimeout(over.current); mediaFiles.silence(); setPlaying(null); };
  useEffect(() => () => { clearTimeout(over.current); mediaFiles.silence(); }, []);
  const play = async (name: string) => {
    silence();
    try {
      const seconds = await mediaFiles.play(name);
      setPlaying(name);
      over.current = setTimeout(silence, seconds * 1000 + 300);
    } catch (e) {
      setMessage(`It cannot be played: ${text(e)}`);
    }
  };
  const keepPicture = async (from: string | Blob) => {
    setMessage(null);
    const name = book.media.newName(mark, 'jpg');
    try {
      const bytes = await mediaFiles.keepPicture(name, from, book.media.side);
      await book.attach(page, mark, { name, type: 'picture', bytes });
    } catch (e) {
      setMessage(`The picture was not kept: ${text(e)}`);
    }
  };
  const remove = (name: string) => {
    if (removing !== name) return setRemoving(name);
    silence();
    setShown(null);
    setRemoving(null);
    book.media.remove(page, mark, name);
  };
  const removeButton = (name: string) => <Button icon={removing === name ? undefined : 'remove'} testID="media-remove" tone={removing === name ? 'bad' : 'quiet'} label={removing === name ? 'Really remove?' : 'Remove'} onPress={() => remove(name)} />;

  return (
    <View style={a.all}>
      {add && (
        <View style={s.buttons}>
          <PictureButton onPicture={keepPicture} onProblem={setMessage} />
          <VoiceButton name={() => book.media.newName(mark, 'm4a')} onProblem={setMessage} onVoice={async (name, voice) => { await book.attach(page, mark, { name, type: 'voice', ...voice }); }} />
        </View>
      )}
      {message && <Text testID="media-message" accessibilityLiveRegion="polite" style={[s.text, a.problem]}>{message}</Text>}
      {!!pictures.length && (
        <View style={a.pictures}>
          {pictures.map((i, n) => (
            <Pressable key={i.name} testID="media-picture" accessibilityRole="button" accessibilityLabel={`Picture ${n + 1}, show it`} onPress={() => { setRemoving(null); setShown(i.name); }}>
              {uris[i.name] ? <Image source={{ uri: uris[i.name]! }} style={a.small} /> : <View style={[a.small, a.none]}><Text style={s.dim}>{i.name in uris ? 'missing' : ''}</Text></View>}
            </Pressable>
          ))}
        </View>
      )}
      {voices.map((i) => (
        <View key={i.name} style={s.buttons}>
          <Button icon={playing === i.name ? 'stop' : 'play'} short={duration(Math.max(1, i.seconds ?? 1))} testID="media-voice" tone={playing === i.name ? 'active' : 'quiet'} label={playing === i.name ? 'Stop playing' : `Play voice note, ${duration(Math.max(1, i.seconds ?? 1))}`} onPress={() => (playing === i.name ? silence() : play(i.name))} />
          {removeButton(i.name)}
        </View>
      ))}
      {!!elsewhere && <Text style={s.dim}>{elsewhere} more on the USB stick, in the notes folder</Text>}
      {!!unsent && <Text testID="media-unsent" style={s.dim}>{book.media.taken === false ? 'Only on this phone: the software of this scanner is too old to take pictures and voice notes' : `${unsent} only on this phone, sent when nothing is being recorded`}</Text>}
      {refused && <Text style={[s.text, a.problem]}>The scanner does not take it: {refused}</Text>}
      <Modal visible={!!shown} animationType="none" onRequestClose={() => setShown(null)}>
        <SafeAreaProvider>
          <SafeAreaView style={a.screen}>
            {shown && uris[shown] && <Image accessibilityLabel="Picture of the marked place" source={{ uri: uris[shown]! }} style={a.large} resizeMode="contain" />}
            {shown && <View style={[s.buttons, a.below]}>{removeButton(shown)}<Button icon="close" testID="media-close" label="Close" onPress={() => setShown(null)} /></View>}
          </SafeAreaView>
          <Tips />
        </SafeAreaProvider>
      </Modal>
    </View>
  );
}

const a = StyleSheet.create({
  all: { gap: 10 },
  pictures: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  small: { width: 92, height: 92, borderRadius: 10, backgroundColor: color.line },
  none: { alignItems: 'center', justifyContent: 'center' },
  problem: { color: '#ffd180' },
  screen: { flex: 1, backgroundColor: color.back },
  large: { flex: 1 },
  below: { padding: 16 },
});
