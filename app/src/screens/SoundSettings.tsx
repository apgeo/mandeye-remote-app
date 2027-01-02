import { useState } from 'react';
import { Linking, Text, View } from 'react-native';
import { sounds } from '../sounds'; // without extension: sounds.web.ts takes its place in a browser
import { BUILT_IN, changed, described, type How, howTold, messageName, type SoundGroup, type SoundMessage, type SoundsNow } from '../soundTypes.ts';
import { Button, Card, Group, s } from '../ui.tsx';
import { VoiceButton } from '../VoiceButton.tsx';

const HOW: [How, string][] = [['silent', 'Silent'], ['sound', 'Sound'], ['spoken', 'Spoken']];
const NAMES: Record<string, string> = { alert_critical: 'Recording at risk', alert_warning: 'Warnings', odometry: 'Way and map' };

/** What each warning sounds like. */
export function SoundSettings({ onBack }: { onBack: () => void }) {
  const [x] = useState(sounds);
  const [now, setNow] = useState(() => x?.now());
  const [group, setGroup] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  if (!x || !now) return null;
  const use = (changes: string) => {
    x.change(changes);
    setNow(x.now());
    setSaid(null);
  };
  const put = (name: 'voice' | 'on_silent', value: boolean) => use(JSON.stringify({ ...JSON.parse(now.changes), [name]: value }));
  const hear = (place: string) => setSaid(x.tryOut(place));
  const choice = (what: 'groups' | 'messages', place: string, value: SoundGroup | SoundMessage) => (
    <Choice key={place} place={place} value={value} now={now} said={said} onSaid={setSaid} onTry={() => hear(place)}
      onChange={(v) => { use(changed(now.changes, what, place, v)); if (v?.sound) hear(place); }} />
  );
  return (
    <>
      <Button icon="back" testID="back" label="Back to the settings" onPress={onBack} />
      <Text style={s.heading}>Sounds of warnings</Text>
      {now.blocked.length > 0 && (
        <Card>
          <Text testID="sounds-blocked" style={s.text}>Switched off in the settings of Android, so without sound: {now.blocked.map((b) => NAMES[b] ?? b).join(', ')}.</Text>
          <Button label="Open Android settings" onPress={() => Linking.openSettings()} />
        </Card>
      )}
      <Card>
        <Button testID="voice" label={`Voice: ${now.voice ? 'on' : 'off'}`} tone={now.voice ? 'active' : 'quiet'} onPress={() => put('voice', !now.voice)} />
        <Text style={s.dim}>After the sound, a voice says what is wrong. Off: only the sound.</Text>
      </Card>
      <Card>
        <Button testID="on-silent" label={`Also on silent: ${now.on_silent ? 'on' : 'off'}`} tone={now.on_silent ? 'active' : 'quiet'} onPress={() => put('on_silent', !now.on_silent)} />
        <Text style={s.dim}>
          For warnings that put a recording at risk. They use the alarm volume and sound again until you tap them or touch the app, 20 seconds at most. With the alarm volume at 0 they use that of notifications. "Do not disturb" with total silence still blocks them. Off: they sound once, like other notifications.
        </Text>
        {now.on_silent && now.alarm_volume * 2 < now.alarm_volume_most && (
          <Text testID="alarm-volume" style={[s.text, { color: '#ffd180' }]}>The alarm volume of this phone is low: {now.alarm_volume} of {now.alarm_volume_most}. Raise it in Android's settings for sound.</Text>
        )}
      </Card>
      {now.groups.map((g) => {
        const button = <Button key={g.id} testID={`group-${g.id}`} label={`${g.name}: ${described(g, now)}`} open={group === g.id} onPress={() => { setGroup(group === g.id ? null : g.id); setMessage(null); setSaid(null); }} />;
        return group !== g.id ? button : (
          <Group key={g.id} open>
            {button}
            {!message && choice('groups', g.id, g)}
            <Button testID="vibrate" label={`Vibration: ${g.vibrate ? 'on' : 'off'}`} tone={g.vibrate ? 'active' : 'quiet'} onPress={() => use(changed(now.changes, 'groups', g.id, { vibrate: !g.vibrate }))} />
            <Text style={s.label}>Messages of this group</Text>
            <Text style={s.dim}>{g.id === 'way' ? 'Tap one to let it sound different. Which of them are told at all is set under "Way and map".' : 'Tap one to let it sound different.'}</Text>
            {now.messages.filter((m) => m.group === g.id).map((m) => {
              const line = <Button key={m.code} testID={`message-${m.code}`} label={`${messageName(m.code)}: ${described(m, now)}`} open={message === m.code} onPress={() => { setMessage(message === m.code ? null : m.code); setSaid(null); }} />;
              return message !== m.code ? line : (
                <Group key={m.code} open>
                  {line}
                  <Text testID="say" style={s.dim}>The voice says: "{m.say}"</Text>
                  {choice('messages', m.code, m)}
                </Group>
              );
            })}
          </Group>
        );
      })}
      <Button testID="sounds-default" label="All as delivered" disabled={now.changes === '{}'} onPress={() => use('{}')} />
    </>
  );
}

type Values = Parameters<typeof changed>[3];

function Choice({ place, value, now, said, onSaid, onTry, onChange }: {
  place: string; value: SoundGroup | SoundMessage; now: SoundsNow; said: string | null; onSaid: (text: string | null) => void; onTry: () => void; onChange: (v: Values) => void;
}) {
  const [record, setRecord] = useState(false);
  const [x] = useState(sounds);
  const single = 'code' in value;
  const own = !!value.how || !!value.sound;
  const has = now.files.includes(`own-${place}`);
  const pick = () => x?.pick(place).then((title) => { if (title) onChange({ sound: 'phone', title }); }).catch((e) => onSaid(e instanceof Error ? e.message : String(e)));
  const how = howTold(value, now);
  const silent = (how ?? now.groups.find((g) => single && g.id === value.group)?.how) === 'silent';
  return (
    <>
      {single && <Button testID="as-group" label="As its group" tone={own ? 'quiet' : 'active'} onPress={() => onChange(null)} />}
      <View style={s.buttons}>
        {HOW.map(([h, name]) => <Button key={h} testID={`how-${h}`} label={name} tone={how === h ? 'active' : 'quiet'} onPress={() => onChange({ how: h })} />)}
      </View>
      {how === 'spoken' && !now.voice && <Text style={s.dim}>The voice is off, so only the sound is heard.</Text>}
      {!silent && (
        <>
          <View style={[s.buttons, { flexWrap: 'wrap' }]}>
            {now.built_in.map((b) => <Button key={b} testID={`sound-${b}`} label={BUILT_IN[b] ?? b} tone={value.sound === b ? 'active' : 'quiet'} onPress={() => onChange({ sound: b })} />)}
            <Button testID="sound-own" label="Own recording" tone={value.sound === 'own' ? 'active' : 'quiet'} onPress={() => { setRecord(true); if (has) onChange({ sound: 'own' }); }} />
            <Button testID="sound-phone" label={value.sound === 'phone' ? `Phone: ${value.title}` : 'Sound of the phone'} tone={value.sound === 'phone' ? 'active' : 'quiet'} onPress={pick} />
          </View>
          {(record || value.sound === 'own') && x && (
            <>
              <Text style={s.dim}>{has ? 'To replace it, hold the button and talk, 10 seconds at most.' : 'Hold the button and talk, 10 seconds at most.'}</Text>
              <VoiceButton name={() => place} recorder={{ start: x.record, stop: x.stop }} onProblem={onSaid} onVoice={async () => onChange({ sound: 'own' })} />
            </>
          )}
          <Button icon="play" testID="try" label="Try" onPress={onTry} />
        </>
      )}
      {!!said && <Text testID="sounds-said" accessibilityLiveRegion="polite" style={[s.text, { color: '#ffd180' }]}>{said}</Text>}
    </>
  );
}
