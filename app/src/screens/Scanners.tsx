import { useState } from 'react';
import { Text, TextInput, View } from 'react-native';
import type { Connection } from '../connect.ts';
import { sameScanner } from '../scanners.ts';
import { Button, Card, color, Row, s } from '../ui.tsx';
import type { Info } from '../view.ts';

/** The scanners this phone knows. Tap one to use it. */
export function Scanners(p: {
  list: Connection[]; used: Connection | null; info: Info | null;
  onUse: (c: Connection | null) => void; onRename: (c: Connection, name: string) => void; onRemove: (c: Connection) => void;
}) {
  const [change, setChange] = useState<{ c: Connection; name: string } | null>(null);
  const [remove, setRemove] = useState<Connection | null>(null);
  const known = p.used && !p.list.some((c) => sameScanner(c, p.used!)) ? [...p.list, p.used] : p.list; // a browser keeps no list
  return known.map((c) => {
    const used = !!p.used && sameScanner(c, p.used);
    const version = used && p.info?.controller.version;
    return (
      <Card key={`${c.ssid} ${c.url} ${c.token}`}>
        {change?.c === c ? (
          <>
            <TextInput testID="scanner-name" style={s.input} value={change.name} maxLength={40} autoFocus placeholder="Name" placeholderTextColor={color.dim} onChangeText={(name) => setChange({ c, name })} />
            <View style={s.buttons}>
              <Button label="Cancel" onPress={() => setChange(null)} />
              <Button testID="scanner-name-save" tone="good" label="Save the name" onPress={() => { p.onRename(c, change.name); setChange(null); }} />
            </View>
          </>
        ) : (
          <>
            <Text testID={used ? 'used' : undefined} style={s.heading}>{c.name}{used ? ', in use' : ''}</Text>
            <Row name={c.ssid ? 'WiFi' : 'Address'} value={c.ssid ?? c.url.replace(/^https?:\/\//, '')} />
            {used && p.info && <Row name="Software" value={`${p.info.gateway_version}${version ? `, recording ${version}` : ''}`} />}
            {used ? (
              <View style={s.buttons}>
                <Button label="Rename" onPress={() => setChange({ c, name: c.name })} />
                <Button testID="disconnect" label="Disconnect" onPress={() => p.onUse(null)} />
              </View>
            ) : remove === c ? (
              <View style={s.buttons}>
                <Button label="Keep" onPress={() => setRemove(null)} />
                <Button testID="scanner-remove-yes" tone="bad" label="Remove, its code is needed again" onPress={() => { setRemove(null); p.onRemove(c); }} />
              </View>
            ) : (
              <View style={s.buttons}>
                <Button label="Rename" onPress={() => setChange({ c, name: c.name })} />
                <Button label="Remove" onPress={() => setRemove(c)} />
                <Button testID={`use-${c.ssid ?? c.name}`} tone="active" label="Use" onPress={() => p.onUse(c)} />
              </View>
            )}
          </>
        )}
      </Card>
    );
  });
}
