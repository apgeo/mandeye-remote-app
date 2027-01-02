import { useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import type { ScannerLink } from '../link.ts';
import { explanation, type MapMethod, METHOD, type Method, METHODS } from '../mapMethod.ts';
import { Button, Card, Group, s } from '../ui.tsx';
import type { Info } from '../view.ts';

export type ScannerMap = { link: ScannerLink | null; online: boolean; info: Info | null; recording: boolean };

/** Which method the scanner uses. both: the phone calculates at the same time, to compare */
export function MapMethodChoice({ link, online, info, recording, both }: ScannerMap & { both: boolean }) {
  const [now, setNow] = useState<MapMethod | null>(null);
  const [asked, setAsked] = useState<Method | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const can = !!link && online && !!info?.can?.includes('map-method');
  const told = (e: unknown) => setMessage(e instanceof Error ? e.message : String(e));
  useEffect(() => {
    setNow(null);
    setAsked(null);
    setMessage(null);
    if (!link || !can) return;
    let open = true;
    link.maintenance.mapMethod().then((m) => { if (open) setNow(m); }).catch((e) => { if (open) told(e); });
    return () => { open = false; };
  }, [link, can]);
  const use = (method: Method) => { setAsked(null); setMessage(null); link?.maintenance.setMapMethod(method).then(setNow).catch(told); };
  return (
    <Group>
      <Text style={s.label}>Method on the scanner</Text>
      {!can ? (
        <Text testID="map-method-hint" style={s.dim}>{!link || !online ? 'Connect to the scanner to choose: HDMapping or RKO-LIO.' : 'This scanner has older software. It always uses RKO-LIO.'}</Text>
      ) : (
        <>
          <View style={s.buttons}>
            {METHODS.map((m) => <Button key={m} testID={`map-method-${m}`} label={METHOD[m]} tone={now?.method === m ? 'active' : 'quiet'} disabled={!now?.methods.includes(m)}
              onPress={() => { if (m !== now?.method) { if (recording) setAsked(m); else use(m); } }} />)}
          </View>
          {asked && (
            <Card>
              <Text style={s.text}>A recording is running. It goes on unchanged, but the map on the screen begins again from here, on every phone.</Text>
              <View style={s.buttons}>
                <Button testID="map-method-keep" label="Leave it" tone="active" onPress={() => setAsked(null)} />
                <Button testID="map-method-change" label={`Use ${METHOD[asked]}`} onPress={() => use(asked)} />
              </View>
            </Card>
          )}
          {now && !now.methods.includes('hdmapping') && <Text style={s.dim}>HDMapping does not run on this scanner.</Text>}
          {both && now?.method === 'hdmapping' && <Text testID="map-method-same" style={s.dim}>The phone uses HDMapping, too. For a real comparison choose RKO-LIO here.</Text>}
        </>
      )}
      {message && <Text testID="map-method-message" style={[s.text, { color: '#ffd180' }]}>{message}</Text>}
    </Group>
  );
}

/** The heading of these settings, with a button that says what they mean. */
export function AboutMap({ phone }: { phone: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Text style={s.heading}>Way and map</Text>
      <Button testID="map-about" label={open ? 'Close the explanation' : 'What do these settings mean?'} open={open} onPress={() => setOpen(!open)} />
      {open && (
        <Card>
          <View testID="map-about-text" style={{ gap: 10 }}>
            {explanation(phone).map(({ title, text }) => (
              <View key={title} style={{ gap: 6 }}>
                <Text style={s.label}>{title}</Text>
                {text.map((t) => <Text key={t} style={s.text}>{t}</Text>)}
              </View>
            ))}
          </View>
        </Card>
      )}
    </>
  );
}
