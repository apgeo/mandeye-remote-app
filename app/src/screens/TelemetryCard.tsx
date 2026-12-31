import { useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import type { ScannerLink } from '../link.ts';
import { type Telemetry, telemetryLines, type TelemetryMode } from '../recordingCheck.ts';
import { Button, Card, s } from '../ui.tsx';

const CHOICES: [TelemetryMode, string][] = [['off', 'Off'], ['next', 'Next only'], ['always', 'Always']];

/** state: of the scanner, because a recording that begins or ends changes what is shown here */
export function TelemetryCard({ link, state }: { link: ScannerLink; state?: string }) {
  const [now, setNow] = useState<Telemetry | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const told = (e: unknown) => setMessage(e instanceof Error ? e.message : String(e));
  useEffect(() => {
    let open = true;
    link.maintenance.telemetry().then((t) => { if (open) { setNow(t); setMessage(null); } }).catch((e) => { if (open) told(e); });
    return () => { open = false; };
  }, [link, state]);
  const choose = (mode: TelemetryMode) => { setMessage(null); link.maintenance.setTelemetry(mode).then(setNow).catch(told); };
  return (
    <Card>
      <Text style={s.label}>Telemetry</Text>
      <Text style={s.dim}>During a recording, the scanner writes a line per second about itself: lidar, clocks, power, temperature. It helps to find out later why a map is bent. It takes about 0.5 MB per hour on the USB stick.</Text>
      {now?.mode !== 'never' && (
        <View style={s.buttons}>
          {CHOICES.map(([mode, label]) => <Button key={mode} testID={`telemetry-${mode}`} label={label} tone={now?.mode === mode ? 'active' : 'quiet'} disabled={!now} onPress={() => choose(mode)} />)}
        </View>
      )}
      {now?.mode === 'next' && !now.writing && <Text style={s.dim}>With the next recording only, then it is off again.</Text>}
      {now && telemetryLines(now).map((line) => <Text key={line} testID="telemetry-line" style={s.dim}>{line}</Text>)}
      {message && <Text testID="telemetry-message" style={[s.text, { color: '#ffd180' }]}>{message}</Text>}
    </Card>
  );
}
