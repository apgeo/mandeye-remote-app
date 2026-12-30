import { useState } from 'react';
import { Linking, Pressable, StyleSheet, Text, View } from 'react-native';
import app from '../../app.json';
import { Button, Card, color, Row, s } from '../ui.tsx';
import { ORIGINAL, versionRows, versionText } from '../versions.ts';
import type { Info, Status } from '../view.ts';

/** What runs on the phone and on the scanner. info: null while no scanner has told it. current: see versionRows */
export function Versions({ info, status, current }: { info: Info | null; status: Status | null; current: boolean }) {
  const [help, setHelp] = useState(false);
  return (
    <View testID="versions">
      <Card>
        <View style={v.head}>
          <Text style={s.heading}>Versions</Text>
          <Pressable testID="versions-help" accessibilityRole="button" accessibilityLabel="About these versions" accessibilityState={{ expanded: help }} aria-expanded={help} style={v.help} onPress={() => setHelp(!help)}>
            <Text style={s.label}>?</Text>
          </Pressable>
        </View>
        {versionRows(app.expo.version, info, status, current).map((r) => <Row key={r.name} {...r} />)}
        {!info && <Text style={s.dim}>Those of the scanner are shown while one is connected.</Text>}
        {help && (
          <>
            <Text testID="versions-about" style={s.text}>{versionText(info, status, current)}</Text>
            <Text style={s.dim}>The original project: {ORIGINAL}</Text>
            <Button testID="versions-link" label="Open the original project" onPress={() => { Linking.openURL(ORIGINAL).catch(() => {}); }} />
          </>
        )}
      </Card>
    </View>
  );
}

const v = StyleSheet.create({
  head: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  help: { width: 48, height: 48, borderRadius: 24, backgroundColor: color.line, alignItems: 'center', justifyContent: 'center' },
});
