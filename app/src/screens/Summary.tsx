import { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import type { Book, Page } from '../book.ts';
import type { ScannerLink } from '../link.ts';
import { odometry } from '../odometry'; // without extension: odometry.web.ts takes its place in a browser
import { Button, Card, Row, s, TONE } from '../ui.tsx';
import { duration, size } from '../view.ts';
import { followedRows, verdict } from '../workflow.ts';
import { RecordingChecker } from './CheckCard.tsx';
import { DetailsForm, type Drafts, type Filled, filled } from './DetailsForm.tsx';

/** After a recording: is it good, or should this part be repeated while we are still here? */
export function Summary(p: { page: Page; book: Book; link: ScannerLink | null; online: boolean; checking: boolean; check: 'no' | 'can' | 'auto'; drafts: Drafts; onDetails: () => void; onDone: () => void }) {
  const { survey } = p.page;
  const form = p.drafts.get(p.page.key) as Filled | undefined;
  const attached = survey.marks.reduce((n, m) => n + new Set([...p.book.media.of(p.page.key, m.id), ...(m.media ?? [])].map((x) => x.name)).size, 0);
  const [message, setMessage] = useState<string | null>(null);
  const v = p.checking || survey.active ? { text: 'Checking what was saved', tone: 'active' as const } : verdict(survey);
  const save = async (then: () => void) => {
    try {
      if (form && p.link) await p.book.describe(p.link, p.page.key, form);
      p.drafts.set(p.page.key, null);
      then();
    } catch (e) {
      setMessage(`Not saved: ${e instanceof Error ? e.message : String(e)}`);
    }
  };
  return (
    <Card>
      <Text style={s.heading}>{survey.name ?? 'Recording'} finished</Text>
      <View style={[m.verdict, { backgroundColor: TONE[v.tone].back }]}><Text testID="summary" accessibilityLiveRegion="polite" style={[s.text, { color: TONE[v.tone].text }]}>{v.text}</Text></View>
      {!survey.active && <Row name="Duration" value={duration(survey.duration_s)} />}
      <Row name="Saved" value={`${survey.files ?? 0} files, ${size(survey.bytes)}`} />
      <Row name="Marks" value={`${survey.marks.length}${p.page.waiting ? `, ${p.page.waiting} not sent` : ''}`} />
      {!!attached && <Row name="Pictures, voice notes" value={`${attached}${p.page.media ? `, ${p.page.media} only on the phone` : ''}`} />}
      {!survey.active && followedRows(odometry()?.recording(survey.id) ?? null, survey).map((r) => <Row key={r.name} {...r} />)}
      {p.check !== 'no' && p.link && p.online && !p.checking && !survey.active && !!survey.files && <RecordingChecker key={p.page.key} page={p.page.key} survey={survey.id} link={p.link} auto={p.check === 'auto'} />}
      <DetailsForm fields={['name', 'note']} value={form ?? filled(survey)} onChange={(next) => { p.drafts.set(p.page.key, next); setMessage(null); }} />
      {message && <Text style={[s.text, { color: '#ffd180' }]}>{message}</Text>}
      <View style={s.buttons}>
        <Button icon="details" testID="summary-details" label="Details" onPress={p.onDetails} />
        <Button icon={form ? 'save' : 'done'} testID="summary-done" tone="good" label={form ? 'Save' : 'Done'} disabled={!!form && !p.online} onPress={() => save(p.onDone)} />
      </View>
    </Card>
  );
}

const m = StyleSheet.create({ verdict: { borderRadius: 12, padding: 12 } });
