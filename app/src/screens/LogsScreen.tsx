import { useEffect, useRef, useState } from 'react';
import { Platform, StyleSheet, Text, View } from 'react-native';
import app from '../../app.json';
import { eventLine, fileName, type LogPart, type LogStarts, missing, PARTS, report, SHOWN_LINES, startName, toShare } from '../maintenance.ts';
import { saveText } from '../save'; // without extension: a browser takes save.web.ts
import { share } from '../share';
import { Button, Card, s } from '../ui.tsx';
import { SwitchCard, text, type ToolProps, useSwitch } from './SwitchCard.tsx';

type What = LogPart | 'lidar';
type Found = { title: string; file: string; lines: string[]; note: string | null };
const WHAT: [What, string][] = [['lidar', 'Lidar events'], ...PARTS];
const FIRST_STARTS = 3;

/** The scanner reads its log only when a button here is pressed, and keeps nothing of it. */
export function LogsScreen({ link, online, info, status, name, onBack }: ToolProps) {
  const allowed = useSwitch('logs', link, online);
  const on = allowed.state === 'on';
  const [what, setWhat] = useState<What>('lidar');
  const [start, setStart] = useState(0);
  const [warnings, setWarnings] = useState(false);
  const [starts, setStarts] = useState<LogStarts | null>(null);
  const [all, setAll] = useState(false);
  const [found, setFound] = useState<Found | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const recording = !!status?.recording;
  const open = useRef(true);
  useEffect(() => { open.current = true; return () => { open.current = false; }; }, []);

  /** One thing at a time, as on the scanner */
  const run = async (title: string, work: () => Promise<string | null | void>) => {
    setBusy(title);
    setMessage(null);
    try {
      const said = await work();
      if (open.current && said) setMessage(said);
    } catch (e) {
      if (!open.current) return;
      setMessage(text(e));
      allowed.again();
    } finally {
      if (open.current) setBusy(null);
    }
  };

  useEffect(() => {
    if (!link || !online || !on || (starts && (!starts.limited || recording))) return; // during a recording perhaps only this start is told
    run('Looking for the starts', async () => { const x = await link.maintenance.starts(); if (open.current) setStarts(x); });
  }, [link, online, on, recording]);

  const choose = (change: () => void) => { change(); setFound(null); setMessage(null); };
  const label = WHAT.find(([w]) => w === what)![1];
  const read = () => link && run('Reading', async () => {
    const title = `${label}, ${start ? `${-start} start${start === -1 ? '' : 's'} before` : 'this start'}`;
    const file = what === 'lidar' ? 'lidar events' : `log ${what}`;
    if (what === 'lidar') {
      const x = await link.maintenance.lidarEvents(start);
      setFound({ title, file, lines: x.events.filter((e) => !warnings || e.level !== 'info').map(eventLine), note: missing(x) });
    } else {
      const x = await link.maintenance.log(what, start, warnings);
      setFound({ title, file, lines: x.text ? x.text.split('\n') : [], note: missing(x) });
    }
  });
  const everything = () => link && run('Reading everything', async () => {
    const made = await report(link.maintenance, { name, app: app.expo.version, phone: `${Platform.OS} ${Platform.Version ?? ''}`.trim(), info, status, now: new Date() },
      (done, of) => { if (open.current) setBusy(`Reading everything, ${done + 1} of ${of}`); }, () => open.current);
    return made && `Saved: ${await saveText(fileName('report', new Date()), made)}`;
  });

  const listed = (starts?.starts ?? []).slice(0, all ? undefined : FIRST_STARTS);
  const content = found ? [found.title, found.note, ...found.lines].filter((x) => x !== null).join('\n') : '';
  return (
    <>
      <Button icon="back" testID="back" label="Back to the settings" onPress={onBack} />
      <Text style={s.heading}>Logs</Text>
      {!online && <Text testID="logs-hint" style={[s.text, { color: '#ffd180' }]}>No connection to the scanner.</Text>}
      {on && (
        <>
          <View style={l.wrap}>
            {WHAT.map(([w, text]) => <Button key={w} testID={`log-${w}`} label={text} tone={what === w ? 'active' : 'quiet'} onPress={() => choose(() => setWhat(w))} />)}
          </View>
          {listed.map((x) => <Button key={x.start} testID={`start${x.start}`} label={startName(x)} tone={start === x.start ? 'active' : 'quiet'} onPress={() => choose(() => setStart(x.start))} />)}
          {starts?.limited && <Text testID="starts-hint" style={s.dim}>Something is being recorded. Earlier starts can be chosen afterwards.</Text>}
          {starts && !all && starts.starts.length > FIRST_STARTS && <Button testID="more-starts" label={`Show all ${starts.starts.length} starts`} onPress={() => setAll(true)} />}
          <View style={s.buttons}>
            <Button testID="log-all" label="Everything" tone={warnings ? 'quiet' : 'active'} onPress={() => choose(() => setWarnings(false))} />
            <Button testID="log-warnings" label="Only problems" tone={warnings ? 'active' : 'quiet'} onPress={() => choose(() => setWarnings(true))} />
          </View>
          <Button testID="log-read" tone="good" label={busy ?? `Read: ${label}`} disabled={!online || !!busy} onPress={read} />
        </>
      )}
      {on && message && <Text testID="logs-message" accessibilityLiveRegion="polite" style={[s.text, { color: '#ffd180' }]}>{message}</Text>}
      {on && found && (
        <Card>
          <Text style={s.heading}>{found.title}</Text>
          {found.note && <Text style={s.dim}>{found.note}</Text>}
          {!found.lines.length && <Text testID="log-empty" style={s.text}>There is nothing.</Text>}
          {!!found.lines.length && (
            <>
              <View style={s.buttons}>
                {Platform.OS !== 'web' && <Button icon="share" testID="log-share" label="Share" onPress={() => run('Sharing', () => share(`Scanner: ${found.title}`, toShare(content)))} />}
                <Button icon="save" testID="log-save" label="Save as a file" disabled={!!busy} onPress={() => run('Saving', async () => `Saved: ${await saveText(fileName(found.file, new Date()), content)}`)} />
              </View>
              {found.lines.length > SHOWN_LINES && <Text style={s.dim}>The last {SHOWN_LINES} of {found.lines.length.toLocaleString()} lines. "Save as a file" gives all of them.</Text>}
              <Text testID="log-text" selectable style={l.text}>{found.lines.slice(-SHOWN_LINES).join('\n')}</Text>
            </>
          )}
        </Card>
      )}
      {on && (
        <Card>
          <Text style={s.text}>For somebody who helps you: the logs of the last two starts, lidar events, versions, statistics and status in one file on this {Platform.OS === 'web' ? 'device' : 'phone, in Download/MANDEYE'}. Access codes, passwords and places are taken out, but look through it before you give it away.</Text>
          <Button testID="log-everything" label="Save everything" disabled={!online || !!busy} onPress={everything} />
        </Card>
      )}
      <SwitchCard what="logs" value={allowed} online={online} />
    </>
  );
}

const l = StyleSheet.create({
  wrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  text: { ...s.dim, color: '#dbe4ea', fontSize: 13, lineHeight: 18, fontFamily: Platform.select({ android: 'monospace', default: 'Menlo, Consolas, monospace' }) },
});
