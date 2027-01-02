import { useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import { type Buzzer, INTERVALS, note, VOLUMES } from '../buzzer.ts';
import type { ScannerLink } from '../link.ts';
import { Button, Card, s } from '../ui.tsx';

/** The beeps of the scanner itself, not those of the phone */
export function BuzzerCard({ link }: { link: ScannerLink }) {
  const [now, setNow] = useState<Buzzer | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const told = (e: unknown) => setMessage(e instanceof Error ? e.message : String(e));
  useEffect(() => {
    let open = true;
    setNow(null);
    setMessage(null);
    link.maintenance.buzzer().then((b) => { if (open) setNow(b); }).catch((e) => { if (open) told(e); });
    return () => { open = false; };
  }, [link]);
  const change = (wanted: Partial<Buzzer>) => {
    setMessage(null);
    setBusy(true);
    link.maintenance.setBuzzer(wanted).then(setNow).catch(told).finally(() => setBusy(false));
  };
  const off = !now || busy;
  return (
    <Card>
      <Text style={s.label}>Beeps of the scanner</Text>
      <View style={s.buttons}>
        <Button testID="buzzer-on" label="On" tone={now?.enabled ? 'active' : 'quiet'} disabled={off} onPress={() => change({ enabled: true })} />
        <Button testID="buzzer-off" label="Off" tone={now && !now.enabled ? 'active' : 'quiet'} disabled={off} onPress={() => change({ enabled: false })} />
      </View>
      {now?.enabled && (
        <>
          <Text style={s.dim}>Volume. After a change the scanner beeps twice.</Text>
          <View style={s.buttons}>
            {VOLUMES.map(([v, label]) => <Button key={v} testID={`buzzer-volume-${v}`} label={label} tone={now.volume === v ? 'active' : 'quiet'} disabled={off} onPress={() => change({ volume: v })} />)}
          </View>
          <Text style={s.dim}>Repeat beeps after</Text>
          <View style={s.buttons}>
            {INTERVALS.map(([t, label]) => <Button key={t} testID={`buzzer-every-${t}`} label={label} tone={now.interval_s === t ? 'active' : 'quiet'} disabled={off} onPress={() => change({ interval_s: t })} />)}
          </View>
        </>
      )}
      {now && <Text testID="buzzer-note" style={s.dim}>{note(now)}</Text>}
      {now && <Text style={s.dim}>For every phone. Kept on the USB stick in the scanner.</Text>}
      {message && <Text testID="buzzer-message" style={[s.text, { color: '#ffd180' }]}>{message}</Text>}
    </Card>
  );
}
