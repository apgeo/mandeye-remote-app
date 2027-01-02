import { CameraView, useCameraPermissions } from 'expo-camera';
import { useState } from 'react';
import { Text, TextInput, View } from 'react-native';
import { type Connection, parseCode } from './connect.ts';
import { Button, color, s } from './ui.tsx';

/** Scan or paste the scanner's code. In a browser Connect.web.tsx takes its place. */
export function Connect({ onConnection }: { onConnection: (c: Connection) => void }) {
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
      onConnection(connection);
    }
  };

  const scan = async () => {
    const answer = permission?.granted ? permission : await askPermission();
    if (answer.granted) setScanning(true);
    else setMessage('Without the camera, paste the text of the code below.');
  };

  return (
    <>
      {scanning ? (
        <>
          <View style={{ height: 320, borderRadius: 14, overflow: 'hidden' }}>
            <CameraView style={{ flex: 1 }} barcodeScannerSettings={{ barcodeTypes: ['qr'] }} onBarcodeScanned={({ data }) => use(data)} />
          </View>
          <Button icon="close" label="Cancel" onPress={() => setScanning(false)} />
        </>
      ) : (
        <Button icon="code" testID="scan" tone="active" label="Scan the QR code of a scanner" onPress={scan} />
      )}
      <TextInput testID="code" style={s.input} value={code} onChangeText={setCode} autoCapitalize="none" autoCorrect={false}
        placeholder="or paste its text: mandeye://…" placeholderTextColor={color.dim} onSubmitEditing={() => use(code)} />
      {message && <Text testID="message" style={[s.text, { color: '#ffd180' }]}>{message}</Text>}
    </>
  );
}
