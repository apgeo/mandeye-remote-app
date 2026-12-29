import { useEffect, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import type { Odometry } from '../odometryTypes.ts';
import { share } from '../share';
import { Button, Card, s } from '../ui.tsx';

/** Measures how fast this phone calculates. Works without a scanner. */
export function SpeedTrial({ o, minutes, onMinutes }: { o: Odometry; minutes: number; onMinutes: (m: number) => void }) {
  const [open, setOpen] = useState(false);
  const [now, setNow] = useState(() => o.trial());
  const [said, setSaid] = useState('');
  useEffect(() => o.watchTrial(setNow), [o]);
  if (!open && !now.running) return <Button testID="trial" label="Speed trial of this phone" onPress={() => { setNow(o.trial()); setOpen(true); }} />;
  const start = () => {
    try {
      o.startTrial();
      setSaid('');
      setNow({ ...now, running: true, step: 'Starting', part: 0 });
    } catch (e) {
      setSaid(e instanceof Error ? e.message : String(e));
    }
  };
  return (
    <Card>
      <Text style={s.text}>Speed trial: the phone calculates the way of an invented cave, first as fast as it can, then at the pace of a recording. You can lock it meanwhile.
        For a true picture, unplug the charger.</Text>
      {now.running ? (
        <>
          <Text testID="trial-step" accessibilityLiveRegion="polite" style={s.text}>{now.step}, {Math.round(now.part * 100)} %</Text>
          <Button testID="trial-stop" label="Stop" tone="warning" onPress={() => o.stopTrial()} />
        </>
      ) : (
        <>
          <View style={s.buttons}>
            {[2, 10, 30, 60].map((m) => <Button key={m} label={`${m} min`} tone={minutes === m ? 'active' : 'quiet'} onPress={() => onMinutes(m)} />)}
          </View>
          <Button testID="trial-start" label="Start" tone="active" onPress={start} />
        </>
      )}
      {!!now.report && (
        <>
          <ScrollView horizontal><Text testID="trial-report" selectable style={[s.dim, { fontFamily: 'monospace', fontSize: 12, lineHeight: 17 }]}>{now.report}</Text></ScrollView>
          <Button testID="trial-share" label="Share the report" onPress={() => share('MANDEYE speed trial', now.report).catch(() => {})} />
        </>
      )}
      {!!said && <Text style={s.text}>{said}</Text>}
      {!now.running && <Button label="Close" onPress={() => setOpen(false)} />}
    </Card>
  );
}
