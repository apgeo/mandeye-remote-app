import { useEffect, useRef, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import type { ScannerLink } from '../link.ts';
import { checked, checkRows, checkVerdict, reasonText, type RecordingCheck } from '../recordingCheck.ts';
import { Button, Row, s, TONE } from '../ui.tsx';

const known = new Map<string, RecordingCheck>(); // until the app ends, by page: the scanner needs a moment for it

/** Is it complete, and did the lidar send everything? The scanner looks at the files when somebody asks. auto: without being asked */
export function RecordingChecker({ page, survey, link, auto }: { page: string; survey: string; link: ScannerLink; auto?: boolean }) {
  const [found, setFound] = useState(known.get(page) ?? null);
  const [share, setShare] = useState<number | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const open = useRef(false);
  const run = async (again: boolean) => {
    setMessage(null);
    setShare(0);
    try {
      const x = await checked((first) => link.maintenance.check(survey, again && first), (n) => { if (open.current) setShare(n); }, () => open.current);
      if (x) known.set(page, x);
      if (x && open.current) setFound(x);
    } catch (e) {
      if (open.current) setMessage(e instanceof Error ? e.message : String(e));
    } finally {
      if (open.current) setShare(null);
    }
  };
  useEffect(() => {
    open.current = true;
    if (auto && !found) run(false);
    return () => { open.current = false; };
  }, [link, survey]);

  if (share !== null) return <Text testID="check-running" accessibilityLiveRegion="polite" style={s.text}>Checking the recording, {Math.round(share * 100)} %</Text>;
  const failed = message && <Text testID="check-message" style={[s.text, c.message]}>{message}</Text>;
  if (!found) return (
    <>
      <Button testID="check-recording" label="Check the recording" onPress={() => run(false)} />
      {failed}
    </>
  );
  const v = checkVerdict(found);
  return (
    <View style={c.all}>
      <Text style={s.label}>What the files say</Text>
      <View style={[c.verdict, { backgroundColor: TONE[v.tone].back }]}><Text testID="check-verdict" accessibilityLiveRegion="polite" style={[s.text, { color: TONE[v.tone].text }]}>{v.text}</Text></View>
      {found.reasons?.map((r, i) => <Text key={i} testID={`check-${r.code}`} style={[r.level === 'bad' || r.level === 'look' ? s.text : s.dim, r.level === 'bad' && c.bad, r.level === 'look' && c.message]}>{reasonText(r)}</Text>)}
      {checkRows(found).map((r) => <Row key={r.name} {...r} />)}
      <Button icon="again" testID="check-again" label="Check again" onPress={() => run(true)} />
      {failed}
    </View>
  );
}

const c = StyleSheet.create({ all: { gap: 10 }, verdict: { borderRadius: 12, padding: 12 }, message: { color: '#ffd180' }, bad: { color: '#ff8a80' } });
