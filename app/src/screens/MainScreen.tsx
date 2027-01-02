import { useEffect, useState } from 'react';
import { Platform, StyleSheet, Text, View } from 'react-native';
import type { Book } from '../book.ts';
import type { ScannerLink, Snapshot } from '../link.ts';
import { Button, Card, color, Row, s, TONE } from '../ui.tsx';
import { ALERT_TEXT, alertTitle, BUSY, type Command, type Details, duration, mainView, minutes, offView, rejection } from '../view.ts';
import { checklist, nextName, type Workflow } from '../workflow.ts';
import type { Drafts } from './DetailsForm.tsx';
import { Checklist } from './Checklist.tsx';
import { placeAt } from '../way'; // without extension: way.web.ts takes its place in a browser
import { Marks } from './Marks.tsx';
import { type Remembered, StartForm } from './StartForm.tsx';
import { Summary } from './Summary.tsx';
import { SwitchOff } from './SwitchOff.tsx';

export function MainScreen({ link, now, seenAt, book, workflow, ...p }: {
  link: ScannerLink | null; now: Snapshot; seenAt: number; book: Book; workflow: Workflow; remembered: Remembered; onRemember: (r: Remembered) => void;
  drafts: Drafts; checking: boolean; finished: string | null; onFinished: (id: null) => void; onDetails: (key: string) => void;
  canCheck: boolean; canOff: boolean; offAt: number | null; onOff: (at: number | null) => void; // finished: id of the recording that has just ended
}) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [, redraw] = useState(0);
  const { status } = now;
  const off = p.offAt === null ? null : offView((Date.now() - p.offAt) / 1000, now.link, workflow.offS);
  const view = off ?? mainView(now.link, status, Platform.OS === 'web');
  const recording = status?.recording ?? null;
  const current = recording?.survey_id ?? null;

  useEffect(() => {
    const timer = setInterval(() => redraw((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, []);

  const over = p.offAt !== null && !off;
  useEffect(() => {
    if (over) p.onOff(null);
  }, [over]);

  const run = async (command: Command, details?: Details) => {
    if (!link) return;
    setBusy(true);
    setMessage(null);
    try {
      const result = await link.command(command, details);
      setMessage(rejection(result));
      if (result.result === 'accepted' && command !== 'stop') {
        p.onFinished(null);
        p.drafts.set('start', null);
        p.onRemember({ project: details?.project?.trim() ?? '', team: details?.team?.trim() ?? '' });
      }
    } catch {
      // Whether the command arrived is not known, so say exactly that.
      setMessage('No answer from the scanner. Check the state above before trying again.');
    } finally {
      setBusy(false);
    }
  };

  const since = Math.max(0, (Date.now() - seenAt) / 1000);
  const tone = TONE[view.tone];
  const lidars = status?.lidars ?? [];
  const pages = book.pages();
  const done = recording ? undefined : pages.find((x) => x.here && x.survey.id === p.finished);
  const page = current ? book.running(current) : '';
  const name = book.newName(page) ?? recording?.survey_name;
  const checks = status && now.link === 'online' ? checklist(status, workflow, seenAt) : [];
  return (
    <>
      <View style={[m.banner, { backgroundColor: tone.back }]} accessibilityLiveRegion="polite">
        <Text testID="state" style={[m.state, { color: tone.text }]}>{view.title}</Text>
        {recording && !view.stale && (
          <Text testID="time" style={[m.time, { color: tone.text }]}>
            {recording.kind === 'still' ? duration((recording.remaining_s ?? 0) - since) : duration(recording.elapsed_s + since)}
          </Text>
        )}
        {recording && !!name && <Text style={[m.hint, { color: tone.text }]}>{name}</Text>}
        {view.hint && <Text testID="hint" style={[m.hint, { color: tone.text }]}>{view.hint}</Text>}
        {view.stale && <Text style={[m.hint, { color: tone.text }]}>Last contact {duration(since)} ago</Text>}
        {!off && !view.stale && status?.state === 'idle' && now.link === 'online' && (
          <Text testID="safe" style={[m.hint, { color: tone.text }]}>
            {status.safe_to_power_off ? 'Safe to switch off' : 'Not yet safe to switch off'}
          </Text>
        )}
      </View>

      {!off && !view.stale && status?.alerts.map((a) => {
        const t = TONE[a.severity === 'critical' ? 'bad' : 'warning'];
        const advice = ALERT_TEXT[a.code]?.advice;
        return (
          <View key={a.code + a.lidar} testID={`alert-${a.code}`} style={[m.alert, { borderColor: t.back }]}>
            <Text style={s.heading}>{alertTitle(a)}</Text>
            {!!advice && <Text style={s.text}>{advice}</Text>}
          </View>
        );
      })}

      {!off && (now.link === 'wifi_refused' || now.link === 'lost') && link?.again && <Button icon="again" testID="again" tone="active" label="Try again" onPress={link.again} />}

      {message && <Text testID="message" style={[s.text, m.message]}>{message}</Text>}

      {off || (status?.state === 'waking' && !view.stale) ? null : view.can.stop || status?.state === 'recording' ? (
        <>
          <Button icon="stop" testID="stop" big tone="bad" label="Stop" disabled={busy || !view.can.stop} onPress={() => run('stop')} />
          {recording && current && (
            // also without a link: the marks wait on the phone
            <Marks key={current} book={book} page={page} kinds={workflow.marks} at={() => recording.elapsed_s + Math.max(0, (Date.now() - seenAt) / 1000)} unsent={book.unsent} unsafe={book.unsafe}
              placeAt={(ms) => (view.stale ? null : placeAt(ms))} placed={(id) => !!book.marks(page).find((m) => m.id === id)?.place} count={book.marks(page).length} onMark={(id, mark) => book.mark(view.stale ? null : link, page, id, mark)} />
          )}
        </>
      ) : (
        <>
          {book.media.quiet && !!book.mediaToSend && (
            <Text testID="media-sending" accessibilityLiveRegion="polite" style={[s.text, m.message]}>
              {book.media.trouble ? `Pictures and voice notes are still on the phone: ${book.media.trouble}` : `Sending pictures and voice notes, ${book.mediaToSend} left. Do not switch the scanner off yet.`}
            </Text>
          )}
          {workflow.summary && done && (
            <Summary key={done.key} page={done} book={book} link={link} online={now.link === 'online'} checking={p.checking} check={!p.canCheck ? 'no' : workflow.check ? 'auto' : 'can'} drafts={p.drafts} onDone={() => p.onFinished(null)}
              onDetails={() => { p.onFinished(null); p.onDetails(done.key); }} />
          )}
          {workflow.checklist && status?.state === 'idle' && !!checks.length && <Checklist checks={checks} />}
          {workflow.summary && p.finished && !recording && !p.checking && !done && <Text style={[s.text, m.message]}>The recording that has just ended is not in the scanner's list. Check the USB stick.</Text>}
          <StartForm after={workflow.summary && !!done} drafts={p.drafts} can={view.can} busy={busy} checks={workflow.checklist ? checks : []} remembered={p.remembered} onStart={run}
            suggest={(project) => (workflow.suggestNames ? nextName(pages.map((x) => x.survey), project) : '')} />
        </>
      )}

      {status && !off && (
        <Card>
          {recording && <Row name="Files saved" value={recording.files?.toLocaleString() ?? '–'} />}
          {recording && <Row name="Points" value={recording.points ? `${(recording.points / 1e6).toFixed(1)} million` : '–'} />}
          <Row name="Recording time left" value={minutes(status.storage.minutes_left)} bad={(status.storage.minutes_left ?? 99) < 15} />
          {lidars.map((l) => (
            <Row key={l.serial} name={lidars.length > 1 ? `${l.model ?? 'Lidar'} ${l.serial}` : l.model ?? 'Lidar'}
              value={l.points_ok === false || l.imu_ok === false ? 'no data' : l.points_ok ? 'working' : status.lidar_rest === 'resting' ? 'rests' : status.lidar_rest ? 'waking up' : '–'} bad={l.points_ok === false || l.imu_ok === false} />
          ))}
          <Row name="Computer" value={status.system.cpu_temp_c == null ? '–' : `${Math.round(status.system.cpu_temp_c)} °C`} />
        </Card>
      )}
      {p.canOff && link && !off && now.link === 'online' && status && !BUSY.includes(status.state) && (
        <SwitchOff link={link} onOff={() => p.onOff(Date.now())} />
      )}
    </>
  );
}

const m = StyleSheet.create({
  banner: { borderRadius: 18, padding: 22, alignItems: 'center', gap: 4 },
  state: { fontSize: 34, fontWeight: '800', textAlign: 'center' },
  time: { fontSize: 44, fontWeight: '700', fontVariant: ['tabular-nums'] },
  hint: { fontSize: 17, textAlign: 'center' },
  alert: { borderWidth: 2, borderRadius: 14, padding: 14, gap: 4, backgroundColor: color.card },
  message: { color: '#ffd180', textAlign: 'center' },
});
