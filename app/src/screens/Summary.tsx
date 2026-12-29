import { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import type { Book, Page } from '../book.ts';
import type { ScannerLink } from '../link.ts';
import { Button, Card, Row, s, TONE } from '../ui.tsx';
import { duration, size } from '../view.ts';
import { verdict } from '../workflow.ts';
import { DetailsForm, filled } from './DetailsForm.tsx';

/** After a recording: is it good, or should this part be repeated while we are still here? */
export function Summary(p: { page: Page; book: Book; link: ScannerLink | null; online: boolean; onDetails: () => void; onDone: () => void }) {
  const { survey } = p.page;
  const [form, setForm] = useState<ReturnType<typeof filled> | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const v = verdict(survey);
  const save = async (then: () => void) => {
    try {
      if (form && p.link) await p.book.describe(p.link, survey.id, form);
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
      <DetailsForm fields={['name', 'note']} value={form ?? filled(survey)} onChange={(next) => { setForm(next); setMessage(null); }} />
      {message && <Text style={[s.text, { color: '#ffd180' }]}>{message}</Text>}
      <View style={s.buttons}>
        <Button testID="summary-details" label="Details" onPress={() => save(p.onDetails)} />
        <Button testID="summary-done" tone="good" label={form ? 'Save' : 'Done'} disabled={!!form && !p.online} onPress={() => save(p.onDone)} />
      </View>
    </Card>
  );
}

const m = StyleSheet.create({ verdict: { borderRadius: 12, padding: 12 } });
