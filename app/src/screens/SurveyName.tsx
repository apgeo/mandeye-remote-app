import { useState } from 'react';
import { Text, TextInput, View } from 'react-native';
import type { Book, Page } from '../book.ts';
import type { ScannerLink } from '../link.ts';
import { Button, Card, color, s } from '../ui.tsx';

/** The name of a survey, to be changed at any time. link: null without a scanner. onName: it has another name now */
export function SurveyName({ page, book, link, onName }: { page: Page; book: Book; link: ScannerLink | null; onName: (name: string) => void }) {
  const { survey, renamed } = page;
  const [text, setText] = useState<string | null>(null); // null: it is not being changed
  const rename = () => {
    const name = text!.trim();
    setText(null);
    if (name === survey.name && !renamed?.refused) return;
    onName(name);
    book.rename(link, page.key, name).catch(() => {}); // what became of it is seen below
  };
  const choose = (mine: boolean) => {
    onName((mine ? survey.name : renamed!.old) ?? '');
    book.chooseName(link, page.key, mine, renamed!.old).catch(() => {});
  };
  const folders = [...new Set(survey.segments.map((g) => g.folder))].join(', ');
  return (
    <>
      {text === null ? (
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
          <Text testID="title" style={[s.heading, { flex: 1 }]}>{survey.name ?? 'Unnamed'}</Text>
          <View><Button icon="rename" testID="rename" label="Rename" onPress={() => setText(survey.name ?? '')} /></View>
        </View>
      ) : (
        <Card>
          <TextInput testID="rename-text" accessibilityLabel="Name" style={s.input} value={text} maxLength={100} autoFocus selectTextOnFocus placeholder="Name" placeholderTextColor={color.dim}
            onChangeText={setText} onSubmitEditing={() => { if (text.trim()) rename(); }} />
          <View style={s.buttons}>
            <Button icon="close" testID="rename-cancel" label="Cancel" onPress={() => setText(null)} />
            <Button icon="save" testID="rename-save" tone="good" label="Save the name" disabled={!text.trim()} onPress={rename} />
          </View>
        </Card>
      )}
      {renamed && (
        <Card>
          <Text testID="name-on-scanner" style={s.text}>On the scanner: {renamed.old ?? 'no name'}</Text>
          {!!folders && <Text style={s.dim}>Folder: {folders}</Text>}
          {renamed.asks ? (
            <>
              <Text testID="rename-asks" style={[s.text, { color: '#ffd180' }]}>Somebody changed the name on the scanner, too. Which one is right?</Text>
              <Button testID="rename-mine" tone="active" label={`"${survey.name}", from this phone`} onPress={() => choose(true)} />
              <Button testID="rename-theirs" label={renamed.old ? `"${renamed.old}", from the scanner` : 'No name, as on the scanner'} onPress={() => choose(false)} />
            </>
          ) : renamed.refused ? <Text testID="rename-refused" style={[s.text, { color: '#ffd180' }]}>The scanner does not take the new name: {renamed.refused}</Text>
            : <Text testID="rename-waits" style={s.dim}>{page.here && link ? 'The new name is being sent.' : 'The new name is sent by itself when this recording is in the scanner again.'}</Text>}
          {renamed.unsafe && <Text style={[s.text, { color: '#ffd180' }]}>The phone's storage is full. Keep the app open until the name is on the scanner.</Text>}
        </Card>
      )}
    </>
  );
}
