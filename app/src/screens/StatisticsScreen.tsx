import { useEffect, useState } from 'react';
import { AppState, Text } from 'react-native';
import { Refused } from '../calls.ts';
import { groups, type Statistics } from '../maintenance.ts';
import { Button, Card, Row, s } from '../ui.tsx';
import { SwitchCard, text, type ToolProps, useSwitch } from './SwitchCard.tsx';

const EVERY_MS = 2000;

/** Whether somebody can see this app now: not with the phone locked, or another app or page in front. */
function useSeen(): boolean {
  const [state, setState] = useState(AppState.currentState);
  useEffect(() => { const x = AppState.addEventListener('change', setState); return () => x.remove(); }, []);
  return state === 'active';
}

/** Asks while it is open and seen. The scanner reads only when it is asked, so nothing has to be ended there. */
export function StatisticsScreen({ link, online, status, onBack }: ToolProps) {
  const allowed = useSwitch('statistics', link, online);
  const seen = useSeen();
  const [now, setNow] = useState<Statistics | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const on = allowed.state === 'on';
  const { again } = allowed;
  useEffect(() => {
    if (!link || !online || !on || !seen) return;
    let open = true;
    let timer: ReturnType<typeof setTimeout>;
    const read = () => link.maintenance.statistics()
      .then((x) => { if (open) { setNow(x); setMessage(null); } })
      .catch((e) => { if (open) { setMessage(text(e)); if (e instanceof Refused && e.code === 409) again(); } }) // another phone has switched it off
      .finally(() => { if (open) timer = setTimeout(read, EVERY_MS); });
    read();
    return () => { open = false; clearTimeout(timer); };
  }, [link, online, on, seen]);

  return (
    <>
      <Button icon="back" testID="back" label="Back to the settings" onPress={onBack} />
      <Text style={s.heading}>Statistics</Text>
      {!online && <Text testID="statistics-hint" style={[s.text, { color: '#ffd180' }]}>No connection to the scanner. {now ? 'These are the last values.' : ''}</Text>}
      {online && message && <Text testID="statistics-hint" style={[s.text, { color: '#ffd180' }]}>{message}{now ? ' These are the last values.' : ''}</Text>}
      {online && on && !now && !message && <Text style={s.dim}>Measuring</Text>}
      {(on || !online) && now && groups(now, status?.lidar_rest).map((g) => (
        <Card key={g.title}>
          <Text style={s.heading}>{g.title}</Text>
          {g.note && <Text style={s.dim}>{g.note}</Text>}
          {g.lines.map((l, i) => <Row key={i} name={l.name} value={l.value} bad={l.bad} />)}
        </Card>
      ))}
      <SwitchCard what="statistics" value={allowed} online={online} />
    </>
  );
}
