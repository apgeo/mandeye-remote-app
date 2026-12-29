import { Linking, Platform, Text, View } from 'react-native';
import { Connect } from '../Connect'; // without extension: Connect.web.tsx takes its place in a browser
import type { Connection } from '../connect.ts';
import { Button, Card, Row, s } from '../ui.tsx';
import type { Workflow } from '../workflow.ts';
import { MapSettings } from './MapSettings.tsx';
import { OdometrySettings } from './OdometrySettings.tsx';
import { WorkflowSettings } from './WorkflowSettings.tsx';

export type Mode = { kind: 'none' } | { kind: 'demo' } | { kind: 'scanner'; connection: Connection };
const WAITS = [30, 60, 180];

export function SettingsScreen(p: {
  mode: Mode; onMode: (m: Mode) => void; lostAfter: number; onLostAfter: (s: number) => void; notifications: boolean; onNotifications: () => void;
  workflow: Workflow; onWorkflow: (w: Workflow) => void;
}) {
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
      <Connect onConnection={(connection) => p.onMode({ kind: 'scanner', connection })} />
      {p.mode.kind === 'none' && <Button testID="demo" label="Try the demo" onPress={() => p.onMode({ kind: 'demo' })} />}

      <WorkflowSettings value={p.workflow} onChange={p.onWorkflow} />

      <OdometrySettings />

      <MapSettings />

      <Text style={s.heading}>Alerts</Text>
      {Platform.OS === 'web'
        ? <Text testID="no-alerts" style={s.text}>Alerts need the Android app. This page shows problems only while it is open in front of you, and is silent when the phone is locked.</Text>
        : <Alerts {...p} />}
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
