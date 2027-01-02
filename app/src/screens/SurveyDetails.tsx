import { useEffect, useState } from 'react';
import { Image, StyleSheet, Text, TextInput, View } from 'react-native';
import type { Book, Page } from '../book.ts';
import type { ScannerLink } from '../link.ts';
import { odometry } from '../odometry'; // like share
import { share } from '../share'; // without extension: share.web.ts takes its place in a browser
import { Button, Card, color, Row, s, TONE } from '../ui.tsx';
import { duration, type Mark, size } from '../view.ts';
import { followedRows, markLine, notesText, problemText, verdict, when } from '../workflow.ts';
import { Attachments } from './Attachments.tsx';
import { RecordingChecker } from './CheckCard.tsx';
import { CopyCard } from './CopyCard.tsx';
import { DetailsForm, type Drafts, type Filled, filled } from './DetailsForm.tsx';
import { SurveyName } from './SurveyName.tsx';

const SAVED = 'Saved on the scanner';

/** Everything about one survey. Readable without the scanner, and it can get another name; only changing the other texts needs the scanner. */
export function SurveyDetails(p: { page: Page; book: Book; link: ScannerLink | null; online: boolean; copy: boolean; check: boolean; copyWait: number; drafts: Drafts; onBack: () => void }) {
  const { survey, here } = p.page;
  const form = p.drafts.get(p.page.key) as Filled | undefined; // none: nothing changed yet
  const [message, setMessage] = useState<string | null>(null);
  const [picture, setPicture] = useState<string | null>(null);
  const [mark, setMark] = useState<Mark | null>(null);
  const [sure, setSure] = useState(false);
  const [forget, setForget] = useState(false);
  const onlyHere = [p.page.renamed && 'the new name', p.page.waiting && `${p.page.waiting} marks`, p.page.media && `${p.page.media} pictures or voice notes`].filter(Boolean).join(' and ');
  const can = p.online && here && !!p.link;
  const said = message === SAVED && p.book.newName(p.page.key) !== null ? `${SAVED}, except for the name` : message; // that one waits, or was refused
  const v = verdict(survey);
  const followed = survey.active ? null : odometry()?.recording(survey.id) ?? null;

  useEffect(() => {
    let open = true;
    p.book.picture(p.page.key).then((data) => { if (open) setPicture(data); });
    return () => { open = false; };
  }, [p.book, p.page.key]);

  const save = async () => {
    if (!form || !p.link) return;
    try {
      await p.book.describe(p.link, p.page.key, form);
      p.drafts.set(p.page.key, null);
      setMessage(SAVED);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e)); // what was typed stays in the form
    }
  };
  const change = (next: Mark | null, id: string) => {
    p.book.mark(p.online ? p.link : null, p.page.key, id, next && { kind: next.kind, text: next.text, at_s: next.at_s, phone_time: next.phone_time, place: next.place });
    setMark(null);
  };
  const remove = (m: Mark) => (!sure && (m.media?.length || p.book.media.of(p.page.key, m.id).length) ? setSure(true) : change(null, m.id));
  const strays = p.book.media.strays(p.page.key, survey.marks.map((m) => m.id));

  return (
    <>
      <Button icon="back" testID="back" label="Back to the list" onPress={p.onBack} />
      <SurveyName page={p.page} book={p.book} link={p.online ? p.link : null} onName={(name) => { if (form) p.drafts.set(p.page.key, { ...form, name }); setMessage(null); }} />
      <View style={[d.verdict, { backgroundColor: TONE[v.tone].back }]}><Text testID="verdict" style={[s.text, { color: TONE[v.tone].text }]}>{v.text}</Text></View>
      {!here && <Text style={s.dim}>From the phone, as last seen {new Date(p.page.seenAt).toLocaleString()}{p.page.scanner ? ` on ${p.page.scanner}` : ''}.</Text>}
      <Card>
        <Row name="Started" value={when(survey)} />
        <Row name="Duration" value={survey.active ? 'running' : duration(survey.duration_s)} />
        <Row name="Files" value={`${survey.files ?? 0}, ${size(survey.bytes)}`} />
        {survey.segments.map((g) => <Row key={g.folder + g.first} name={g.folder} value={g.last === null ? `from ${g.first}` : `${g.first} to ${g.last}`} />)}
        {!!survey.notes_files?.length && <Text style={s.dim}>Notes on the stick: {survey.notes_files.join(', ')}</Text>}
        {!!survey.telemetry && <Text style={s.dim}>Telemetry on the stick: {survey.telemetry}</Text>}
        {followedRows(followed, survey).map((r) => <Row key={r.name} {...r} />)}
      </Card>
      {can && p.check && !survey.active && !!survey.files && <Card><RecordingChecker key={p.page.key} page={p.page.key} survey={survey.id} link={p.link!} /></Card>}
      <CopyCard page={p.page} can={can && p.copy} waitMinutes={p.copyWait} />
      {picture && <Image testID="picture" accessibilityLabel="Picture of the map" source={{ uri: picture }} style={d.picture} resizeMode="contain" />}

      {!!survey.problems.length && (
        <Card>
          <Text style={s.heading}>Problems</Text>
          {survey.problems.map((x) => (
            <Text key={x.code + x.lidar + x.at_s} style={[s.text, x.severity === 'critical' && { color: '#ff8a80' }]}>
              {duration(x.at_s)}  {problemText(x.code)}{x.lasted_s ? `, for ${duration(x.lasted_s)}` : x.lasted_s === null ? ', still there' : ''}
            </Text>
          ))}
        </Card>
      )}

      <Card>
        <Text style={s.heading}>Marks</Text>
        {!survey.marks.length && <Text style={s.dim}>None</Text>}
        {survey.marks.map((m) => mark?.id === m.id ? (
          <View key={m.id} style={{ gap: 10 }}>
            <Text style={s.text}>{duration(m.at_s)}  {m.kind}</Text>
            <TextInput testID="mark-text" style={s.input} value={mark.text ?? ''} maxLength={500} autoFocus placeholder="Text" placeholderTextColor={color.dim}
              onChangeText={(text) => setMark({ ...mark, text })} />
            <Attachments book={p.book} page={p.page.key} mark={m.id} media={m.media} add />
            {sure && <Text style={s.text}>Its pictures and voice notes are removed too.</Text>}
            <View style={s.buttons}>
              <Button icon={sure ? undefined : 'remove'} testID="mark-remove" label={sure ? 'Really remove?' : 'Remove'} tone="bad" onPress={() => remove(m)} />
              <Button icon="close" label="Cancel" onPress={() => setMark(null)} />
              <Button icon="save" label="Save" tone="good" onPress={() => change(mark, m.id)} />
            </View>
          </View>
        ) : (
          <View key={m.id}>
            <Text testID="mark-line" accessibilityRole="button" accessibilityHint="Change this mark" style={[s.text, d.mark]} onPress={() => { setSure(false); setMark(m); }}>{markLine(m)}</Text>
            <Attachments book={p.book} page={p.page.key} mark={m.id} media={m.media} />
          </View>
        ))}
        {!!strays.length && <Text style={s.text}>Only on this phone; the mark was removed on the scanner:</Text>}
        {strays.map((id) => <Attachments key={id} book={p.book} page={p.page.key} mark={id} />)}
        {!!p.page.waiting && <Text style={s.dim}>{p.page.waiting} only on the phone{p.page.refused ? `. The scanner refused: ${p.page.refused}` : '. Sent when this recording is in the scanner again'}</Text>}
      </Card>

      {can ? (
        <Card>
          <DetailsForm value={form ?? filled(survey)} onChange={(next) => { p.drafts.set(p.page.key, next); setMessage(null); }} />
          <Button icon="save" testID="save" label="Save" tone="good" disabled={!form} onPress={save} />
        </Card>
      ) : (survey.project || survey.team || survey.note) && (
        <Card>
          {survey.project && <Row name="Project" value={survey.project} />}
          {survey.team && <Row name="Team" value={survey.team} />}
          {survey.note && <Text style={s.text}>{survey.note}</Text>}
        </Card>
      )}
      {!can && <Text style={s.dim}>Project, team and note can be changed while the scanner with this recording is connected.</Text>}
      {said && <Text testID="message" style={[s.text, { color: '#ffd180' }]}>{said}</Text>}
      <Button icon="share" testID="share" label="Send the notes" onPress={() => share(survey.name ?? 'Survey', notesText(survey, followed)).catch((e) => setMessage(String(e?.message ?? e)))} />
      {!here && (forget
        ? <Button testID="forget-yes" tone="bad" label={onlyHere ? `Remove, with ${onlyHere} only here` : 'Remove from the phone now'} onPress={() => { p.book.forget(p.page.key); odometry()?.forgetMap(survey.id); p.onBack(); }} />
        : <Button icon="remove" testID="forget" label="Remove from the phone" onPress={() => setForget(true)} />)}
    </>
  );
}

const d = StyleSheet.create({
  verdict: { borderRadius: 12, padding: 12 },
  picture: { width: '100%', aspectRatio: 0.75, borderRadius: 12, backgroundColor: color.card },
  mark: { minHeight: 40, paddingVertical: 8 },
});
