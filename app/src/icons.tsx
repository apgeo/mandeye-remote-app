import { type ComponentRef, createContext, useContext, useEffect, useRef, useState } from 'react';
import { Image, type ImageSourcePropType, StyleSheet, Text, View } from 'react-native';

/** White on nothing, 96 pixels; they get their colour where they are shown. */
const ICONS = {
  above: require('../assets/icons/above.png'), again: require('../assets/icons/again.png'), back: require('../assets/icons/back.png'), behind: require('../assets/icons/behind.png'),
  'buttons-hide': require('../assets/icons/buttons-hide.png'), 'buttons-show': require('../assets/icons/buttons-show.png'), camera: require('../assets/icons/camera.png'),
  clear: require('../assets/icons/clear.png'), close: require('../assets/icons/close.png'), code: require('../assets/icons/code.png'), copy: require('../assets/icons/copy.png'),
  details: require('../assets/icons/details.png'), done: require('../assets/icons/done.png'), file: require('../assets/icons/file.png'), folder: require('../assets/icons/folder.png'),
  follow: require('../assets/icons/follow.png'), full: require('../assets/icons/full.png'), 'full-end': require('../assets/icons/full-end.png'),
  'keep-picture': require('../assets/icons/keep-picture.png'), light: require('../assets/icons/light.png'), map: require('../assets/icons/map.png'), mark: require('../assets/icons/mark.png'),
  measure: require('../assets/icons/measure.png'), 'new-map': require('../assets/icons/new-map.png'), now: require('../assets/icons/now.png'), picture: require('../assets/icons/picture.png'),
  play: require('../assets/icons/play.png'), power: require('../assets/icons/power.png'), problems: require('../assets/icons/problems.png'), remove: require('../assets/icons/remove.png'),
  rename: require('../assets/icons/rename.png'), save: require('../assets/icons/save.png'), scanner: require('../assets/icons/scanner.png'), settings: require('../assets/icons/settings.png'),
  share: require('../assets/icons/share.png'), start: require('../assets/icons/start.png'), still: require('../assets/icons/still.png'), stop: require('../assets/icons/stop.png'),
  surveys: require('../assets/icons/surveys.png'), undo: require('../assets/icons/undo.png'), view: require('../assets/icons/view.png'),
} satisfies Record<string, ImageSourcePropType>;
export type IconName = keyof typeof ICONS;

/** Whether buttons show a picture instead of words, where they have one. */
export const IconMode = createContext(false);
export const useIcons = () => useContext(IconMode);

export function Icon({ name, size = 26, tint }: { name: IconName; size?: number; tint: string }) {
  // The button is what is touched: on a picture, a browser would open its own menu.
  return <View style={{ pointerEvents: 'none' }}><Image source={ICONS[name]} tintColor={tint} style={{ width: size, height: size }} accessible={false} /></View>;
}

// --- what a button does, while a finger rests on it ------------------------------------------------------------------

type Tip = { text: string; x: number; y: number; width: number; height: number };
const SHOW_MS = 250;
const STAY_MS = 700; // after letting go, because the finger was in the way
export const LOOK_MS = 600; // whoever holds a button so long only wants to know what it does

let shown: Tip | null = null;
const listeners = new Set<(tip: Tip | null) => void>();
const tell = (tip: Tip | null) => { shown = tip; listeners.forEach((l) => l(tip)); };

/** For a button without words: give it the ref and both handlers. */
export function useTip(text: string) {
  const ref = useRef<ComponentRef<typeof View>>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const held = useRef(false);
  const mine = useRef<Tip | null>(null);
  const hide = () => { if (mine.current && shown === mine.current) tell(null); mine.current = null; };
  useEffect(() => () => { held.current = false; clearTimeout(timer.current); hide(); }, []);
  return {
    ref,
    onPressIn: () => {
      clearTimeout(timer.current);
      held.current = true;
      timer.current = setTimeout(() => ref.current?.measureInWindow((x, y, width, height) => {
        if (held.current) tell(mine.current = { text, x, y, width, height });
      }), SHOW_MS);
    },
    onPressOut: () => {
      held.current = false;
      clearTimeout(timer.current);
      timer.current = setTimeout(hide, STAY_MS);
    },
  };
}

/** Over everything else, once in every window: at the end of the app, and of each Modal with such buttons. */
export function Tips() {
  const [tip, setTip] = useState<Tip | null>(null);
  const [place, setPlace] = useState({ x: 0, y: 0, width: 0, height: 0 });
  const all = useRef<ComponentRef<typeof View>>(null);
  useEffect(() => {
    const look = (next: Tip | null) => {
      if (next) all.current?.measureInWindow((x, y, width, height) => setPlace({ x, y, width, height }));
      setTip(next);
    };
    listeners.add(look);
    return () => { listeners.delete(look); };
  }, []);
  const top = (tip?.y ?? 0) - place.y;
  const middle = tip && place.width ? (tip.x - place.x + tip.width / 2) / place.width : 0.5;
  return (
    <View ref={all} collapsable={false} style={t.all}>
      {tip && !!place.height && (
        <View style={[t.line, top > 80 ? { bottom: place.height - top + 10 } : { top: top + tip.height + 10 }, { alignItems: middle < 1 / 3 ? 'flex-start' : middle > 2 / 3 ? 'flex-end' : 'center' }]}>
          <Text testID="tip" style={t.text}>{tip.text}</Text>
        </View>
      )}
    </View>
  );
}

const t = StyleSheet.create({
  all: { ...StyleSheet.absoluteFill, pointerEvents: 'none' },
  line: { position: 'absolute', left: 8, right: 8 },
  text: { backgroundColor: '#f4f7f9', color: '#101418', fontSize: 17, fontWeight: '600', paddingHorizontal: 14, paddingVertical: 9, borderRadius: 10, overflow: 'hidden' },
});
