import { useEffect, useState } from 'react';
import { Platform, StyleSheet, Text, TextInput, View } from 'react-native';
import type { ScannerLink, Snapshot } from '../link.ts';
import { Button, Card, color, Row, s, TONE } from '../ui.tsx';
import { ALERT_TEXT, type Command, duration, mainView, minutes, rejection } from '../view.ts';

export function MainScreen({ link, now, seenAt }: { link: ScannerLink | null; now: Snapshot; seenAt: number }) {
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [, redraw] = useState(0);
  const { status } = now;
  const view = mainView(now.link, status, Platform.OS === 'web');
  const recording = status?.recording ?? null;

  useEffect(() => {
    const timer = setInterval(() => redraw((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, []);

  const run = async (command: Command) => {
    if (!link) return;
    setBusy(true);
    setMessage(null);
    try {
      const result = await link.command(command, command === 'stop' ? null : name.trim() || null);
      setMessage(rejection(result));
      if (result.result === 'accepted' && command !== 'stop') setName('');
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
  return (
    <>
      <View style={[m.banner, { backgroundColor: tone.back }]} accessibilityLiveRegion="polite">
        <Text testID="state" style={[m.state, { color: tone.text }]}>{view.title}</Text>
        {recording && !view.stale && (
          <Text testID="time" style={[m.time, { color: tone.text }]}>
            {recording.kind === 'still' ? duration((recording.remaining_s ?? 0) - since) : duration(recording.elapsed_s + since)}
          </Text>
        )}
        {recording?.survey_name && <Text style={[m.hint, { color: tone.text }]}>{recording.survey_name}</Text>}
        {view.hint && <Text testID="hint" style={[m.hint, { color: tone.text }]}>{view.hint}</Text>}
        {view.stale && <Text style={[m.hint, { color: tone.text }]}>Last contact {duration(since)} ago</Text>}
        {!view.stale && status?.state === 'idle' && now.link === 'online' && (
          <Text testID="safe" style={[m.hint, { color: tone.text }]}>
            {status.safe_to_power_off ? 'Safe to switch off' : 'Not yet safe to switch off'}
          </Text>
        )}
      </View>

      {!view.stale && status?.alerts.map((a) => {
        const t = TONE[a.severity === 'critical' ? 'bad' : 'warning'];
        const text = ALERT_TEXT[a.code] ?? { text: a.message, advice: '' };
        return (
          <View key={a.code + a.lidar} testID={`alert-${a.code}`} style={[m.alert, { borderColor: t.back }]}>
            <Text style={s.heading}>{text.text}{a.lidar ? ` (${a.lidar})` : ''}</Text>
            {!!text.advice && <Text style={s.text}>{text.advice}</Text>}
          </View>
        );
      })}

      {message && <Text testID="message" style={[s.text, m.message]}>{message}</Text>}

      {view.can.stop || status?.state === 'recording' ? (
        <Button testID="stop" big tone="bad" label="Stop" disabled={busy || !view.can.stop} onPress={() => run('stop')} />
      ) : (
        <>
          <TextInput testID="name" style={s.input} value={name} onChangeText={setName} maxLength={100}
            placeholder="Name of the next survey (optional)" placeholderTextColor={color.dim} />
          <View style={s.buttons}>
            <Button testID="start" big tone="good" label="Start" disabled={busy || !view.can.start} onPress={() => run('start')} />
            <Button testID="still" big tone="active" label="Still scan" disabled={busy || !view.can.still} onPress={() => run('still')} />
          </View>
        </>
      )}

      {status && (
        <Card>
          {recording && <Row name="Files saved" value={recording.files?.toLocaleString() ?? '–'} />}
          {recording && <Row name="Points" value={recording.points ? `${(recording.points / 1e6).toFixed(1)} million` : '–'} />}
          <Row name="Recording time left" value={minutes(status.storage.minutes_left)} bad={(status.storage.minutes_left ?? 99) < 15} />
          {lidars.map((l) => (
            <Row key={l.serial} name={lidars.length > 1 ? `${l.model ?? 'Lidar'} ${l.serial}` : l.model ?? 'Lidar'}
              value={l.points_ok === false || l.imu_ok === false ? 'no data' : l.points_ok ? 'working' : '–'} bad={l.points_ok === false || l.imu_ok === false} />
          ))}
          <Row name="Computer" value={status.system.cpu_temp_c == null ? '–' : `${Math.round(status.system.cpu_temp_c)} °C`} />
        </Card>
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
