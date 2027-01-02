import type { ReactNode } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { Icon, type IconName, LOOK_MS, useIcons, useTip } from './icons.tsx';
import type { Tone } from './view.ts';

// Dark, because the app is used underground; strong contrast for daylight.
export const color = { back: '#101418', card: '#1c2329', line: '#36414b', text: '#f4f7f9', dim: '#a9b6c0', key: '#4da3ff' };
export const TONE: Record<Tone, { back: string; text: string }> = {
  good: { back: '#14532d', text: '#ffffff' },
  active: { back: '#0b4a8f', text: '#ffffff' },
  warning: { back: '#ffc53d', text: '#1a1300' },
  bad: { back: '#c62828', text: '#ffffff' },
  quiet: { back: '#36414b', text: '#ffffff' },
};

type ButtonProps = { label: string; onPress: () => void; disabled?: boolean; big?: boolean; tone?: Tone; open?: boolean; testID?: string };

/** open: whether it shows what belongs to it, for a button that does so. icon: instead of the words, if the user wants that; leave it out while the words matter, as in "Really remove?".
 *  short: stays beside the icon, such as a number */
export function Button({ icon, short, ...p }: ButtonProps & { icon?: IconName; short?: string }) {
  const icons = useIcons();
  const tone = TONE[p.tone ?? 'quiet'];
  if (icons && icon) return <IconButton {...p} icon={icon} short={short} />;
  return (
    <Pressable testID={p.testID} accessibilityRole="button" accessibilityLabel={p.label} accessibilityState={{ disabled: !!p.disabled, expanded: p.open }} aria-expanded={p.open}
      disabled={p.disabled} onPress={p.onPress}
      style={({ pressed }) => [s.button, p.big && s.big, { backgroundColor: tone.back }, p.disabled && s.disabled, pressed && s.pressed]}>
      <Text style={[s.buttonText, p.big && s.bigText, { color: tone.text }]}>{p.label}</Text>
    </Pressable>
  );
}

/** Always an icon. Holding it tells what it does, and then letting go does nothing. Except for a big one: "Stop" must also work with a slow finger in a glove.
 *  over: small, and the map shows through */
export function IconButton({ icon, short, over, ...p }: ButtonProps & { icon: IconName; short?: string; over?: boolean }) {
  const tone = TONE[p.tone ?? 'quiet'];
  const tip = useTip(p.label);
  return (
    <Pressable {...tip} testID={p.testID} accessibilityRole="button" accessibilityLabel={p.label} accessibilityState={{ disabled: !!p.disabled, expanded: p.open }} aria-expanded={p.open}
      disabled={p.disabled} onPress={p.onPress} delayLongPress={LOOK_MS} onLongPress={p.big ? undefined : () => {}}
      style={({ pressed }) => [s.button, s.icon, icon === 'back' && s.alone, p.big && s.big, over ? s.over : { backgroundColor: tone.back }, p.disabled && s.disabled, pressed && s.pressed]}>
      <Icon name={icon} size={p.big ? 52 : 26} tint={tone.text} />
      {!!short && <Text style={[s.buttonText, { color: tone.text }]}>{short}</Text>}
    </Pressable>
  );
}

export function Row({ name, value, bad }: { name: string; value: string; bad?: boolean }) {
  return (
    <View style={s.row} accessible accessibilityLabel={`${name}: ${value}`}>
      <Text style={s.name}>{name}</Text>
      <Text style={[s.value, bad && { color: '#ff8a80' }]}>{value}</Text>
    </View>
  );
}

export const Card = ({ children }: { children: ReactNode }) => <View style={s.card}>{children}</View>;

/** Choices that belong together, with what they are about. open: the one the user is working on */
export const Group = ({ children, open }: { children: ReactNode; open?: boolean }) => <View style={[s.card, s.group, open && s.open]}>{children}</View>;

export const s = StyleSheet.create({
  button: { flexGrow: 1, minHeight: 52, borderRadius: 12, paddingHorizontal: 16, paddingVertical: 12, alignItems: 'center', justifyContent: 'center' },
  big: { minHeight: 96, borderRadius: 18 },
  icon: { flexDirection: 'row', gap: 8, minWidth: 48, minHeight: 48, paddingHorizontal: 8, paddingVertical: 8 },
  alone: { alignSelf: 'flex-start', minWidth: 72 },
  over: { flexGrow: 0, width: 48, backgroundColor: `${color.back}b3` },
  disabled: { opacity: 0.35 },
  pressed: { opacity: 0.7 },
  buttonText: { fontSize: 17, fontWeight: '600' },
  bigText: { fontSize: 28, fontWeight: '700' },
  card: { backgroundColor: color.card, borderRadius: 14, padding: 16, gap: 10 },
  group: { padding: 12, borderWidth: 2, borderColor: color.line },
  open: { borderColor: color.key },
  row: { flexDirection: 'row', justifyContent: 'space-between', gap: 12 },
  name: { color: color.dim, fontSize: 16 },
  value: { color: color.text, fontSize: 16, fontWeight: '600', flexShrink: 1, textAlign: 'right', fontVariant: ['tabular-nums'] },
  text: { color: color.text, fontSize: 16, lineHeight: 22 },
  dim: { color: color.dim, fontSize: 15, lineHeight: 21 },
  heading: { color: color.text, fontSize: 20, fontWeight: '700' },
  label: { color: color.text, fontSize: 17, fontWeight: '600' },
  input: { borderWidth: 1, borderColor: color.line, borderRadius: 10, paddingHorizontal: 14, minHeight: 50, color: color.text, fontSize: 17 },
  buttons: { flexDirection: 'row', gap: 12 },
});
