import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { Card, color, s, TONE } from '../ui.tsx';
import { type Check, checkSummary } from '../workflow.ts';

const SIGN: Record<Check['state'], { sign: string; color: string }> = {
  ok: { sign: '✓', color: '#7ddc9a' }, look: { sign: '!', color: TONE.warning.back }, bad: { sign: '✕', color: '#ff8a80' }, unknown: { sign: '?', color: color.dim },
};

/** One line when all is fine; what needs attention is always open. */
export function Checklist({ checks }: { checks: Check[] }) {
  const [all, setAll] = useState(false);
  const summary = checkSummary(checks);
  const shown = all ? checks : checks.filter((c) => c.state !== 'ok');
  return (
    <Card>
      <Pressable testID="checks" accessibilityRole="button" accessibilityState={{ expanded: all }} accessibilityLabel={`${summary.text}. ${all ? 'Show less' : 'Show all checks'}`}
        style={c.head} onPress={() => setAll(!all)}>
        <Text style={[s.heading, c.grow]}>{summary.text}</Text>
        <Text style={s.dim}>{all ? 'Less' : 'All'}</Text>
      </Pressable>
      {shown.map((check) => (
        <View key={check.id} testID={`check-${check.id}`} style={c.line} accessible accessibilityLabel={`${check.name}: ${check.text}`}>
          <Text style={[c.sign, { color: SIGN[check.state].color }]}>{SIGN[check.state].sign}</Text>
          <Text style={[s.text, c.grow]}>{check.name}: {check.text}</Text>
        </View>
      ))}
    </Card>
  );
}

const c = StyleSheet.create({
  head: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 32 },
  grow: { flex: 1 },
  line: { flexDirection: 'row', gap: 10 },
  sign: { width: 20, fontSize: 18, fontWeight: '800', textAlign: 'center' },
});
