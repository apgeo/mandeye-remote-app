import { useState } from 'react';
import { Pressable, Text, TextInput } from 'react-native';
import type { Book, Page } from '../book.ts';
import type { ScannerLink } from '../link.ts';
import { Button, Card, color, s } from '../ui.tsx';
import { duration, size } from '../view.ts';
import { verdict, when } from '../workflow.ts';
import type { Drafts } from './DetailsForm.tsx';
import { FilesScreen } from './FilesScreen.tsx';
import { SurveyDetails } from './SurveyDetails.tsx';

/** @param open key of the survey whose details are shown. copy: the scanner lets its files be copied. check: it can check a recording. files: it shows what is on its stick. copyWait: minutes without a link. several: more than one scanner is known */
export function SurveysScreen(p: { book: Book; link: ScannerLink | null; online: boolean; refresh: () => void; copy: boolean; check: boolean; files: boolean; onTop: () => void; copyWait: number; several: boolean; drafts: Drafts; open: string | null; onOpen: (key: string | null) => void }) {
  const [search, setSearch] = useState('');
  const [files, setFiles] = useState(false);
  const { book, online } = p;
  const pages = book.pages();
  const open = pages.find((x) => x.key === p.open);
  if (open) return <SurveyDetails key={open.key} page={open} book={book} link={p.link} online={online} copy={p.copy} check={p.check} copyWait={p.copyWait} drafts={p.drafts} onBack={() => p.onOpen(null)} />;
  if (files && p.files) return <FilesScreen link={p.link} online={online} onTop={p.onTop} onBack={() => setFiles(false)} />;

  const words = search.trim().toLowerCase();
  const found = pages.filter(({ survey: x }) => !words || [x.name, x.project, x.team, x.note, ...x.marks.flatMap((m) => [m.kind, m.text])].some((t) => t?.toLowerCase().includes(words)));
  const here = online ? found.filter((x) => x.here) : [];
  const others = found.filter((x) => !here.includes(x));
  return (
    <>
      {pages.length > 5 && <TextInput testID="search" style={s.input} value={search} onChangeText={setSearch} placeholder="Search names, notes and marks" placeholderTextColor={color.dim} />}
      {online && <Text style={s.heading}>On the scanner</Text>}
      {online && p.files && <Button testID="files" icon="folder" short="USB" label="Files on the USB stick" onPress={() => setFiles(true)} />}
      {book.error && <Text testID="error" style={[s.text, { color: '#ffd180' }]}>{book.error}</Text>}
      {book.full && <Text style={[s.text, { color: '#ffd180' }]}>The phone has no room for a copy of everything.</Text>}
      {online && !book.available && <Text style={s.text}>The USB stick is missing.</Text>}
      {online && book.available && !book.writable && <Text style={s.text}>Names and marks cannot be saved: the USB stick cannot be written.</Text>}
      {online && book.available && !here.length && <Text style={s.dim}>{words ? 'Nothing found.' : 'Nothing recorded yet.'}</Text>}
      {here.map((x) => <Entry key={x.key} page={x} onPress={() => p.onOpen(x.key)} />)}
      {online && <Button icon="again" label="Refresh" onPress={p.refresh} />}
      {(!online || !!others.length) && <Text style={s.heading}>{online ? 'Earlier, kept on the phone' : 'Kept on the phone'}</Text>}
      {!online && !others.length && <Text style={s.dim}>Surveys appear here after the first connection with the scanner.</Text>}
      {others.map((x) => <Entry key={x.key} page={x} from={p.several ? x.scanner : ''} onPress={() => p.onOpen(x.key)} />)}
    </>
  );
}

function Entry({ page: { survey, waiting, media, renamed }, from, onPress }: { page: Page; from?: string; onPress: () => void }) {
  const v = verdict(survey);
  return (
    <Pressable testID={`survey-${survey.id}`} accessibilityRole="button" accessibilityLabel={`${survey.name ?? 'Unnamed survey'}, details`} onPress={onPress}>
      <Card>
        <Text style={s.heading}>{survey.name ?? 'Unnamed'}</Text>
        {renamed && <Text style={[s.dim, renamed.asks && { color: '#ffd180' }]}>On the scanner: {renamed.old ?? 'no name'}{renamed.asks ? '. Tap to choose the name' : ''}</Text>}
        <Text style={s.dim}>
          {survey.project ? `${survey.project}\n` : ''}{when(survey)}{from ? `, ${from}` : ''}{'\n'}
          {survey.kind === 'still' ? 'Still scan' : 'Recording'}{survey.active ? ', running' : `, ${duration(survey.duration_s)}`}
          {`, ${survey.files} files, ${size(survey.bytes)}`}
          {survey.marks.length ? `, ${survey.marks.length} ${survey.marks.length === 1 ? 'mark' : 'marks'}` : ''}{waiting ? ` (${waiting} not sent)` : ''}{media ? `, ${media} pictures or voice notes only on the phone` : ''}
        </Text>
        {(v.tone === 'bad' || v.tone === 'warning') && <Text style={[s.text, { color: v.tone === 'bad' ? '#ff8a80' : '#ffd180' }]}>{v.text}</Text>}
      </Card>
    </Pressable>
  );
}
