import { useState } from 'react';
import { Text, View } from 'react-native';
import type { ScannerLink } from '../link.ts';
import { Button, Card, s } from '../ui.tsx';

/** Second press before the scanner goes off. If it is not sure that all is saved, a third one. */
export function SwitchOff({ link, onOff }: { link: ScannerLink; onOff: () => void }) {
  const [ask, setAsk] = useState<'no' | 'yes' | 'anyway'>('no');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const off = async (anyway: boolean) => {
    setBusy(true);
    setMessage(null);
    try {
      const { result, reason, message: why } = await link.powerOff(anyway);
      if (result === 'accepted') return onOff();
      setMessage(why ?? 'The scanner refused.');
      setAsk(['offline', 'starting', 'copying', 'not_saved'].includes(reason ?? '') ? 'anyway' : 'no');
    } catch {
      setMessage('No answer from the scanner. Look at it before you cut the power.');
      setAsk('no');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {message && <Text testID="off-message" style={[s.text, { color: '#ffd180', textAlign: 'center' }]}>{message}</Text>}
      {ask === 'no' ? <Button icon="power" testID="off" label="Switch the scanner off" onPress={() => { setMessage(null); setAsk('yes'); }} /> : (
        <Card>
          <Text style={s.text}>{ask === 'yes' ? 'Everything is saved first. To use the scanner again, somebody must switch it on by hand.' : 'Something may be lost. Switch off all the same?'}</Text>
          <View style={s.buttons}>
            <Button label="Leave it on" onPress={() => { setMessage(null); setAsk('no'); }} />
            <Button testID="off-yes" tone="bad" disabled={busy} label={busy ? 'Saving' : ask === 'yes' ? 'Switch off now' : 'Switch off anyway'} onPress={() => off(ask === 'anyway')} />
          </View>
        </Card>
      )}
    </>
  );
}
