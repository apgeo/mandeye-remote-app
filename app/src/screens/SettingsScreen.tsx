import { useState } from 'react';
import { Linking, Platform, Text, View } from 'react-native';
import { Connect } from '../Connect'; // without extension: Connect.web.tsx takes its place in a browser
import type { Connection } from '../connect.ts';
import { Button, Card, s } from '../ui.tsx';
import type { Info, Status } from '../view.ts';
import type { Workflow } from '../workflow.ts';
import { BuzzerCard } from './BuzzerCard.tsx';
import { ButtonSettings } from './ButtonSettings.tsx';
import { MapSettings } from './MapSettings.tsx';
import { OdometrySettings } from './OdometrySettings.tsx';
import { Scanners } from './Scanners.tsx';
import { ScannerTools, ToolScreen } from './ScannerTools.tsx';
import { SoundSettings } from './SoundSettings.tsx';
import type { Tool, ToolProps } from './SwitchCard.tsx';
import { TelemetryCard } from './TelemetryCard.tsx';
import { Versions } from './Versions.tsx';
import { WorkflowSettings } from './WorkflowSettings.tsx';

export type Mode = { kind: 'none' } | { kind: 'demo' } | { kind: 'scanner'; connection: Connection };
const WAITS = [30, 60, 180];

export function SettingsScreen(p: Pick<ToolProps, 'link' | 'online' | 'status'> & {
  mode: Mode; onMode: (m: Mode) => void; lostAfter: number; onLostAfter: (s: number) => void; notifications: boolean; onNotifications: () => void;
  workflow: Workflow; onWorkflow: (w: Workflow) => void; icons: boolean; onIcons: (on: boolean) => void;
  scanners: Connection[]; info: Info | null; infoCurrent: boolean; busy: boolean; onRename: (c: Connection, name: string) => void; onRemove: (c: Connection) => void; // busy: the scanner in use is recording
  asked: Mode | null; onTop: () => void; onAsk: (m: Mode | null) => void; // a change that waits for a second press
}) {
  const scanner = p.mode.kind === 'scanner' ? p.mode.connection : null;
  const { asked, onAsk } = p;
  const [tool, setTool] = useState<Tool | null>(null);
  const [sounds, setSounds] = useState(false);
  const change = (mode: Mode) => (scanner && p.busy ? onAsk(mode) : p.onMode(mode));
  if (tool && !asked && p.mode.kind !== 'none') return <ToolScreen key={scanner?.url ?? 'demo'} tool={tool} link={p.link} online={p.online} info={p.info} status={p.status} name={scanner?.name ?? 'Demo'} onBack={() => setTool(null)} />;
  if (sounds && !asked) return <SoundSettings onBack={() => setSounds(false)} />;
  return (
    <>
      <Text style={s.heading}>Scanner</Text>
      {asked && scanner && (
        <Card>
          <Text style={s.heading}>{scanner.name} is recording</Text>
          <Text style={s.text}>It goes on recording, but this phone will no longer warn you if something goes wrong there.</Text>
          <View style={s.buttons}>
            <Button testID="stay" tone="active" label="Stay connected" onPress={() => onAsk(null)} />
            <Button testID="leave" tone="bad" label={asked.kind === 'scanner' ? `Change to ${asked.connection.name}` : 'Disconnect anyway'} onPress={() => { onAsk(null); p.onMode(asked); }} />
          </View>
        </Card>
      )}
      <Scanners list={p.scanners} used={scanner} onRename={p.onRename} onRemove={p.onRemove}
        onUse={(connection) => change(connection ? { kind: 'scanner', connection } : { kind: 'none' })} />
      {p.mode.kind === 'demo' && (
        <Card>
          <Text style={s.text}>Demo: a made-up scanner in this app. Nothing is recorded.</Text>
          <Button label="End demo" onPress={() => p.onMode({ kind: 'none' })} />
        </Card>
      )}
      {p.mode.kind !== 'none' && <ScannerTools info={p.info} online={p.online} onOpen={setTool} />}
      {p.mode.kind !== 'none' && p.link && p.online && p.info?.can?.includes('telemetry') && <TelemetryCard link={p.link} state={p.status?.state} />}
      {p.mode.kind !== 'none' && p.link && p.online && p.info?.can?.includes('buzzer') && <BuzzerCard link={p.link} />}
      <Connect onConnection={(connection) => change({ kind: 'scanner', connection })} />
      {p.mode.kind === 'none' && <Button testID="demo" label="Try the demo" onPress={() => p.onMode({ kind: 'demo' })} />}

      <ButtonSettings icons={p.icons} onIcons={p.onIcons} />

      <WorkflowSettings value={p.workflow} onChange={p.onWorkflow} />

      <OdometrySettings scanner={{ link: p.mode.kind === 'none' ? null : p.link, online: p.online, info: p.info, recording: !!p.status?.recording }} />

      <MapSettings />

      <Text style={s.heading}>Warnings</Text>
      {Platform.OS === 'web'
        ? <Text testID="no-alerts" style={s.text}>Alerts need the Android app. This page shows problems only while it is open in front of you, and is silent when the phone is locked.</Text>
        : <><Alerts {...p} /><Button testID="sounds" label="Sounds and voice" onPress={() => { setSounds(true); p.onTop(); }} /></>}

      <Versions info={p.info} status={p.status} current={p.infoCurrent} />
    </>
  );
}

function Alerts(p: { lostAfter: number; onLostAfter: (s: number) => void; notifications: boolean; onNotifications: () => void }) {
  return (
    <>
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
