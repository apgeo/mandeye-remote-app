import { useState } from 'react';
import { Text, TextInput, View } from 'react-native';
import { odometry } from '../odometry'; // without extension: odometry.web.ts takes its place in a browser
import { KINDS, type Kind, type Quality, set, type Where } from '../odometryTypes.ts';
import { share } from '../share';
import { Button, Card, color, Group, s } from '../ui.tsx';
import { AboutMap, MapMethodChoice, type ScannerMap } from './MapMethod.tsx';
import { SpeedTrial } from './SpeedTrial.tsx';

const WHERE: [Where, string][] = [['scanner', 'Scanner'], ['phone', 'Phone'], ['both', 'Both']];
const QUALITY: [Quality, string][] = [['automatic', 'Automatic'], ['fast', 'Fast'], ['balanced', 'Balanced'], ['precise', 'Precise']];
const WAYS = [['show', 'On the screen'], ['sound', 'Sound'], ['vibrate', 'Vibration'], ['notify', 'When locked']] as const;

/** Where and how the way and the map are calculated, and which problems are told. */
export function OdometrySettings({ scanner }: { scanner: ScannerMap }) {
  const [o] = useState(odometry);
  const [now, setNow] = useState(() => o?.settings());
  const [kind, setKind] = useState<Kind | null>(null);
  const [text, setText] = useState<string | null>(null);
  const [said, setSaid] = useState('');
  if (!o || !now || !o.state().available) return (
    <>
      <AboutMap phone={false} />
      {o && <Text testID="no-odometry" style={s.text}>This phone cannot calculate the way itself. The scanner does it.</Text>}
      <MapMethodChoice {...scanner} both={false} />
    </>
  );
  const use = (changes: string) => {
    try {
      o.change(changes);
      setNow(o.settings());
      setSaid('');
      return true;
    } catch (e) {
      setSaid(e instanceof Error ? e.message : String(e));
      return false;
    }
  };
  const put = (path: string[], value: unknown) => use(set(now.changes, path, value));
  const { all } = now;
  return (
    <>
      <AboutMap phone />
      <Group>
        <Text style={s.label}>Calculated by</Text>
        <Text style={s.dim}>"Both" compares the two and tells when they disagree. Changing this or the quality begins a new map.</Text>
        <View style={s.buttons}>
          {WHERE.map(([w, name]) => <Button key={w} testID={`where-${w}`} label={name} tone={all.where === w ? 'active' : 'quiet'} onPress={() => put(['where'], w)} />)}
        </View>
      </Group>
      {all.where !== 'phone' && <MapMethodChoice {...scanner} both={all.where === 'both'} />}
      {all.where === 'scanner' ? <Text style={s.dim}>The messages about the way need the calculation on the phone.</Text> : (
        <>
          <Group>
            <Text style={s.label}>Quality</Text>
            <Text style={s.dim}>"Automatic" becomes faster when the phone falls behind or gets hot.</Text>
            <View style={[s.buttons, { flexWrap: 'wrap' }]}>
              {QUALITY.map(([q, name]) => <Button key={q} testID={`quality-${q}`} label={name} tone={all.quality === q ? 'active' : 'quiet'} onPress={() => put(['quality'], q)} />)}
            </View>
          </Group>
          <Group>
            <Text style={s.label}>Coming back to a mapped place</Text>
            <Text style={s.dim}>The app says how far the map is off, and offers to straighten it.</Text>
            <Button testID="loops-automatic" label={`Straighten the map by itself: ${all.loops.automatic ? 'on' : 'off'}`} tone={all.loops.automatic ? 'active' : 'quiet'}
              onPress={() => put(['loops', 'automatic'], !all.loops.automatic)} />
          </Group>
          <Text style={s.label}>Messages</Text>
          <Text style={s.dim}>Tap one to change how it is told. What it sounds like is set under "Warnings". With notifications switched off in Android it vibrates, but makes no sound.</Text>
          {(Object.keys(KINDS) as Kind[]).map((k) => {
            const c = all.checks[k];
            const how = !c.on ? 'off' : WAYS.filter(([w]) => c[w]).map(([, name]) => name.toLowerCase()).join(', ') || 'only kept in the list';
            const message = <Button key={k} testID={`check-${k}`} label={`${KINDS[k].name}: ${how}`} open={kind === k} onPress={() => setKind(kind === k ? null : k)} />;
            return kind !== k ? message : (
              <Group key={k} open>
                {message}
                <Text style={s.text}>{c.on ? 'How to tell you:' : 'You are not told of it:'}</Text>
                <View style={[s.buttons, { flexWrap: 'wrap' }]}>
                  <Button testID={`check-${k}-on`} label={c.on ? 'On' : 'Off'} tone={c.on ? 'active' : 'quiet'} onPress={() => put(['checks', k, 'on'], !c.on)} />
                  {c.on && WAYS.map(([w, name]) => <Button key={w} testID={`check-${k}-${w}`} label={name} tone={c[w] ? 'active' : 'quiet'} onPress={() => put(['checks', k, w], !c[w])} />)}
                </View>
              </Group>
            );
          })}
        </>
      )}
      <Button testID="odometry-text" label={text === null ? 'All values as text' : 'Close the text'} onPress={() => { setSaid(''); setText(text === null ? now.changes : null); }} />
      {text !== null && (
        <Card>
          <Text style={s.dim}>Only what differs from the defaults, for example {'{"checks": {"weak": {"matched_share": 0.3}}}'}. "Share all" shows every name.</Text>
          <TextInput testID="odometry-json" style={[s.input, { minHeight: 140, textAlignVertical: 'top', fontFamily: 'monospace', fontSize: 14 }]} multiline value={text} onChangeText={setText}
            autoCapitalize="none" autoCorrect={false} placeholderTextColor={color.dim} />
          <View style={[s.buttons, { flexWrap: 'wrap' }]}>
            <Button testID="odometry-use" label="Use" tone="active" onPress={() => { if (use(text)) setText(null); }} />
            <Button icon="share" testID="odometry-share" label="Share all" onPress={() => share('MANDEYE way and map settings', now.text).catch(() => {})} />
            <Button testID="odometry-default" label="Defaults" onPress={() => { if (use('{}')) setText('{}'); }} />
          </View>
        </Card>
      )}
      {!!said && <Text testID="odometry-said" accessibilityLiveRegion="polite" style={[s.text, { color: '#ff8a80' }]}>{said}</Text>}
      <SpeedTrial o={o} minutes={all.trial.minutes} onMinutes={(m) => put(['trial', 'minutes'], m)} />
    </>
  );
}
