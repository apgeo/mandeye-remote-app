import { useState } from 'react';
import { Text, TextInput } from 'react-native';
import { type Connection, parseCode, parseWebLink, typed, webLink } from './connect.ts';
import { Button, color, s } from './ui.tsx';

/** Address and access code. The camera is only available to pages with encryption, which this one does not have. */
export function Connect({ onConnection }: { onConnection: (c: Connection) => void }) {
  const [address, setAddress] = useState(location.host);
  const [code, setCode] = useState('');
  const [message, setMessage] = useState<string | null>(null);

  const use = () => {
    const c = parseCode(code) ?? parseWebLink(code) ?? typed(address, code); // the whole link may be pasted as well
    if (!c) return setMessage('Please enter the address, for example 10.55.0.1:8080, and the access code.');
    setMessage(null);
    setCode('');
    // Every scanner serves its own page and answers only to that one, so another scanner means another page.
    if (c.url === location.origin) onConnection(c);
    else location.assign(webLink(c.url, c.token));
  };

  const input = { style: s.input, autoCapitalize: 'none', autoCorrect: false, placeholderTextColor: color.dim, onSubmitEditing: use } as const;
  return (
    <>
      <Text style={s.dim}>Join the WiFi of the scanner first. Then open the link that the scanner printed, or enter both here.</Text>
      <TextInput testID="address" aria-label="Address" {...input} value={address} onChangeText={setAddress} placeholder="Address" inputMode="url" />
      <TextInput testID="code" aria-label="Access code" {...input} value={code} onChangeText={setCode} placeholder="Access code" />
      <Button testID="connect" tone="active" label="Connect" onPress={use} />
      {message && <Text testID="message" style={[s.text, { color: '#ffd180' }]}>{message}</Text>}
    </>
  );
}
