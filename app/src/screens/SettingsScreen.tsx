import { CameraView, useCameraPermissions } from 'expo-camera';
import { useState } from 'react';
import { Linking, Text, TextInput, View } from 'react-native';
import { type Connection, parseCode } from '../connect.ts';
import { Button, Card, color, Row, s } from '../ui.tsx';

export type Mode = { kind: 'none' } | { kind: 'demo' } | { kind: 'scanner'; connection: Connection };
const WAITS = [30, 60, 180];

export function SettingsScreen(p: {
  mode: Mode; onMode: (m: Mode) => void; lostAfter: number; onLostAfter: (s: number) => void; notifications: boolean; onNotifications: () => void;
}) {
  const [scanning, setScanning] = useState(false);
  const [code, setCode] = useState('');
  const [message, setMessage] = useState<string | null>(null);
  const [permission, askPermission] = useCameraPermissions();

  const use = (text: string) => {
    const connection = parseCode(text);
    setScanning(false);
    setMessage(connection ? null : 'This is not the code of a MANDEYE scanner.');
    if (connection) {
      setCode('');
      p.onMode({ kind: 'scanner', connection });
    }
  };

  const scan = async () => {
    const answer = permission?.granted ? permission : await askPermission();
    if (answer.granted) setScanning(true);
    else setMessage('Without the camera, paste the text of the code below.');
  };

  const scanner = p.mode.kind === 'scanner' ? p.mode.connection : null;
  return (
    <>
      <Text style={s.heading}>Scanner</Text>
      {scanner && (
        <Card>
          <Row name="Name" value={scanner.name} />
          <Row name="Address" value={scanner.url.replace(/^https?:\/\//, '')} />
          {scanner.ssid && <Row name="WiFi" value={scanner.ssid} />}
          <Button testID="disconnect" label="Disconnect" onPress={() => p.onMode({ kind: 'none' })} />
        </Card>
      )}
      {p.mode.kind === 'demo' && (
        <Card>
          <Text style={s.text}>Demo: a made-up scanner in this app. Nothing is recorded.</Text>
          <Button label="End demo" onPress={() => p.onMode({ kind: 'none' })} />
        </Card>
      )}
      {scanning ? (
        <>
          <View style={{ height: 320, borderRadius: 14, overflow: 'hidden' }}>
            <CameraView style={{ flex: 1 }} barcodeScannerSettings={{ barcodeTypes: ['qr'] }} onBarcodeScanned={({ data }) => use(data)} />
          </View>
          <Button label="Cancel" onPress={() => setScanning(false)} />
        </>
      ) : (
        <Button testID="scan" tone="active" label="Scan the QR code of a scanner" onPress={scan} />
      )}
      <TextInput testID="code" style={s.input} value={code} onChangeText={setCode} autoCapitalize="none" autoCorrect={false}
        placeholder="or paste its text: mandeye://…" placeholderTextColor={color.dim} onSubmitEditing={() => use(code)} />
      {message && <Text testID="message" style={[s.text, { color: '#ffd180' }]}>{message}</Text>}
      {p.mode.kind === 'none' && <Button testID="demo" label="Try the demo" onPress={() => p.onMode({ kind: 'demo' })} />}

      <Text style={s.heading}>Alerts</Text>
      {!p.notifications && (
        <Card>
          <Text style={s.text}>Notifications are off. With the phone locked, you would not learn of a problem.</Text>
          <Button testID="notifications" tone="warning" label="Allow notifications" onPress={p.onNotifications} />
          <Button label="Open Android settings" onPress={() => Linking.openSettings()} />
        </Card>
      )}
      <Text style={s.dim}>Alert when the link is lost during a recording for longer than</Text>
      <View style={s.buttons}>
        {WAITS.map((w) => (
          <Button key={w} label={w < 60 ? `${w} s` : `${w / 60} min`} tone={p.lostAfter === w ? 'active' : 'quiet'} onPress={() => p.onLostAfter(w)} />
        ))}
      </View>
    </>
  );
}
