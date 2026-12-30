import { useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import type { ScannerLink } from '../link.ts';
import type { Switches } from '../maintenance.ts';
import { Button, Card, s } from '../ui.tsx';
import type { Info, Status } from '../view.ts';

export type Tool = 'statistics' | 'logs';
export type ToolProps = { link: ScannerLink | null; online: boolean; info: Info | null; status: Status | null; name: string; onBack: () => void };

/** Whether it may be read on this scanner. null: not known yet */
export function useSwitch(what: Tool, link: ScannerLink | null, online: boolean) {
  const [state, setState] = useState<Switches[Tool] | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [asked, ask] = useState(0);
  useEffect(() => {
    if (!link || !online) return;
    let open = true;
    link.maintenance.switches().then((x) => { if (open) setState(x[what]); }).catch((e) => { if (open) setMessage(text(e)); });
    return () => { open = false; };
  }, [link, online, asked, what]);
  const allow = (on: boolean) => {
    setMessage(null);
    link?.maintenance.allow(what, on).then((x) => setState(x[what])).catch((e) => { setMessage(text(e)); again(); });
  };
  const again = () => ask((n) => n + 1);
  return { state, message, allow, again };
}

export const text = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function SwitchCard({ what, value, online }: { what: Tool; value: ReturnType<typeof useSwitch>; online: boolean }) {
  const { state, message, allow } = value;
  const name = what === 'logs' ? 'Logs' : 'Statistics';
  return (
    <Card>
      <Text testID={`${what}-switch`} style={s.text}>{state === 'never' ? `${name} are forbidden in the settings of the scanner itself. To allow them, enter there: sudo mandeye-remote ${what} on`
        : state === 'off' ? `${name} are switched off on this scanner, for every phone.` : `May phones read ${what === 'logs' ? 'the logs' : 'statistics'} on this scanner? This holds for every phone. Nothing is stored there either way.`}</Text>
      {state !== 'never' && (
        <View style={s.buttons}>
          <Button testID={`${what}-on`} label="Allowed" tone={state === 'on' ? 'active' : 'quiet'} disabled={!online || !state} onPress={() => allow(true)} />
          <Button testID={`${what}-off`} label="Switched off" tone={state === 'off' ? 'active' : 'quiet'} disabled={!online || !state} onPress={() => allow(false)} />
        </View>
      )}
      {message && <Text style={[s.text, { color: '#ffd180' }]}>{message}</Text>}
    </Card>
  );
}
