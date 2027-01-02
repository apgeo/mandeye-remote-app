import { useEffect, useRef, useState } from 'react';
import { BackHandler, Image, Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import { Icon } from '../icons.tsx';
import type { ScannerLink } from '../link.ts';
import { about, above, below, exactSize, iconOf, nameOf, noteOn, opens, type StickEntry, type StickFile, type StickFolder } from '../stick.ts';
import { Button, Card, color, s } from '../ui.tsx';

/** What is on the USB stick. Only to look at: nothing here can change, move or delete a file. */
export function FilesScreen({ link, online, onTop, onBack }: { link: ScannerLink | null; online: boolean; onTop: () => void; onBack: () => void }) {
  const [path, setPath] = useState('');
  const [folder, setFolder] = useState<StickFolder | null>(null);
  const [file, setFile] = useState<StickFile | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const asked = useRef(0); // only the newest answer counts

  const ask = async <T,>(question: (link: ScannerLink) => Promise<T>, use: (answer: T) => void) => {
    if (!link) return;
    const mine = ++asked.current;
    setBusy(true);
    setMessage(null);
    try {
      const answer = await question(link);
      if (mine === asked.current) use(answer);
    } catch (e) {
      if (mine === asked.current) setMessage(e instanceof Error ? e.message : String(e));
    } finally {
      if (mine === asked.current) setBusy(false);
    }
  };
  const open = (to: string) => {
    setPath(to);
    setFile(null);
    if (to !== path) setFolder(null);
    ask((l) => l.stickFolder(to, 0), setFolder);
  };
  useEffect(() => {
    if (online && !file) open(path);
    return () => { asked.current++; };
  }, [link, online]);
  useEffect(onTop, [path, file]);

  const choose = (e: StickEntry) => {
    const to = below(path, e.name);
    if (e.kind === 'folder') open(to);
    else ask((l) => l.stickFile(to), setFile);
  };
  const more = () => ask((l) => l.stickFolder(path, folder!.entries.length), (x) => setFolder((old) => old && { ...x, from: 0, entries: [...old.entries, ...x.entries] }));
  const closeFile = () => { asked.current++; setBusy(false); setFile(null); setMessage(null); };
  const back = () => (file ? closeFile() : path ? open(above(path)) : onBack());
  const newest = useRef(back);
  newest.current = back;
  useEffect(() => {
    const key = BackHandler.addEventListener('hardwareBackPress', () => { newest.current(); return true; });
    return () => key.remove();
  }, []);

  const note = file && noteOn(file);
  return (
    <>
      <Button testID="back" icon="back" label={file ? 'Back to the folder' : path ? `Up to ${nameOf(above(path))}` : 'Back to the list'} onPress={back} />
      <Text testID="files-path" style={s.heading}>{['USB stick', ...(file?.path ?? path).split('/')].filter(Boolean).join(' / ')}</Text>
      {!online && <Text testID="files-offline" style={[s.text, f.look]}>No connection to the scanner.</Text>}
      {message && <Text testID="files-message" accessibilityLiveRegion="polite" style={[s.text, f.look]}>{message}</Text>}
      {file ? (
        <>
          <Text testID="file-about" style={s.dim}>{exactSize(file.bytes)}{note ? `. ${note}` : ''}</Text>
          {file.picture && <Image testID="file-picture" accessibilityLabel={nameOf(file.path)} source={{ uri: file.picture }} style={f.picture} resizeMode="contain" />}
          {!!file.text && <Card><Text testID="file-text" selectable style={f.text}>{file.text}</Text></Card>}
        </>
      ) : (
        <>
          {!folder && busy && <Text style={s.dim}>Reading</Text>}
          {folder && !folder.count && <Text testID="files-empty" style={s.dim}>This folder is empty.</Text>}
          {!!folder?.count && (
            <View style={f.list}>
              {folder.entries.map((e) => (
                <Pressable key={e.name} testID={`file-${e.name}`} accessibilityRole={opens(e) ? 'button' : undefined} accessibilityLabel={`${e.kind === 'folder' ? 'Folder ' : ''}${e.name}, ${about(e)}`}
                  disabled={!opens(e) || !online} onPress={() => choose(e)} style={({ pressed }) => [f.row, pressed && s.pressed]}>
                  <Icon name={iconOf(e)} tint={e.kind === 'folder' ? color.key : color.dim} />
                  <View style={f.words}>
                    <Text style={[s.text, !opens(e) && { color: color.dim }]}>{e.name}</Text>
                    <Text style={f.small}>{about(e)}</Text>
                  </View>
                </Pressable>
              ))}
            </View>
          )}
          {folder && folder.entries.length < folder.count && (
            <Button testID="files-more" label={`Show more: ${folder.entries.length.toLocaleString()} of ${folder.count.toLocaleString()}`} disabled={busy || !online} onPress={more} />
          )}
          <Button testID="files-again" icon="again" label="Refresh" disabled={busy || !online} onPress={() => open(path)} />
          <Text style={s.dim}>Only to look at. Texts and pictures can be opened while nothing is being recorded.</Text>
        </>
      )}
    </>
  );
}

const f = StyleSheet.create({
  look: { color: '#ffd180' },
  list: { backgroundColor: color.card, borderRadius: 14, overflow: 'hidden' },
  row: { flexDirection: 'row', alignItems: 'center', gap: 14, minHeight: 56, paddingHorizontal: 14, paddingVertical: 8, borderBottomWidth: 1, borderColor: color.back },
  words: { flex: 1 },
  small: { color: color.dim, fontSize: 14 },
  picture: { width: '100%', aspectRatio: 0.75, borderRadius: 12, backgroundColor: color.card },
  text: { color: '#dbe4ea', fontSize: 13, lineHeight: 18, fontFamily: Platform.select({ android: 'monospace', default: 'Menlo, Consolas, monospace' }) },
});
